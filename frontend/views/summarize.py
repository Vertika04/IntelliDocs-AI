import streamlit as st

from frontend import components as C

MODES = {
    "medium": "Medium summary", "short": "Short summary", "detailed": "Detailed summary", "bullets": "Bullet points",
    "sections": "Chapter / section-wise", "definitions": "Important definitions", "takeaways": "Key takeaways",
    "terms": "Important terms", "topics": "Main topics & subtopics",
}


def show_summary(s: dict, doc_title: str, key: str) -> None:
    st.caption(f"Source: **{doc_title}** · {MODES.get(s['mode'], s['mode'])} · {C.fmt_date(s['created_at'])}")
    st.markdown(s["content"])
    with st.expander("Copy text"):
        st.code(s["content"], language=None)
    C.export_buttons("summary", s["id"], [("Download TXT", "txt"), ("Download PDF", "pdf")], key=key)


def render() -> None:
    C.flash()
    st.title("Summarize")
    doc = C.doc_selector()
    if not doc:
        return
    mode = st.selectbox("Summary type", list(MODES), format_func=MODES.get)
    c1, c2 = st.columns(2)
    run = c1.button("Generate summary", type="primary")
    regen = c2.button("Regenerate (new version)")
    if run or regen:
        s = C.call(C.api().post, "/summaries", {"document_id": doc["id"], "mode": mode, "regenerate": regen},
                   spinner="Summarizing… long documents are processed in chunks and can take a few minutes.")
        if s:
            st.session_state["last_summary"] = s
            if s.get("cached"):
                st.info("Showing your saved summary. Press “Regenerate” for a fresh one.")
    s = st.session_state.get("last_summary")
    if s and s["document_id"] == doc["id"]:
        st.divider()
        show_summary(s, doc["title"], "sum_now")
    st.divider()
    st.subheader("Saved summaries for this document")
    saved = C.call(C.api().get, "/summaries", document_id=doc["id"]) or []
    if not saved:
        C.empty_state("No summaries yet", "Generate one above - it will be saved here.")
    for item in saved:
        with st.expander(f"{MODES.get(item['mode'], item['mode'])} · {C.fmt_date(item['created_at'])}"):
            show_summary(item, doc["title"], f"sum_{item['id']}")
            if st.button("Translate this summary", key=f"tr_{item['id']}"):
                st.session_state["translate_summary_id"] = item["id"]
                C.go("translate")
