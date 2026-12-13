# Operating Folio

[Back to Folio](../README.md) · [Health and capacity](#health-and-capacity) · [Logs](#investigate-a-request) · [OpenTelemetry](#optional-opentelemetry-logs-and-traces) · [Checks](#check-the-project)

## Docker Compose

The [Compose file](../compose.yaml) starts Nginx after the API passes readiness. Nginx serves the compiled React app and proxies API requests. Only port 3000 on the local machine is published. Use `SITE_PORT=3001 docker compose up --build` to change it. Both containers run as non-root users. Only the API receives `api/.env`, at runtime.

Press `Ctrl+C` to stop, or run `docker compose down`. After editing `api/.env`, run `docker compose up -d` to recreate the API with the new settings. The FastEmbed download stays in a named volume. Disk mode uses the same `api/data` directory as native development. Run only one API against that directory at a time. On Linux, if the directory owner differs from UID 1000, build with `APP_UID=$(id -u) docker compose up --build` as its non-root owner.

In Docker, Nginx asks the browser to revalidate the HTML and caches Vite's versioned assets for a year. The app's content security policy allows resources from its own origin. FastAPI serves its interactive docs separately.

## Health and capacity

| Endpoint | What it checks |
| --- | --- |
| [`GET /health/live`](http://localhost:3000/health/live) | The API can respond independently of model providers and storage. |
| [`GET /health/ready`](http://localhost:3000/health/ready) | The model configuration and required key are present. Disk mode checks directory access. External mode queries Qdrant with a two-second timeout. |

Use **one API worker** for document sessions. It holds up to 32 documents and accepts four concurrent POST requests, with up to three parallel generations per batch. A fifth simultaneous POST returns `429` with `Retry-After`. Concurrent writes to the same document return `409`. This keeps slow model requests out of the session registry lock.

Readiness returns `503` on failure. It doesn't call a model, validate provider credit or download FastEmbed. If Compose reports an unhealthy API, check `docker compose logs api` and the settings in `api/.env`.

## Investigate a request

Every API response carries an `X-Request-ID`. The site shows it on API errors. Folio uses [structlog](https://www.structlog.org/) to write one JSON summary per request to stdout, except for successful health checks. Look for the matching `request_id` in the API terminal or use the following commands.

```sh
docker compose logs -f api
docker compose logs --no-log-prefix api | grep -F 'paste-request-id-here'
```

At the default `LOG_LEVEL=INFO`, the `http_request` summary includes HTTP status, duration, stage timings and counts by outcome. For two-file requests, compare `cache_hits` with `chunk_count` to check how many passages skipped embedding. Folio also logs when it starts loading the local model. The `answers_failed` and `answers_unverified` warnings list affected question numbers (starting at 1), even when the batch returns HTTP 200.

To investigate a slow batch, set `LOG_LEVEL=DEBUG` in `api/.env` and restart the API. Follow the same `request_id` through ingestion, retrieval, search and generation. For example, if the last event is `passage_index_checked`, `missing_count` tells you how many passages need embeddings before search can start. Folio's logs exclude filenames, uploaded text, questions, prompts, answers, credentials and raw exception messages.

## Restarts and deployment

For a rollout, check readiness on the replacement, route new requests to it, then signal the old process to stop. Uvicorn allows 60 seconds for active requests to finish. Compose stops Nginx gracefully before the API and gives each container 70 seconds before forcing termination. Long batches can exceed the deadline. A single Compose instance will have downtime during replacement.

Anonymous sessions associate a document with one browser. Public deployment would also need authenticated ownership checks, per-user quotas, proxy request limits and isolated PDF processing. Multiple API workers would need shared session and passage storage. A crash can leave orphaned vectors in persistent Qdrant, so a durable deployment should track expiry outside the worker and reconcile abandoned points. The two-file cache has no automatic expiration.

## Optional OpenTelemetry logs and traces

Set `OTEL_EXPORTER_OTLP_ENDPOINT` in `api/.env` and restart the API. This is the only required setting for an existing [OTLP/HTTP receiver](https://opentelemetry.io/docs/specs/otel/protocol/exporter/). For example, use `OTEL_EXPORTER_OTLP_ENDPOINT=http://localhost:4318` when both processes run on your machine. In Docker, use an address reachable from the API container.

Folio sends Protobuf batches to `/v1/logs` and `/v1/traces` under that base URL. The service name defaults to `folio-api` and can be changed with `OTEL_SERVICE_NAME`. Leave the endpoint blank for console logs only.

To check delivery without a model call, request `GET /api/embedding-options` and look up the response's `X-Request-ID` as `request_id` in your receiver. For `POST /api/answers`, expand the FastAPI endpoint span to see each timed RAG operation. For example, each `rag.search` span represents one query, while the request log totals the search time across questions.

Health probes are excluded from tracing. HTTP spans retain the route template and redact raw paths and queries. Failed stages report the exception type without its message or stack trace. Folio uses its own structured logs and disables FastAPI's extra log and metric exporters.

## Check the project

After [native setup](../README.md#native-development), install the headless Chromium build for the site tests. Repeat this step when updating Playwright.

```sh
(cd site && npx playwright install --only-shell chromium)
```

Run `make check` and `make audit` inside either `api/` or `site/`. Neither command requires an API key or a running server. To check both projects from the repository root, use Make's `-C` option.

```sh
make -C api check
make -C site check
make -C api audit
make -C site audit
```

- In [api/](../api/Makefile), `make check` checks the locked Python environment, runs Ruff for linting and formatting, type-checks the app, tests and evaluation script with strict Pyright, then runs pytest with warnings treated as errors. The first run of `npx` may download the pinned Pyright version. In VS Code, select `api/.venv/bin/python` as the interpreter for Pylance.
- In [site/](../site/Makefile), `make check` verifies packages, runs Biome lint and formatting checks, type-checks the app and tests, then builds with Vite. [Two Playwright smoke tests](../site/tests/session.spec.ts) exercise retry and export on desktop and session expiry on mobile. They serve the build on `127.0.0.1:4173` and intercept API calls. Use `npm run format` for automatic fixes.
- `make audit` queries vulnerability databases with `uv audit` in the API or `npm audit` in the site. These scans require network access.

The smoke tests use local doubles for model calls. They exercise uploads, parsing, retrieval in memory and on disk, cookie isolation, follow-ups, retries without retrieval, citation checks, provider failures, request logging and health checks.

[GitHub Actions](../.github/workflows/ci.yml) runs these checks and audits on pull requests, pushes to `main` and manual runs. A third job builds both images and checks the proxied API with a placeholder key. No provider credentials, image publishing or deployment are needed.

For a manual quality check, compare both example formats. Look for the missing notification deadline, AWS as the sole host despite the Azure and Google Cloud connectors, and no claim about APM, EUM or DEM.
