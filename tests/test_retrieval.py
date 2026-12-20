"""Offline tests for BM25 tokenizer, RRF hybrid fusion, and eval metrics."""

from app.retrieval import RetrievedChunk, reciprocal_rank_fusion, tokenize_for_bm25
from eval.run_eval import compute_metrics


def test_bm25_tokenizer_preserves_aws_codes_and_strips_trailing_colon():
    tokens = tokenize_for_bm25("ClientError: s3:GetObject AccessDenied 502 ERR_TIMEOUT.")
    assert tokens == ["clienterror", "s3:getobject", "accessdenied", "502", "err_timeout"]


def test_rrf_boosts_consensus_chunk_and_preserves_raw_cosine_similarity():
    vec = [
        RetrievedChunk("c1", "ec2.pdf", 1, "vector top", 0.85, "vector"),
        RetrievedChunk("c2", "s3.pdf", 2, "consensus", 0.77, "vector"),
    ]
    bm25 = [
        RetrievedChunk("c2", "s3.pdf", 2, "consensus", 0.0, "bm25"),
        RetrievedChunk("c3", "iam.pdf", 3, "bm25 only", 0.0, "bm25"),
    ]
    fused = reciprocal_rank_fusion(vec, bm25, rrf_k=60, top_k=3)

    assert [c.chunk_id for c in fused] == ["c2", "c1", "c3"]
    # Raw vector cosine similarity must NOT be overwritten with RRF score
    assert fused[0].cosine_similarity == 0.77
    assert fused[1].cosine_similarity == 0.85
    assert fused[2].cosine_similarity == 0.0
    assert all(c.rrf_score is not None for c in fused)
    assert all(c.retrieval_mode == "hybrid" for c in fused)


def test_compute_metrics_hit3_mrr_and_abstention():
    items = [
        {"id": "q1", "answerable": True, "expected_refs": [{"source": "ec2.pdf", "page": 2}]},
        {"id": "q2", "answerable": True, "expected_refs": [{"source": "s3.pdf", "page": 5}]},
        {"id": "u1", "answerable": False, "expected_refs": []},
    ]
    results = {
        "q1": [RetrievedChunk("a", "ec2.pdf", 2, "t", 0.82)],
        "q2": [
            RetrievedChunk("b", "other.pdf", 1, "t", 0.74),
            RetrievedChunk("c", "s3.pdf", 5, "t", 0.71),
        ],
        "u1": [RetrievedChunk("d", "other.pdf", 9, "t", 0.48)],
    }
    m = compute_metrics(items, results, label="t", mode="vector", threshold=0.65, top_k=5)

    assert m.hit_at_3 == 1.0
    assert m.mrr == 0.75
    assert m.abstention_accuracy == 1.0
    assert m.unanswerable_recall == 1.0
    assert m.false_abstention_rate == 0.0
