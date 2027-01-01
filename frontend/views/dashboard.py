import streamlit as st

from frontend import components as C

ALLOWED = ["pdf", "docx", "txt", "md", "pptx"]


def _stat(col, number, label):
    col.markdown(f"<div class='stat'><div class='n'>{number}</div><div class='l'>{label}</div></div>", unsafe_allow_html=True)


def _added_banner() -> None:
    added = st.session_state.get("added")
    if not added:
        return
    doc = added["doc"]
    with st.container(border=True):
        st.success(f"✅ Added **{doc['title']}** - {doc['char_count']:,} characters"
                   + (f", {doc['page_count']} pages/parts" if doc["page_count"] else ""))
        if doc.get("notes"):
            st.info(doc["notes"])
        if added.get("summary_error"):
            st.warning("Document saved, but the automatic summary failed: " + added["summary_error"])
        if added.get("summary"):
            st.markdown("**Summary**")
            st.markdown(added["summary"]["content"])
        with st.expander("Extracted text preview"):
            st.text(added["preview"])
        cols = st.columns(6)
        for col, (label, page) in zip(cols, [("Summarize", "summarize"), ("Translate", "translate"), ("Chat", "chat"),
                                             ("Quiz", "quiz"), ("Flashcards", "flashcards"), ("Dismiss", None)]):
            if col.button(label, key=f"added_{label}"):
                if page:
                    C.go(page)
                st.session_state.pop("added")
                st.rerun()


def _after_add(doc: dict | None, auto_summary: bool) -> None:
    if not doc:
        return
    st.session_state["active_doc_id"] = doc["id"]
    entry = {"doc": doc, "preview": "", "summary": None}
    text = C.call(C.api().doc_text, doc["id"], 3000, spinner="Preparing preview…")
    if text:
        entry["preview"] = text["text"] + ("\n…" if text["truncated"] else "")
    if auto_summary:
        try:
            with st.spinner("Generating summary (this can take a while for long documents on a laptop)…"):
                entry["summary"] = C.api().post("/summaries", {"document_id": doc["id"], "mode": "medium"})
        except Exception as exc:  # noqa: BLE001
            entry["summary_error"] = getattr(exc, "message", str(exc))
    st.session_state["added"] = entry
    st.rerun()


def _add_content() -> None:
    st.subheader("Add content")
    auto = st.checkbox("Generate a summary automatically after processing", value=True,
                       help="Needs Ollama running. Untick to only extract the text.")
    t1, t2, t3, t4 = st.tabs(["📄 Upload file", "🌐 Website", "▶️ YouTube", "📝 Paste text"])
    api = C.api()
    with t1:
        f = st.file_uploader("PDF, DOCX, PPTX, TXT or MD (max 25 MB)", type=ALLOWED, key="uploader")
        if st.button("Process file", type="primary", disabled=f is None):
            _after_add(C.call(api.upload, f.name, f.getvalue(), spinner="Extracting text…"), auto)
    with t2:
        url = st.text_input("Web page address", placeholder="https://en.wikipedia.org/wiki/Photosynthesis")
        st.caption("Only public pages are fetched. Pages that need a login or JavaScript may not work.")
        if st.button("Fetch page", type="primary", disabled=not url.strip()):
            _after_add(C.call(api.add_url, url.strip(), spinner="Fetching and cleaning the page…"), auto)
    with t3:
        yt = st.text_input("YouTube video link", placeholder="https://www.youtube.com/watch?v=…")
        st.caption("Uses the video's captions/transcript (internet required). Videos without captions cannot be processed.")
        if st.button("Get transcript", type="primary", disabled=not yt.strip()):
            _after_add(C.call(api.add_youtube, yt.strip(), spinner="Retrieving captions…"), auto)
    with t4:
        title = st.text_input("Title (optional)")
        text = st.text_area("Paste notes or study material", height=180)
        if st.button("Use this text", type="primary", disabled=len(text.strip()) < 20):
            _after_add(C.call(api.add_text, title, text, spinner="Saving…"), auto)


def render() -> None:
    C.flash()
    user = st.session_state.get("user", {})
    st.title(f"Welcome, {user.get('name', '').split(' ')[0] or 'there'} 👋")
    st.caption("Upload a document, paste a link or add notes - then summarize, translate, chat, quiz yourself or make flashcards.")
    stats = C.call(C.api().get, "/stats", spinner="Loading your dashboard…")
    if stats is None:
        return
    cols = st.columns(5)
    for col, (n, label) in zip(cols, [(stats["documents"], "Documents processed"), (stats["summaries"], "Summaries generated"),
                                      (stats["quizzes"], "Quizzes created"), (stats["flashcards"], "Flashcards created"),
                                      (stats["translations"], "Translations")]):
        _stat(col, n, label)
    st.write("")
    _added_banner()
    left, right = st.columns([3, 2], gap="large")
    with left:
        _add_content()
    with right:
        st.subheader("Quick actions")
        a = st.columns(2)
        for i, (label, page, icon) in enumerate([("Summarize", "summarize", "📋"), ("Translate", "translate", "🌍"), ("Ask the AI", "chat", "💬"),
                                                  ("Take a quiz", "quiz", "🧠"), ("Flashcards", "flashcards", "🗂️"), ("My documents", "documents", "📚")]):
            if a[i % 2].button(f"{icon}  {label}", use_container_width=True, key=f"qa_{page}"):
                C.go(page)
        st.subheader("Recent activity")
        if not stats["recent_activity"]:
            C.empty_state("Nothing yet", "Your actions will show up here.")
        for act in stats["recent_activity"]:
            st.markdown(f"{C.ACTIVITY_ICONS.get(act['kind'], '•')} {act['detail']}  \n<small>{C.fmt_date(act['created_at'])}</small>",
                        unsafe_allow_html=True)
    st.divider()
    st.subheader("Recent documents")
    q = st.text_input("Search your documents", placeholder="Type a title…", key="dash_search")
    docs = C.call(C.api().documents, q, "", 6) if q else stats["recent_documents"]
    if not docs:
        C.empty_state("No documents found", "Add your first document above." if not q else "Try a different search.")
    for d in docs or []:
        c1, c2, c3 = st.columns([6, 2, 2])
        c1.markdown(f"{C.TYPE_ICONS.get(d['source_type'], '📄')} **{d['title']}**  \n<small>{C.fmt_date(d['created_at'])}</small>", unsafe_allow_html=True)
        c2.markdown(f"<span class='tag'>{d.get('content_type', '')}</span>", unsafe_allow_html=True)
        if c3.button("Open", key=f"open_{d['id']}"):
            st.session_state["active_doc_id"] = d["id"]
            C.go("summarize")
