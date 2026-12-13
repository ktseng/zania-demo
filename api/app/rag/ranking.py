"""Rank passages by diversity or combine semantic and keyword matches."""

from fastembed import SparseEmbedding
from langchain_core.documents import Document
from qdrant_client import QdrantClient, models
from qdrant_client.hybrid.fusion import reciprocal_rank_fusion

from app.providers.embeddings import keyword_model

LIMIT = 4
CANDIDATES = 12


def _sparse(embedding: SparseEmbedding) -> models.SparseVector:
    return models.SparseVector(indices=embedding.indices.tolist(), values=embedding.values.tolist())


class KeywordIndex:
    """Keep BM25 term frequencies local to this upload, even with shared dense storage."""

    def __init__(self, passages: dict[str, Document]):
        self.model = keyword_model()
        vectors = self.model.embed(doc.page_content for doc in passages.values())
        points = [
            models.PointStruct(id=key, vector={"bm25": _sparse(vector)})
            for key, vector in zip(passages, vectors, strict=True)
        ]
        self.client = QdrantClient(":memory:")
        self.client.create_collection(
            "passages",
            vectors_config={},
            sparse_vectors_config={"bm25": models.SparseVectorParams(modifier=models.Modifier.IDF)},
        )
        self.client.upsert("passages", points)

    def search(self, question: str, limit: int) -> list[models.ScoredPoint]:
        (embedding,) = self.model.query_embed(question)
        if not embedding.indices.size:
            return []
        return self.client.query_points(
            "passages", query=_sparse(embedding), using="bm25", limit=limit, with_payload=False
        ).points

    def close(self) -> None:
        self.client.close()


def rank(
    client: QdrantClient,
    collection: str,
    scope: models.Filter,
    vector: list[float],
    question: str,
    keywords: KeywordIndex | None,
) -> list[models.ScoredPoint]:
    if keywords is None:
        return client.query_points(
            collection,
            query=models.NearestQuery(
                nearest=vector, mmr=models.Mmr(diversity=0.7, candidates_limit=CANDIDATES)
            ),
            query_filter=scope,
            limit=LIMIT,
            with_payload=False,
        ).points

    dense = client.query_points(
        collection, query=vector, query_filter=scope, limit=CANDIDATES, with_payload=False
    ).points
    if not dense:
        return []
    lexical = keywords.search(question, CANDIDATES)
    return reciprocal_rank_fusion([dense, lexical], limit=LIMIT)
