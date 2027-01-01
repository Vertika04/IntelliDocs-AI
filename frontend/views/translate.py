import streamlit as st

from frontend import components as C
from frontend.api_client import ApiError

TIER_BADGE = {"supported": "🟢", "limited": "🟡", "experimental": "🔴"}


def render() -> None:
    C.flash()
    st.title("Translate")
    st.caption("Whole documents are translated chunk by chunk. Quality depends on the local model - see the notes below each language.")
    try:
        langs = C.api().get("/languages")["languages"]
    except ApiError as exc:
        C.show_error(exc)
        return
    by_code = {l["code"]: l for l in langs}
    doc = C.doc_selector()
    if not doc:
        return
    source = st.radio("What to translate", ["Whole document", "A saved summary", "Pasted text"], horizontal=True)
    payload: dict = {}
    if source == "Whole document":
        payload = {"source": "document", "document_id": doc["id"]}
    elif source == "A saved summary":
        sums = C.call(C.api().get, "/summaries", document_id=doc["id"]) or []
        if not sums:
            st.info("No saved summaries for this document yet - create one on the Summarize page.")
            return
        ids = [s["id"] for s in sums]
        pre = st.session_state.pop("translate_summary_id", None)
        pick = st.selectbox("Summary", sums, index=ids.index(pre) if pre in ids else 0,
                            format_func=lambda s: f"{s['mode']} · {C.fmt_date(s['created_at'])}")
        payload = {"source": "summary", "summary_id": pick["id"]}
    else:
        text = st.text_area("Text to translate", height=150)
        payload = {"source": "text", "text": text}

    c1, c2 = st.columns(2)
    src = c1.selectbox("From", ["auto"] + [l["code"] for l in langs],
                       format_func=lambda c: "Auto-detect (script based)" if c == "auto" else f"{by_code[c]['name']} ({by_code[c]['native']})")
    tgt = c2.selectbox("To", [l["code"] for l in langs], index=0,
                       format_func=lambda c: f"{TIER_BADGE[by_code[c]['tier']]} {by_code[c]['name']} ({by_code[c]['native']})")
    info = by_code[tgt]
    (st.success if info["tier"] == "supported" else st.warning if info["tier"] == "limited" else st.error)(f"**{info['name']}** - {info['note']}")
    accept = False
    if info["tier"] == "experimental":
        accept = st.checkbox(f"I understand the {info['name']} translation may be inaccurate")
    if st.button("Translate", type="primary", disabled=(info["tier"] == "experimental" and not accept)):
        res = C.call(C.api().post, "/translate", {**payload, "source_lang": src, "target_lang": tgt, "accept_limitations": accept},
                     spinner="Translating chunk by chunk… this can take a while on a laptop.")
        if res:
            st.session_state["last_translation"] = res
    res = st.session_state.get("last_translation")
    if res:
        st.divider()
        st.subheader(f"{by_code[res['target_lang']]['name']} translation")
        for w in res["warnings"]:
            st.warning(w)
        st.markdown(res["content"])
        with st.expander("Copy text"):
            st.code(res["content"], language=None)
        C.export_buttons("translation", res["id"], [("Download TXT", "txt"), ("Download PDF", "pdf")], key="tr_now")
    st.divider()
    st.subheader("Translation history for this document")
    hist = C.call(C.api().get, "/translations", document_id=doc["id"]) or []
    if not hist:
        C.empty_state("No translations yet", "Saved translations appear here.")
    for t in hist:
        with st.expander(f"{by_code.get(t['source_lang'], {}).get('name', t['source_lang'])} → {by_code[t['target_lang']]['name']} · {C.fmt_date(t['created_at'])}"):
            for w in t["warnings"]:
                st.warning(w)
            st.markdown(t["content"][:3000])
            C.export_buttons("translation", t["id"], [("Download TXT", "txt"), ("Download PDF", "pdf")], key=f"trh_{t['id']}")
