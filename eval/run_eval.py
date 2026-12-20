"""Evaluation harness: computes Hit@3, MRR, and abstention accuracy from real runs.

Usage:
    # Run current index in vector mode (baseline)
    python -m eval.run_eval --label vector_fixed_400 --mode vector

    # Sweep abstention thresholds to pick ABSTENTION_THRESHOLD empirically
    python -m eval.run_eval --label vector_fixed_400 --mode vector --sweep-thresholds 0.55,0.60,0.65,0.70,0.75,0.80

    # Compare modes (hybrid & hybrid_rerank work after Phase 4)
    python -m eval.run_eval --label hybrid_fixed_400 --mode hybrid
"""

from __future__ import annotations

import argparse
import json
from dataclasses import asdict, dataclass
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from app.config import PROJECT_ROOT, get_settings
from app.retrieval import RetrievedChunk, VectorRetriever

DEFAULT_QUESTIONS_PATH = PROJECT_ROOT / "eval" / "questions.json"
DEFAULT_RESULTS_DIR = PROJECT_ROOT / "eval" / "results"


@dataclass(frozen=True)
class EvalMetrics:
    label: str
    mode: str
    timestamp_utc: str
    total_items: int
    answerable_items: int
    unanswerable_items: int
    hit_at_3: float
    mrr: float
    abstention_accuracy: float
    unanswerable_recall: float
    false_abstention_rate: float
    threshold: float
    top_k: int
    notes: str = ""


def load_questions(path: Path) -> list[dict[str, Any]]:
    raw = json.loads(path.read_text(encoding="utf-8"))
    items = raw["questions"] if isinstance(raw, dict) and "questions" in raw else raw
    if not isinstance(items, list):
        raise ValueError(f"Expected a list of questions in {path}")
    return items


def find_placeholder_items(items: list[dict[str, Any]]) -> list[str]:
    flagged: list[str] = []
    for item in items:
        for ref in item.get("expected_refs", []):
            src = str(ref.get("source", ""))
            if src.startswith("TODO_") or not src:
                flagged.append(str(item.get("id", "?")))
                break
    return flagged


def _matches_expected(chunk: RetrievedChunk, expected_refs: list[dict[str, Any]]) -> bool:
    """True if chunk matches any expected {source, page} (page optional)."""
    for ref in expected_refs:
        exp_src = str(ref.get("source", "")).strip().lower()
        exp_page = ref.get("page")
        if chunk.source.strip().lower() != exp_src:
            continue
        if exp_page is None or int(chunk.page) == int(exp_page):
            return True
    return False


def compute_metrics(
    items: list[dict[str, Any]],
    results_by_id: dict[str, list[RetrievedChunk]],
    *,
    label: str,
    mode: str,
    threshold: float,
    top_k: int,
    notes: str = "",
) -> EvalMetrics:
    """Pure-Python metric calculation (also used directly in unit tests)."""
    answerable_count = 0
    unanswerable_count = 0
    hit3_sum = 0.0
    rr_sum = 0.0
    abstention_correct = 0
    unanswerable_abstained = 0
    answerable_abstained = 0

    for item in items:
        qid = str(item["id"])
        answerable = bool(item.get("answerable", True))
        expected_refs = item.get("expected_refs", [])
        chunks = results_by_id.get(qid, [])

        # Guardrail: abstention ALWAYS uses raw vector cosine similarity, never RRF.
        max_sim = max((c.cosine_similarity for c in chunks), default=0.0)
        predicted_abstain = (not chunks) or (max_sim < threshold)

        if predicted_abstain == (not answerable):
            abstention_correct += 1

        if answerable:
            answerable_count += 1
            if predicted_abstain:
                answerable_abstained += 1

            # Hit@3
            top3 = chunks[:3]
            if any(_matches_expected(c, expected_refs) for c in top3):
                hit3_sum += 1.0

            # MRR over top_k
            rr = 0.0
            for rank, chunk in enumerate(chunks, start=1):
                if _matches_expected(chunk, expected_refs):
                    rr = 1.0 / rank
                    break
            rr_sum += rr
        else:
            unanswerable_count += 1
            if predicted_abstain:
                unanswerable_abstained += 1

    total = len(items)
    return EvalMetrics(
        label=label,
        mode=mode,
        timestamp_utc=datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        total_items=total,
        answerable_items=answerable_count,
        unanswerable_items=unanswerable_count,
        hit_at_3=(hit3_sum / answerable_count) if answerable_count else 0.0,
        mrr=(rr_sum / answerable_count) if answerable_count else 0.0,
        abstention_accuracy=(abstention_correct / total) if total else 0.0,
        unanswerable_recall=(
            unanswerable_abstained / unanswerable_count if unanswerable_count else 0.0
        ),
        false_abstention_rate=(
            answerable_abstained / answerable_count if answerable_count else 0.0
        ),
        threshold=threshold,
        top_k=top_k,
        notes=notes,
    )


def _format_markdown_table(rows: list[dict[str, Any]]) -> str:
    header = (
        "| Label | Mode | Threshold | Hit@3 | MRR | Abstention Acc | "
        "Unans. Recall | False Abstain | Notes |\n"
        "|---|---|---:|---:|---:|---:|---:|---:|---|"
    )
    lines = [header]
    for r in rows:
        lines.append(
            f"| {r['label']} | {r['mode']} | {r['threshold']:.2f} | "
            f"{r['hit_at_3']:.3f} | {r['mrr']:.3f} | {r['abstention_accuracy']:.3f} | "
            f"{r['unanswerable_recall']:.3f} | {r['false_abstention_rate']:.3f} | "
            f"{r.get('notes', '')} |"
        )
    return "\n".join(lines) + "\n"


def save_result(metrics: EvalMetrics, results_dir: Path, details: list[dict[str, Any]]) -> None:
    results_dir.mkdir(parents=True, exist_ok=True)
    history_path = results_dir / "history.jsonl"
    with history_path.open("a", encoding="utf-8") as f:
        f.write(json.dumps(asdict(metrics)) + "\n")

    detail_path = results_dir / f"{metrics.label}.json"
    detail_path.write_text(
        json.dumps({"metrics": asdict(metrics), "items": details}, indent=2),
        encoding="utf-8",
    )

    rows = [json.loads(line) for line in history_path.read_text(encoding="utf-8").splitlines() if line.strip()]
    comparison_path = results_dir / "comparison.md"
    comparison_path.write_text(_format_markdown_table(rows), encoding="utf-8")


def _retrieve_for_mode(retriever: VectorRetriever, query: str, mode: str, top_k: int) -> list[RetrievedChunk]:
    if mode == "vector":
        return retriever.search_vector(query, top_k=top_k)
    if mode == "hybrid" and hasattr(retriever, "search_hybrid"):
        return retriever.search_hybrid(query, top_k=top_k, enable_rerank=False)
    if mode == "hybrid_rerank" and hasattr(retriever, "search_hybrid"):
        return retriever.search_hybrid(query, top_k=top_k, enable_rerank=True)
    raise ValueError(
        f"Retrieval mode {mode!r} is not available yet. "
        "Use --mode vector in Phase 3, or implement Phase 4 for hybrid/hybrid_rerank."
    )


def main() -> None:
    parser = argparse.ArgumentParser(description="Evaluate retrieval & abstention quality.")
    parser.add_argument("--questions", type=Path, default=DEFAULT_QUESTIONS_PATH)
    parser.add_argument("--results-dir", type=Path, default=DEFAULT_RESULTS_DIR)
    parser.add_argument("--label", type=str, default="vector_baseline")
    parser.add_argument("--mode", choices=["vector", "hybrid", "hybrid_rerank"], default="vector")
    parser.add_argument("--top-k", type=int, default=5)
    parser.add_argument("--threshold", type=float, default=None)
    parser.add_argument("--sweep-thresholds", type=str, default=None)
    parser.add_argument("--notes", type=str, default="")
    parser.add_argument("--validate-only", action="store_true")
    parser.add_argument("--allow-placeholders", action="store_true")
    args = parser.parse_args()

    cfg = get_settings()
    threshold = args.threshold if args.threshold is not None else cfg.abstention_threshold
    items = load_questions(args.questions)
    placeholders = find_placeholder_items(items)

    print(f"Loaded {len(items)} eval item(s) from {args.questions}.")
    if placeholders:
        print(
            f"WARNING: {len(placeholders)} item(s) still contain TODO_ source placeholders: "
            f"{', '.join(placeholders[:10])}{'...' if len(placeholders) > 10 else ''}"
        )

    if args.validate_only:
        answerable = sum(1 for i in items if i.get("answerable", True))
        logs = sum(1 for i in items if i.get("category") == "error_log")
        unans = len(items) - answerable
        print(f"Breakdown: answerable={answerable} (error_logs={logs}), unanswerable={unans}")
        return

    if placeholders and not args.allow_placeholders:
        raise SystemExit(
            "Aborting eval run: replace TODO_ placeholders in eval/questions.json with real "
            "source filenames and page numbers from data/raw/ first (or pass --allow-placeholders)."
        )

    retriever = VectorRetriever(cfg)
    results_by_id: dict[str, list[RetrievedChunk]] = {}
    details: list[dict[str, Any]] = []

    for item in items:
        qid = str(item["id"])
        query = str(item["query"])
        chunks = _retrieve_for_mode(retriever, query, args.mode, args.top_k)
        results_by_id[qid] = chunks
        details.append(
            {
                "id": qid,
                "category": item.get("category", "general"),
                "answerable": bool(item.get("answerable", True)),
                "expected_refs": item.get("expected_refs", []),
                "max_cosine_similarity": round(max((c.cosine_similarity for c in chunks), default=0.0), 4),
                "top_hits": [
                    {
                        "source": c.source,
                        "page": c.page,
                        "cosine_similarity": round(c.cosine_similarity, 4),
                        "rrf_score": round(c.rrf_score, 4) if c.rrf_score is not None else None,
                        "rerank_score": round(c.rerank_score, 4) if c.rerank_score is not None else None,
                    }
                    for c in chunks
                ],
            }
        )

    if args.sweep_thresholds:
        thresholds = [float(t.strip()) for t in args.sweep_thresholds.split(",") if t.strip()]
        print("\nThreshold sweep (raw cosine similarity):")
        print("Threshold | Abstention Acc | Unans. Recall | False Abstain")
        for t in thresholds:
            m = compute_metrics(items, results_by_id, label=args.label, mode=args.mode, threshold=t, top_k=args.top_k)
            print(
                f"{t:9.2f} | {m.abstention_accuracy:14.3f} | "
                f"{m.unanswerable_recall:13.3f} | {m.false_abstention_rate:13.3f}"
            )
        return

    metrics = compute_metrics(
        items,
        results_by_id,
        label=args.label,
        mode=args.mode,
        threshold=threshold,
        top_k=args.top_k,
        notes=args.notes,
    )
    save_result(metrics, args.results_dir, details)

    print("\n" + _format_markdown_table([asdict(metrics)]))
    print(f"Saved results to {args.results_dir / 'comparison.md'} and {args.results_dir / f'{args.label}.json'}.")


if __name__ == "__main__":
    main()
