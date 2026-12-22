"""Retrieval pipeline: vector baseline, BM25, RRF hybrid merge, and optional reranker."""

from __future__ import annotations

import argparse
import pickle
import re
from dataclasses import dataclass, replace

from app.config import Settings, get_settings

RRF_K = 60  # Standard Reciprocal Rank Fusion smoothing constant


def tokenize_for_bm25(text: str) -> list[str]:
    """Keep AWS error codes, underscores, colons, dots, and slashes intact."""
    raw_tokens = re.findall(r"[a-z0-9][a-z0-9_\-:./]*", text.lower())
    return [tok.rstrip(":.,/") for tok in raw_tokens if tok.rstrip(":.,/")]


@dataclass(frozen=True)
class RetrievedChunk:
    chunk_id: str
    source: str
    page: int
    text: str
    cosine_similarity: float  # Raw vector cosine similarity (ALWAYS used for abstention)
    retrieval_mode: str = "vector"
    rrf_score: float | None = None
    rerank_score: float | None = None


def reciprocal_rank_fusion(
    vector_chunks: list[RetrievedChunk],
    bm25_chunks: list[RetrievedChunk],
    *,
    rrf_k: int = RRF_K,
    top_k: int = 5,
) -> list[RetrievedChunk]:
    """Merge vector and BM25 rankings using pure-Python Reciprocal Rank Fusion.

    RRF formula: score(d) = sum(1 / (rrf_k + rank_i(d))) where rank is 1-indexed.
    Each chunk keeps its raw vector cosine_similarity (never replaced by RRF score)
    so downstream abstention stays grounded in embedding similarity.
    """
    scores: dict[str, float] = {}
    by_id: dict[str, RetrievedChunk] = {}
    vector_sim_by_id: dict[str, float] = {}

    for rank, chunk in enumerate(vector_chunks, start=1):
        scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + (1.0 / (rrf_k + rank))
        by_id[chunk.chunk_id] = chunk
        vector_sim_by_id[chunk.chunk_id] = chunk.cosine_similarity

    for rank, chunk in enumerate(bm25_chunks, start=1):
        scores[chunk.chunk_id] = scores.get(chunk.chunk_id, 0.0) + (1.0 / (rrf_k + rank))
        if chunk.chunk_id not in by_id:
            by_id[chunk.chunk_id] = chunk

    ranked_ids = sorted(scores.keys(), key=lambda cid: scores[cid], reverse=True)
    fused: list[RetrievedChunk] = []
    for cid in ranked_ids[:top_k]:
        base = by_id[cid]
        fused.append(
            replace(
                base,
                cosine_similarity=vector_sim_by_id.get(cid, 0.0),
                retrieval_mode="hybrid",
                rrf_score=scores[cid],
            )
        )
    return fused


class VectorRetriever:
    """Queries ChromaDB (vector), BM25 (keyword), RRF (hybrid), and optional CrossEncoder."""

    def __init__(self, settings: Settings | None = None) -> None:
        self.settings = settings or get_settings()
        self._model = None
        self._collection = None
        self._bm25_payload = None
        self._reranker = None
        self._indexed_namespaces: frozenset[str] | None = None

    @property
    def model(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer

            self._model = SentenceTransformer(self.settings.embedding_model)
        return self._model

    @property
    def collection(self):
        if self._collection is None:
            import chromadb

            client = chromadb.PersistentClient(path=str(self.settings.chroma_dir))
            self._collection = client.get_collection(name=self.settings.chroma_collection)
        return self._collection

    @property
    def bm25_payload(self) -> dict:
        if self._bm25_payload is None:
            if not self.settings.bm25_path.exists():
                raise FileNotFoundError(
                    f"BM25 index not found at {self.settings.bm25_path}. "
                    "Run `python -m app.ingest` first."
                )
            with self.settings.bm25_path.open("rb") as f:
                self._bm25_payload = pickle.load(f)
        return self._bm25_payload

    @property
    def indexed_namespaces(self) -> frozenset[str]:
        """AWS metric namespaces (e.g. "AWS/RDS") mentioned anywhere in the indexed docs."""
        if self._indexed_namespaces is None:
            self._indexed_namespaces = frozenset(
                match
                for chunk in self.bm25_payload["chunks"]
                for match in re.findall(r"\bAWS/[A-Za-z0-9]+", chunk["text"])
            )
        return self._indexed_namespaces

    @property
    def reranker(self):
        if self._reranker is None:
            from sentence_transformers import CrossEncoder

            self._reranker = CrossEncoder(self.settings.reranker_model)
        return self._reranker

    def format_query(self, query: str) -> str:
        """Apply BGE retrieval instruction to queries ONLY (never passages)."""
        if self.settings.use_bge_query_prefix:
            return f"{self.settings.bge_query_prefix}{query}"
        return query

    def search_vector(self, query: str, top_k: int | None = None) -> list[RetrievedChunk]:
        k = top_k if top_k is not None else self.settings.top_k
        formatted = self.format_query(query)
        embedding = self.model.encode(
            [formatted],
            normalize_embeddings=True,
            show_progress_bar=False,
        ).tolist()

        results = self.collection.query(
            query_embeddings=embedding,
            n_results=k,
            include=["documents", "metadatas", "distances"],
        )

        ids = results["ids"][0]
        docs = results["documents"][0]
        metas = results["metadatas"][0]
        distances = results["distances"][0]

        chunks: list[RetrievedChunk] = []
        for cid, doc, meta, dist in zip(ids, docs, metas, distances):
            # Chroma cosine distance = 1 - cosine_similarity
            cosine_sim = float(max(-1.0, min(1.0, 1.0 - dist)))
            chunks.append(
                RetrievedChunk(
                    chunk_id=cid,
                    source=str(meta["source"]),
                    page=int(meta["page"]),
                    text=doc,
                    cosine_similarity=cosine_sim,
                    retrieval_mode="vector",
                )
            )
        return chunks

    def search_bm25(self, query: str, top_k: int | None = None) -> list[RetrievedChunk]:
        k = top_k if top_k is not None else self.settings.top_k
        payload = self.bm25_payload
        bm25 = payload["bm25"]
        corpus_chunks = payload["chunks"]

        tokens = tokenize_for_bm25(query)
        if not tokens:
            return []

        raw_scores = bm25.get_scores(tokens)
        ranked_indices = sorted(
            range(len(raw_scores)),
            key=lambda i: raw_scores[i],
            reverse=True,
        )

        results: list[RetrievedChunk] = []
        for idx in ranked_indices[:k]:
            if raw_scores[idx] <= 0:
                continue
            item = corpus_chunks[idx]
            results.append(
                RetrievedChunk(
                    chunk_id=str(item["chunk_id"]),
                    source=str(item["source"]),
                    page=int(item["page"]),
                    text=str(item["text"]),
                    cosine_similarity=0.0,  # Filled from vector candidates during RRF
                    retrieval_mode="bm25",
                )
            )
        return results

    def _rerank(
        self,
        query: str,
        candidates: list[RetrievedChunk],
        top_k: int,
    ) -> list[RetrievedChunk]:
        """Rerank fused candidates with a cross-encoder, preserving raw cosine_similarity."""
        if not candidates:
            return []
        pairs = [(query, c.text) for c in candidates]
        scores = self.reranker.predict(pairs)
        rescored = [
            replace(c, retrieval_mode="hybrid_rerank", rerank_score=float(score))
            for c, score in zip(candidates, scores)
        ]
        rescored.sort(key=lambda c: c.rerank_score or float("-inf"), reverse=True)
        return rescored[:top_k]

    def search_hybrid(
        self,
        query: str,
        top_k: int | None = None,
        *,
        candidate_k: int | None = None,
        enable_rerank: bool | None = None,
    ) -> list[RetrievedChunk]:
        """Run vector + BM25, merge via RRF, and optionally apply cross-encoder reranking."""
        k = top_k if top_k is not None else self.settings.top_k
        pool_k = candidate_k if candidate_k is not None else max(k * 4, 20)
        do_rerank = self.settings.enable_reranker if enable_rerank is None else enable_rerank

        vector_hits = self.search_vector(query, top_k=pool_k)
        bm25_hits = self.search_bm25(query, top_k=pool_k)

        fused_pool_size = pool_k if do_rerank else k
        fused = reciprocal_rank_fusion(
            vector_hits,
            bm25_hits,
            rrf_k=RRF_K,
            top_k=fused_pool_size,
        )

        if do_rerank:
            return self._rerank(query, fused, top_k=k)
        return fused


def main() -> None:
    parser = argparse.ArgumentParser(description="Run a retrieval CLI check.")
    parser.add_argument("query", type=str, help="Question or error log snippet to search for.")
    parser.add_argument("--top-k", type=int, default=3)
    parser.add_argument("--mode", choices=["vector", "bm25", "hybrid", "hybrid_rerank"], default="vector")
    args = parser.parse_args()

    retriever = VectorRetriever()
    if args.mode == "vector":
        hits = retriever.search_vector(args.query, top_k=args.top_k)
    elif args.mode == "bm25":
        hits = retriever.search_bm25(args.query, top_k=args.top_k)
    elif args.mode == "hybrid":
        hits = retriever.search_hybrid(args.query, top_k=args.top_k, enable_rerank=False)
    else:
        hits = retriever.search_hybrid(args.query, top_k=args.top_k, enable_rerank=True)

    print(f"\nQuery: {args.query}")
    print(f"Mode: {args.mode} | BGE prefix: {retriever.settings.use_bge_query_prefix}")
    print(f"Returned {len(hits)} chunk(s):\n")
    for rank, hit in enumerate(hits, start=1):
        preview = hit.text.replace("\n", " ")[:180]
        extra = ""
        if hit.rrf_score is not None:
            extra += f" rrf={hit.rrf_score:.4f}"
        if hit.rerank_score is not None:
            extra += f" rerank={hit.rerank_score:.4f}"
        print(
            f"{rank}. [{hit.source}, p.{hit.page}] "
            f"cosine_sim={hit.cosine_similarity:.4f}{extra} | id={hit.chunk_id}\n"
            f"   {preview}...\n"
        )


if __name__ == "__main__":
    main()
