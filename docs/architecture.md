# Architecture

## Mutual Fund FAQ Assistant

**Status:** Draft  
**Source:** `docs/PRD.md`  
**Style:** Small local RAG prototype. Two paths share one corpus: an offline ingestion pipeline and an online question path. Every stage writes an artifact a demo can open.

---

## 1. System context

The assistant answers factual questions about a fixed set of HDFC, SBI, and HSBC mutual fund schemes. It reads only public pages on an approved source list (15–25 URLs), retrieves matching passages from a local vector index, and asks Groq to phrase an answer of at most three sentences with one citation link.

It does not call the Groww app back-end, does not browse the web at question time, and does not give investment advice.

```mermaid
flowchart LR
  subgraph sources [Public sources]
    Pages[AMC, scheme, SEBI, and AMFI pages]
  end

  subgraph app [Local prototype]
    UI[Tiny web UI]
    Ingest[Ingestion pipeline]
    Ask[Question path]
    Store[(Artifact store and ChromaDB)]
  end

  Groq[Groq API]

  Pages -->|fetch during ingest only| Ingest
  Ingest --> Store
  UI --> Ask
  Ask --> Store
  Ask -->|prompt plus retrieved chunks| Groq
  Groq -->|answer text| Ask
  Ask --> UI
```

## 2. Design choices

| Decision | Choice | Why |
| --- | --- | --- |
| Language | Python | Native libraries for `sentence-transformers`, ChromaDB, and the Groq client. |
| UI | One web page (local Streamlit demo + Vercel-served web UI) | Welcome line, three example questions, disclaimer, input, and answer. Enough for the prototype and a short demo. |
| UI design source of truth | `UI.zip` / `docs/ui_reference/mutual_fund_faq_assistant.html` (implemented as `src/ui/web.html`) + Stitch project https://stitch.google.com/projects/5331069858171739031 + Groww-only palette | Keeps the UI professional and consistent with Groww branding (primary `#00D09C`, hover `#00B386`, tint `#E5FAF5`, text `#44475B`/`#7C7E8C`, bg `#FFFFFF`/`#F6F7F9`, border `#EBEDF0`). |
| Ingestion | Offline command, rerun when sources change | Question time never fetches pages, so citations stay inside the approved list. |
| Embeddings | `sentence-transformers/all-MiniLM-L6-v2` | Required model. Same id is used for chunks and for the query. |
| Vector store | ChromaDB on a local path | Required store. Persistence path comes from config. |
| Generator | Groq chat completion | API key and model id come from `.env`. |
| Retrieval | Single nearest-neighbor query over one collection (local) / lexical over prebuilt `chunks.jsonl` (Vercel runtime) | Small corpus. No agent, no query-time web search. Vercel path avoids heavy embedding deps while keeping the same cited/guarded answer contract. |
| Chunking | Structure-aware, two shapes | Scheme fact labels stay paired with their values. Longer how-to prose is split by section. |

Config changes select the embedding model, the vector database path, and the LLM. Pipeline code reads those settings. It does not hard-code them.

## 3. Components

```mermaid
flowchart TB
  subgraph ui [UI]
    Page[Welcome, examples, disclaimer, question, answer]
  end

  subgraph query [Question path]
    Guard[PII gate]
    Retrieve[Retriever]
    Generate[Answer generator]
  end

  subgraph ingest [Ingestion path]
    Load[Loader]
    Chunk[Chunker]
    Embed[Embedder]
    Index[Indexer]
  end

  subgraph shared [Shared]
    Config[config.yaml]
    Env[".env"]
    Embedder[Embedding model]
  end

  subgraph disk [data/]
    Raw[raw documents]
    Chunks[chunks.jsonl]
    Chroma[(ChromaDB)]
    Traces[query traces]
    Meta[corpus_meta.json]
  end

  Config --> Load
  Config --> Embedder
  Env --> Generate
  Load --> Raw
  Raw --> Chunk --> Chunks
  Chunks --> Embed --> Index --> Chroma
  Page --> Guard --> Retrieve
  Embedder --> Retrieve
  Retrieve --> Chroma
  Retrieve --> Generate
  Generate --> Traces
  Meta --> Generate
  Generate --> Page
```

| Component | Responsibility |
| --- | --- |
| Loader | Fetch each URL in the source list. Write the raw document and a load log. Record the last successful load date. |
| Chunker | Turn raw text into passages that keep a fact label and its value together. Attach source URL, title, and AMC. |
| Embedder | Encode chunk text and, later, the user query with the configured sentence-transformer. |
| Indexer | Upsert chunk embeddings and metadata into ChromaDB. Write an embedding manifest. |
| PII gate | Block questions that contain personal identifiers before retrieval, the LLM call, or any trace write. |
| Retriever | Embed the question, query ChromaDB, return the top chunks and their source URLs. |
| Answer generator | Build the prompt from retrieved chunks only. Call Groq. Enforce one citation, the length cap, and the last-updated line. |
| UI | Collect the question and render the answer, the single link, and the disclaimer. Visual/layout source of truth: `UI.zip` / `docs/ui_reference/mutual_fund_faq_assistant.html` (deployed as `src/ui/web.html`), secondary Stitch ref https://stitch.google.com/projects/5331069858171739031 (Groww-only palette). |

## 4. Ingestion path

Run ingestion as a single command before anyone asks a question. Stages run in order. A later stage reads the previous stage’s files, so a demo can stop after any phase and show its output.

```mermaid
flowchart LR
  List[sources.csv] --> Load
  Load --> Raw[data/raw/*.json]
  Load --> Log[data/load_log.json]
  Load --> Meta[data/corpus_meta.json]
  Raw --> Chunk
  Chunk --> Chunks[data/chunks/chunks.jsonl]
  Chunks --> Embed
  Embed --> Manifest[data/embeddings/manifest.json]
  Embed --> Chroma[(data/chroma)]
```

### 4.1 Load

Input is the source list and nothing else. For each URL the loader stores:

- source URL
- page title
- fetched text
- HTTP status
- fetch timestamp

A failed fetch is recorded in `load_log.json` and skipped. The loader does not replace it with another site. `corpus_meta.json` stores `last_updated` as the date of the latest successful load. That date is the value printed in “Last updated from sources:”.

### 4.2 Chunk

Scheme pages on Groww are mostly labeled facts (expense ratio, exit load, minimum SIP, lock-in, riskometer, benchmark) plus some longer sections. One chunking strategy covers both shapes.

**Fact chunks.** One chunk per labeled field. The text includes the scheme name, the field label, and the value, so a hit contains the number and the scheme it belongs to. Example shape:

```text
Scheme: HDFC Equity Fund Direct Growth
AMC: HDFC Mutual Fund
Fact: Expense ratio
Value: <value as written on the page>
```

**Section chunks.** How-to and overview prose (statement downloads, AMC overview, SEBI or AMFI education pages) is split on headings. Target size is about 400–600 characters with a small overlap only when a section exceeds that size. Overlap is not applied to fact chunks. Splitting a fact row would separate the label from the value.

Each chunk record:

| Field | Use |
| --- | --- |
| `chunk_id` | Stable id, `{url_slug}-{index}` |
| `source_url` | Citation link |
| `title` | Scheme or page title |
| `amc` | HDFC, SBI, or HSBC when the page belongs to one |
| `kind` | `fact` or `section` |
| `text` | Text that is embedded and later shown to the model |

Output is `data/chunks/chunks.jsonl`, one JSON object per line.

### 4.3 Embed and index

The embedder reads the model id from config, encodes each chunk’s `text`, and upserts into one Chroma collection. Metadata stored with the vector: `chunk_id`, `source_url`, `title`, `amc`, `kind`. The citation URL is always `source_url` from this metadata. The model never invents a link.

`data/embeddings/manifest.json` lists each `chunk_id`, the model id, and the vector dimension so the demo can show what was embedded without dumping raw vectors into the UI.

Re-running ingestion replaces the collection contents for the current source list so removed URLs do not remain searchable.

## 5. Question path

```mermaid
sequenceDiagram
  actor User
  participant UI
  participant Gate as PII gate
  participant Retriever
  participant Chroma as ChromaDB
  participant Gen as Generator
  participant Groq

  User->>UI: Question
  UI->>Gate: Question text
  alt Contains PII
    Gate-->>UI: Ask to resend without personal information
  else Allowed
    Gate->>Retriever: Question
    Retriever->>Chroma: Query embedding, top k
    Chroma-->>Retriever: Chunks, scores, source URLs
    Retriever->>Gen: Question plus chunks
    Gen->>Groq: System prompt and context
    Groq-->>Gen: Draft answer
    Gen-->>UI: At most 3 sentences, one link, last-updated line
  end
```

1. The UI sends the question to the PII gate.
2. If the text contains PAN, Aadhaar, an account number, an OTP, an email address, or a phone number, the app returns a short request to resend the question without that information. It does not echo the identifier, embed the question, call Groq, or write a trace.
3. Otherwise the retriever embeds the question with the same model id used at ingestion and queries the same Chroma collection.
4. The generator receives only those chunks. It calls Groq and then checks the draft before display.
5. The app writes a query trace and returns the answer to the UI.

### 5.1 Retrieval

Top k defaults to 4 and is set in config. That is enough to cover one fact plus nearby fields on a short scheme page without flooding the prompt.

The retriever writes, as part of the trace:

- query text
- embedding model id
- retrieved `chunk_id`s, scores, and `source_url`s

### 5.2 Generation

The system prompt instructs the model to:

- Decide whether the user asked for a fact or for an opinion, a portfolio decision, or a performance claim.
- For a fact, answer only with values present in the retrieved chunks. If the number is not in the chunks, say it is not in the loaded pages and cite the closest official URL. Do not invent a figure.
- For buy, sell, hold, “which is better,” or any return comparison, refuse. The refusal is the entire answer: a polite facts-only statement plus one educational link from the retrieved chunks (or a configured official SEBI or AMFI URL if no chunk is relevant). Do not add a recommendation under the refusal.
- For performance questions, do not compute or compare returns. Point to the official factsheet URL present in the context.
- Use at most three sentences.
- Cite exactly one `source_url` from the supplied metadata.
- End with `Last updated from sources: {date}` using `corpus_meta.json`.

After the model returns, the generator checks the draft:

- If more than one URL appears, keep a single URL that is present in the retrieved metadata and drop the others.
- If the citation is not in the retrieved metadata or the configured educational allow-list, replace it with the top retrieved `source_url`.
- Append the last-updated line when the model omitted it.

The trace stores the context actually sent (chunk ids and text) and the final answer shown to the user. Traces are for the demo. They are local files, not a user database.

### 5.3 UI contract

The page always shows:

- a welcome line
- three example questions that fill the input when chosen
- the note “Facts-only. No investment advice.”
- the answer, one citation link, and the last-updated line

Example questions:

1. What is the expense ratio of HDFC Equity Fund Direct Growth?
2. What is the exit load of SBI Large Cap Direct Plan Growth?
3. How do I download a capital-gains statement?

## 6. Configuration

`config.yaml` holds non-secret settings. `.env` holds secrets and the LLM model id. `.env` is not committed. `.env.example` lists the variable names only.

| Setting | File | Default |
| --- | --- | --- |
| Embedding model id | `config.yaml` | `sentence-transformers/all-MiniLM-L6-v2` |
| Chroma persist path | `config.yaml` | `data/chroma` |
| Chroma collection name | `config.yaml` | `mf_faq` |
| Top k | `config.yaml` | `4` |
| Source list path | `config.yaml` | `data/sources.csv` |
| LLM provider | `config.yaml` | `groq` |
| LLM model id | `.env` `GROQ_MODEL` | Value in `.env` |
| API key | `.env` `GROQ_API_KEY` | Required for answers |

Ingestion and the question path both read this config, so the query embedding model cannot drift from the index model unless someone changes config and forgets to re-index. The README must say that a model change requires a fresh ingestion run.

## 7. Repository layout

```text
config.yaml
.env.example
README.md
data/
  sources.csv
  corpus_meta.json
  load_log.json
  raw/
  chunks/chunks.jsonl
  embeddings/manifest.json
  chroma/
  traces/
src/
  ingest/
    load.py
    chunk.py
    embed.py
  ask/
    guard.py
    retrieve.py
    generate.py
  ui/
    app.py
docs/
  ProblemStatement.txt
  PRD.md
  architecture.md
```

`data/raw`, `data/chroma`, and `data/traces` are generated. They stay out of git. `data/sources.csv` is a deliverable and is committed. It lists every URL the loader is allowed to fetch, within the 15–25 cap, including any official factsheet or SEBI or AMFI page added for citations.

## 8. Trust boundaries

| Boundary | Rule |
| --- | --- |
| Source list | The loader fetches only rows in `sources.csv`. No other host is contacted during ingestion. |
| Question time | No page fetches and no web search. Answers come from Chroma plus one Groq call. |
| Citation | The link shown to the user is a `source_url` stored at index time, or a pre-approved educational URL for a refusal. |
| PII | Personal identifiers are not stored, not sent to Groq, and not written into traces. |
| Secrets | `GROQ_API_KEY` lives only in `.env`. |
| Advice | The prompt and the post-check refuse portfolio and performance questions. The app does not calculate returns. |

## 9. What a demo opens

| Step | Artifact |
| --- | --- |
| Source list and one raw page | `data/sources.csv`, one file in `data/raw/` |
| Chunks with a fact kept intact | `data/chunks/chunks.jsonl` |
| Embeddings | `data/embeddings/manifest.json` and the Chroma path in `config.yaml` |
| A factual answer | `data/traces/<id>.json` (retrieval plus final answer) and the UI |
| A refusal | A second trace for “Should I buy this?” |
| Config | `config.yaml` and `.env.example` |

## 10. Failure behavior

| Condition | Behavior |
| --- | --- |
| A source URL fails to load | Log it, skip it, continue. Do not invent a substitute page. |
| Chroma has no index yet | UI asks the operator to run ingestion. |
| Retrieval scores are weak and the fact is absent from the chunks | Say the fact is not in the loaded pages and cite the closest official URL. |
| Groq is unreachable or the API key is missing | Return a short error. Do not fall back to an uncited answer. |
| Question contains PII | Ask for a resend. Write nothing to `data/traces`. |
