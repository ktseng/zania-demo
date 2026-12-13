"""Compare retrieval on the challenge questions without calling an answer provider."""

import argparse
from collections.abc import Callable
from contextlib import closing
from pathlib import Path
from statistics import fmean, median
from time import perf_counter
from uuid import UUID

from langchain_core.documents import Document
from qdrant_client import QdrantClient, models

from app.providers.embeddings import local_embeddings
from app.rag.documents import load_chunks, load_questions
from app.rag.ranking import LIMIT, KeywordIndex, rank

QUESTIONS = Path(__file__).resolve().parents[1] / "examples" / "questions.json"

# One list per question. Each fact can appear on several one-based PDF pages.
AWS_DATABASE = "managed database services provided by AWS"
EVIDENCE: list[list[dict[int, str]]] = [
    [
        {p: "communicated to affected parties" for p in (17, 37, 47, 48)},
        {p: "breach assessment and notification process" for p in (48, 49)},
    ],
    [
        {18: "name and e-mail address"},
        {18: "disclosed to third parties outside"},
        {19: AWS_DATABASE},
    ],
    [{13: "(AWS) cloud hosting services", 19: AWS_DATABASE}],
    [
        {13: "US-EAST-1"},
        {
            13: "replicated in real-time to the secondary region",
            17: "replicated to a secondary region in real time",
        },
    ],
    [],  # No explicit confirmation of APM, EUM or DEM.
]


def matches(passage: Document, fact: dict[int, str]) -> bool:
    page = int(passage.metadata["location"].removeprefix("Page "))
    return page in fact and fact[page] in " ".join(passage.page_content.split())


def measure(
    name: str,
    search: Callable[[str, list[float]], list[models.ScoredPoint]],
    queries: list[tuple[str, list[float]]],
    passages: dict[str, Document],
) -> None:
    recalls: list[float] = []
    reciprocal_ranks: list[float] = []
    timings: list[float] = []
    print(f"\n{name}")
    for number, ((question, vector), facts) in enumerate(zip(queries, EVIDENCE, strict=True), 1):
        hits = [passages[str(p.id)] for p in search(question, vector)]
        for _ in range(5):
            start = perf_counter()
            search(question, vector)
            timings.append((perf_counter() - start) * 1000)

        pages = [int(hit.metadata["location"].split()[1]) for hit in hits]
        if not facts:
            print(f"  Q{number}  pages {pages}  unscored")
            continue
        ranks = [
            next((i for i, hit in enumerate(hits, 1) if matches(hit, fact)), None) for fact in facts
        ]
        found = [r for r in ranks if r is not None]
        recalls.append(len(found) / len(facts))
        reciprocal_ranks.append(1 / min(found) if found else 0)
        print(f"  Q{number}  pages {pages}  evidence ranks {ranks}")

    print(
        f"  Recall@{LIMIT} {fmean(recalls):.1%}   MRR@{LIMIT} {fmean(reciprocal_ranks):.3f}"
        f"   median search {median(timings):.2f} ms"
    )


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("report", type=Path, help="OneTrust 2025 SOC 2 Type 2 PDF")
    report: Path = parser.parse_args().report
    if not report.is_file():
        parser.error("Supply the OneTrust PDF with make evaluate REPORT=/path/to/report.pdf")
    with report.open("rb") as file:
        chunks = load_chunks(file, ".pdf")
    with QUESTIONS.open("rb") as file:
        questions = load_questions(file)
    for number, facts in enumerate(EVIDENCE, 1):
        for fact in facts:
            if not any(matches(chunk, fact) for chunk in chunks):
                parser.error(f"Missing Q{number} evidence on pages {list(fact)}. Check the report.")

    model = local_embeddings()
    print(f"{len(chunks)} passages, {len(questions)} questions, {model.MODEL_NAME}", flush=True)
    passages = {str(UUID(int=i)): chunk for i, chunk in enumerate(chunks)}
    vectors = model.embed_documents([chunk.page_content for chunk in chunks])
    queries = list(zip(questions, model.embed_documents(questions), strict=True))
    scope = models.Filter(must=[models.HasIdCondition(has_id=[*passages])])
    with closing(QdrantClient(":memory:")) as client, closing(KeywordIndex(passages)) as keywords:
        client.create_collection(
            "report",
            vectors_config=models.VectorParams(
                size=len(vectors[0]), distance=models.Distance.COSINE
            ),
        )
        client.upsert(
            "report",
            [
                models.PointStruct(id=key, vector=vector)
                for key, vector in zip(passages, vectors, strict=True)
            ],
        )
        methods: dict[str, Callable[[str, list[float]], list[models.ScoredPoint]]] = {
            "Cosine": lambda _, v: (
                client.query_points(
                    "report", query=v, query_filter=scope, limit=LIMIT, with_payload=False
                ).points
            ),
            "MMR": lambda q, v: rank(client, "report", scope, v, q, None),
            "BM25": lambda q, _: keywords.search(q, LIMIT),
            "Hybrid": lambda q, v: rank(client, "report", scope, v, q, keywords),
        }
        for name, search in methods.items():
            measure(name, search, queries, passages)


if __name__ == "__main__":
    main()
