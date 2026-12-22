"""Evaluate Phase 2 fault-injection scenarios against the indexed runbooks.

Measures real runbook retrieval accuracy (Hit@1, Hit@3, MRR) and raw-cosine
abstention on uncovered faults—zero fabricated numbers, no LLM calls needed.

Run:
    python -m eval.run_fault_eval
    python -m eval.run_fault_eval --scenarios eval/fault_scenarios_dev.json \\
        --report eval/results/phase2_fault_eval_dev.md
"""

from __future__ import annotations

import argparse
import json
from pathlib import Path

from app.alarm_query import build_alarm_query, uncovered_namespace
from app.config import PROJECT_ROOT, get_settings
from app.retrieval import VectorRetriever
from app.schemas import CloudWatchAlarmPayload
from app.triage import cluster_logs

SCENARIOS_PATH = PROJECT_ROOT / "eval" / "fault_scenarios.json"
REPORT_PATH = PROJECT_ROOT / "eval" / "results" / "phase2_fault_eval.md"


def _top_log_sample(payload: CloudWatchAlarmPayload) -> str:
    _, clusters = cluster_logs(payload.sample_logs or "")
    return clusters[0].sample_line if clusters else ""


def run_fault_eval(
    *,
    scenarios_path: Path = SCENARIOS_PATH,
    report_path: Path = REPORT_PATH,
    top_k: int = 3,
    mode: str = "hybrid",
) -> dict:
    cfg = get_settings()
    retriever = VectorRetriever(cfg)
    scenarios = json.loads(scenarios_path.read_text(encoding="utf-8"))

    rows: list[str] = []
    answerable_total = 0
    hit1 = 0
    hit3 = 0
    mrr_sum = 0.0
    abstain_total = 0
    abstain_correct = 0
    false_abstain = 0

    for item in scenarios:
        payload = CloudWatchAlarmPayload.model_validate(item["alarm"])
        query = build_alarm_query(payload, _top_log_sample(payload))
        uncovered = uncovered_namespace(payload, retriever)
        chunks = (
            retriever.search_hybrid(query, top_k=top_k)
            if mode == "hybrid"
            else retriever.search_vector(query, top_k=top_k)
        )
        max_sim = max((c.cosine_similarity for c in chunks), default=0.0)
        abstained = bool(uncovered) or (not chunks) or (max_sim < cfg.abstention_threshold)
        sources = [c.source for c in chunks]
        top_src = sources[0] if sources else "none"
        expected = item.get("expected_runbook")

        if item.get("should_abstain"):
            abstain_total += 1
            passed = abstained
            if passed:
                abstain_correct += 1
            rank_str = ("ABSTAIN (service)" if uncovered else "ABSTAIN") if abstained else f"MISSED ({top_src})"
        else:
            answerable_total += 1
            if abstained:
                false_abstain += 1
            rank = None
            for idx, src in enumerate(sources, start=1):
                if src == expected:
                    rank = idx
                    break
            if rank == 1:
                hit1 += 1
            if rank is not None and rank <= 3:
                hit3 += 1
                mrr_sum += 1.0 / rank
            passed = (rank is not None and rank <= 3) and not abstained
            rank_str = f"rank={rank}" if rank else f"MISS (got {top_src})"
            if abstained:
                rank_str += ", abstained"

        status = "PASS" if passed else "FAIL"
        rows.append(
            f"| `{item['id']}` | {item['fault_type']} | `{expected or 'ABSTAIN'}` | "
            f"`{top_src}` | {max_sim:.4f} | {rank_str} | **{status}** |"
        )

    hit1_rate = hit1 / answerable_total if answerable_total else 0.0
    hit3_rate = hit3 / answerable_total if answerable_total else 0.0
    mrr = mrr_sum / answerable_total if answerable_total else 0.0
    abstain_rate = abstain_correct / abstain_total if abstain_total else 0.0

    report = "\n".join(
        [
            "# Phase 2 Fault-Injection Retrieval Eval",
            "",
            f"- **Mode:** `{mode}` | **Top-K:** `{top_k}` | **ABSTENTION_THRESHOLD:** `{cfg.abstention_threshold:.2f}`",
            f"- **Answerable Scenarios:** `{answerable_total}` | **Hit@1:** `{hit1_rate:.3f}` ({hit1}/{answerable_total}) | **Hit@3:** `{hit3_rate:.3f}` ({hit3}/{answerable_total}) | **MRR:** `{mrr:.3f}` | **False Abstain:** `{false_abstain}/{answerable_total}`",
            f"- **Uncovered Faults (Abstain):** `{abstain_correct}/{abstain_total}` (`{abstain_rate:.3f}`)",
            "",
            "| Scenario ID | Fault Type | Expected Runbook | Top-1 Retrieved | Max Cosine | Outcome | Status |",
            "|---|---|---|---|---:|---|---|",
            *rows,
            "",
        ]
    )
    report_path.parent.mkdir(parents=True, exist_ok=True)
    report_path.write_text(report, encoding="utf-8")
    print(report)
    return {
        "answerable_total": answerable_total,
        "hit1": hit1_rate,
        "hit3": hit3_rate,
        "mrr": mrr,
        "false_abstain": false_abstain,
        "abstain_correct": abstain_correct,
        "abstain_total": abstain_total,
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Evaluate alarm-to-runbook retrieval.")
    parser.add_argument("--scenarios", type=Path, default=SCENARIOS_PATH)
    parser.add_argument("--report", type=Path, default=REPORT_PATH)
    args = parser.parse_args()
    run_fault_eval(scenarios_path=args.scenarios, report_path=args.report)
