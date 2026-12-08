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


INDEX_HTML = """<!doctype html>
<html lang="en">
<head>
  <meta charset="utf-8" />
  <meta name="viewport" content="width=device-width, initial-scale=1" />
  <title>Mutual Fund FAQ Assistant</title>
  <style>
    :root { --bg:#f7f8fb; --card:#fff; --text:#1f2937; --muted:#6b7280; --line:#e5e7eb; --accent:#0b6e4f; --accent2:#e8f5f1; }
    * { box-sizing: border-box; }
    body { margin:0; font-family: system-ui, -apple-system, Segoe UI, Roboto, Arial, sans-serif; background:var(--bg); color:var(--text); }
    .wrap { max-width: 920px; margin: 32px auto; padding: 0 16px; }
    .card { background:var(--card); border:1px solid var(--line); border-radius: 14px; padding: 24px; box-shadow: 0 1px 2px rgba(0,0,0,.04); }
    h1 { margin: 0 0 6px; font-size: 28px; }
    .sub { margin:0 0 4px; color:#374151; }
    .caption { margin:0 0 20px; color:var(--muted); font-size: 14px; }
    .label { font-weight: 600; margin: 10px 0 10px; font-size: 14px; }
    .examples { display:grid; grid-template-columns: repeat(3, minmax(0,1fr)); gap: 10px; margin-bottom: 18px; }
    .ex { text-align:left; padding: 12px 14px; border:1px solid #cfe3dc; background:var(--accent2); color:#134e3a; border-radius:10px; cursor:pointer; font-size:14px; line-height:1.35; }
    .ex:hover { background:#dbefe8; }
    form { display:flex; gap:10px; align-items:stretch; }
    input[type=text] { flex:1; padding: 12px 14px; border:1px solid var(--line); border-radius:10px; font-size:15px; }
    input[type=text]:focus { outline:2px solid #bfe3d6; border-color:#8bc7b0; }
    button.ask { padding: 12px 20px; border:0; border-radius:10px; background:var(--accent); color:#fff; font-size:15px; font-weight:600; cursor:pointer; }
    button.ask:disabled { opacity:.7; cursor:wait; }
    .result { margin-top: 20px; padding-top: 18px; border-top:1px solid var(--line); min-height: 24px; }
    .answer { white-space: pre-wrap; line-height: 1.55; }
    .source { margin-top: 10px; }
    .source a { color:#0b6e4f; word-break: break-word; }
    .muted { color:var(--muted); font-size: 13px; margin-top: 18px; padding-top: 14px; border-top:1px solid var(--line); }
    .error { color:#991b1b; }
    .warn { color:#92400e; }
    @media (max-width: 800px) { .examples { grid-template-columns: 1fr; } form { flex-direction:column; } }
  </style>
</head>
<body>
  <div class="wrap">
    <div class="card">
      <h1>Mutual Fund FAQ Assistant</h1>
      <p class="sub">Look up a scheme fact from official public pages.</p>
      <p class="caption">Facts-only. No investment advice.</p>

      <div class="label">Try an example:</div>
      <div class="examples">
        <button class="ex" type="button" data-q="What is the expense ratio of HDFC Equity Fund Direct Growth?">What is the expense ratio of HDFC Equity Fund Direct Growth?</button>
        <button class="ex" type="button" data-q="What is the exit load of SBI Large Cap Direct Plan Growth?">What is the exit load of SBI Large Cap Direct Plan Growth?</button>
        <button class="ex" type="button" data-q="How do I download a capital-gains statement?">How do I download a capital-gains statement?</button>
      </div>

      <form id="askForm">
        <input id="question" type="text" name="question" placeholder="Ask about expense ratio, exit load, minimum SIP, lock-in, riskometer, benchmark, or statements" />
        <button class="ask" id="askBtn" type="submit">Ask</button>
      </form>

      <div id="result" class="result" aria-live="polite"></div>

      <div class="muted">Answers are short extracts from official public pages with one source link. This assistant does not recommend buying, selling, or holding any scheme.</div>
    </div>
  </div>
  <script>
    const form = document.getElementById('askForm');
    const q = document.getElementById('question');
    const btn = document.getElementById('askBtn');
    const result = document.getElementById('result');

    function esc(s) {
      return String(s).replace(/&/g,'&amp;').replace(/</g,'&lt;').replace(/>/g,'&gt;').replace(/"/g,'&quot;').replace(/'/g,'&#39;');
    }
    function render(data) {
      const answer = (data && data.answer) ? String(data.answer) : '';
      const source = (data && data.source_url) ? String(data.source_url) : '';
      const err = data && data.error;
      let html = '';
      if (answer) html += '<div class="answer ' + (err ? 'error' : '') + '">' + esc(answer) + '</div>';
      if (source) {
        const safe = esc(source);
        html += '<div class="source"><a href="' + safe + '" target="_blank" rel="noopener noreferrer">Source</a></div>';
      }
      result.innerHTML = html || '<div class="muted">No answer.</div>';
    }

    async function ask(question) {
      const text = (question || '').trim();
      if (!text) { result.innerHTML = '<div class="warn">Enter a question first.</div>'; return; }
      btn.disabled = true;
      result.innerHTML = '<div class="muted">Looking up official pages...</div>';
      try {
        const resp = await fetch('/api/ask', {
          method: 'POST',
          headers: { 'Content-Type': 'application/json' },
          body: JSON.stringify({ question: text })
        });
        const data = await resp.json();
        render(data);
      } catch (e) {
        result.innerHTML = '<div class="error">Something went wrong while answering. Please try again.</div>';
      } finally {
        btn.disabled = false;
      }
    }

    document.querySelectorAll('.ex').forEach(b => {
      b.addEventListener('click', () => {
        q.value = b.getAttribute('data-q') || '';
        ask(q.value);
      });
    });
    form.addEventListener('submit', (e) => { e.preventDefault(); ask(q.value); });
  </script>
</body>
</html>
"""


@app.get("/", response_class=HTMLResponse)
def index() -> HTMLResponse:
    return HTMLResponse(INDEX_HTML)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/ask")
def ask(req: AskRequest) -> JSONResponse:
    question = (req.question or "").strip()
    if not question:
        return JSONResponse({"question": "", "answer": "Enter a question first.", "source_url": "", "error": True})
    try:
        result: dict[str, Any] = answer(question)
    except Exception:
        result = {
            "question": question,
            "answer": "Something went wrong while answering. Please try again.",
            "source_url": "",
            "error": True,
        }
    return JSONResponse(
        {
            "question": result.get("question", question),
            "answer": result.get("answer", ""),
            "source_url": result.get("source_url", ""),
            "blocked": bool(result.get("blocked", False)),
            "error": bool(result.get("error", False)),
        }
    )
