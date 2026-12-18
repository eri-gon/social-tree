#!/usr/bin/env python3
"""
Export notes and social graph data to app/static/data/{notes,graph}.json
for instant static loading on GitHub Pages.

Usage:
    python3 scripts/export_static_data.py --api-url https://social-tree-k188.onrender.com
    python3 scripts/export_static_data.py --from-db
"""

import argparse
import json
import os
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DEFAULT_OUT_DIR = ROOT / "app" / "static" / "data"
DEFAULT_API_URL = "https://social-tree-k188.onrender.com"


def fetch_json_with_retries(url: str, timeout: int = 60, attempts: int = 4, delay: int = 10):
    last_err = None
    for attempt in range(1, attempts + 1):
        try:
            req = urllib.request.Request(
                url,
                headers={"Accept": "application/json", "User-Agent": "social-tree-static-exporter/1.0"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                if resp.status != 200:
                    raise RuntimeError(f"HTTP {resp.status} from {url}")
                return json.loads(resp.read().decode("utf-8"))
        except Exception as exc:
            last_err = exc
            print(f"[attempt {attempt}/{attempts}] Failed fetching {url}: {exc}", file=sys.stderr)
            if attempt < attempts:
                time.sleep(delay)
    raise RuntimeError(f"Could not fetch {url} after {attempts} attempts: {last_err}")


def export_from_api(api_url: str):
    base = api_url.rstrip("/")
    print(f"Fetching notes and graph from {base} ...")
    notes = fetch_json_with_retries(f"{base}/api/notes")
    graph = fetch_json_with_retries(f"{base}/api/graph")
    return notes, graph


def export_from_db():
    sys.path.insert(0, str(ROOT))
    from dotenv import load_dotenv
    import psycopg2

    load_dotenv(dotenv_path=ROOT / ".env")
    database_url = os.environ.get("DATABASE_URL", "").strip()
    if database_url:
        conn = psycopg2.connect(dsn=database_url)
    else:
        conn = psycopg2.connect(
            host="localhost",
            port=5432,
            user="eric",
            password="password123",
            database="keep_social_graph",
        )

    try:
        with conn.cursor() as cur:
            cur.execute("SELECT id, name, type, metadata, contexts FROM nodes WHERE id <> 'eric_gan';")
            nodes = [
                {"id": r[0], "name": r[1], "type": r[2], "metadata": r[3], "contexts": r[4]}
                for r in cur.fetchall()
            ]
            cur.execute(
                "SELECT id, source, target, type, context FROM edges WHERE source <> 'eric_gan' AND target <> 'eric_gan';"
            )
            edges = [
                {"id": r[0], "source": r[1], "target": r[2], "type": r[3], "context": r[4]}
                for r in cur.fetchall()
            ]
            cur.execute(
                """
                SELECT id, title, content, color, pinned, source, created_at, updated_at
                FROM notes
                ORDER BY pinned DESC, updated_at DESC, id DESC;
                """
            )
            notes = [
                {
                    "id": r[0],
                    "title": r[1],
                    "content": r[2],
                    "color": r[3],
                    "pinned": r[4],
                    "source": r[5],
                    "created_at": r[6].isoformat() if r[6] else None,
                    "updated_at": r[7].isoformat() if r[7] else None,
                }
                for r in cur.fetchall()
            ]
        return notes, {"nodes": nodes, "edges": edges}
    finally:
        conn.close()


def write_snapshot(out_dir: Path, notes, graph):
    out_dir.mkdir(parents=True, exist_ok=True)
    notes_path = out_dir / "notes.json"
    graph_path = out_dir / "graph.json"

    notes_path.write_text(json.dumps(notes, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    graph_path.write_text(json.dumps(graph, ensure_ascii=False, separators=(",", ":")), encoding="utf-8")
    print(
        f"Wrote {len(notes)} notes to {notes_path} and "
        f"{len(graph.get('nodes', []))} nodes / {len(graph.get('edges', []))} edges to {graph_path}."
    )


def main():
    parser = argparse.ArgumentParser(description="Export static JSON snapshots for GitHub Pages.")
    parser.add_argument("--api-url", default=DEFAULT_API_URL, help="Live Render API base URL.")
    parser.add_argument("--from-db", action="store_true", help="Export directly from Postgres instead of the API.")
    parser.add_argument("--out-dir", type=Path, default=DEFAULT_OUT_DIR, help="Output directory for JSON files.")
    parser.add_argument(
        "--allow-existing-fallback",
        action="store_true",
        help="Exit 0 and keep existing snapshot files if export fails.",
    )
    args = parser.parse_args()

    try:
        if args.from_db:
            notes, graph = export_from_db()
        else:
            notes, graph = export_from_api(args.api_url)
        write_snapshot(args.out_dir, notes, graph)
    except Exception as exc:
        notes_exists = (args.out_dir / "notes.json").exists()
        graph_exists = (args.out_dir / "graph.json").exists()
        if args.allow_existing_fallback and notes_exists and graph_exists:
            print(f"Warning: Export failed ({exc}); keeping existing snapshot files.", file=sys.stderr)
            return 0
        print(f"Error: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
