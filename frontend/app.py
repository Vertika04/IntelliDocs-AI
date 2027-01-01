"""IntelliDocs AI - Streamlit entry point.   Run from the project root:  streamlit run frontend/app.py"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import streamlit as st  # noqa: E402

st.set_page_config(page_title="IntelliDocs AI", page_icon="📚", layout="wide")

from frontend import components as C  # noqa: E402
from frontend.styles import CSS  # noqa: E402
from frontend.views import (auth_pages, chat, dashboard, documents, flashcards, history, quiz,  # noqa: E402
                            settings, summarize, translate)

st.markdown(CSS, unsafe_allow_html=True)


def brand() -> None:
    st.sidebar.markdown("<div class='brand'><div class='logo'>iD</div><div><div class='name'>IntelliDocs AI</div>"
                        "<div class='tag'>Your personal AI study assistant</div></div></div>", unsafe_allow_html=True)


if not st.session_state.get("token"):
    # Signup comes first; after a successful signup the user is sent to Login.
    pages = {
        "signup": st.Page(auth_pages.signup, title="Sign up", icon=":material/person_add:", url_path="signup", default=True),
        "login": st.Page(auth_pages.login, title="Log in", icon=":material/login:", url_path="login"),
    }
    st.session_state["pages"] = pages
    brand()
    st.navigation(list(pages.values())).run()
else:
    pages = {
        "dashboard": st.Page(dashboard.render, title="Dashboard", icon=":material/dashboard:", url_path="dashboard", default=True),
        "documents": st.Page(documents.render, title="My Documents", icon=":material/folder:", url_path="documents"),
        "summarize": st.Page(summarize.render, title="Summarize", icon=":material/summarize:", url_path="summarize"),
        "translate": st.Page(translate.render, title="Translate", icon=":material/translate:", url_path="translate"),
        "chat": st.Page(chat.render, title="AI Assistant", icon=":material/chat:", url_path="chat"),
        "quiz": st.Page(quiz.render, title="Quizzes", icon=":material/quiz:", url_path="quiz"),
        "flashcards": st.Page(flashcards.render, title="Flashcards", icon=":material/style:", url_path="flashcards"),
        "history": st.Page(history.render, title="History", icon=":material/history:", url_path="history"),
        "settings": st.Page(settings.render, title="Profile & Settings", icon=":material/settings:", url_path="settings"),
    }
    st.session_state["pages"] = pages
    brand()
    nav = st.navigation(list(pages.values()))
    user = st.session_state.get("user", {})
    with st.sidebar:
        st.divider()
        st.caption(f"Signed in as **{user.get('name', '')}**  \n{user.get('email', '')}")
        if st.button("Log out", icon=":material/logout:", use_container_width=True):
            try:
                C.api().logout()
            except Exception:  # noqa: BLE001 - logging out must always work locally
                pass
            C.logout_state()
            st.session_state["flash"] = ("success", "You have been logged out.")
            st.rerun()
    nav.run()
