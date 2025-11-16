"""Streamlit UI for YouTube comment analysis workflow."""

from __future__ import annotations

import io
import json
import os
from collections import Counter
from contextlib import redirect_stdout
from typing import List

import altair as alt
import pandas as pd
import streamlit as st

import analyze_comments as ac
from deepseek_client import call_deepseek, DEEPSEEK_API_KEY_ENV
from fetch_youtube_comments import fetch_comments

st.set_page_config(page_title="YouTube 輿情分析儀表板", layout="wide")
st.title("YouTube 輿情分析儀表板")
st.markdown(
    """
    <style>
    .metric-card {
        padding: 1rem 1.2rem;
        border-radius: 12px;
        background: #f6f9fc;
        border: 1px solid #e4e9f2;
        text-align: center;
        box-shadow: 0 2px 6px rgba(15, 23, 42, 0.08);
    }
    .metric-card h3 {
        margin: 0;
        font-size: 1.6rem;
        color: #111827;
    }
    .metric-card span {
        color: #6b7280;
        font-size: 0.9rem;
    }
    .comment-card {
        border-left: 4px solid #6366f1;
        padding: 0.8rem 1rem;
        margin-bottom: 0.8rem;
        background: #fff;
        border-radius: 8px;
        box-shadow: 0 1px 4px rgba(15, 23, 42, 0.08);
    }
    .comment-card .author {
        font-weight: 600;
        color: #111827;
    }
    .comment-card .likes {
        color: #ef4444;
        font-weight: 600;
        margin-left: 0.5rem;
    }
    .comment-card .translation {
        margin-top: 0.4rem;
        padding-left: 0.6rem;
        border-left: 2px solid #e5e7eb;
        color: #4b5563;
        font-size: 0.95rem;
    }
    </style>
    """,
    unsafe_allow_html=True,
)

if "raw_items" not in st.session_state:
    st.session_state.raw_items = None
if "video_id" not in st.session_state:
    st.session_state.video_id = ""

st.sidebar.header("全域設定")
translate_all_default = st.sidebar.checkbox("預先翻譯所有留言", value=False)
deepseek_enabled_default = st.sidebar.checkbox("啟用 DeepSeek 高階分析", value=False)
st.sidebar.caption("翻譯功能需安裝 deep-translator；DeepSeek 需設好 API Key。")

tab_fetch, tab_analyze = st.tabs(["抓取留言", "分析資料"])

with tab_fetch:
    st.subheader("1. 從 YouTube 抓取最新留言")
    api_key = st.text_input(
        "YouTube API Key",
        value=os.environ.get("YOUTUBE_API_KEY", ""),
        type="password",
        help="建議使用環境變數 YOUTUBE_API_KEY 儲存，這裡只作覆寫。",
    )
    video_id = st.text_input("影片 ID (例如 nMsVhGy8LOM)", value=st.session_state.video_id)
    max_pages = st.slider("抓取頁數（每頁 100 則）", min_value=1, max_value=10, value=3)
    order = st.selectbox("排序方式", options=["relevance", "time"], index=0)

    fetch_btn = st.button("開始抓取")
    if fetch_btn:
        if not api_key or not video_id:
            st.error("請輸入 API Key 與影片 ID")
        else:
            with st.spinner("抓取中..."):
                try:
                    items = fetch_comments(
                        api_key=api_key,
                        video_id=video_id,
                        max_pages=max_pages,
                        order=order,
                    )
                    st.success(f"抓取完成，共取得 {len(items)} 組留言/回覆")
                    st.session_state.raw_items = items
                    st.session_state.video_id = video_id
                    json_bytes = json.dumps(items, ensure_ascii=False, indent=2).encode("utf-8")
                    filename = f"comments_{video_id}.json"
                    st.download_button(
                        "下載 JSON",
                        json_bytes,
                        file_name=filename,
                        mime="application/json",
                    )
                except Exception as exc:
                    st.error(f"抓取失敗：{exc}")

with tab_analyze:
    st.subheader("2. 上傳或使用剛抓的留言進行分析")
    uploaded = st.file_uploader("上傳 comments_xxx.json", type=["json"])
    use_session = st.checkbox("使用上一步抓取的資料", value=st.session_state.raw_items is not None)
    translate_all = st.checkbox("翻譯所有留言", value=translate_all_default)
    deepseek_enabled = st.checkbox("使用 DeepSeek", value=deepseek_enabled_default)
    deepseek_key = st.text_input(
        "DeepSeek API Key",
        value=os.environ.get(DEEPSEEK_API_KEY_ENV, ""),
        type="password",
        help=f"若留空則使用環境變數 {DEEPSEEK_API_KEY_ENV}",
        disabled=not deepseek_enabled,
    )

    analyze_btn = st.button("開始分析")

    if analyze_btn:
        raw_items: List[dict] | None = None
        if uploaded is not None:
            try:
                raw_items = json.load(uploaded)
            except json.JSONDecodeError as exc:
                st.error(f"上傳的檔案不是合法 JSON：{exc}")
                raw_items = None
        if raw_items is None and use_session:
            raw_items = st.session_state.raw_items
        if raw_items is None:
            st.error("請先上傳 JSON 或在 '抓取' 頁籤取得資料。")
            st.stop()

        comments = list(ac.iter_comments(raw_items))
        if not comments:
            st.warning("沒有任何留言資料。")
            st.stop()

        if translate_all:
            progress = st.progress(0.0, text="翻譯留言中...")
            total = len(comments)
            for idx, comment in enumerate(comments, 1):
                translated = ac.translate_to_chinese(comment.text)
                if translated:
                    comment.translated_text = translated
                progress.progress(idx / total)
            progress.empty()

        deepseek_report = None
        if deepseek_enabled:
            sample = [c.translated_text or c.text for c in sorted(comments, key=lambda c: c.likes, reverse=True)[:40]]
            with st.spinner("呼叫 DeepSeek 分析..."):
                try:
                    deepseek_report = call_deepseek(sample, api_key=deepseek_key or None)
                except Exception as exc:
                    deepseek_report = f"[DeepSeek 呼叫失敗: {exc}]"

        buffer = io.StringIO()
        with redirect_stdout(buffer):
            ac.summarize(comments, deepseek_report=deepseek_report)
        report_text = buffer.getvalue()

        # 計算統計數據
        total = len(comments)
        replies = sum(1 for c in comments if c.is_reply)
        top_authors = Counter(c.author for c in comments).most_common(8)
        bucket_counts = Counter()
        for c in comments:
            for bucket in ac.detect_keyword_hits(c.text):
                bucket_counts[bucket] += 1
        sentiment_counts = Counter()
        for c in comments:
            score = ac.sentiment_score(c.text)
            sentiment_counts["positive" if score > 0 else "negative" if score < 0 else "neutral"] += 1
        top_comments = sorted(comments, key=lambda c: c.likes, reverse=True)[:5]

        st.success("分析完成！")
        st.download_button(
            "下載分析文字",
            data=report_text.encode("utf-8"),
            file_name="analysis_report.txt",
            mime="text/plain",
        )

        col_a, col_b, col_c = st.columns(3)
        col_a.markdown(
            f"<div class='metric-card'><span>留言總數</span><h3>{total}</h3></div>",
            unsafe_allow_html=True,
        )
        col_b.markdown(
            f"<div class='metric-card'><span>主留言</span><h3>{total - replies}</h3></div>",
            unsafe_allow_html=True,
        )
        col_c.markdown(
            f"<div class='metric-card'><span>回覆</span><h3>{replies}</h3></div>",
            unsafe_allow_html=True,
        )

        st.subheader("關鍵議題分布")
        if bucket_counts:
            bucket_df = pd.DataFrame(bucket_counts.items(), columns=["議題", "次數"])
            chart = (
                alt.Chart(bucket_df)
                .mark_bar(cornerRadiusTopLeft=4, cornerRadiusTopRight=4)
                .encode(
                    x="議題",
                    y="次數",
                    color=alt.Color("議題", legend=None),
                    tooltip=["議題", "次數"],
                )
                .properties(height=300)
            )
            st.altair_chart(chart, use_container_width=True)
        else:
            st.info("目前關鍵字設定沒有命中任何留言。")

        st.subheader("情緒趨勢")
        sentiment_df = pd.DataFrame(
            [
                {"情緒": "正向", "數量": sentiment_counts.get("positive", 0)},
                {"情緒": "中立", "數量": sentiment_counts.get("neutral", 0)},
                {"情緒": "負向", "數量": sentiment_counts.get("negative", 0)},
            ]
        )
        pie = (
            alt.Chart(sentiment_df)
            .mark_arc(innerRadius=50)
            .encode(theta="數量", color="情緒", tooltip=["情緒", "數量"])
            .properties(height=300)
        )
        st.altair_chart(pie, use_container_width=True)

        st.subheader("發言最多的帳號")
        author_df = pd.DataFrame(top_authors, columns=["帳號", "留言數"])
        st.dataframe(author_df, use_container_width=True, hide_index=True)

        st.subheader("按讚最高的留言")
        for comment in top_comments:
            translated = comment.translated_text or ac.translate_to_chinese(comment.text)
            body = comment.text.replace("\n", " ")
            st.markdown(
                f"""
                <div class='comment-card'>
                    <div class='author'>{comment.author}<span class='likes'>👍 {comment.likes}</span></div>
                    <div>{body}</div>
                    {f"<div class='translation'>翻譯：{translated}</div>" if translated else ''}
                </div>
                """,
                unsafe_allow_html=True,
            )

        with st.expander("原始文字報告"):
            st.code(report_text, language="text")

        def _normalize_deepseek(text: str) -> str:
            if text.startswith("```"):
                parts = text.strip().split("```")
                if len(parts) >= 3:
                    inner = parts[1]
                    # handle ```json ...```
                    if inner.lower().startswith("json"):
                        inner = inner[4:]
                    return inner.strip()
            return text

        if deepseek_report:
            st.subheader("DeepSeek 高階分析")
            try:
                sanitized = _normalize_deepseek(deepseek_report)
                ds_data = json.loads(sanitized)
            except json.JSONDecodeError:
                st.warning("無法解析 DeepSeek JSON，已提供原始文字供參考。")
                st.text(deepseek_report)
            else:
                st.download_button(
                    "下載 DeepSeek JSON",
                    data=deepseek_report.encode("utf-8"),
                    file_name="deepseek_report.json",
                    mime="application/json",
                )
                ds_cols = st.columns(3)
                sentiments = ds_data.get("sentiment", {})
                for col, (label, value) in zip(
                    ds_cols,
                    [("正向", sentiments.get("positive", 0)),
                     ("中立", sentiments.get("neutral", 0)),
                     ("負向", sentiments.get("negative", 0))],
                ):
                    col.markdown(
                        f"<div class='metric-card'><span>{label}占比</span><h3>{value}%</h3></div>",
                        unsafe_allow_html=True,
                    )

                themes = ds_data.get("themes", [])
                if themes:
                    st.markdown("### 核心敘事")
                    for item in themes:
                        st.markdown(
                            f"""
                            <div class='comment-card'>
                                <div class='author'>{item.get('name','')}</div>
                                <div>{item.get('evidence','')}</div>
                            </div>
                            """,
                            unsafe_allow_html=True,
                        )

                risks = ds_data.get("risks", [])
                followups = ds_data.get("followups", [])
                cols = st.columns(2)
                if risks:
                    with cols[0]:
                        st.markdown("### 風險預警")
                        for r in risks:
                            st.markdown(f"- ⚠️ {r}")
                if followups:
                    with cols[1]:
                        st.markdown("### 後續追問")
                        for q in followups:
                            st.markdown(f"- ❓ {q}")
