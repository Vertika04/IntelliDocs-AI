import streamlit as st

from frontend import components as C
from frontend.api_client import ApiError


def signup() -> None:
    C.flash()
    st.title("Create your account")
    st.caption("Start studying smarter: summaries, translations, quizzes, flashcards and a chatbot for your own documents.")
    with st.form("signup_form"):
        name = st.text_input("Full name")
        email = st.text_input("Email address")
        password = st.text_input("Password", type="password",
                                 help="At least 8 characters with an uppercase letter, a lowercase letter and a digit.")
        confirm = st.text_input("Confirm password", type="password")
        submitted = st.form_submit_button("Create account", type="primary")
    if submitted:
        try:
            with st.spinner("Creating your account…"):
                C.api().signup(name, email, password, confirm)
        except ApiError as exc:
            st.error(exc.message)
        else:
            st.session_state["flash"] = ("success", "Account created! Please log in.")
            st.switch_page(st.session_state["pages"]["login"])
    st.write("Already have an account?")
    if st.button("Go to log in"):
        st.switch_page(st.session_state["pages"]["login"])


def login() -> None:
    C.flash()
    st.title("Welcome back")
    with st.form("login_form"):
        email = st.text_input("Email address")
        password = st.text_input("Password", type="password")
        submitted = st.form_submit_button("Log in", type="primary")
    if submitted:
        try:
            with st.spinner("Logging in…"):
                data = C.api().login(email, password)
        except ApiError as exc:
            st.error(exc.message)
        else:
            st.session_state["token"] = data["token"]
            st.session_state["user"] = data["user"]
            st.rerun()  # rebuilds the navigation with the protected pages
    st.write("New here?")
    if st.button("Create an account"):
        st.switch_page(st.session_state["pages"]["signup"])
