"""The post and video cards the boards show for one ticked stock. Shared by the XStock,
YouTube and Master boards. Display only: nothing here fetches."""
from __future__ import annotations

import streamlit as st

from ui import common
from ui.youtube_common import at, clock, label, md


def post_cards(posts: list[dict], symbol: str, source) -> None:
    """One bordered card per X post or thread. Post text comes from X, so it is never
    rendered as Markdown."""
    for post in posts:
        with st.container(border=True):
            parts = post.get("thread_parts")
            header = (f"**[@{post['handle']}]({post.get('url') or source.url(post['handle'])})**"
                      f" · {common.to_ist(post['created_at']):%d %b %Y, %H:%M} IST")
            if parts:
                header += f" · 🧵 thread of {post['thread_size']} posts"
            if post["bullish"]:
                header += " · :green-badge[bullish]"
            st.markdown(header)
            if not parts:
                st.text(post["text"])
                continue
            for i, part in enumerate(parts, start=1):
                mentions = symbol in part["symbols"]
                note = " · mentions this stock" if mentions else ""
                note += "" if part["in_window"] else " · outside window"
                st.caption(f"{i}/{len(parts)} · {common.to_ist(part['created_at']):%d %b, %H:%M}{note}")
                with st.container(border=mentions):
                    st.text(part["text"])


def video_cards(videos: list[dict]) -> None:
    """One bordered card per video, with its calls on this stock."""
    for video in videos:
        with st.container(border=True):
            st.markdown(f"**{md(video['channel'])}** · [{md(video['title'])}]({video['url']})"
                        f" · {common.to_ist(video['published_at']):%d %b %Y}")
            if video["categories"]:
                st.markdown(" ".join(f":blue-badge[{label(k)}]" for k in video["categories"]))
            for c in video["calls"]:
                levels = " · ".join(f"{name} {c[key]}" for name, key in (
                    ("entry", "entry"), ("target", "target"), ("stop", "stop_loss")) if c[key])
                st.markdown(f"[{clock(c['start_seconds'])}]({at(video['url'], c['start_seconds'])}) "
                            f"{label(c['category'])} · {label(c['action'])}"
                            + (f" · {md(levels)}" if levels else ""))
                if c["reason"]:
                    st.text(c["reason"])
