import streamlit as st

from frontend import components as C

TYPES = {"All": "", "Files": "file", "Websites": "url", "YouTube": "youtube", "Pasted text": "text"}


def render() -> None:
    C.flash()
    st.title("My Documents")
    c1, c2 = st.columns([3, 1])
    q = c1.text_input("Search", placeholder="Search by title or source…")
    kind = c2.selectbox("Type", list(TYPES))
    docs = C.call(C.api().documents, q, TYPES[kind], 200, spinner="Loading…")
    if docs is None:
        return
    if not docs:
        C.empty_state("No documents found", "Add content from the Dashboard.", "Go to Dashboard", "dashboard")
        return
    st.caption(f"{len(docs)} document(s)")
    for d in docs:
        with st.expander(f"{C.TYPE_ICONS.get(d['source_type'], '📄')}  {d['title']}  ·  {C.fmt_date(d['created_at'])}"):
            st.markdown(f"**Source:** {d['source_ref'] or '-'}  \n**Type:** {d['content_type']} · **Status:** {d['status']} · "
                        f"**Size:** {d['char_count']:,} characters · **Language (detected):** {d['language']}")
            if d["notes"]:
                st.info(d["notes"])
            st.markdown(f"<span class='tag'>{d['summary_count']} summaries</span><span class='tag'>{d['quiz_count']} quizzes</span>"
                       f"<span class='tag'>{d['flashcard_set_count']} flashcard sets</span><span class='tag'>{d['translation_count']} translations</span>",
                       unsafe_allow_html=True)
            cols = st.columns(6)
            for col, (label, page) in zip(cols, [("Summarize", "summarize"), ("Translate", "translate"), ("Chat", "chat"),
                                                 ("Quiz", "quiz"), ("Flashcards", "flashcards")]):
                if col.button(label, key=f"d_{page}_{d['id']}"):
                    st.session_state["active_doc_id"] = d["id"]
                    C.go(page)
            if st.checkbox("Show extracted text", key=f"show_{d['id']}"):
                t = C.call(C.api().doc_text, d["id"], 6000)
                if t:
                    st.text(t["text"] + ("\n…(truncated)" if t["truncated"] else ""))
            C.export_buttons("document", d["id"], [("Download text (TXT)", "txt")], key=f"dl_{d['id']}")
            sure = st.checkbox("I want to delete this document and everything made from it", key=f"sure_{d['id']}")
            if st.button("Delete document", key=f"del_{d['id']}", disabled=not sure, type="secondary"):
                if C.call(C.api().delete, f"/documents/{d['id']}"):
                    st.session_state.pop("active_doc_id", None)
                    st.session_state["flash"] = ("success", f"Deleted “{d['title']}”.")
                    st.rerun()
