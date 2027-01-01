import streamlit as st

from frontend import components as C

TYPES = {"mcq": "Multiple choice", "tf": "True / False", "fill": "Fill in the blanks", "short": "Short answer", "mixed": "Mixed"}


def _reset() -> None:
    for k in ("quiz", "quiz_result", "quiz_answers", "quiz_index"):
        st.session_state.pop(k, None)


def _widget(q: dict, quiz_id: int) -> None:
    key = f"ans_{quiz_id}_{q['id']}"
    answers = st.session_state["quiz_answers"]
    cur = answers.get(q["id"])

    def save():
        answers[q["id"]] = st.session_state[key]

    label = f"**{q['question']}**"
    if q["type"] == "mcq":
        opts = q["options"]
        st.radio(label, list(range(len(opts))), format_func=lambda i: f"{'ABCD'[i]}. {opts[i]}",
                 index=cur if isinstance(cur, int) else None, key=key, on_change=save)
    elif q["type"] == "tf":
        st.radio(label, [True, False], format_func=lambda v: "True" if v else "False",
                 index=None if cur is None else (0 if cur else 1), key=key, on_change=save)
    elif q["type"] == "fill":
        st.text_input(label, value=cur or "", key=key, on_change=save)
    else:
        st.text_area(label, value=cur or "", key=key, on_change=save, height=90)


def _taking(quiz: dict) -> None:
    questions = quiz["questions"]
    st.subheader(quiz["title"])
    if quiz.get("warnings"):
        for w in quiz["warnings"]:
            st.warning(w)
    mode = st.radio("Show", ["One question at a time", "All questions"], horizontal=True, key="quiz_mode")
    if mode == "All questions":
        for i, q in enumerate(questions, 1):
            st.markdown(f"Question {i} of {len(questions)}")
            _widget(q, quiz["id"])
            st.write("")
    else:
        i = min(st.session_state.get("quiz_index", 0), len(questions) - 1)
        st.progress((i + 1) / len(questions), text=f"Question {i + 1} of {len(questions)}")
        _widget(questions[i], quiz["id"])
        a, b, _ = st.columns([1, 1, 4])
        if a.button("◀ Previous", disabled=i == 0):
            st.session_state["quiz_index"] = i - 1
            st.rerun()
        if b.button("Next ▶", disabled=i == len(questions) - 1):
            st.session_state["quiz_index"] = i + 1
            st.rerun()
    answers = {k: v for k, v in st.session_state["quiz_answers"].items() if v not in (None, "")}
    st.caption(f"Answered {len(answers)} of {len(questions)}")
    c1, c2 = st.columns([1, 1])
    if c1.button("Submit answers", type="primary"):
        res = C.call(C.api().post, f"/quizzes/{quiz['id']}/submit", {"answers": answers}, spinner="Marking…")
        if res:
            st.session_state["quiz_result"] = res
            st.rerun()
    if c2.button("Back to quizzes"):
        _reset()
        st.rerun()


def _result(quiz: dict, res: dict) -> None:
    st.subheader("Your result")
    c1, c2, c3 = st.columns(3)
    c1.metric("Marks", f"{res['score']} / {res['total']}")
    c2.metric("Percentage", f"{res['percentage']}%")
    c3.metric("Grade", "Excellent" if res["percentage"] >= 80 else "Good" if res["percentage"] >= 60 else "Keep practising")
    if any(r["approximate"] for r in res["results"]):
        st.caption("Short-answer questions are marked by keyword match - always compare with the model answer.")
    for i, r in enumerate(res["results"], 1):
        with st.expander(f"{'✅' if r['correct'] else '❌'}  {i}. {r['question'][:110]}", expanded=not r["correct"]):
            st.markdown(f"**Your answer:** {r['your_answer'] if r['your_answer'] not in (None, '') else '*(no answer)*'}")
            st.markdown(f"**Correct answer:** {r['correct_answer']}")
            if r["explanation"]:
                st.markdown(f"**Why:** {r['explanation']}")
            if r["evidence"]:
                st.caption(f"From the source: “{r['evidence']}”")
    a, b, c = st.columns([1, 1, 3])
    if a.button("Retake", type="primary"):
        st.session_state.pop("quiz_result", None)
        st.session_state["quiz_answers"] = {}
        st.session_state["quiz_index"] = 0
        for k in [k for k in st.session_state if str(k).startswith("ans_")]:
            del st.session_state[k]
        st.rerun()
    if b.button("Back to quizzes"):
        _reset()
        st.rerun()
    C.export_buttons("quiz", quiz["id"], [("Download Q&A (TXT)", "txt"), ("Download Q&A (PDF)", "pdf")], key="quiz_dl")


def render() -> None:
    C.flash()
    st.title("Quizzes")
    quiz, res = st.session_state.get("quiz"), st.session_state.get("quiz_result")
    if quiz and res:
        return _result(quiz, res)
    if quiz:
        return _taking(quiz)
    doc = C.doc_selector()
    if not doc:
        return
    tab_new, tab_saved = st.tabs(["Generate a quiz", "Saved quizzes & attempts"])
    with tab_new:
        c1, c2, c3 = st.columns(3)
        qtype = c1.selectbox("Question type", list(TYPES), format_func=TYPES.get)
        count = c2.slider("Number of questions", 1, 20, 5)
        difficulty = c3.selectbox("Difficulty", ["easy", "medium", "hard"], index=1)
        topic = st.text_input("Focus on a topic (optional)", placeholder="e.g. Calvin cycle")
        if st.button("Generate quiz", type="primary"):
            q = C.call(C.api().post, "/quizzes", {"document_id": doc["id"], "qtype": qtype, "count": count, "difficulty": difficulty,
                                                  "topic": topic}, spinner="Writing questions from your document…")
            if q:
                st.session_state.update(quiz=q, quiz_answers={}, quiz_index=0)
                st.rerun()
    with tab_saved:
        quizzes = C.call(C.api().get, "/quizzes", document_id=doc["id"]) or []
        if not quizzes:
            C.empty_state("No saved quizzes", "Generate one in the first tab.")
        for q in quizzes:
            with st.expander(f"{q['title']} · {q['n_questions']} questions · {C.fmt_date(q['created_at'])}"):
                a, b = st.columns([1, 1])
                if a.button("Take quiz", key=f"take_{q['id']}"):
                    full = C.call(C.api().get, f"/quizzes/{q['id']}")
                    if full:
                        st.session_state.update(quiz=full, quiz_answers={}, quiz_index=0)
                        st.rerun()
                if b.button("Delete", key=f"delq_{q['id']}"):
                    C.call(C.api().delete, f"/quizzes/{q['id']}")
                    st.rerun()
                attempts = C.call(C.api().get, f"/quizzes/{q['id']}/attempts") or []
                if attempts:
                    st.markdown("**Previous attempts**")
                    for at in attempts:
                        st.write(f"{C.fmt_date(at['created_at'])} - {at['score']}/{at['total']} ({at['percentage']}%)")
