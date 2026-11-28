# m1-02 failure taxonomy (manual review)

Run `m1-02`, main set, 53 measured turns, 27 correct. The 26 misses below were
classified by reading the answer and the gold value. This is a manual coding,
not an automatic rule; the per-turn evidence is in
`outputs/runs/m1-02/turns.jsonl`.

| Bucket | n | Question ids | What went wrong |
|---|---:|---|---|
| Citation only (value right, page wrong) | 10 | q0013, q0016, q0021, q0022, q0023, q0026, q0046, q0055, q0057, q0058 | The printed figure matches the gold value, but the prose cites a financial-review, MD&A or cash-flow page instead of the statement page. Numeric accuracy is 71.7%; page accuracy is 54.7%. |
| Basis (consolidated instead of standalone) | 4 | q0011, q0049, q0050, q0052 | The question says "standalone"; the answer quotes the consolidated statement. HUL 60,680 vs 61,469; UltraTech 75,955 vs 71,895; UltraTech PAT 6,039.64 vs 6,192.63; q0052 uses the same consolidated revenue pair. |
| Wrong line item or calculation | 6 | q0012, q0018, q0031, q0034, q0035, q0036 | q0012 subtracts current tax but not deferred tax (10,775 vs 10,644); q0018 uses FY2025 total comprehensive income (10,625) as FY2026 profit; the ONGC answers use a different revenue/profit line, and q0036 adds a 10× unit error. |
| Unit / scale | 2 | q0028, q0029 | Maruti prints ₹ million. q0028 converted 1,832,661 million to 18,326.61 crore (should be 183,266.1); q0029 called a crore figure million and divided by 10. |
| Retrieval / abstention failure | 4 | q0017, q0024, q0027, q0053 | Says the figure is not in the filings when it is (q0017, q0024, q0027); q0053 is the reproducible ~41 s timeout on UltraTech FY2025 profit growth. |

## What this says

- **The dominant error is provenance, not arithmetic.** Eleven of 26 misses
  contain the right number; ten cite only the wrong page, and q0028 also
  mislabels the crore conversion. A reader who trusts the citation is misled
  even though the value is correct.
- **Basis adherence is a model behaviour, not a retrieval failure.** The
  standalone qualifier is in the question and the answer repeats it while
  quoting the consolidated figure. The retriever returns both statements.
- **Two unit conventions in one corpus** (crore for five companies, million for
  ONGC and Maruti) still produce 10× errors after the prompt states the
  conversion. The prompt reduces but does not remove the error.
- **Derived growth questions are the weakest metric**: revenue growth 50.0%,
  net-profit growth 44.4%, against EPS 90.0%. They need two figures from the
  same statement, and the second figure is often not retrieved.

## Not counted as model failures

- `q0053` is a timeout, not a wrong answer: it is a 41 s miss in `m1-02` and
  a 500 error in `n1-02`, where it is excluded from the paired n=52 and
  reported separately.
- The 5 warm-up turns are excluded from accuracy and latency but are used, with
  a flag, to complete the three period pairs that straddle the warm-up window.
