# Folio API

[Back to Folio](../README.md) · [Two-file endpoint](#two-file-endpoint) · [Answer status](#answer-status) · [Document sessions](#document-sessions)

Use `POST /api/answers` to process a document and a question file in one request. For follow-ups or individual retries, [open a document session](#document-sessions). The examples below use the site proxy at `http://localhost:3000`. When running FastAPI directly, port 8000 also works.

[Interactive docs](http://localhost:3000/docs) list the API and health endpoints. `GET /api/embedding-options` returns the default selection (`use_openai`) and whether the client may change it (`can_toggle`). Both are booleans.

## Two-file endpoint

Run this multipart request to `POST /api/answers` from the repository root.

```sh
curl --fail-with-body -i http://localhost:3000/api/answers \
  -F 'questions=@examples/questions.json' \
  -F 'document=@examples/security.pdf'
```

| Field | Accepted content |
| --- | --- |
| `questions` | JSON array of strings or objects with a `question` string, e.g. `["Who hosts the service?"]`. Only the question text is used. |
| `document` | Text-based PDF, JSON object or JSON array. Array items are separate records. |
| `use_openai_embeddings` | Optional boolean. Omit for the server default or add `-F 'use_openai_embeddings=false'` to try local embeddings. Changing a locked setting returns `422`. |

Results follow the order of the questions. This example uses a question file containing only `["Who hosts the service?"]`.

```json
[
  {
    "question": "Who hosts the service?",
    "answer": "Amazon Web Services (AWS).",
    "status": "answered",
    "sources": [
      {
        "location": "Page 2",
        "quote": "Amazon Web Services (AWS) is the sole cloud hosting provider."
      }
    ]
  }
]
```

## Answer status

The [generation pipeline](../api/app/rag/generation.py) runs up to three model requests in parallel and limits each output to 500 tokens. It validates the structured response with Pydantic and checks every quote against its passage after normalizing whitespace. The server resolves the page or record from the passage ID.

| Status | Interpretation |
| --- | --- |
| `answered` | The model reports full support and the cited text matches. |
| `partial` | The response identifies which parts the evidence leaves open. |
| `not_found` | The retrieved passages do not establish an answer. This does not imply “no.” |
| `unverified` | The model refused, returned malformed output or supplied an invalid citation. Folio withholds the draft. |
| `failed` | A timeout, connection failure or temporary provider error interrupted this question. |

If four questions succeed and one times out, the API returns HTTP 200 with all five results in input order. The timed-out question has `status: "failed"`, a safe explanation and no sources. Use **Retry** on a failed or unverified question to replace just that result. **Export JSON** includes the latest results.

The two-file endpoint is stateless. To retry there, resubmit the document with just the failed question. The site uses the session API below to skip that work.

## Limits and errors

Limits per request are 10 MiB per file, 1–25 questions of up to 2,000 characters each, 300,000 extracted characters and 1,000 passages. Page and record numbers start at 1. PDF page numbers follow file order. OCR and password entry are outside the scope of this app.

The API returns `413` for oversized files, `415` for unsupported file types and `422` for invalid content. Shared failures such as invalid credentials, rate or quota limits, embedding errors and storage failures return a `5xx` for the whole request. The same applies when every generation fails with a temporary provider error, including a single-question timeout (`504`).

Use the `X-Request-ID` response header to [look up a failed request](operations.md#investigate-a-request).

## Document sessions

The site indexes the document on the first submission. It converts uploaded questions to an array of strings and uses these routes for the rest of the session.

| Method and path | Behavior |
| --- | --- |
| `POST /api/documents` | Send multipart `document` and optional `use_openai_embeddings`. Returns `201` with `document_id`, `filename`, `passage_count` and a document-scoped HttpOnly cookie. |
| `POST /api/documents/{id}/answers` | Send JSON with `questions`. Set `use_history` to true for a single conversational question. Each result includes an `answer_id` for retries. |
| `POST /api/documents/{id}/answers/{answer_id}/retry` | Empty body. Retry a failed or unverified answer against its saved passages. Returns one answer with the same ID. |
| `DELETE /api/documents/{id}` | Discard the conversation, extracted passages and private vectors. Returns `204`. |

The [site API client](../site/src/api.ts) verifies answer IDs and question order before displaying results. It never automatically repeats a model request. If the first batch fails after a successful upload, the next submission reuses the document.

Try a question and a follow-up from the repository root. This example uses curl and Python 3, saves the cookie in a temporary file and calls the configured model.

```sh
base=http://localhost:3000/api/documents
jar=$(mktemp)
upload=$(curl -fsS -c "$jar" -F 'document=@examples/security.pdf' "$base")
id=$(printf '%s' "$upload" | python3 -c 'import json, sys; print(json.load(sys.stdin)["document_id"])')
first=$(curl -fsS -b "$jar" "$base/$id/answers" \
  -H 'Content-Type: application/json' -d '{"questions":["Who hosts the service?"]}')
printf '%s\n' "$first"
curl -fsS -b "$jar" "$base/$id/answers" -H 'Content-Type: application/json' \
  -d '{"questions":["Which regions do they use?"],"use_history":true}'
curl -fsS -b "$jar" -X DELETE "$base/$id"
rm -f "$jar"
```

- **Independent questions** are the API default. The input panel submits them without conversation history. Each batch can add up to 25 questions, with a total of 100 per session.
- **Bottom chat box** sends `"use_history": true`. Folio uses up to five recent exchanges from the same document, skipping failed and unverified results. The model can request clarification if several subjects fit. The site keeps your draft so you can clarify it and send it again.
- **Retry** skips upload, parsing, rewriting, embeddings and vector search. Only generation and verification run. If the request fails, the previous results remain available.
- **Lifetime** is 30 minutes after indexing or the latest question or retry finishes. Reading, typing and exporting leave the timer unchanged. The API checks expiry on every access and cleans up expired sessions once a minute and on graceful shutdown. An expired session or a wrong cookie returns `404`. You can still export answers on screen.
- **After expiry**, copy any unsent chat draft and export the results. Choose **Start new session** to clear the conversation and keep the selected inputs. The next submission uploads the document again.
- **Restarts** end all sessions, even with external Qdrant. The [API worker](../api/app/sessions.py) holds the expiry timer, cookie secret, passage text, point IDs and conversation history in memory. Qdrant stores only vectors and their IDs. Refreshing the browser also clears the visible conversation, so export first.

The chat box accepts one question at a time. When context is available, one extra model call resolves references before retrieval. The answer model then receives the standalone question and fresh document passages for citation checks. Display and export retain your original wording.
