"""
Video Transcript Ingest Pipeline
=================================
Reads video_manifest.json, fetches YouTube transcripts, chunks them,
and stores everything in a local ChromaDB vector database.

Usage:
    uv run python ingest.py
    uv run python ingest.py --manifest video_manifest.json
    uv run python ingest.py --cookies /path/to/cookies.txt

Rate limiting: 5s delay between requests + exponential backoff on IP blocks.
Skips already-ingested videos (idempotent re-runs).
"""

import json
import sys
import time
import hashlib
from pathlib import Path
from youtube_transcript_api import YouTubeTranscriptApi
from youtube_transcript_api._errors import (
    TranscriptsDisabled,
    NoTranscriptFound,
    VideoUnavailable,
    IpBlocked,
    RequestBlocked,
)
import chromadb

MANIFEST_FILE = Path(__file__).parent / "video_manifest.json"
CHROMA_DIR = Path(__file__).parent / "chroma_db"
COLLECTION_NAME = "startup_empire_transcripts"

# Chunking config
CHUNK_SIZE = 500  # approximate words per chunk
CHUNK_OVERLAP = 50  # words of overlap between chunks

# Rate limiting config
REQUEST_DELAY = 5      # seconds between requests
MAX_RETRIES = 3        # max retries on IP block
BACKOFF_DELAYS = [10, 30, 60]  # seconds to wait on each retry

# Global API instance (set in main() with optional cookies)
_ytt_api = None


def fetch_transcript(youtube_id: str) -> list[dict] | None:
    """Fetch transcript for a YouTube video with retry+backoff. Returns list of {text, start, duration} or None."""
    global _ytt_api
    if _ytt_api is None:
        _ytt_api = YouTubeTranscriptApi()

    for attempt in range(MAX_RETRIES + 1):
        try:
            transcript = _ytt_api.fetch(youtube_id)
            return [
                {"text": snippet.text, "start": snippet.start, "duration": snippet.duration}
                for snippet in transcript
            ]
        except (TranscriptsDisabled, NoTranscriptFound, VideoUnavailable) as e:
            print(f"  ⚠️  Could not fetch transcript for {youtube_id}: {type(e).__name__}")
            return None
        except (IpBlocked, RequestBlocked) as e:
            if attempt < MAX_RETRIES:
                wait = BACKOFF_DELAYS[min(attempt, len(BACKOFF_DELAYS) - 1)]
                print(f"  🔄 IP blocked, retry {attempt+1}/{MAX_RETRIES} in {wait}s...")
                time.sleep(wait)
                continue
            else:
                print(f"  ❌ IP blocked after {MAX_RETRIES} retries for {youtube_id}")
                return None
        except Exception as e:
            print(f"  ❌ Unexpected error for {youtube_id}: {type(e).__name__}: {e}")
            return None
    return None


def format_timestamp(seconds: float) -> str:
    """Convert seconds to HH:MM:SS format."""
    hours = int(seconds // 3600)
    minutes = int((seconds % 3600) // 60)
    secs = int(seconds % 60)
    if hours > 0:
        return f"{hours:02d}:{minutes:02d}:{secs:02d}"
    return f"{minutes:02d}:{secs:02d}"


def transcript_to_text(transcript: list[dict]) -> str:
    """Convert transcript segments into a single text string."""
    return " ".join(seg["text"] for seg in transcript)


def chunk_transcript(
    transcript: list[dict], chunk_size: int = CHUNK_SIZE, overlap: int = CHUNK_OVERLAP
) -> list[dict]:
    """
    Chunk a transcript into segments of approximately `chunk_size` words
    with `overlap` words of overlap. Each chunk includes timestamp info.
    """
    if not transcript:
        return []

    chunks = []
    words = []
    word_timestamps = []

    # Build word-level timestamp mapping
    for seg in transcript:
        seg_words = seg["text"].split()
        for i, word in enumerate(seg_words):
            words.append(word)
            # Approximate timestamp for each word within the segment
            frac = i / max(len(seg_words), 1)
            word_timestamps.append(seg["start"] + frac * seg["duration"])

    # Create chunks with overlap
    start_idx = 0
    while start_idx < len(words):
        end_idx = min(start_idx + chunk_size, len(words))
        chunk_words = words[start_idx:end_idx]
        chunk_text = " ".join(chunk_words)

        timestamp_start = word_timestamps[start_idx]
        timestamp_end = word_timestamps[min(end_idx - 1, len(word_timestamps) - 1)]

        chunks.append({
            "text": chunk_text,
            "timestamp_start": timestamp_start,
            "timestamp_end": timestamp_end,
            "timestamp_start_fmt": format_timestamp(timestamp_start),
            "timestamp_end_fmt": format_timestamp(timestamp_end),
            "word_count": len(chunk_words),
        })

        # Move forward by (chunk_size - overlap)
        start_idx += chunk_size - overlap
        if end_idx >= len(words):
            break

    return chunks


def generate_chunk_id(course: str, lesson: str, youtube_id: str, chunk_idx: int) -> str:
    """Generate a deterministic ID for a chunk."""
    raw = f"{course}::{lesson}::{youtube_id}::{chunk_idx}"
    return hashlib.md5(raw.encode()).hexdigest()


def ingest_to_chromadb(manifest: list[dict]):
    """Process manifest and ingest transcripts into ChromaDB."""
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))

    # Create or get collection
    collection = client.get_or_create_collection(
        name=COLLECTION_NAME,
        metadata={"description": "Startup Empire classroom video transcripts"},
    )

    print(f"📦 Using ChromaDB collection: {COLLECTION_NAME}")
    print(f"   Storage: {CHROMA_DIR}\n")

    total_chunks = 0
    success_count = 0
    fail_count = 0

    for i, entry in enumerate(manifest):
        course = entry["course"]
        module = entry.get("module", "Unknown Module")
        lesson = entry["lesson"]
        youtube_ids = entry["youtube_ids"]

        print(f"[{i+1}/{len(manifest)}] {course} > {lesson}")

        for youtube_id in youtube_ids:
            # Check if already ingested
            existing = collection.get(where={"youtube_id": youtube_id})
            if existing and existing["ids"]:
                print(f"  ⏭️  Already ingested: {youtube_id} ({len(existing['ids'])} chunks)")
                total_chunks += len(existing["ids"])
                success_count += 1
                continue

            # Fetch transcript (with rate limiting)
            transcript = fetch_transcript(youtube_id)
            time.sleep(REQUEST_DELAY)  # Rate limit
            if not transcript:
                fail_count += 1
                continue

            # Chunk the transcript
            chunks = chunk_transcript(transcript)
            if not chunks:
                print(f"  ⚠️  Empty transcript for {youtube_id}")
                fail_count += 1
                continue

            # Prepare batch for ChromaDB
            ids = []
            documents = []
            metadatas = []

            for chunk_idx, chunk in enumerate(chunks):
                chunk_id = generate_chunk_id(course, lesson, youtube_id, chunk_idx)
                ids.append(chunk_id)
                documents.append(chunk["text"])
                metadatas.append({
                    "course": course,
                    "module": module,
                    "lesson": lesson,
                    "youtube_id": youtube_id,
                    "youtube_url": f"https://www.youtube.com/watch?v={youtube_id}",
                    "chunk_index": chunk_idx,
                    "total_chunks": len(chunks),
                    "timestamp_start": chunk["timestamp_start_fmt"],
                    "timestamp_end": chunk["timestamp_end_fmt"],
                    "word_count": chunk["word_count"],
                })

            # Upsert to ChromaDB
            collection.upsert(ids=ids, documents=documents, metadatas=metadatas)
            total_chunks += len(chunks)
            success_count += 1
            print(f"  ✅ {youtube_id}: {len(chunks)} chunks ingested")

    print(f"\n{'='*50}")
    print(f"📊 Ingestion Complete!")
    print(f"   Videos processed: {success_count}")
    print(f"   Videos failed: {fail_count}")
    print(f"   Total chunks stored: {total_chunks}")
    print(f"   Collection: {COLLECTION_NAME}")
    print(f"   Storage: {CHROMA_DIR}")


def main():
    global _ytt_api

    # Check for custom manifest path
    manifest_path = MANIFEST_FILE
    if "--manifest" in sys.argv:
        idx = sys.argv.index("--manifest")
        if idx + 1 < len(sys.argv):
            manifest_path = Path(sys.argv[idx + 1])

    # Optional cookies file for YouTube auth (bypasses IP blocks)
    cookies_path = None
    if "--cookies" in sys.argv:
        idx = sys.argv.index("--cookies")
        if idx + 1 < len(sys.argv):
            cookies_path = sys.argv[idx + 1]
            print(f"🍪 Using cookies from: {cookies_path}")
            import http.cookiejar
            import requests as req
            cookie_jar = http.cookiejar.MozillaCookieJar(cookies_path)
            cookie_jar.load(ignore_discard=True, ignore_expires=True)
            session = req.Session()
            session.cookies = cookie_jar
            _ytt_api = YouTubeTranscriptApi(http_client=session)

    if not manifest_path.exists():
        print(f"❌ Manifest not found: {manifest_path}")
        print("   Run scrape_videos.py first to generate the manifest.")
        return

    manifest = json.loads(manifest_path.read_text())
    print(f"📋 Loaded manifest: {len(manifest)} entries from {manifest_path}")
    print(f"⏱️  Rate limit: {REQUEST_DELAY}s between requests\n")

    ingest_to_chromadb(manifest)


if __name__ == "__main__":
    main()
