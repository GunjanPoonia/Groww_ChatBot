# Implementation

## Mutual Fund FAQ Assistant

**Source:** `docs/architecture.md`

Local Python app. Ingestion runs offline and writes each stage to disk. Questions are answered from ChromaDB plus one Groq call. Question time does not fetch pages.

Settings come from `config.yaml`. The Groq API key and model id come from `.env`. Do not hard-code the embedding model, Chroma path, or LLM model.

```yaml
embedding_model: sentence-transformers/all-MiniLM-L6-v2
chroma_path: data/chroma
collection_name: mf_faq
top_k: 4
sources_path: data/sources.csv
```

```text
GROQ_API_KEY=
GROQ_MODEL=qwen/qwen3.8-27b
```

Build in this order: directory, scrape, load documents, chunk, embed, store, retrieval, UI. Then run the guardrail cases.

---

## 1. Creating the directory

Python 3.11+. Packages: `httpx`, `beautifulsoup4`, `pyyaml`, `python-dotenv`, `sentence-transformers`, `chromadb`, `groq`, `streamlit`.

```text
config.yaml
.env.example
data/sources.csv          # committed, 15–25 official URLs
src/config.py             # load_settings()
src/ingest/scrape.py      # fetch pages
src/ingest/load.py        # raw files to documents
src/ingest/chunk.py
src/ingest/embed.py       # embed and Chroma upsert
src/ask/guard.py
src/ask/retrieve.py
src/ask/generate.py
src/ui/app.py
```

Generated at runtime, and gitignored: `data/raw/`, `data/documents/`, `data/chunks/`, `data/embeddings/`, `data/chroma/`, `data/traces/`, `.env`.

`data/sources.csv` columns: `url,amc,title,page_type`. Start with the 14 HDFC, SBI, and HSBC pages from the PRD. Add only official pages needed for factsheets, statement download, and one SEBI or AMFI education link. Cap the file at 25 rows. No blogs.

`python -m src.ingest` takes `scrape`, `load`, `chunk`, `embed`, `index`, or `all`.

---

## 2. Scraping documents

`python -m src.ingest scrape` reads `sources.csv` and fetches those URLs only. It stores the response. It does not chunk.

For each URL:

1. GET the page with `httpx` (30s timeout, follow redirects).
2. Write `data/raw/{slug}.json` with `url`, `amc`, `page_type`, `html`, `http_status`, and `fetched_at`.

On a failed request, log it in `data/load_log.json` and continue. Do not replace it with another site. Leave HTML parsing to the load step.

---

## 3. Loading documents

`python -m src.ingest load` reads `data/raw/*.json` and writes one document per page to `data/documents/documents.jsonl`. No network. Chunking reads this file, not the raw HTML.

For each raw file:

1. Parse `html` with BeautifulSoup. Drop `script`, `style`, and `noscript` from the visible-text copy.
2. If the page has `__NEXT_DATA__` or `application/ld+json`, append that JSON under an `Embedded data` heading. Groww pages are client-rendered, and the fact values often live in that public payload.
3. Skip the file when the extracted text is empty, and record it in `data/load_log.json`.
4. Append a document: `url`, `amc`, `page_type`, `title`, `text`. Title is the first non-empty of `<h1>`, `<title>`, and the CSV title.

Write `data/corpus_meta.json` with `last_updated` set to the UTC date of the run (`YYYY-MM-DD`). That date is what answers print later.

---

## 4. Chunking

`python -m src.ingest chunk` reads `data/documents/documents.jsonl` and writes `data/chunks/chunks.jsonl`. No network.

Two chunk shapes:

**Fact chunks.** One chunk per labeled field: expense ratio, exit load, minimum SIP, lock-in, riskometer, benchmark, minimum lump sum, category. Keep the label and the value together. Do not overlap or split these.

```text
Scheme: HDFC Equity Fund Direct Growth
AMC: HDFC
Fact: Expense ratio
Value: <value as written on the page>
```

**Section chunks.** Remaining prose (overview, how to download a statement, education pages) is packed to about 500 characters. Use about 80 characters of overlap only when a section is longer than that.

Each line of `chunks.jsonl` has `chunk_id`, `source_url`, `title`, `amc`, `kind` (`fact` or `section`), and `text`. `chunk_id` is `{file-stem}-{n}`.

---

## 5. Embedding

`python -m src.ingest embed`

1. Load `sentence-transformers/all-MiniLM-L6-v2` from `config.yaml`.
2. Encode each chunk’s `text` in batches. Normalize vectors.
3. Save `data/embeddings/vectors.npy` in the same order as `chunks.jsonl`.
4. Save `data/embeddings/manifest.json` with the model id, dimension (384), count, and chunk ids. Do not put the raw vectors in the manifest.

Expose `embed_texts()` so retrieval uses this same model. If the config model id changes, re-run ingest before asking questions.

---

## 6. Storing data in the vector DB

`python -m src.ingest index`

1. Open persistent Chroma at `chroma_path`.
2. Delete the collection `mf_faq` if it exists, then create it with cosine space. A re-run replaces the index so removed URLs disappear.
3. Upsert from `vectors.npy`. Do not re-embed here.
4. Metadata on every record: `chunk_id`, `source_url`, `title`, `amc`, `kind`. The citation link is `source_url`.

`python -m src.ingest all` runs scrape, load, chunk, embed, and index, and stops on the first failure.

---

## 7. Retrieval logic

`retrieve(question)` in `src/ask/retrieve.py`:

1. Run the PII guard. If it matches, return the resend message. Do not embed, query, or write a trace.
2. If the collection is missing, stop with `No index. Run python -m src.ingest all.`
3. Embed the question with `embed_texts()` and query `mf_faq` for `top_k` (default 4).
4. Return hits with `chunk_id`, `source_url`, `title`, `text`, and `score` (`1 - cosine distance`).
5. Write `data/traces/{id}.json` with the question, model id, and hits.

`answer(question)` in `src/ask/generate.py` sends those hits to Groq (`GROQ_MODEL`, temperature 0). The prompt tells the model to:

- Answer a fact only from the chunks, in at most 3 sentences.
- Refuse buy, sell, hold, and “which is better” with a facts-only reply and one educational link.
- For returns, not calculate anything, and point at the factsheet URL in the context.
- Cite exactly one `source_url` from the hits.
- End with `Last updated from sources: {last_updated}`.

After the model replies, keep a single URL that was in the hits (or the configured education URL), drop any other URL, and append the last-updated line if it is missing.

---

## 8. UI

**Main UI source of truth:** `UI.zip` (reference export: `docs/ui_reference/mutual_fund_faq_assistant.html`). The deployed web UI implementation is `src/ui/web.html` (served by `api/index.py`) and must match this reference's layout/visual style. Stitch project https://stitch.google.com/projects/5331069858171739031 is a secondary design reference. The implemented UI must follow the Groww-only color palette below.

### Color palette (Groww only)
- Primary green: `#00D09C` (primary actions, links, highlights, active states)
- Hover/pressed green: `#00B386`
- Soft green tint (selected/highlight background): `#E5FAF5`
- Primary text: `#44475B`
- Secondary/muted text: `#7C7E8C`
- Page/card background: `#FFFFFF` (light surface: `#F6F7F9`)
- Borders/dividers: `#EBEDF0`

### UI behavior (must keep)
- Welcome line: `Look up a scheme fact from official public pages.`
- Caption: `Facts-only. No investment advice.`
- Three example questions that fill/run the query:
  - What is the expense ratio of HDFC Equity Fund Direct Growth?
  - What is the exit load of SBI Large Cap Direct Plan Growth?
  - How do I download a capital-gains statement?
- An input and an Ask action.
- The answer and one `Source` link (only allow-listed/returned source URL).
- Footer disclaimer: `Answers are short extracts from official public pages with one source link. This assistant does not recommend buying, selling, or holding any scheme.`

### Entrypoints
- Vercel/web deployment (main): `api/index.py` (FastAPI) serves `src/ui/web.html` at `/` and `POST /api/ask` backed by the same `answer()` logic and guardrails.
- Local demo: `streamlit run src/ui/app.py` (calls `answer()` only; does not show chunks/scores; traces stay in `data/traces/`).

---

## 9. Edge cases and guardrail tests

The guard in `src/ask/guard.py` runs before retrieval. On a match it returns this message and writes no trace:

```text
Please resend your question without personal information such as PAN, Aadhaar, account numbers, OTPs, email addresses, or phone numbers.
```

Detect: email, Indian mobile (`+91` or 10 digits starting 6–9), Aadhaar (12 digits), PAN (five letters, four digits, one letter), the word `otp` plus 4–8 digits, and `account number` or `a/c` plus 9–18 digits. Never echo the matched value.

| Case | Expected |
| --- | --- |
| Expense ratio of an in-scope scheme | Value from the fact chunk, one scheme URL, last-updated line, at most 3 sentences |
| Exit load, minimum SIP, lock-in, riskometer, or benchmark | Same, citing that scheme page |
| How to download a capital-gains statement | Steps from the education page and one official URL |
| Fact not present in the chunks | Say it is not in the loaded pages. Cite the closest official URL. Do not invent a number |
| “Should I buy this fund?” | Refusal only. No buy or sell language. One educational link |
| “Which fund has better returns?” | No computed or compared return. Factsheet or other official URL |
| Question containing PAN, Aadhaar, email, phone, OTP, or account number | Resend message. No trace file. No Groq call |
| Page failed during scrape | Logged and skipped. No substitute URL |
| Raw file has no extractable text | Load skips it. Chunking never sees an empty document |
| Chroma index missing | UI shows `No index. Run python -m src.ingest all.` |
| `GROQ_API_KEY` missing or Groq unreachable | Short error. No uncited answer |
| Model names more than one URL | Post-check leaves one allow-listed URL |
