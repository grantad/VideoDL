"""
Transcript Explorer — Web GUI
==============================
Flask server that serves a beautiful web interface for querying
the ChromaDB transcript vector database.

Usage:
    uv run python server.py
    Then open http://localhost:5050 in your browser.
"""

import json
from pathlib import Path
from flask import Flask, request, jsonify, send_from_directory
import chromadb

CHROMA_DIR = Path(__file__).parent / "chroma_db"
COLLECTION_NAME = "startup_empire_transcripts"
STATIC_DIR = Path(__file__).parent / "static"

app = Flask(__name__, static_folder=str(STATIC_DIR))


def get_collection():
    """Get the ChromaDB collection."""
    client = chromadb.PersistentClient(path=str(CHROMA_DIR))
    return client.get_collection(name=COLLECTION_NAME)


# ─── API Routes ───────────────────────────────────────────────

@app.route("/")
def index():
    return send_from_directory(STATIC_DIR, "index.html")


@app.route("/api/search", methods=["POST"])
def api_search():
    """Semantic search across transcripts."""
    data = request.get_json()
    query = data.get("query", "")
    n_results = min(data.get("n_results", 8), 30)
    course_filter = data.get("course", None)

    if not query.strip():
        return jsonify({"results": [], "error": "Empty query"})

    collection = get_collection()

    where_filter = None
    if course_filter and course_filter != "all":
        where_filter = {"course": course_filter}

    results = collection.query(
        query_texts=[query],
        n_results=n_results,
        include=["documents", "metadatas", "distances"],
        where=where_filter,
    )

    items = []
    if results["documents"] and results["documents"][0]:
        for doc, meta, dist in zip(
            results["documents"][0],
            results["metadatas"][0],
            results["distances"][0],
        ):
            relevance = max(0, (2 - dist) / 2) * 100
            # Calculate YouTube timestamp link
            ts_parts = meta["timestamp_start"].split(":")
            if len(ts_parts) == 3:
                ts_seconds = int(ts_parts[0]) * 3600 + int(ts_parts[1]) * 60 + int(ts_parts[2])
            else:
                ts_seconds = int(ts_parts[0]) * 60 + int(ts_parts[1])

            items.append({
                "text": doc,
                "course": meta["course"],
                "module": meta["module"],
                "lesson": meta["lesson"],
                "youtube_id": meta["youtube_id"],
                "youtube_url": f"{meta['youtube_url']}&t={ts_seconds}s",
                "timestamp_start": meta["timestamp_start"],
                "timestamp_end": meta["timestamp_end"],
                "chunk_index": meta["chunk_index"],
                "total_chunks": meta["total_chunks"],
                "relevance": round(relevance, 1),
            })

    return jsonify({"results": items, "query": query})


@app.route("/api/courses")
def api_courses():
    """List all courses and their lessons."""
    collection = get_collection()
    all_data = collection.get(include=["metadatas"])

    courses = {}
    for meta in all_data["metadatas"]:
        course = meta["course"]
        module = meta["module"]
        lesson = meta["lesson"]
        yt_id = meta["youtube_id"]

        if course not in courses:
            courses[course] = {"modules": {}, "chunk_count": 0}

        courses[course]["chunk_count"] += 1

        if module not in courses[course]["modules"]:
            courses[course]["modules"][module] = {}

        if lesson not in courses[course]["modules"][module]:
            courses[course]["modules"][module][lesson] = {
                "youtube_id": yt_id,
                "chunk_count": 0,
            }
        courses[course]["modules"][module][lesson]["chunk_count"] += 1

    # Convert to serializable format
    result = []
    for course_name, course_data in sorted(courses.items()):
        modules = []
        for mod_name, mod_lessons in sorted(course_data["modules"].items()):
            lessons = []
            for les_name, les_data in sorted(mod_lessons.items()):
                lessons.append({
                    "title": les_name,
                    "youtube_id": les_data["youtube_id"],
                    "chunk_count": les_data["chunk_count"],
                })
            modules.append({"title": mod_name, "lessons": lessons})

        result.append({
            "title": course_name,
            "chunk_count": course_data["chunk_count"],
            "modules": modules,
        })

    return jsonify({"courses": result})


@app.route("/api/stats")
def api_stats():
    """Database statistics."""
    collection = get_collection()
    count = collection.count()
    all_data = collection.get(include=["metadatas"])

    courses = set()
    lessons = set()
    videos = set()
    total_words = 0

    for meta in all_data["metadatas"]:
        courses.add(meta["course"])
        lessons.add(meta["lesson"])
        videos.add(meta["youtube_id"])
        total_words += meta.get("word_count", 0)

    return jsonify({
        "total_chunks": count,
        "total_courses": len(courses),
        "total_lessons": len(lessons),
        "total_videos": len(videos),
        "total_words": total_words,
        "courses": sorted(list(courses)),
    })


@app.route("/api/transcript/<youtube_id>")
def api_transcript(youtube_id):
    """Get full transcript for a specific video."""
    collection = get_collection()
    results = collection.get(
        where={"youtube_id": youtube_id},
        include=["documents", "metadatas"],
    )

    if not results["ids"]:
        return jsonify({"error": "Video not found"}), 404

    # Sort by chunk_index
    chunks = sorted(
        zip(results["documents"], results["metadatas"]),
        key=lambda x: x[1]["chunk_index"],
    )

    return jsonify({
        "youtube_id": youtube_id,
        "course": chunks[0][1]["course"],
        "module": chunks[0][1]["module"],
        "lesson": chunks[0][1]["lesson"],
        "total_chunks": len(chunks),
        "chunks": [
            {
                "text": doc,
                "timestamp_start": meta["timestamp_start"],
                "timestamp_end": meta["timestamp_end"],
                "chunk_index": meta["chunk_index"],
            }
            for doc, meta in chunks
        ],
    })


if __name__ == "__main__":
    print("🚀 Transcript Explorer running at http://localhost:5050")
    print(f"📦 ChromaDB: {CHROMA_DIR}")
    print(f"📁 Static files: {STATIC_DIR}\n")
    app.run(host="0.0.0.0", port=5050, debug=True)
