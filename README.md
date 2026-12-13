# Folio · Document Q&A

Folio uses a language model to answer questions about a PDF or JSON document. Submit a batch of questions through the API or ask follow-ups in the web app. Folio cites supporting passages by page or record and flags gaps in the evidence.

[Run locally](#run-locally) · [Two-file API](#two-file-api) · [Design decisions](#design-decisions) · [Retrieval evaluation](#evaluate-retrieval) · [Checks](#check-the-project)

**Demo (1:09)** · Watch Folio answer five questions, check a citation, and handle a follow-up. Unmute for narration or follow the captions.

https://github.com/user-attachments/assets/d1e3f11f-3d0e-4caa-9cdd-20c269a08696

*The demo uses real model responses. Screenshots use simulated answers · [Desktop results](docs/answers.png) · [Mobile upload](docs/mobile.png) · [Mobile follow-up](docs/follow-up.png)*

## Try the example

[Start Folio](#run-locally) and open [the app](http://localhost:3000). Select **Load example**, then **Generate answers**. This pairs the [five challenge questions](examples/questions.json) with a [fictional security policy](examples/security.pdf).

## Run locally

From the repository root, create a configuration file without overwriting an existing one.

```sh
test -f api/.env || cp api/.env.example api/.env
```

Set `LLM_API_KEY` in `api/.env` to an [OpenAI API key](https://platform.openai.com/api-keys) with credit. The default model is `gpt-6-luna`. You can also [configure Claude, Groq or another compatible endpoint](docs/configuration.md#choose-an-answer-model). Keep keys on the server.

**Before uploading a document**, check which providers will receive its contents. OpenAI embeddings send the extracted text and questions to OpenAI. Local embeddings keep that step on the API server. The answer provider still receives the question and up to four passages. Follow-ups can also send up to five recent exchanges.

### Docker quick start

Start both services with Docker and Compose v2 or newer.

```sh
docker compose up --build
```

Open [Folio](http://localhost:3000) and [try the example](#try-the-example). Press `Ctrl+C` to stop. [Docker settings and troubleshooting](docs/operations.md#docker-compose) cover port changes, volumes and health checks.

### Native development

Install [uv](https://docs.astral.sh/uv/getting-started/installation/) and [Node.js 24](https://nodejs.org/) with npm. The API pins Python 3.12. Run these commands in separate terminals from the repository root.

```sh
# Terminal 1 · FastAPI on port 8000
cd api
uv sync --locked
make run
```

```sh
# Terminal 2 · Vite on port 3000
cd site
npm ci
npm run dev
```

Open [Folio](http://localhost:3000). Restart the API after editing `api/.env`.

## Two-file API

`POST /api/answers` accepts a JSON file containing 1–25 questions and a text-based PDF or JSON document. Try the bundled files from the repository root.

```sh
curl --fail-with-body http://localhost:3000/api/answers \
  -F 'questions=@examples/questions.json' \
  -F 'document=@examples/security.pdf'
```

Each result includes `question`, `answer`, `status` and `sources`. The endpoint handles each upload independently. The site uses [document sessions](docs/api.md#document-sessions) to reuse the index for follow-ups and retries.

[Example response and status codes](docs/api.md#two-file-endpoint) · [Interactive API docs](http://localhost:3000/docs)

## Design decisions

Folio uses retrieval-augmented generation (RAG). [LangChain splits the document](api/app/rag/documents.py) into passages within each PDF page or JSON record. [Qdrant](api/app/rag/retrieval.py) retrieves up to four passages per question. The language model uses those passages to draft a structured answer.

- **Make answers reviewable.** The model cites passage IDs and quotes. [Folio checks each quote](api/app/rag/generation.py) against the extracted text and supplies the location. Invalid citations cause Folio to withhold the draft. A reviewer still needs to judge whether the text supports the claim.
- **Isolate each upload.** Searches use only IDs from the current document. A document-scoped cookie protects the conversation. Follow-ups use recent exchanges to resolve references, then search the document again for evidence.
- **Keep successful work.** If one of five answers times out, the other four remain available. **Retry** reuses the saved passages for that question, skipping parsing, embedding and search.
- **Why Qdrant?** The demo and CI tests run real vector searches in memory without a separate database server. The same Python client can [persist vectors on disk or connect to a server](docs/configuration.md#choose-qdrant-storage). Qdrant also supports document filters, [diversity ranking and hybrid search](docs/configuration.md#choose-a-retrieval-mode). If Folio already used PostgreSQL, [pgvector](https://github.com/pgvector/pgvector) could keep both workloads in one database.
- **Keep provider choices independent.** The [answer model](api/app/providers/chat.py) and [embedding model](api/app/providers/embeddings.py) are configured separately. With Claude or a compatible endpoint, FastEmbed runs locally by default.

The [React and TypeScript site](site/src/App.tsx) manages the conversation through a [session hook](site/src/useDocumentSession.ts). [FastAPI routes](api/app/routes.py) handle HTTP and delegate to the [Python Q&A pipeline](api/app/rag/pipeline.py).

## Evaluate retrieval

**Can the search step find the evidence an answer needs?** The [benchmark](api/evaluate.py) compares four search methods on 154 passages from [OneTrust’s 2025 SOC 2 report](https://www.onetrust.com/content/dam/onetrust/brand/content/asset/certifications/ot-onetrust-certification-automation-2025-soc2-type-2-report.pdf). Its cover restricts redistribution, so the repository includes the questions and evidence labels but omits the report. Supply your own authorized copy.

```sh
make -C api evaluate REPORT="$HOME/Downloads/ot-onetrust-certification-automation-2025-soc2-type-2-report.pdf"
```

Run this from the repository root with uv and Make installed. Substitute your local PDF path. The [benchmark runs locally](docs/configuration.md#reproduce-the-retrieval-evaluation) with FastEmbed and in-memory Qdrant. It downloads model files on first use and needs no API key, running service or LLM call.

| Search method | Evidence found (Recall@4) | First match (MRR@4) |
| --- | ---: | ---: |
| Cosine similarity | 33.3% | 0.750 |
| Maximal marginal relevance (default) | 33.3% | 0.750 |
| BM25 keyword search | 70.8% | 0.521 |
| Hybrid search | 45.8% | 0.750 |

**How to read the scores.** The [manual answer key](api/evaluate.py) identifies eight pieces of evidence by page and phrase. Recall measures the fraction found in the first four passages, averaged across questions. Mean reciprocal rank (MRR) rewards finding the first matching passage early. A first-place match earns 1, second place earns ½, and a miss earns 0. Neither metric grades the generated answers.

**Why keep the default?** Maximal marginal relevance favors relevant passages that add new information. Hybrid search found additional evidence about backup replication. BM25 found the most evidence overall, but its first match typically appeared later. The report gave no explicit confirmation of the monitoring practices in question five, leaving just four scored questions. That sample is too small to justify changing the default, so [hybrid search is optional](docs/configuration.md#choose-a-retrieval-mode).

## Check the project

After native setup, run the checks from the repository root. Tests use simulated model calls.

```sh
(cd site && npx playwright install --only-shell chromium)
make -C api check
make -C site check
```

**Deployment limit.** Sessions live in one API worker, expire after 30 minutes of inactivity and end on restart, even with external Qdrant. Export results before refreshing the page. The [operations guide](docs/operations.md) covers health checks, request tracing, CI and what would need to change for a multi-worker deployment.

[API reference](docs/api.md) · [Model and storage configuration](docs/configuration.md) · [Checks and dependency audits](docs/operations.md#check-the-project)
