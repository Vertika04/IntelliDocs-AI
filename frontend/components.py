"""Shared Streamlit helpers."""
from __future__ import annotations

import streamlit as st

from frontend.api_client import Api, ApiError

TYPE_ICONS = {"file": "📄", "url": "🌐", "youtube": "▶️", "text": "📝"}
ACTIVITY_ICONS = {"document": "📥", "summary": "📋", "translation": "🌍", "chat": "💬", "quiz": "🧠",
                  "quiz_attempt": "✅", "flashcards": "🗂️", "delete": "🗑️"}


def api() -> Api:
    return Api(st.session_state.get("token"))


def logout_state() -> None:
    for key in list(st.session_state.keys()):
        del st.session_state[key]


def show_error(exc: ApiError) -> None:
    if exc.status == 401:  # session expired or logged out elsewhere
        logout_state()
        st.session_state["flash"] = ("warning", "Your session has expired. Please log in again.")
        st.rerun()
    st.error(exc.message)


def call(fn, *args, spinner: str = "Working…", **kwargs):
    """Run an API call with a spinner; show a friendly error and return None on failure."""
    try:
        with st.spinner(spinner):
            return fn(*args, **kwargs)
    except ApiError as exc:
        show_error(exc)
        return None


def flash() -> None:
    msg = st.session_state.pop("flash", None)
    if msg:
        {"success": st.success, "warning": st.warning, "error": st.error}.get(msg[0], st.info)(msg[1])


def go(page_key: str) -> None:
    st.switch_page(st.session_state["pages"][page_key])


def empty_state(title: str, text: str, button: str | None = None, target: str | None = None) -> None:
    st.markdown(f"<div class='empty'><h4>{title}</h4><p>{text}</p></div>", unsafe_allow_html=True)
    if button and target and st.button(button, type="primary", key=f"empty_{target}_{title}"):
        go(target)


def fmt_date(iso: str) -> str:
    return (iso or "").replace("T", " ").replace("Z", "")[:16]


def doc_label(d: dict) -> str:
    return f"{TYPE_ICONS.get(d['source_type'], '📄')} {d['title'][:70]}"


def doc_selector(key: str = "doc_select", needs_text: bool = True) -> dict | None:
    """Select one of the user's documents; remembers the choice across pages."""
    docs = call(api().documents, spinner="Loading documents…")
    if docs is None:
        return None
    if not docs:
        empty_state("No documents yet", "Add a file, website, YouTube link or some text from the Dashboard first.",
                    "Go to Dashboard", "dashboard")
        return None
    ids = [d["id"] for d in docs]
    active = st.session_state.get("active_doc_id")
    index = ids.index(active) if active in ids else 0
    chosen = st.selectbox("Document", docs, index=index, format_func=doc_label, key=key)
    st.session_state["active_doc_id"] = chosen["id"]
    return chosen


def export_buttons(kind: str, item_id: int, formats: list[tuple[str, str]], key: str, **params) -> None:
    """Render download buttons. formats = [(label, fmt)]. PDF problems are explained instead of crashing."""
    cols = st.columns(len(formats) + 2)
    for col, (label, fmt) in zip(cols, formats):
        with col:
            try:
                data, _ = api().download(f"/export/{kind}/{item_id}", format=fmt, **params)
            except ApiError as exc:
                st.button(label, disabled=True, key=f"{key}_{fmt}_x", help=exc.message)
                continue
            mime = {"txt": "text/plain", "pdf": "application/pdf", "csv": "text/csv"}[fmt]
            st.download_button(label, data, file_name=f"intellidocs_{kind}_{item_id}.{fmt}", mime=mime, key=f"{key}_{fmt}")
