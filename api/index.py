from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

# Ensure repo root is importable on Vercel.
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from fastapi import FastAPI
from fastapi.responses import HTMLResponse, JSONResponse
from pydantic import BaseModel

from src.ask.generate import answer

app = FastAPI(title="Groww MF FAQ Assistant")

EXAMPLES = [
    "What is the expense ratio of HDFC Equity Fund Direct Growth?",
    "What is the exit load of SBI Large Cap Direct Plan Growth?",
    "How do I download a capital-gains statement?",
]


class AskRequest(BaseModel):
    question: str = ""


from pathlib import Path as _Path

_UI_HTML_PATH = _Path(__file__).resolve().parents[1] / "src" / "ui" / "web.html"
_FALLBACK_HTML = """<!doctype html><html><body><h1>Mutual Fund FAQ Assistant</h1><p>UI file missing.</p></body></html>"""


def _load_index_html() -> str:
    try:
        return _UI_HTML_PATH.read_text(encoding="utf-8")
    except OSError:
        return _FALLBACK_HTML


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(_load_index_html())