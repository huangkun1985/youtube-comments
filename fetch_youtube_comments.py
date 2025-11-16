"""Simple helper script to download YouTube comments via the Data API v3.

Fill in the blank constants (API_KEY, VIDEO_ID, OUTPUT_PATH optionally) before
running. Requires ``requests`` (``pip install requests``).
"""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Dict, List, Optional

import requests

# >>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>>
# TODO: Fill in your own credentials / targets below before running.
API_KEY: str = ""  # e.g. "AIza..."
VIDEO_ID: str = ""  # e.g. "nMsVhGy8LOM"
OUTPUT_PATH: str = ""  # Leave blank to use default "comments_<video_id>.json"
MAX_PAGES: int = 3  # Increase to retrieve more than 3 * 100=300 top-level comments
ORDER: str = "relevance"  # "relevance" or "time"
# <<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<<

API_URL = "https://www.googleapis.com/youtube/v3/commentThreads"


def fetch_comments(
    *,
    api_key: str,
    video_id: str,
    max_pages: int = 1,
    order: str = "relevance",
) -> List[Dict[str, Any]]:
    """Fetch up to ``max_pages`` batches of comment threads (100 per page)."""

    if not api_key:
        raise ValueError("API key is required. Set API_KEY before running.")
    if not video_id:
        raise ValueError("Video ID is required. Set VIDEO_ID before running.")

    params: Dict[str, Any] = {
        "part": "snippet,replies",
        "videoId": video_id,
        "maxResults": 100,
        "order": order,
        "textFormat": "plainText",
        "key": api_key,
    }

    items: List[Dict[str, Any]] = []
    next_page: Optional[str] = None

    for _ in range(max_pages):
        if next_page:
            params["pageToken"] = next_page
        elif "pageToken" in params:
            params.pop("pageToken")

        response = requests.get(API_URL, params=params, timeout=30)
        response.raise_for_status()
        data = response.json()

        items.extend(data.get("items", []))
        next_page = data.get("nextPageToken")

        if not next_page:
            break

    return items


def save_comments(items: List[Dict[str, Any]], *, output_path: Path) -> None:
    output_path.parent.mkdir(parents=True, exist_ok=True)
    with output_path.open("w", encoding="utf-8") as fh:
        json.dump(items, fh, ensure_ascii=False, indent=2)


def main() -> None:
    comments = fetch_comments(
        api_key=API_KEY,
        video_id=VIDEO_ID,
        max_pages=MAX_PAGES,
        order=ORDER,
    )

    target = Path(OUTPUT_PATH or f"comments_{VIDEO_ID}.json")
    save_comments(comments, output_path=target)

    print(f"Saved {len(comments)} comment threads to {target}")


if __name__ == "__main__":
    main()
