import json
from contextlib import closing
from pathlib import Path
from unittest.mock import Mock

import pytest
from fastapi.testclient import TestClient
from fastembed import SparseTextEmbedding
from langchain_core.documents import Document
from langchain_core.embeddings import DeterministicFakeEmbedding, Embeddings
from langchain_core.exceptions import ModelTimeoutError
from langchain_core.runnables import RunnableLambda
from openai.types.responses import ResponseError
from qdrant_client import QdrantClient

from app.main import app
from app.models import Citation, Draft
from app.providers import embeddings
from app.rag import generation, ranking
from app.rag.retrieval import DocumentIndex

EXAMPLES = Path(__file__).resolve().parents[2] / "examples"


def unexpected_provider_call(*_args: object, **_kwargs: object) -> None:
    pytest.fail("Unexpected provider call")


@pytest.fixture(autouse=True)
def isolate_retrieval(monkeypatch: pytest.MonkeyPatch) -> None:
    for name in ("QDRANT_PATH", "QDRANT_URL", "QDRANT_API_KEY", "RETRIEVAL_MODE"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def client(monkeypatch: pytest.MonkeyPatch) -> TestClient:
    def respond(prompt: dict[str, str]) -> Draft:
        request = json.loads(prompt["request"])
        if request["question"] == "What is the price?":
            return Draft(status="not_found", answer="", citations=[])
        if request["question"] == "Which encryption standard is used?":
            raise ModelTimeoutError("private provider detail")

        quote = {
            "Where are backups stored?": "US West (Oregon, us-west-2)",
            "When are customers notified?": "Cedarline notifies affected customers",
            "Who hosts the service?": "Amazon Web Services (AWS) is the sole cloud hosting provider.",
            "What is the uptime?": "Guaranteed uptime of 99.99%",
        }[request["question"]]
        index = next((p["passage_id"] for p in request["passages"] if quote in p["text"]), 1)
        return Draft(
            status="answered", answer=quote, citations=[Citation(passage_id=index, quote=quote)]
        )

    monkeypatch.setenv("LLM_MODEL", "claude-test")
    monkeypatch.setenv("LLM_BASE_URL", "")
    monkeypatch.setenv("OPENAI_API_KEY", "")
    monkeypatch.setattr(embeddings, "OpenAIEmbeddings", unexpected_provider_call)
    monkeypatch.setattr(embeddings, "local_embeddings", lambda: DeterministicFakeEmbedding(size=16))
    monkeypatch.setattr(generation, "answer_chain", lambda: RunnableLambda(respond))
    return TestClient(app)


def test_pdf_answers_in_order_with_page_numbers(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setenv("LLM_MODEL", "gpt-6-luna")
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    assert client.get("/api/embedding-options").json() == {"use_openai": True, "can_toggle": True}

    questions = ["Where are backups stored?", "When are customers notified?"]
    response = client.post(
        "/api/answers",
        data={"use_openai_embeddings": "false"},
        files={
            "document": ("policy.pdf", (EXAMPLES / "security.pdf").read_bytes()),
            "questions": ("questions.json", json.dumps(questions)),
        },
    )
    assert response.status_code == 200
    results = response.json()
    assert [item["question"] for item in results] == questions
    assert [item["sources"][0]["location"] for item in results] == ["Page 2", "Page 1"]


def test_json_distinguishes_missing_and_unverified_evidence(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    assert client.get("/api/embedding-options").json() == {"use_openai": False, "can_toggle": False}
    caplog.clear()
    caplog.set_level("DEBUG", logger="folio")
    questions = [
        {"question": q}
        for q in ("Who hosts the service?", "What is the price?", "What is the uptime?")
    ]
    response = client.post(
        "/api/answers",
        files={
            "document": ("policy.json", (EXAMPLES / "security.json").read_bytes()),
            "questions": ("questions.json", json.dumps(questions)),
        },
    )
    assert response.status_code == 200
    results = response.json()
    assert [item["status"] for item in results] == ["answered", "not_found", "unverified"]
    assert results[0]["sources"][0]["location"] == "Record 3"
    assert "99.99%" not in response.text

    events = [json.loads(r.getMessage()) for r in caplog.records if r.name == "folio"]
    assert all(event["request_id"] == response.headers["X-Request-ID"] for event in events)
    assert any(event["event"] == "generation_started" for event in events)
    (warning,) = [event for event in events if event["level"] == "WARNING"]
    assert warning["event"] == "answers_unverified" and warning["question_numbers"] == [3]
    (summary,) = [event for event in events if event["event"] == "http_request"]
    assert summary["level"] == "INFO" and summary["route"] == "/api/answers"
    assert summary["outcomes"] == {"answered": 1, "not_found": 1, "unverified": 1}
    assert "generation" in summary["timings_ms"]
    assert "Who hosts" not in caplog.text and "Amazon Web Services" not in caplog.text


def test_timeout_preserves_other_answers_in_order(
    client: TestClient, caplog: pytest.LogCaptureFixture
) -> None:
    questions = [
        "Who hosts the service?",
        "Which encryption standard is used?",
        "Where are backups stored?",
    ]
    response = client.post(
        "/api/answers",
        files={
            "document": ("policy.json", (EXAMPLES / "security.json").read_bytes()),
            "questions": ("questions.json", json.dumps(questions)),
        },
    )
    assert response.status_code == 200
    results = response.json()
    assert [item["question"] for item in results] == questions
    assert [item["status"] for item in results] == ["answered", "failed", "answered"]
    assert results[1]["sources"] == []
    assert "answers_failed" in caplog.text
    assert "private provider detail" not in response.text + caplog.text


def test_failed_generation_returns_a_safe_provider_error(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, caplog: pytest.LogCaptureFixture
) -> None:
    def fail(_: dict[str, str]) -> Draft:
        raise ValueError(ResponseError(code="server_error", message="private provider detail"))

    monkeypatch.setattr(generation, "answer_chain", lambda: RunnableLambda(fail))
    response = client.post(
        "/api/answers",
        files={
            "document": ("policy.json", '["Hosted on AWS."]'),
            "questions": ("questions.json", '["Who hosts the service?"]'),
        },
    )
    assert response.status_code == 502
    (error,) = [
        json.loads(r.getMessage())
        for r in caplog.records
        if r.name == "folio" and r.levelname == "ERROR"
    ]
    assert error["failed_stage"] == "generation"
    assert error["request_id"] == response.headers["X-Request-ID"]
    assert "private provider detail" not in response.text + caplog.text


def test_readiness_checks_configuration_without_model_calls(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.delenv("LLM_API_KEY", raising=False)
    assert client.get("/health/live").status_code == 200
    assert client.get("/health/ready").status_code == 503
    monkeypatch.setenv("LLM_API_KEY", "test-key")
    assert client.get("/health/ready").status_code == 200


def test_disk_index_reuses_vectors_and_isolates_uploads(
    client: TestClient, monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("QDRANT_PATH", str(tmp_path))
    policy = "Amazon Web Services (AWS) is the sole cloud hosting provider."
    for text, status in [
        (policy, "answered"),
        ("No provider specified.", "unverified"),
        (policy, "answered"),
    ]:
        response = client.post(
            "/api/answers",
            files={
                "document": ("policy.json", json.dumps([text])),
                "questions": ("questions.json", '["Who hosts the service?"]'),
            },
        )
        assert response.json()[0]["status"] == status

    with closing(QdrantClient(path=str(tmp_path))) as store:
        (collection,) = store.get_collections().collections
        points, _ = store.scroll(collection.name, with_payload=True)
        assert len(points) == 2
        assert all(not point.payload for point in points)


def test_hybrid_recovers_a_keyword_match_outside_the_dense_candidates(
    monkeypatch: pytest.MonkeyPatch, tmp_path: Path
) -> None:
    monkeypatch.setenv("RETRIEVAL_MODE", "hybrid")
    # Skip the stopword download while exercising real BM25 and rank fusion.
    bm25 = SparseTextEmbedding(
        "Qdrant/bm25", specific_model_path=str(tmp_path), disable_stemmer=True
    )
    monkeypatch.setattr(ranking, "keyword_model", lambda: bm25)
    distractors = [Document(page_content=f"Other service {i}") for i in range(ranking.CANDIDATES)]
    target = Document(page_content="Cedarline hosts production in Oregon.")
    dense = Mock(spec=Embeddings)
    dense.embed_documents.return_value = [[1.0, 0.0]] * len(distractors) + [[0.0, 1.0]]
    with closing(DocumentIndex([*distractors, target], "test", dense)) as index:
        index.build()
        dense.embed_documents.return_value = [[1.0, 0.0]]
        (hits,) = index.search(["Cedarline"])
    assert target in hits and len(hits) == ranking.LIMIT


def test_invalid_questions_rejected_before_model_setup(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(embeddings, "embedding_model", unexpected_provider_call)
    response = client.post(
        "/api/answers",
        files={
            "document": ("policy.json", '{"company": "Cedarline"}'),
            "questions": ("questions.json", '[""]'),
        },
    )
    assert response.status_code == 422
    assert "Question 1" in response.json()["detail"]


def test_private_document_follow_up_and_retry(
    client: TestClient, monkeypatch: pytest.MonkeyPatch
) -> None:
    upload = client.post(
        "/api/documents",
        files={"document": ("policy.json", (EXAMPLES / "security.json").read_bytes())},
    )
    assert upload.status_code == 201
    path = "/api/documents/" + upload.json()["document_id"]
    questions = {"questions": ["Who hosts the service?", "Which encryption standard is used?"]}
    stranger = TestClient(app)
    assert stranger.post(path + "/answers", json=questions).status_code == 404
    first, failed = client.post(path + "/answers", json=questions).json()
    assert first["status"] == "answered" and failed["status"] == "failed"

    def rewrite(history: list[dict[str, str]], question: str) -> str:
        assert history[0] == {"question": first["question"], "answer": first["answer"]}
        if question == "When do they notify clients?":
            assert [item["question"] for item in history] == [
                first["question"],
                "Where are backups stored?",
            ]
            return "When are customers notified?"
        assert len(history) == 1 and question == "Where do they keep backups?"
        return "Where are backups stored?"

    monkeypatch.setattr(generation, "standalone_question", rewrite)
    follow_up = {"questions": ["Where do they keep backups?"], "use_history": True}
    (reply,) = client.post(path + "/answers", json=follow_up).json()
    assert reply["question"] == "Where do they keep backups?" and "Oregon" in reply["answer"]

    chat = {"questions": ["When do they notify clients?"], "use_history": True}
    (response,) = client.post(path + "/answers", json=chat).json()
    assert response["status"] == "answered"

    def recovered(prompt: dict[str, str]) -> Draft:
        passages = json.loads(prompt["request"])["passages"]
        quote = "AWS handles encrypted production data and backups"
        number = next(p["passage_id"] for p in passages if quote in p["text"])
        return Draft(
            status="partial",
            answer="AWS handles encrypted data. The standard is unspecified.",
            citations=[Citation(passage_id=number, quote=quote)],
        )

    monkeypatch.setattr(generation, "answer_chain", lambda: RunnableLambda(recovered))
    monkeypatch.setattr("app.rag.pipeline.DocumentIndex.search", unexpected_provider_call)
    retry = path + "/answers/" + failed["answer_id"] + "/retry"
    assert stranger.post(retry).status_code == 404
    result = client.post(retry).json()
    assert result["status"] == "partial" and result["answer_id"] == failed["answer_id"]
    assert result["sources"][0]["location"] == "Record 2"
    assert stranger.delete(path).status_code == 404
    assert client.delete(path).status_code == 204
    assert client.post(path + "/answers", json=questions).status_code == 404
