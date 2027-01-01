import streamlit as st

from frontend import components as C
from frontend.api_client import BACKEND_URL


def render() -> None:
    C.flash()
    st.title("Profile & Settings")
    user = st.session_state.get("user", {})
    st.subheader("Your profile")
    st.markdown(f"**Name:** {user.get('name')}  \n**Email:** {user.get('email')}")
    st.subheader("AI engine status")
    try:
        import requests
        s = requests.get(BACKEND_URL + "/system/status", timeout=10).json()
    except Exception:  # noqa: BLE001
        st.error(f"Cannot reach the backend at {BACKEND_URL}.")
        return
    if s["reachable"]:
        st.success(f"Ollama is running ({s['ollama_url']}).")
    else:
        st.error("Ollama is not reachable. Install it from https://ollama.com and start it (`ollama serve`).")
    rows = [("Chat / summaries / quizzes", s["llm_model"], s["llm_installed"]), ("Translation", s["translate_model"], s["llm_installed"] or s["translate_model"] in s["installed_models"]),
            ("Embeddings (document chat)", s["embed_model"], s["embed_installed"])]
    for label, model, ok in rows:
        st.markdown(f"{'✅' if ok else '⚠️'} **{label}:** `{model}` - " + ("installed" if ok else f"not found → run `ollama pull {model}`"))
    st.markdown(f"{'✅' if s['ocr_available'] else 'ℹ️'} **OCR for scanned PDFs:** " + ("available" if s["ocr_available"] else "not installed (optional - see README)"))
    with st.expander("Hardware guidance"):
        st.markdown("""
- **Minimum:** 8 GB RAM, no GPU - use a ~3B model such as `qwen2.5:3b` (slow but works; long documents take minutes).
- **Recommended:** 16 GB RAM or a GPU with 6+ GB VRAM - 7-8B models give clearly better summaries, quizzes and translations.
- Models are downloaded once (internet needed); afterwards summaries, chat, quizzes and flashcards run locally.
- Website and YouTube import need internet access.
        """)
    st.subheader("Privacy")
    st.caption("Your documents and the AI models stay on this computer. Only website/YouTube fetching uses the internet.")
