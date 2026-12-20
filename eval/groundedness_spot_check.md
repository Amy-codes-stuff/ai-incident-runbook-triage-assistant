# Groundedness Spot-Check Template (~15 Answers)

After running `POST /ask` on 15 representative questions (10 normal AWS Qs, 3 error-log queries, 2 unanswerable/borderline Qs), inspect **every factual claim** against the returned `[source, page]` snippets.

Scoring key:
- **Grounded (Y):** Every claim is supported by the cited `[source, page]` chunk(s), and citation tags are valid (`invalid_citation_tags == []`).
- **Partial (P):** Mostly accurate, minor phrasing extrapolation or missing citation on one claim.
- **Hallucinated (N):** Contains a claim unsupported by the retrieved chunks OR cites a wrong `[source, page]`.

| # | Question / Log | Abstained? | Max Cos Sim | Cited Tags | Verified / Invalid Tags | Grounded (Y/P/N) | Notes |
|---:|---|---|---:|---|---|---|
| 1 | | | | | | | |
| 2 | | | | | | | |
| 3 | | | | | | | |
| 4 | | | | | | | |
| 5 | | | | | | | |
| 6 | | | | | | | |
| 7 | | | | | | | |
| 8 | | | | | | | |
| 9 | | | | | | | |
| 10 | | | | | | | |
| 11 | | | | | | | |
| 12 | | | | | | | |
| 13 | | | | | | | |
| 14 | | | | | | | |
| 15 | | | | | | | |

**Summary (fill from real counts only):**
- Fully grounded: `__/15`
- Invalid citation tags observed: `__/15`
- Proper abstentions on unanswerable items: `__/2`
