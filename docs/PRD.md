# Product Requirements Document

## Mutual Fund FAQ Assistant

**Status:** Draft  
**Source:** `docs/ProblemStatement.txt`  
**Product type:** Working prototype (facts-only RAG assistant)

---

## 1. Summary

Build a small FAQ assistant that answers factual questions about mutual fund schemes using only official public pages. Answers cover facts such as expense ratio, exit load, minimum SIP, ELSS lock-in, riskometer, benchmark, and how to download statements.

Every answer includes one source link. The assistant does not give investment advice, does not compute or compare returns, and does not accept or store personal information.

The prototype is a demonstration of retrieval-augmented generation (RAG). Each pipeline stage persists its output so the flow can be inspected: data loading, chunking, embedding, vector storage, retrieval, and answer generation.

## 2. Problem

Retail users and support or content teams repeatedly need the same scheme facts (expense ratio, exit load, minimum SIP, lock-in, riskometer, benchmark, statement download steps). Those facts live on official public pages and are easy to misstate when answered from memory or unofficial blogs.

The assistant must retrieve the fact from a scoped public corpus, answer in a few sentences, and show the page it used.

## 3. Who this is for

| User | Need |
| --- | --- |
| Retail users comparing schemes | Look up a single scheme fact without receiving a buy or sell recommendation. |
| Support and content teams | Answer repetitive mutual fund questions with a cited official source. |

## 4. Goals

1. Answer factual scheme queries from a fixed corpus of official public pages.
2. Show one clear citation link in every answer, including refusals.
3. Refuse opinion, portfolio, and performance questions with a short, polite, facts-only message and a relevant educational link.
4. Keep answers to three sentences or fewer, and stamp each answer with “Last updated from sources:”.
5. Implement RAG in phases and store the artifact of each phase so the demo can show how an answer was produced.
6. Make the embedding model, vector database, and LLM model configurable without code changes.

## 5. Non-goals

- Investment advice, portfolio construction, or buy/sell/hold opinions.
- Computing, ranking, or comparing returns or any other performance claim. If asked, link to the official factsheet.
- Screenshots or data from the Groww app back-end.
- Third-party blogs, forums, or unofficial commentary as sources.
- Accepting or storing PAN, Aadhaar, account numbers, OTPs, email addresses, or phone numbers.
- A production support desk, user accounts, or a full AMC catalog beyond the scoped schemes.

## 6. Corpus scope

Public pages only. Target **15–25 URLs** in total. The scheme and AMC pages below are in scope. Additional official pages (scheme factsheets, AMC, SEBI, or AMFI educational pages) may be added only when they are required to answer an in-scope fact or to cite a refusal. Record every URL in the source list.

### HDFC Mutual Fund

- Overview: https://groww.in/mutual-funds/amc/hdfc-mutual-funds
- https://groww.in/mutual-funds/hdfc-equity-fund-direct-growth
- https://groww.in/mutual-funds/hdfc-silver-etf-fof-direct-growth
- https://groww.in/mutual-funds/hdfc-mid-cap-fund-direct-growth
- https://groww.in/mutual-funds/hdfc-small-cap-fund-direct-growth

### SBI Mutual Fund

- Overview: https://groww.in/mutual-funds/amc/sbi-mutual-funds
- https://groww.in/mutual-funds/sbi-small-midcap-fund-direct-growth
- https://groww.in/mutual-funds/sbi-silver-etf-fof-direct-growth
- https://groww.in/mutual-funds/sbi-large-cap-direct-plan-growth
- https://groww.in/mutual-funds/sbi-mid-cap-direct-plan-growth

### HSBC Mutual Fund

- Overview: https://groww.in/mutual-funds/amc/hsbc-mutual-funds
- https://groww.in/mutual-funds/hsbc-midcap-fund-direct-growth
- https://groww.in/mutual-funds/hsbc-small-cap-fund-direct-growth
- https://groww.in/mutual-funds/hsbc-india-opportunities-fund-direct-growth

### Allowed source types

- Groww public scheme and AMC pages listed above.
- Official AMC, SEBI, or AMFI pages used as the citation for a fact or for a refusal (for example, an educational page on statements or risk).

### Disallowed sources

- Groww app back-end, private APIs, or screenshots of internal tools.
- Third-party blogs and unofficial articles.

## 7. User experience

### Tiny UI

- A welcome line.
- Three example questions a user can ask.
- A persistent note: **“Facts-only. No investment advice.”**
- A question input and an answer area.
- Every answer shows one citation link and the line “Last updated from sources: \<date\>”.

### Example questions (UI)

The three examples should be factual and drawn from the allowed question types, for example:

1. What is the expense ratio of HDFC Equity Fund Direct Growth?
2. What is the exit load of SBI Large Cap Direct Plan Growth?
3. How do I download a capital-gains statement?

### Answer rules

| Rule | Requirement |
| --- | --- |
| Length | At most 3 sentences. |
| Citation | Exactly one clear source link in every answer, including refusals. |
| Freshness | End with “Last updated from sources: \<date\>”. The date is the date the corpus was last loaded or refreshed. |
| Tone | Neutral and factual. No recommendations. |
| Missing fact | If the corpus does not contain the fact, say so and still cite the most relevant official page. Do not invent a number. |

### Question handling

The assistant must identify the exact fact asked and choose **answer** or **refuse**.

**Answer** when the question asks for a fact that can be read from the corpus:

- Expense ratio
- Exit load
- Minimum SIP
- Lock-in (including ELSS)
- Riskometer
- Benchmark
- How to download statements (including capital-gains statements)
- Other scheme facts present on the official pages (for example, minimum lump sum, fund category), stated only as written on the source page

**Refuse** when the question asks for an opinion, a portfolio decision, or a performance claim:

- “Should I buy or sell?”
- “Which fund is better?”
- “What returns will I get?”
- Comparisons of past or expected performance

Refusal copy is polite, states that the assistant gives facts only and no investment advice, and includes one relevant educational link (AMC, SEBI, or AMFI). Do not answer the opinion and then add a disclaimer. The refusal is the whole answer.

**Performance questions:** Do not compute or compare returns. Point the user to the official factsheet and cite that page.

**PII:** If the user submits PAN, Aadhaar, account numbers, OTPs, email addresses, or phone numbers, do not echo them back, do not store them, and ask the user to resend the question without personal information.

## 8. RAG pipeline

Implement the pipeline in phases. Each phase writes its output to disk (or an equivalent inspectable store) so a demo can open the artifact and show what that stage produced.

Configuration for models and the vector database lives in a config file (and secrets in `.env`). Changing the embedding model, vector database, or LLM model does not require editing pipeline code.

### Phase 1 — Data loading

- Fetch only the URLs in the source list.
- Store the raw document for each URL: URL, fetched text, HTTP status, and fetch timestamp.
- Skip pages that fail to load; record the failure in the load log. Do not substitute a blog or unofficial mirror.

### Phase 2 — Data chunking

- Chunk loaded documents with a strategy chosen for this corpus (scheme fact pages: short labeled fields such as expense ratio and exit load, plus longer prose for process answers such as statement downloads).
- Prefer structure-aware chunks that keep a fact label and its value together, so a retrieval hit contains the number and the scheme name.
- Persist each chunk with a stable id, source URL, scheme or page title, and the chunk text.

### Phase 3 — Data embedding

- Embed chunks with `sentence-transformers/all-MiniLM-L6-v2`.
- The model id is read from config so it can be changed.
- Persist embeddings keyed by chunk id (stored inside the vector database, with a manifest of chunk ids embedded).

### Phase 4 — Vector database

- Store embeddings in **ChromaDB**.
- The vector database implementation and persistence path are set in config.
- Metadata on each record includes at least: chunk id, source URL, scheme or page title, and AMC when known. The citation link is taken from this metadata.

### Phase 5 — Retrieval

- Embed the user query with the **same** embedding model used at ingestion.
- Query the **same** vector database used at ingestion.
- Return the top matching chunks and their source URLs.
- Persist the retrieval trace for the query: query text, retrieved chunk ids, scores, and source URLs.

### Phase 6 — Answer generation

- LLM provider: **Groq**.
- API key: environment variable (`.env`), never committed.
- Model id: read from `.env` (problem statement names `qwen/qwen3.8-27b`; treat the `.env` value as the source of truth).
- Prompt the model to:
  - Answer only from retrieved chunks.
  - Identify the exact fact asked.
  - Stay within 3 sentences.
  - Emit exactly one citation URL from the retrieved metadata.
  - Refuse advice, portfolio, and performance questions as specified in section 7.
  - Add “Last updated from sources: \<date\>”.
- Persist the prompt inputs (retrieved context actually sent) and the model output for the demo trace.

### Config and secrets

| Setting | Where | Default |
| --- | --- | --- |
| Embedding model | Config file | `sentence-transformers/all-MiniLM-L6-v2` |
| Vector database | Config file | ChromaDB, with a local persistence path |
| LLM provider | Config file | Groq |
| LLM model id | `.env` | Value supplied in `.env` |
| Groq API key | `.env` | Required to generate answers |
| Corpus source list | Config or source-list file | URLs in section 6 |
| Last-updated date | Written by the loader | Date of the latest successful load |

`.env` is not committed. Provide `.env.example` with the variable names and no secrets.

## 9. Functional requirements

1. **FR-1** The system loads only URLs from the approved source list.
2. **FR-2** Chunks, embeddings, and retrieval traces are stored and can be shown during a demo.
3. **FR-3** A factual in-scope question returns the fact, one citation link, and the last-updated line, in at most 3 sentences.
4. **FR-4** An opinion or portfolio question returns only the refusal, one educational link, and the last-updated line.
5. **FR-5** A returns or performance question does not state or calculate a return. It points to the official factsheet.
6. **FR-6** The UI shows a welcome line, three example questions, and “Facts-only. No investment advice.”
7. **FR-7** The assistant does not accept or store PAN, Aadhaar, account numbers, OTPs, emails, or phone numbers.
8. **FR-8** Embedding model, vector database, and LLM model are configurable as specified in section 8.
9. **FR-9** If retrieval does not support a numeric fact, the assistant does not invent one.

## 10. Deliverables

| Deliverable | Requirement |
| --- | --- |
| Working prototype | Hosted app or notebook link. If hosting is not possible, a demo video of at most 3 minutes. |
| Source list | CSV or Markdown of the 15–25 URLs used. |
| README | Setup steps, scope (AMCs and schemes), and known limits. |
| Sample Q&A | 5–10 queries with the assistant’s answers and links. |
| Disclaimer snippet | The facts-only, no-advice text used in the UI. |

Suggested disclaimer (UI):

> Facts-only. No investment advice. Answers are short extracts from official public pages and include one source link. This assistant does not recommend buying, selling, or holding any scheme.

## 11. What the prototype is meant to demonstrate

- **W1 — Thinking like a model:** Identify the exact fact asked, then answer or refuse.
- **W2 — LLMs and prompting:** Instruction style, concise phrasing, polite safe refusals, and citation wording.
- **W3 — RAG only:** Small-corpus retrieval with accurate citations from AMC, SEBI, or AMFI pages. No tool-use agent beyond this pipeline.

## 12. Acceptance criteria

- Asking for expense ratio, exit load, minimum SIP, lock-in, riskometer, or benchmark of an in-scope scheme returns that fact and one link to a page in the source list.
- Asking how to download a capital-gains statement returns the documented steps (or where to do it) and one official link.
- “Should I buy this fund?” (and similar) returns the refusal and an educational link, with no recommendation.
- “Which of these has better returns?” returns no computed or compared return, and cites a factsheet or other official page.
- Answers are at most 3 sentences and include “Last updated from sources:”.
- A reviewer can open stored artifacts for load, chunks, embeddings/vector store, retrieval, and the generated answer for a sample question.
- The source list contains 15–25 public URLs and no third-party blogs.
- README setup matches the config and `.env` variables the app actually reads.

## 13. Known limits (to document in the README)

- Coverage is three AMCs and the schemes listed in section 6, plus any official pages added to reach a useful citation set within the 15–25 URL cap.
- Facts can be stale relative to the AMC until the corpus is reloaded. The last-updated line is the load date, not a live NAV timestamp.
- The assistant quotes retrieved text. It does not independently verify a figure against a second source.
- No performance analytics and no personalized advice.

## 14. Success check for a demo

1. Show the source list and one raw loaded page.
2. Show chunks for a scheme page, including a fact field kept intact (for example, expense ratio).
3. Ask an example factual question and show the retrieval trace plus the answer with one link.
4. Ask “Should I buy this?” and show the refusal.
5. Point at config where the embedding model, ChromaDB path, and LLM model id are set.
