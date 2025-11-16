"""Helper utilities to call DeepSeek chat API for opinion summaries."""

from __future__ import annotations

import os
from typing import Iterable, List, Mapping

import requests

DEEPSEEK_API_KEY_ENV = "DEEPSEEK_API_KEY"
DEEPSEEK_API_URL = "https://api.deepseek.com/v1/chat/completions"
DEFAULT_MODEL = "deepseek-chat"

PROMPT_TEMPLATE = """
You are an experienced political communication analyst. Given the following
YouTube comments, produce a concise JSON summary in **Chinese** describing:
- overall sentiment balance (percentages for positive/negative/neutral)
- major talking points or narratives (each with short evidence snippets)
- notable controversies or risks the audience highlights
- any recommended follow-up questions to investigate

Translate any non-Chinese quotes into Chinese before citing them.
The response must be valid JSON with keys:
{
  "sentiment": {"positive": %, "neutral": %, "negative": %},
  "themes": [ {"name": str, "evidence": str} ],
  "risks": [str],
  "followups": [str]
}
Output JSON only, no additional commentary.
"""


def _build_messages(snippets: List[str]) -> List[Mapping[str, str]]:
    joined = "\n".join(f"- {text}" for text in snippets)
    user_content = f"These are representative comments:\n{joined}\n\nReturn JSON only."
    return [
        {"role": "system", "content": PROMPT_TEMPLATE.strip()},
        {"role": "user", "content": user_content},
    ]


def call_deepseek(
    comments: Iterable[str],
    *,
    api_key: str | None = None,
    model: str = DEFAULT_MODEL,
    limit: int = 40,
) -> str:
    key = api_key or os.environ.get(DEEPSEEK_API_KEY_ENV)
    if not key:
        raise RuntimeError(
            f"DeepSeek API key missing. Set {DEEPSEEK_API_KEY_ENV} env var or pass api_key explicitly."
        )

    snippets = [text.strip() for text in comments if text.strip()]
    if not snippets:
        raise ValueError("No comment text supplied to call_deepseek().")
    snippets = snippets[:limit]

    payload = {
        "model": model,
        "temperature": 0.2,
        "messages": _build_messages(snippets),
    }

    headers = {
        "Authorization": f"Bearer {key}",
        "Content-Type": "application/json",
    }

    response = requests.post(DEEPSEEK_API_URL, json=payload, headers=headers, timeout=45)
    response.raise_for_status()
    data = response.json()
    return data["choices"][0]["message"]["content"].strip()
