import streamlit as st

from frontend import components as C


def render() -> None:
    C.flash()
    st.title("History")
    h = C.call(C.api().get, "/history", spinner="Loading history…")
    if h is None:
        return
    tabs = st.tabs(["Summaries", "Translations", "Chats", "Quiz attempts", "Flashcard sets"])
    with tabs[0]:
        if not h["summaries"]:
            C.empty_state("No summaries yet", "Summaries you generate are saved here.", "Summarize a document", "summarize")
        for s in h["summaries"]:
            with st.expander(f"{s['document_title']} · {s['mode']} · {C.fmt_date(s['created_at'])}"):
                full = C.call(C.api().get, f"/summaries/{s['id']}")
                if full:
                    st.markdown(full["content"])
                    C.export_buttons("summary", s["id"], [("TXT", "txt"), ("PDF", "pdf")], key=f"hs_{s['id']}")
    with tabs[1]:
        if not h["translations"]:
            C.empty_state("No translations yet", "Translations you create are saved here.", "Translate", "translate")
        for t in h["translations"]:
            with st.expander(f"{t['document_title'] or 'Pasted text'} · {t['source_lang']} → {t['target_lang']} · {C.fmt_date(t['created_at'])}"):
                full = C.call(C.api().get, f"/translations/{t['id']}")
                if full:
                    st.markdown(full["content"][:4000])
                    C.export_buttons("translation", t["id"], [("TXT", "txt"), ("PDF", "pdf")], key=f"ht_{t['id']}")
    with tabs[2]:
        if not h["chats"]:
            C.empty_state("No conversations yet", "Chats with your documents appear here.", "Open the assistant", "chat")
        for c in h["chats"]:
            st.markdown(f"💬 **{c['document_title']}** - {c['messages']} messages · last {C.fmt_date(c['last_at'])}")
            if st.button("Continue this chat", key=f"hc_{c['document_id']}"):
                st.session_state["active_doc_id"] = c["document_id"]
                C.go("chat")
    with tabs[3]:
        if not h["quiz_attempts"]:
            C.empty_state("No quiz attempts yet", "Your scores are saved here.", "Take a quiz", "quiz")
        for a in h["quiz_attempts"]:
            with st.expander(f"{a['quiz_title']} · {a['score']}/{a['total']} ({a['percentage']}%) · {C.fmt_date(a['created_at'])}"):
                detail = C.call(C.api().get, f"/quizzes/attempts/{a['id']}")
                for i, r in enumerate((detail or {}).get("results", []), 1):
                    st.markdown(f"{'✅' if r['correct'] else '❌'} {i}. {r['question']}  \n*Correct answer:* {r['correct_answer']}")
    with tabs[4]:
        if not h["flashcard_sets"]:
            C.empty_state("No flashcard sets yet", "Saved sets appear here.", "Make flashcards", "flashcards")
        for f in h["flashcard_sets"]:
            st.markdown(f"🗂️ **{f['title']}** - {f['n_cards']} cards, {f['known']} known · {C.fmt_date(f['created_at'])}")
            if st.button("Study", key=f"hf_{f['id']}"):
                st.session_state.update(active_doc_id=f["document_id"], fc_set_id=f["id"], fc_index=0, fc_flipped=False)
                C.go("flashcards")
