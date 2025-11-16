"""YouTube 留言輿情輔助分析工具。

使用方式
--------
1. 先用 ``fetch_youtube_comments.py`` 抓取留言並輸出 JSON。
2. 執行 ``python analyze_comments.py path/to/comments.json``。
3. 需要監控不同議題時，可調整檔案開頭的 ``KEYWORD_BUCKETS``、
   ``POSITIVE_WORDS``、``NEGATIVE_WORDS``。
4. 若要在報表中自動翻譯熱門非中文留言，安裝 ``deep-translator``
   （`pip install deep-translator`），並保持 ``ENABLE_TRANSLATION = True``。
   若要翻譯全部留言，可執行 ``--translate-all`` 參數，但速度會慢很多。

輸出內容包含：
- 留言總數（主留言／回覆）
- 發言最多的帳號
- 按讚最高的留言（前 5 則）
- 關鍵議題命中次數
- 以關鍵字推估的情緒分布（正向／中立／負向）
"""

from __future__ import annotations

import argparse
import json
from collections import Counter, defaultdict
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional
from concurrent.futures import ThreadPoolExecutor, TimeoutError

from deepseek_client import call_deepseek
try:
    from deep_translator import GoogleTranslator  # type: ignore
except ImportError:  # pragma: no cover - optional dependency
    GoogleTranslator = None

# ---------------------------------------------------------------------------
# 可依需求調整以下詞庫，以符合你想追蹤的敘事或議題。
# ---------------------------------------------------------------------------
KEYWORD_BUCKETS: Dict[str, List[str]] = {
    "pro_government": ["高市", "自民", "守る", "支持"],
    "anti_government": ["立憲", "共産", "売国", "辞めろ"],
    "china_focus": ["中国", "中共", "台湾", "侵略"],
}

POSITIVE_WORDS: List[str] = ["支持", "素晴らしい", "最高", "賛成", "good", "great"]
NEGATIVE_WORDS: List[str] = ["最悪", "許せない", "酷い", "dislike", "hate", "bad"]

TOP_AUTHOR_LIMIT = 10
TOP_COMMENT_LIMIT = 5
ENABLE_TRANSLATION = True
TRANSLATE_TARGET = "zh-CN"
TRANSLATION_TIMEOUT_SECONDS = 5

# ---------------------------------------------------------------------------


def load_comments(path: Path) -> List[Dict[str, Any]]:
    with path.open("r", encoding="utf-8") as fh:
        return json.load(fh)


@dataclass
class Comment:
    text: str
    author: str
    likes: int
    published_at: str
    is_reply: bool
    translated_text: Optional[str] = None


def iter_comments(raw_items: Iterable[Dict[str, Any]]) -> Iterable[Comment]:
    for item in raw_items:
        snippet = item.get("snippet", {}).get("topLevelComment", {}).get("snippet")
        if snippet:
            yield Comment(
                text=snippet.get("textDisplay", ""),
                author=snippet.get("authorDisplayName", "unknown"),
                likes=int(snippet.get("likeCount", 0) or 0),
                published_at=snippet.get("publishedAt", ""),
                is_reply=False,
            )
        replies = item.get("replies", {}).get("comments", [])
        for reply in replies:
            rep_snippet = reply.get("snippet")
            if not rep_snippet:
                continue
            yield Comment(
                text=rep_snippet.get("textDisplay", ""),
                author=rep_snippet.get("authorDisplayName", "unknown"),
                likes=int(rep_snippet.get("likeCount", 0) or 0),
                published_at=rep_snippet.get("publishedAt", ""),
                is_reply=True,
            )


def text_needs_translation(text: str) -> bool:
    if not text:
        return False
    han = sum(1 for ch in text if "\u4e00" <= ch <= "\u9fff")
    hira = sum(1 for ch in text if "\u3040" <= ch <= "\u309f")
    kata = sum(1 for ch in text if "\u30a0" <= ch <= "\u30ff")
    latin = sum(1 for ch in text if ch.encode("utf-8", "ignore").isalpha())
    total = han + hira + kata + latin
    if hira or kata:
        return True  # 日本語（含假名）視為需要翻譯
    if han >= 2 and total and han / total >= 0.5:
        return False  # 大量漢字且無假名 -> 視為中文
    return True


_translator: Optional[GoogleTranslator] = None
_translator_pool: Optional[ThreadPoolExecutor] = None


def translate_to_chinese(text: str) -> Optional[str]:
    global _translator
    global _translator_pool
    if not ENABLE_TRANSLATION or not GoogleTranslator:
        return None
    if not text_needs_translation(text):
        return None
    if _translator is None:
        _translator = GoogleTranslator(source="auto", target=TRANSLATE_TARGET)
    if _translator_pool is None:
        _translator_pool = ThreadPoolExecutor(max_workers=1)

    future = _translator_pool.submit(_translator.translate, text)
    try:
        return future.result(timeout=TRANSLATION_TIMEOUT_SECONDS)
    except TimeoutError:
        future.cancel()
        return "[翻譯超時，已跳過]"
    except Exception as exc:  # pragma: no cover - network issues
        return f"[翻譯失敗: {exc}]"


def detect_keyword_hits(text: str) -> Iterable[str]:
    hits = set()
    lowered = text.lower()
    for bucket, terms in KEYWORD_BUCKETS.items():
        for term in terms:
            if not term:
                continue
            if term.lower() in lowered:
                hits.add(bucket)
                break
    return hits


def sentiment_score(text: str) -> int:
    lowered = text.lower()
    score = 0
    for word in POSITIVE_WORDS:
        if word and word.lower() in lowered:
            score += 1
    for word in NEGATIVE_WORDS:
        if word and word.lower() in lowered:
            score -= 1
    return score


def summarize(comments: List[Comment], *, deepseek_report: Optional[str] = None) -> None:
    total = len(comments)
    replies = sum(1 for c in comments if c.is_reply)
    print(f"留言總數（含回覆）: {total}")
    print(f"  主留言: {total - replies}")
    print(f"  回覆  : {replies}\n")

    author_counter = Counter(c.author for c in comments)
    print("發言最多的帳號：")
    for author, count in author_counter.most_common(TOP_AUTHOR_LIMIT):
        print(f"  {author:<30} {count}")
    print()

    most_liked = sorted(comments, key=lambda c: c.likes, reverse=True)[:TOP_COMMENT_LIMIT]
    print("按讚數最高的留言：")
    for idx, comment in enumerate(most_liked, 1):
        translated = comment.translated_text or translate_to_chinese(comment.text)
        preview = comment.text.replace("\n", " ")
        if len(preview) > 120:
            preview = preview[:117] + "..."
        print(
            f"  #{idx} | 👍 {comment.likes:>4} | {'回覆' if comment.is_reply else '主留言'} | {comment.author}\n"
            f"      {preview}"
        )
        if translated:
            print(f"      翻譯: {translated}")
    print()

    bucket_counts = Counter()
    for comment in comments:
        for bucket in detect_keyword_hits(comment.text):
            bucket_counts[bucket] += 1
    print("關鍵議題命中次數：")
    for bucket, count in bucket_counts.most_common():
        print(f"  {bucket:<20} {count}")
    if not bucket_counts:
        print("  （沒有命中，調整 KEYWORD_BUCKETS 試試）")
    print()

    sentiment_totals = defaultdict(int)
    for comment in comments:
        score = sentiment_score(comment.text)
        label = "positive" if score > 0 else "negative" if score < 0 else "neutral"
        sentiment_totals[label] += 1
    label_map = {
        "positive": "正向",
        "neutral": "中立",
        "negative": "負向",
    }
    print("情緒指標（簡易詞典法）：")
    for label in ("positive", "neutral", "negative"):
        print(f"  {label_map[label]:<6} {sentiment_totals[label]}")

    if deepseek_report:
        print("\nDeepSeek 高階分析：")
        print(deepseek_report)


def main() -> None:
    parser = argparse.ArgumentParser(description="YouTube 留言輿情快速分析工具")
    parser.add_argument("json_path", type=Path, help="comments_<video_id>.json 的路徑")
    parser.add_argument(
        "--translate-all",
        action="store_true",
        help="將所有疑似非中文留言先行翻譯（耗時較長）",
    )
    parser.add_argument(
        "--deepseek",
        action="store_true",
        help="啟用 DeepSeek API 產生高階輿情摘要（需設定 DEEPSEEK_API_KEY）",
    )
    args = parser.parse_args()

    raw_items = load_comments(args.json_path)
    comments = list(iter_comments(raw_items))

    if args.translate_all and ENABLE_TRANSLATION:
        total = len(comments)
        for idx, comment in enumerate(comments, 1):
            translated = translate_to_chinese(comment.text)
            if translated:
                comment.translated_text = translated
            if total:
                if idx == total or idx % 10 == 0:
                    print(f"翻譯進度: {idx}/{total}", end="\r", flush=True)
        if total:
            print("".ljust(40), end="\r")

    deepseek_report: Optional[str] = None
    if args.deepseek:
        try:
            sample = [c.text for c in sorted(comments, key=lambda c: c.likes, reverse=True)[:40]]
            deepseek_report = call_deepseek(sample)
        except Exception as exc:
            deepseek_report = f"[DeepSeek 呼叫失敗: {exc}]"

    if not comments:
        print("No comments found. Did you pass the correct JSON file?")
        return

    summarize(comments, deepseek_report=deepseek_report)


if __name__ == "__main__":
    main()
