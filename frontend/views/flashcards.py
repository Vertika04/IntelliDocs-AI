import html
import random

import streamlit as st

from frontend import components as C

STATUS_FILTERS = {"All cards": None, "Not reviewed": "new", "Needs revision": "revise", "Known": "known"}


def _study(set_id: int) -> None:
    data = C.call(C.api().get, f"/flashcards/sets/{set_id}")
    if not data:
        return
    st.subheader(data["title"])
    st.caption(f"{data['n_cards']} cards · ✅ {data['known']} known · 🔁 {data['revise']} need revision · 🆕 {data['new']} not reviewed")
    cards = data["cards"]
    c1, c2, c3 = st.columns([2, 2, 1])
    topic = c1.selectbox("Topic", ["All"] + sorted({c["topic"] for c in cards}))
    status = c2.selectbox("Show", list(STATUS_FILTERS))
    seed = st.session_state.setdefault("fc_seed", 0)
    if c3.button("🔀 Shuffle"):
        st.session_state["fc_seed"] = seed + 1
        st.session_state["fc_index"] = 0
        st.rerun()
    shown = [c for c in cards if (topic == "All" or c["topic"] == topic) and (STATUS_FILTERS[status] in (None, c["status"]))]
    if seed:
        random.Random(seed).shuffle(shown)
    if not shown:
        C.empty_state("No cards match", "Change the topic or status filter.")
        return
    i = min(st.session_state.get("fc_index", 0), len(shown) - 1)
    card = shown[i]
    flipped = st.session_state.get("fc_flipped", False)
    st.progress((i + 1) / len(shown), text=f"Card {i + 1} of {len(shown)}")
    side, text = ("back", card["back"]) if flipped else ("front", card["front"])
    st.markdown(f"<div class='flashcard {side}'><div><small>{'Answer' if flipped else 'Question / term'} · {html.escape(card['topic'])}</small>"
                f"{html.escape(text)}</div></div>", unsafe_allow_html=True)
    a, b, c = st.columns(3)
    if a.button("◀ Previous", disabled=i == 0, use_container_width=True):
        st.session_state.update(fc_index=i - 1, fc_flipped=False)
        st.rerun()
    if b.button("🔄 Flip", use_container_width=True, type="primary"):
        st.session_state["fc_flipped"] = not flipped
        st.rerun()
    if c.button("Next ▶", disabled=i == len(shown) - 1, use_container_width=True):
        st.session_state.update(fc_index=i + 1, fc_flipped=False)
        st.rerun()
    k, r = st.columns(2)
    if k.button("✅ I know this", use_container_width=True):
        C.call(C.api().patch, f"/flashcards/cards/{card['id']}", {"status": "known"})
        st.rerun()
    if r.button("🔁 Needs revision", use_container_width=True):
        C.call(C.api().patch, f"/flashcards/cards/{card['id']}", {"status": "revise"})
        st.rerun()
    st.caption(f"This card: {card['status']}")
    C.export_buttons("flashcards", set_id, [("Download CSV", "csv"), ("Download TXT", "txt")], key="fc_dl")


def render() -> None:
    C.flash()
    st.title("Flashcards")
    doc = C.doc_selector()
    if not doc:
        return
    active = st.session_state.get("fc_set_id")
    if active:
        if st.button("← Back to flashcard sets"):
            for k in ("fc_set_id", "fc_index", "fc_flipped"):
                st.session_state.pop(k, None)
            st.rerun()
        return _study(active)
    tab_new, tab_saved = st.tabs(["Generate flashcards", "Saved sets"])
    with tab_new:
        c1, c2 = st.columns(2)
        count = c1.slider("Number of cards", 3, 40, 10)
        topic = c2.text_input("Focus on a topic (optional)")
        if st.button("Generate flashcards", type="primary"):
            res = C.call(C.api().post, "/flashcards/generate", {"document_id": doc["id"], "count": count, "topic": topic},
                         spinner="Creating flashcards from your document…")
            if res:
                for w in res["warnings"]:
                    st.session_state["flash"] = ("warning", w)
                st.session_state.update(fc_set_id=res["id"], fc_index=0, fc_flipped=False)
                st.rerun()
    with tab_saved:
        sets = C.call(C.api().get, "/flashcards/sets", document_id=doc["id"]) or []
        if not sets:
            C.empty_state("No saved sets", "Generate your first set in the other tab.")
        for s in sets:
            with st.container(border=True):
                st.markdown(f"**{s['title']}**  \n{s['n_cards']} cards · ✅ {s['known']} known · 🔁 {s['revise']} to revise · {C.fmt_date(s['created_at'])}")
                a, b, _ = st.columns([1, 1, 4])
                if a.button("Study", key=f"study_{s['id']}"):
                    st.session_state.update(fc_set_id=s["id"], fc_index=0, fc_flipped=False)
                    st.rerun()
                if b.button("Delete", key=f"delset_{s['id']}"):
                    C.call(C.api().delete, f"/flashcards/sets/{s['id']}")
                    st.rerun()
