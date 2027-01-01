import streamlit as st

from frontend import components as C


def render() -> None:
    C.flash()
    st.title("IntelliDocs AI Assistant")
    st.caption("Ask questions about one document. Answers come only from its text, with the passages used shown as sources.")
    doc = C.doc_selector()
    if not doc:
        return
    try:
        langs = C.api().get("/languages")["languages"]
    except Exception:  # noqa: BLE001
        langs = [{"code": "en", "name": "English", "tier": "supported"}]
    c1, c2 = st.columns([2, 1])
    lang = c1.selectbox("Answer language", [l["code"] for l in langs], index=[l["code"] for l in langs].index("en"),
                        format_func=lambda c: next(l["name"] for l in langs if l["code"] == c))
    if c2.button("Clear chat", icon=":material/delete:"):
        C.call(C.api().delete, f"/chat/{doc['id']}")
        st.rerun()
    history = C.call(C.api().get, f"/chat/{doc['id']}", spinner="Loading conversation…") or []
    if not history:
        st.info("No questions yet. Try: “What are the main points of this document?”")
    for m in history:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m["sources"]:
                with st.expander(f"Sources ({len(m['sources'])})"):
                    for s in m["sources"]:
                        st.markdown(f"**[{s['n']}] {s['label']}**")
                        st.caption(s["excerpt"])
    question = st.chat_input("Ask something about this document…")
    if question:
        with st.chat_message("user"):
            st.markdown(question)
        res = C.call(C.api().post, "/chat", {"document_id": doc["id"], "question": question, "language": lang},
                     spinner="Searching the document and thinking…")
        if res:
            if res["warning"]:
                st.session_state["flash"] = ("warning", res["warning"])
            if res["retrieval"] == "keyword":
                st.session_state["flash"] = ("warning", "The embedding model is not installed, so keyword search was used. "
                                                        "Run `ollama pull nomic-embed-text` for better answers.")
            st.rerun()
    if history:
        C.export_buttons("chat", doc["id"], [("Download chat (TXT)", "txt")], key="chat_dl")
