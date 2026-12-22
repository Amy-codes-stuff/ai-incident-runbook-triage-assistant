| Label | Mode | Threshold | Hit@3 | MRR | Abstention Acc | Unans. Recall | False Abstain | Notes |
|---|---|---:|---:|---:|---:|---:|---:|---|
| vector_fixed_400 | vector | 0.65 | 1.000 | 0.924 | 0.956 | 0.800 | 0.000 | vector baseline |
| hybrid_fixed_400 | hybrid | 0.65 | 1.000 | 0.957 | 0.956 | 0.800 | 0.000 | vector + bm25 RRF |
| hybrid_rerank_fixed_400 | hybrid_rerank | 0.65 | 1.000 | 0.933 | 0.956 | 0.800 | 0.000 | RRF + MiniLM rerank |
| hybrid_fixed_400_t070 | hybrid | 0.70 | 1.000 | 0.957 | 0.956 | 1.000 | 0.057 | RRF + tuned threshold 0.70 |
| phase2_hybrid_t070 | hybrid | 0.70 | 1.000 | 0.952 | 0.978 | 1.000 | 0.029 | v2: 6 PDFs + 12 runbooks |
| heldout_hybrid_t070 | hybrid | 0.70 | 0.800 | 0.700 | 0.775 | 0.850 | 0.300 | held-out: 20 answerable + 20 near-domain unanswerable |
