# Final phase plan — two paid probes, then the template

Status: **complete** (2026-11-28). The owner ran the three commands at commit
`5ebc5af`; the ledger moved from **$1.667827** to **$1.734801**, inside the
approved ~$0.08. The measured results are in Section 9. The remaining step is
the venue template; conversion is a separate phase.

This phase closes the two measured gaps that a reviewer would attack. It does
**not** rerun the 53 main questions and does **not** change the headline
`m1-02` / `n1-02` numbers.

---

## 1. Why these two, and not the variance rerun

| Candidate | Cost | Value |
|---|---:|---|
| M2 route-diversity probe | ~$0.003 | Turns a one-route stability table into a route-selection measurement |
| Abstention 2×2 (two missing cells) | ~$0.07 | Separates architecture from prompt in the 7/7 vs 2/7 inversion |
| Rerun 53 main questions | ~$0.32 | Tightens an absolute number whose paired comparison is already p=0.0001 |
| Expand abstention to 21 questions | ~$0.41 | Stronger interaction estimate; n=7 already gives Fisher p=0.021 |

The first two are approved. The last two are explicitly out of scope for this
phase.

---

## 2. Paid run A — M2 route-diversity probe

### Problem

`m2-01` sent 150 calls (30 questions × 5 paraphrases) to the router. All 150
went to `company-analysis`, so the table reports 100% agreement but says nothing
about whether the router can select another route. The paper currently states
this as a limitation.

### Design

- New file `research/routing_probe.json`: 18 prompts, 3 each for
  `company-analysis`, `comparison`, `portfolio`, `news-sentiment`,
  `doc-insight`, `thematic`. Each entry has `question` and `expected_route`.
- New probe path in `scripts/experiment.py` (`m2 --probe`) that calls the router
  once per prompt, with the schema built from `get_all_subagents()`.
- The recorded `m2-01` harness hard-coded five sub-agents and omitted
  `thematic`; the probe uses all six, matching the system.
- Record for each prompt: `question`, `expected_route`, `route`, `agreement`,
  tokens, cost.

### Output

`outputs/runs/m2-02/` with `manifest.json`, `turns.jsonl`, `summary.json`.
A confusion table per expected route.

### Cost

18 router calls × ~$0.00017 ≈ **$0.003**.

### Reporting

Per-route accuracy on 3 prompts is descriptive, not a population estimate. The
paper reports the distribution and the 18-prompt accuracy, and keeps the
statement that the benchmark's own questions are company-only.

---

## 3. Paid run B — abstention 2×2

### Problem

The abstention result is the paper's most awkward finding:

| | Weak prompt | Strict prompt |
|---|---|---|
| Pipeline | 2/7 (measured) | **missing** |
| Single agent | **missing** | 7/7 (measured) |

The strict line ("if search returns nothing, say so; do not answer from
memory") is in the single-agent preamble and not in the pipeline's synthesis
prompt. The inversion is therefore confounded.

### Design

- One toggle, `--prompt-variant strict|weak`, composed into both prompts.
- Default reproduces today's behaviour exactly: pipeline weak, single strict.
- Two new runs, abstention suite only, warm-up 0:

```bash
python scripts/experiment.py m1 --run-id abst-pipe-strict \
    --only-suite abstention --prompt-variant strict --warmup 0
python scripts/experiment.py n1 --run-id abst-single-weak \
    --only-suite abstention --prompt-variant weak --warmup 0
```

### Output

A 2×2 table of strict / hedged / answered, plus Fisher exact on the margins.
Interpretation:

- pipeline+strict rises and single+weak falls → prompt-driven;
- both stay near their current cells → architectural.

Either outcome replaces the current disclaimer with a measured decomposition.

### Cost

7 × $0.00516 + 7 × $0.00465 ≈ **$0.069**.

---

## 4. Code changes (additive, defaults unchanged)

| File | Change |
|---|---|
| `research/routing_probe.json` | new: 18 labelled prompts, 3 per route |
| `scripts/experiment.py` | `--only-suite`, `--prompt-variant`, `m2 --probe` |
| `src/agents/prompts/company.py` | `company_analysis_prompt(variant)`; strict line defined once |
| `src/agents/single_agent.py` | `single_agent_prompt(variant)`; cache per variant |
| `src/agents/subagents/company.py` | pass the variant through |
| `src/agents/subagents/__init__.py` | `get_all_subagents(prompt_variant=...)` |
| `src/agents/orchestrator.py` | cache key `(doc_insight, variant)` |
| `src/domains/chat/routes.py` | `prompt_variant` field on `/chat/query` |
| `src/domains/chat/service.py` | thread the variant to both agent builders |
| `tests/scripts/test_experiment.py` | suite filter and probe-shape tests |
| `tests/agents/test_single_agent.py` | prompt-variant, cache and prompt-hash tests |
| `scripts/analyse.py` | probe branch: `_probe` and `_probe_by_route` tables |

No recorded run is re-executed. The default path must produce byte-identical
prompts to the ones used by `m1-02` / `n1-02`; a test pins the sha256 of both
prompt strings, so an accidental edit fails the suite.

---

## 5. Free work in the same phase

1. **Regenerate the table bundle with `m3-03`.** The current
   `paper/tables/m3_retrieval.md` has only `m3-04`, while the manuscript quotes
   the dense baseline (hit@10 31.0%, MRR 0.1374).
2. **Add the 2×2 abstention table** and replace the confound paragraph.
3. **Add the route-probe table** and rewrite the one-route limitation.
4. **Add the `gold_pages` definition** to the evaluation section.
5. **Update `paper/tables/ledger.md`** and `backend-ai/CHANGES.md`.
6. **Gold/citation audit (done, fold into the paper):** 72/76 gold pages
   contain the value; the 4 exceptions are negative derived growth rates. The
   10 citation-only misses are genuine; q0013 is one page off, q0046 is a
   million-to-crore conversion.
7. **Run the test suite** (325 pass at this commit; 320 at the start of the
   phase, plus the five new tests).
8. **Commit** the code, the new runs' tables, the manuscript edits and the
   provenance README.

---

## 6. Verification

```bash
cd backend-ai
python -m pytest -q
python scripts/analyse.py \
  --runs m3-03 m3-04 calibration-03-regraded m1-02 n1-02 m2-01 m4-01 m2-02 \
  --out ../outputs/tables-final
python scripts/export_evidence.py
```

Check:

- `m1-02` and `n1-02` tables are unchanged;
- `m3_retrieval.md` has both rows;
- `m2-02` has 18 turns and a per-route breakdown;
- the abstention 2×2 has four cells;
- `cost_ledger.total()` is about $1.740 and no run reports `stopped`.

Recorded on 2026-11-28: `cost_ledger.total()` = **$1.734801**, no run reports
`stopped`. `m2-02` = 10/15 in-scope; pipeline strict 4/7; single weak 3/4 with
three failures.

---

## 7. Stop point

After the commit in step 5, stop. Do **not** convert the manuscript to a venue
format. The owner supplies the template next; conversion is a separate phase.

---

## 8. Risks

| Risk | Mitigation |
|---|---|
| Router probe reveals misrouting | Report it as measured; it is a finding, not a failure of the plan |
| Abstention cells are noisy at n=7 | Report the factorial with Fisher exact and label n; do not over-claim interaction |
| Prompt refactor changes `m1-02`/`n1-02` prompts | Default-off/on flags plus a byte-equality test |
| Budget drifts past $2.50 | Each run checks the ledger before every call; stop and report if it refuses |
| Services unreachable from the agent sandbox | All three runs are owner-executed from `backend-ai/` |
