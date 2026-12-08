"""Tiny facts-only FAQ page."""

from __future__ import annotations

import sys
from pathlib import Path

# When run as `streamlit run src/ui/app.py`, Streamlit puts src/ui on sys.path.
# Add the repository root so `src.ask.generate` imports resolve.
ROOT = Path(__file__).resolve().parents[2]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

import streamlit as st  # noqa: E402

from src.ask.generate import answer  # noqa: E402

EXAMPLES = [
    "What is the expense ratio of HDFC Equity Fund Direct Growth?",
    "What is the exit load of SBI Large Cap Direct Plan Growth?",
    "How do I download a capital-gains statement?",
]


def _init_state() -> None:
    st.session_state.setdefault("question", "")
    st.session_state.setdefault("last_result", None)


def _set_example(example: str) -> None:
    st.session_state.question = example
    st.session_state.last_result = None


def _render_result(result: dict) -> None:
    if not result:
        return
    answer_text = str(result.get("answer") or "").strip()
    if answer_text:
        st.markdown(answer_text)

    source_url = str(result.get("source_url") or "").strip()
    if source_url:
        st.markdown(f"[Source]({source_url})")


def main() -> None:
    st.set_page_config(page_title="Mutual Fund FAQ Assistant", page_icon="📄")
    _init_state()

    st.title("Mutual Fund FAQ Assistant")
    st.write("Look up a scheme fact from official public pages.")
    st.caption("Facts-only. No investment advice.")

    st.markdown("**Try an example:**")
    example_cols = st.columns(3)
    for index, (col, example) in enumerate(zip(example_cols, EXAMPLES)):
        with col:
            st.button(
                example,
                key=f"example_{index}",
                use_container_width=True,
                on_click=_set_example,
                args=(example,),
            )

    with st.form("ask_form", clear_on_submit=False):
        st.text_input(
            "Your question",
            key="question",
            placeholder=(
                "Ask about expense ratio, exit load, minimum SIP, lock-in, "
                "riskometer, benchmark, or statements"
            ),
        )
        submitted = st.form_submit_button("Ask")

    if submitted:
        question = str(st.session_state.get("question") or "").strip()
        if not question:
            st.warning("Enter a question first.")
        else:
            with st.spinner("Looking up official pages..."):
                try:
                    st.session_state.last_result = answer(question)
                except Exception:
                    st.session_state.last_result = {
                        "answer": "Something went wrong while answering. Please try again.",
                        "source_url": "",
                        "error": True,
                    }

    _render_result(st.session_state.get("last_result") or {})

    st.divider()
    st.caption(
        "Answers are short extracts from official public pages with one source link. "
        "This assistant does not recommend buying, selling, or holding any scheme."
    )


if __name__ == "__main__":
    main()
