# Model and storage configuration

[Back to Folio](../README.md) · [Answer models](#choose-an-answer-model) · [Embeddings](#how-embeddings-are-selected) · [Retrieval](#choose-a-retrieval-mode) · [Qdrant](#choose-qdrant-storage)

Start with [`api/.env.example`](../api/.env.example). Edit `api/.env` on the server and restart FastAPI after changing it. With Docker, run `docker compose up -d` from the repository root. For native development, stop the API with `Ctrl+C` and run `make run` in `api/`.

## Choose an answer model

Use the provider's exact model ID in `LLM_MODEL` and its key in `LLM_API_KEY`. Claude and compatible providers use [local embeddings](#how-embeddings-are-selected) by default.

### OpenAI (default)

One [OpenAI key](https://platform.openai.com/api-keys) covers embeddings and [GPT answers](https://developers.openai.com/api/docs/models/gpt-6-luna). If you set a separate `OPENAI_API_KEY`, Folio uses it for embeddings.

```dotenv
LLM_MODEL=gpt-6-luna
LLM_API_KEY=your-openai-key
LLM_BASE_URL=
```

### Claude

Use your [Anthropic key](https://console.anthropic.com/settings/keys) for [Claude](https://platform.claude.com/docs/en/models/overview). Leave `OPENAI_API_KEY` blank to compute embeddings locally.

```dotenv
LLM_MODEL=claude-haiku-5-5
LLM_API_KEY=your-anthropic-key
LLM_BASE_URL=
OPENAI_API_KEY=
```

### Groq or another OpenAI-compatible provider

Use the provider's API root, key and full model ID. In this [Groq example](https://console.groq.com/docs/openai), `openai/` is part of [the model ID](https://console.groq.com/docs/model/openai/gpt-oss-20b). The [Groq key](https://console.groq.com/keys) goes in `LLM_API_KEY`.

```dotenv
LLM_MODEL=openai/gpt-oss-20b
LLM_API_KEY=your-groq-key
LLM_BASE_URL=https://api.groq.com/openai/v1
OPENAI_API_KEY=
```

**A nonempty `LLM_BASE_URL` always takes priority.** Clear it to switch back to OpenAI or Claude. Compatible endpoints must support Chat Completions with `max_completion_tokens` and [strict JSON Schema responses](https://console.groq.com/docs/structured-outputs).

With the URL blank, Folio routes `claude-` models to Anthropic and `gpt-`, `o1`, `o3` and `o4` families to OpenAI. It rejects unrecognized families before sending text. Existing OpenAI setups using `OPENAI_MODEL` and `OPENAI_API_KEY` still work when the corresponding `LLM_` settings are omitted.

## How embeddings are selected

**Use OpenAI embeddings** controls how Folio converts both the document and the questions into vectors. Turn it off to try [FastEmbed](https://github.com/qdrant/fastembed) on the API server without changing the answer model or restarting the server. The site sends the selection when it uploads the document. It remains fixed for the session so questions use the same embedding space as the passages. Choose **End session** to switch.

| Answer provider | OpenAI key available | Switch on page load |
| --- | --- | --- |
| Direct OpenAI | `OPENAI_API_KEY` or the shared `LLM_API_KEY` | On, editable |
| Claude or a custom endpoint | Separate `OPENAI_API_KEY` | On, locked |
| Any provider | None | Off, locked |

OpenAI embeddings use `text-embedding-3-small`. If both keys are set, `OPENAI_API_KEY` takes priority for embeddings. The answer model still needs its own valid credentials.

The first local request downloads about 65 MB for [BGE small English](https://huggingface.co/BAAI/bge-small-en-v1.5). FastEmbed caches the model on disk and Folio reuses it in memory. Large reports can take tens of seconds to index. To use hosted embeddings instead, set `OPENAI_API_KEY` and restart FastAPI. A rejected key or a provider outage returns an error without switching providers.

Only upload documents you are authorized to share with the configured providers. Hosted embeddings send extracted text and questions to OpenAI. The chat provider receives the question and retrieved passages even when embeddings run locally. With conversation history enabled, a separate call can send up to five recent exchanges to clarify the question. Folio sets `store=false` on direct OpenAI Responses requests.

## Choose a retrieval mode

Set `RETRIEVAL_MODE` to one of the values below. Both [ranking strategies](../api/app/rag/ranking.py) use one embedding per question and send up to four passages to the answer model.

- **`mmr` (default)** uses maximal marginal relevance to pick from 12 semantic matches. It favors relevant passages that add information to the ones already selected.
- **`hybrid`** combines 12 semantic matches with up to 12 keyword matches from BM25. [Reciprocal rank fusion](https://qdrant.tech/documentation/search/hybrid-queries/) gives more weight to high ranks and to passages that appear on both lists. This adds no LLM calls.

Hybrid mode downloads FastEmbed's English BM25 resources on first use. Each upload gets a small in-memory Qdrant keyword index, so other uploads cannot affect term frequencies. Sessions reuse it for follow-ups and release it on close. Only dense vectors use the configured persistent store.

### Reproduce the retrieval evaluation

Follow the [benchmark instructions](../README.md#evaluate-retrieval) with an authorized copy of the OneTrust report. You can omit `REPORT` if the PDF is in `api/data/` under its original filename. The script always compares all four methods with local embeddings and in-memory Qdrant, independently of the API settings.

The [evaluation script](../api/evaluate.py) pairs the [five questions](../examples/questions.json) with its evidence labels in file order. Keep that order when reproducing the results. A match requires the expected phrase on a labeled page after whitespace normalization. Repeated mentions count once. A differently worded passage can be useful even if it earns no credit.

The output shows the retrieved pages, each fact's rank (`None` for a miss) and median search time over five warm runs per question. Timing excludes indexing, dense embedding and generation.

## Choose Qdrant storage

Storage settings work independently of the embedding switch. Leave unused settings blank.

| Mode | Setting | Behavior |
| --- | --- | --- |
| In memory (default) | None | One index per document session or one-shot request. |
| Local disk | `QDRANT_PATH=./data/qdrant` | Retains vectors under `api/data/qdrant` with `make run`. Use one API process. Access to the directory is serialized. |
| External server | `QDRANT_URL=http://localhost:6333` | Uses a separate Qdrant server. Conversation state still lives in one API worker. For Qdrant Cloud, use the cluster's HTTPS endpoint and set `QDRANT_API_KEY`. |

To try external mode locally, start a separate [Qdrant server](https://qdrant.tech/documentation/quickstart/) with Docker. The named volume keeps the index across restarts.

```sh
docker run --rm -p 127.0.0.1:6333:6333 -v folio-qdrant:/qdrant/storage qdrant/qdrant:v1.15.5
```

Setting both `QDRANT_PATH` and `QDRANT_URL`, supplying a key without a URL or losing access to storage returns `503`. External mode requires [Qdrant 1.15 or newer for maximal marginal relevance](https://qdrant.tech/blog/qdrant-1.15.x/) and permission to create collections and read, write and delete points.

The localhost example assumes a native API. Inside Compose, use a Qdrant address reachable from the API container. A server bound to the host's loopback interface is only reachable on the host.

Treat vectors as sensitive. The two-file API caches matching vectors on disk or external Qdrant until you remove them. Document sessions use private point IDs, even for identical uploads. Ending a session deletes only its points. Qdrant receives vectors and IDs. Extracted text and citation locations stay in the API process.
