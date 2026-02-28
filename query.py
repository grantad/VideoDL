"""
Semantic Search CLI for Startup Empire Transcripts
====================================================
Query the ChromaDB vector database for relevant transcript chunks.

Usage:
    uv run python query.py "How do I set up automations?"
    uv run python query.py "vibe coding tutorial" --results 10
    uv run python query.py --list-courses
"""

import sys
import chromadb
from pathlib import Path

CHROMA_DIR = Path(__file__).parent / "chroma_db"
COLLECTION_NAME = "startup_empire_transcripts"


def get_collection():
    """Get the ChromaDB collection."""
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    try:
        return client.get_collection(name=COLLECTION_NAME)
    except Exception:
        print("❌ Collection not found. Run ingest.py first.")
        sys.exit(1)


def search(query: str, n_results: int = 5):
    """Search the transcript database."""
    collection = get_collection()

    results = collection.query(
        query_texts=[query],
        n_results=n_results,
        include=["documents", "metadatas", "distances"],
    )

    if not results["documents"] or not results["documents"][0]:
        print("No results found.")
        return

    print(f"\n🔍 Search: \"{query}\"")
    print(f"   Found {len(results['documents'][0])} results\n")
    print("=" * 70)

    for i, (doc, meta, dist) in enumerate(zip(
        results["documents"][0],
        results["metadatas"][0],
        results["distances"][0],
    )):
        relevance = max(0, (2 - dist) / 2) * 100  # Cosine distance: 0=identical, 2=opposite
        print(f"\n📌 Result {i+1} (relevance: {relevance:.1f}%)")
        print(f"   📖 Course: {meta['course']}")
        print(f"   📁 Module: {meta['module']}")
        print(f"   🎬 Lesson: {meta['lesson']}")
        print(f"   ⏱️  Timestamp: {meta['timestamp_start']} - {meta['timestamp_end']}")
        print(f"   🔗 {meta['youtube_url']}&t={int(float(meta['timestamp_start'].split(':')[0])*60 + float(meta['timestamp_start'].split(':')[-1]))}s")
        print(f"   {'─' * 60}")
        # Show first 300 chars of the chunk
        preview = doc[:300] + "..." if len(doc) > 300 else doc
        print(f"   {preview}")
        print()


def list_courses():
    """List all courses in the database."""
    collection = get_collection()
    all_data = collection.get(include=["metadatas"])

    courses = {}
    for meta in all_data["metadatas"]:
        course = meta["course"]
        lesson = meta["lesson"]
        if course not in courses:
            courses[course] = set()
        courses[course].add(lesson)

    print(f"\n📚 Courses in database ({len(courses)} total)\n")
    for course, lessons in sorted(courses.items()):
        print(f"  📖 {course} ({len(lessons)} lessons)")
        for lesson in sorted(lessons):
            print(f"      🎬 {lesson}")


def stats():
    """Show database statistics."""
    collection = get_collection()
    count = collection.count()
    all_data = collection.get(include=["metadatas"])

    courses = set()
    lessons = set()
    videos = set()

    for meta in all_data["metadatas"]:
        courses.add(meta["course"])
        lessons.add(meta["lesson"])
        videos.add(meta["youtube_id"])

    print(f"\n📊 Database Statistics")
    print(f"   Total chunks: {count}")
    print(f"   Courses: {len(courses)}")
    print(f"   Lessons: {len(lessons)}")
    print(f"   Unique videos: {len(videos)}")
    print(f"   Storage: {CHROMA_DIR}")


def main():
    if len(sys.argv) < 2:
        print("Usage:")
        print('  uv run python query.py "your search query"')
        print("  uv run python query.py --list-courses")
        print("  uv run python query.py --stats")
        return

    if sys.argv[1] == "--list-courses":
        list_courses()
    elif sys.argv[1] == "--stats":
        stats()
    elif sys.argv[1] == "--search" and len(sys.argv) > 2:
        query = sys.argv[2]
        n_results = 5
        if "--results" in sys.argv:
            idx = sys.argv.index("--results")
            if idx + 1 < len(sys.argv):
                n_results = int(sys.argv[idx + 1])
        search(query, n_results)
    else:
        query = sys.argv[1]
        n_results = 5
        if "--results" in sys.argv:
            idx = sys.argv.index("--results")
            if idx + 1 < len(sys.argv):
                n_results = int(sys.argv[idx + 1])
        search(query, n_results)


if __name__ == "__main__":
    main()
