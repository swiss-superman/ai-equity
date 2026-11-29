# Reader's explanation

This file explains the IEEE paper (`paper/minerva_ieee.tex`) for a human reader.
It is not part of the paper. It says what each number means, what each experiment
was testing, and what the paper does not claim.

The paper describes the system as it exists in this repository. It does not
compare the current system against an earlier design. That comparison, and the
list of bugs fixed to reach the current behaviour, is in `research/REFACTORING.md`
and `backend-ai/CHANGES.md`.

All numbers here come from the run records and evidence files listed in
`paper/evidence/README.md`.

## 1. How to read the numbers

The paper reports three accuracies, and they are not the same thing.

- **Numeric accuracy**: the answer contains the right figure. It does not matter
  which page is cited.
- **Page accuracy**: the gold page appears in the answer, either in the prose or
  in the source list that the system appends. It does not matter whether the
  figure is right.
- **Joint accuracy**: the number is right and the page is right. This is the
  headline number.

A system can score well on one and badly on another. That is the point of
measuring all three. The paper separates the two sources of a page match, because
they measure different things: a page in the prose is the model's own citation;
the source list is written by code from the pages the tools returned.

## 2. The conclusion in plain words

Imagine one student and a team of students answering questions from a 500-page
annual report.

Both get the same number of numbers right. The team is not better at the
arithmetic. But the team's answer is much more likely to contain the page where
the number came from: when its prose omits the page, a list of the pages it read
is appended to the answer. The single student writes a page into the prose more
often, but usually the wrong one. So the team is not smarter at maths, and its
model is not better at citing. It is better at making sure the page reaches you.

The bigger problem is finding the right page in the first place. Even after
reranking, the correct page is in the top 10 search results only about 59% of the
time. A perfect answer-writer cannot answer the other 41% from what it was given.

One more small result: when the report does not contain the year we asked about,
the single student is better at saying "I don't know" than the team. Giving the
team the same instruction helps a little but does not close the gap. That test has
seven questions per cell, so the paper reports the direction, not a proven
difference.

Bottom line: more agents buy provenance - the right page reaches the answer -
not arithmetic. Finding the right page is the bottleneck.

## 3. "Not better at arithmetic" - what that means

On the 52 questions that both systems answered:

| | Right number | Right page | Both right |
|---|---:|---:|---:|
| Multi-agent | 38/52 (73.1%) | 29/52 (55.8%) | 27/52 (51.9%) |
| Single agent | 38/52 (73.1%) | 12/52 (23.1%) | 10/52 (19.2%) |

The gap in "both right" is 17 questions. The gap in "right page" is also 17
questions. The gap in "right number" is zero.

So the whole 32.7-point difference is the page step. Nothing is left over for
arithmetic. In the prose alone the pipeline is behind: 0 of 52 against 6 of 52.

Two more details make this stronger.

- On the 33 questions where both systems had the right number, the pipeline's
  answer contained the correct page 23 times and the single agent's 9 times. In
  the prose alone it is 0 and 5.
- On the numbers alone, the systems trade wins evenly: 5 questions where only the
  pipeline had the right number, and 5 where only the single agent did.

That is a clean null result, not a small win in either direction.

### Why the page reaches the answer more often

The pipeline does not have better tools, and its model does not cite better. The
single agent has the same model, the same six company tools, the calculator and
the same company prompt. What differs is what happens after the answer is
written. The pipeline's retrieval records the pages it read, and when the prose
names no page, code appends that list to the answer. The single agent writes a
page into its prose more often, but it tends to write a page it read earlier,
such as a financial-highlights or MD&A page instead of the statement page.

So the pipeline's advantage is that the right page is more likely to be in front
of you, not that the model is better at citing. The experiment measures the
difference. It does not isolate the cause.

### What it does not prove

- It does not prove orchestration cannot help arithmetic in some other setting. It
  says that here, with the same model and the same retrieval, the numbers came out
  the same.
- Both systems still get the number wrong about 27% of the time, and those
  failures are largely shared. Of the 26 misses, 4 are consolidated-versus-
  standalone basis errors, 6 are wrong-line or calculation errors and 2 are
  unit/scale errors. Adding agents does not fix those.
- Page accuracy is not a substitute for numeric accuracy. In each system, 2
  answers carry the right page with the wrong number.
- The significance test treats the 52 questions as independent, and they are
  not: 40 come in 20 same-company, same-metric year pairs and 18 are growth
  questions built from the level values. So *p* = 0.0001 is optimistic. The
  direction is still robust: the pipeline wins more questions than it loses in
  all seven companies, and a sign test over the seven companies gives *p* ≈ 0.016.

## 4. The experiments

| Experiment | What we did | Hypothesis | Result | What it means |
|---|---|---|---|---|
| Gold build and audit | Read revenue, net profit and basic EPS from the Statement of Profit and Loss using PDF word coordinates, converted to crore, dropped ambiguous and restated rows. | Gold can be built from the filings without human labels. | 58 main questions (21 derived), 10 controls, 7 abstention. 76 gold page checks: 72 pages contain the printed value; the 4 exceptions are negative growth rates, which are derived and printed nowhere. | The gold is programmatic and auditable. It is limited to figures readable from a statement row. |
| M1-02 | Ran the multi-agent pipeline on 75 turns: 58 main, 10 controls, 7 abstention. The first 5 main turns were warm-up and excluded. | Can the pipeline get both the number and the page right? | 27/53 main correct (50.9%). Numeric 71.7%, page 54.7%. | The pipeline often has the right number; its prose rarely names the page, which comes from the source list. |
| N1-02 | Ran one ReAct agent with the same model, the same six company tools plus the resolver, and the same company prompt. 75 turns; one UltraTech profit-growth question failed, leaving 52 measured main turns. | Does a single agent with the same tools and model do as well? | 10/52 correct (19.2%). Numeric 73.1%, page 23.1%. | The single agent finds numbers at the same rate; it names a page in most answers but usually the wrong one. |
| Paired comparison | Paired M1-02 and N1-02 on the 52 questions both answered, with an exact McNemar test on the discordant pairs. | Is the pipeline's advantage real on the same questions? | 51.9% versus 19.2%, +32.7 points, p = 0.0001. Numeric 73.1% for both. Page 55.8% versus 23.1%. 18 questions correct only for the pipeline, 1 only for the single agent, 9 for both. | The gain is entirely page grounding, and it comes from the source list rather than the prose. The pipeline does not extract better numbers. |
| M3-03 | Dense retrieval on all 58 questions at depth 50, with no chat call. | Does dense retrieval alone put the gold page in the top 10? | hit@1 8.6%, hit@5 13.8%, hit@10 31.0%, MRR@10 0.1374. The gold value is in the top 50 for 81.1% of the 37 numeric questions. | Dense ranking is weak at the page level even when the value is somewhere in the candidate pool. |
| M3-04 | BM25 rerank over the same 50 dense candidates, returning the top 10. No reindex, no second embedding call. | Does reranking the same candidates improve the page rank? | hit@1 15.5%, hit@5 55.2%, hit@10 58.6% (34/58), MRR@10 0.3219. Value@10 75.7% (28/37), page@10 53.4%. | Reranking improves ranking, not recall. 24 questions still have the gold page outside the top 10. |
| M2-01 | Took 30 base company questions and rewrote each five ways: original, paraphrase, typo, ticker only, Hinglish. 150 router calls. | Does the router give the same route when the question is reworded? | All 150 calls routed to company-analysis; 100% top-1 agreement. | The router is stable for single-company questions. This is a stability result, not a routing-accuracy result. |
| M2-02 | Wrote 18 prompts before any call, three per specialist route, and sent them to the router alone. | Does the router pick the right specialist for each route? | Company 3/3, portfolio 3/3, news 3/3, comparison 0/3, thematic 1/3. Document prompts excluded because no document was in scope. In-scope total 10/15 (66.7%); raw 9/18 because the probe used the wrong label for the thematic route. | The router handles single-company, portfolio and news well. It sends comparison questions to the company route. |
| M4-01 | Injected six faults: unknown ticker, malformed company ID, missing file, corrupt PDF, embedding failure, company with no filing. | Do failures show up as errors instead of silent wrong answers? | 5 of 6 produced an explicit error. The no-filing case returned an empty result, which is the correct behaviour. | Most failures are visible. "No filing" looks like "no results", but that is the right result. |
| Abstention 2x2 | Crossed architecture (pipeline versus single agent) with the "do not answer from memory" instruction (with versus without). Seven FY2019 questions per cell. | Is the single agent's better abstention caused by the prompt or by the architecture? | Pipeline weak 2/7 strict; pipeline strict 4/7; single weak 4/7 with 2 failed turns; single strict 7/7. Fisher exact: 0.59, 0.42, 0.19, 0.24. | The prompt moves the pipeline from 2/7 to 4/7 but does not close the gap. The gap is not explained by the prompt alone. The two single-weak failures were the agent reaching the recursion limit. |
| Failure analysis | Read all 26 main-set misses and coded them by hand. | What kinds of errors dominate? | 10 right number with the gold page absent, 4 consolidated versus standalone, 6 wrong line or calculation, 2 unit/scale, 4 retrieval or abstention. | The dominant failure is provenance, not arithmetic. This matches the paired result. |
| Cost and latency | Read the paid-call ledger and the run latencies. | What does the system cost and how slow is it? | $1.751407 total over 492 entries. M1-02 $0.424710; N1-02 $0.382449; indexing $0.1575. Main-set cost per query $0.005962 versus $0.005224. p50 18.6 s versus 8.9 s on the paired set. | The pipeline is about twice as slow and about 14% more expensive per query. |

## 5. Why the gold is programmatic

The gold values and pages are read from the statement pages of the PDFs using raw
word coordinates, and converted to crore. No analyst or paid annotator wrote them.
This matters because a human-labelled gold would make the benchmark expensive to
extend and hard to audit.

The rules are narrow on purpose:

- Only the Statement of Profit and Loss is read.
- Basic EPS outranks diluted EPS.
- Ambiguous rows are dropped.
- Growth and period pairs are dropped when the comparative year was restated.
- Net profit accepts either the total or the attributable figure.

The audit checked 76 gold pages against the printed PDF. 72 contain the value. The
4 exceptions are negative growth rates, which are computed and printed nowhere.

## 6. Corrections made while drafting

These are the changes made after the first draft, all reflected in the paper.

- **Scope wording.** The scope section no longer refers to an earlier system
  design. It states only what this repository contains and what was measured.
- **Recursion limit.** The two HTTP 500 turns in the single-agent weak-prompt cell
  were caused by the agent reaching the recursion limit of 50 graph steps, not by
  a transport error.
- **NSE source.** The corpus page
  `https://www.nseindia.in/companies-listing/corporate-filings-annual-reports` is
  now a reference and is cited where the corpus is introduced.
- **Demo corpus sentence.** The paper no longer mentions the development demo
  corpus or its synthetic rows. It says only that the benchmark companies have no
  structured financial rows, so the filing is the only path to an answer.
- **Meta phrasing.** Sentences that read like notes to the author, such as "the
  narrow claim" and "a paper that reported only the confounded comparison", were
  rewritten as plain statements.
- **M2-01 count.** The sentence said one base question was rewritten five ways.
  It is 30 base questions, each rewritten five ways, giving 150 calls.
- **arXiv identifiers.** FinQA is `2109.00122` and ConvFinQA is `2210.03849`.

## 7. References

The bibliography covers prior work, not the software stack.

| Reference | Why it is cited |
|---|---|
| Lewis et al., RAG | The retrieval-augmented design the system follows. |
| Gao et al., RAG survey | Broader context for retrieval-augmented generation. |
| Chen et al., FinQA | Financial QA over filings, the closest task. |
| Chen et al., ConvFinQA | Conversational financial QA, the multi-turn relative. |
| Yao et al., ReAct | The single-agent baseline is a ReAct loop. |
| Wei et al., chain of thought | Reasoning style the agents use. |
| Wu et al., AutoGen | Multi-agent orchestration as a design pattern. |
| Hong et al., MetaGPT | Role-specialised agents, the pattern the router follows. |
| Robertson and Zaragoza, BM25 | The reranker used in M3-04. |
| Thakur et al., BEIR | Retrieval evaluation practice. |
| Es et al., RAGAS | Evaluation of retrieval-augmented systems. |
| McNemar (1947) | The exact test on the paired comparison. |
| Fisher (1935) | The exact test on the abstention cells. |
| Manning, Raghavan and Schutze | Definition of hit@k and MRR. |
| NSE (2026) | The source of the annual reports. |

Qdrant, LangGraph, deepagents, PyMuPDF, pdfplumber and the OpenAI models are named
in a footnote with verified URLs, so the numbered list stays about prior work.

## 8. Figures

The paper now has two figures, drawn with `pgfplots` inside the `.tex`, so the
file stays self-contained and Overleaf needs nothing else.

- **Figure 1** is a grouped bar chart of the paired comparison: joint, numeric and
  page accuracy for the multi-agent pipeline and the single agent. It shows the
  equal numeric bars and the 32.7-point joint gap in one glance.
- **Figure 2** is a stacked bar chart of the abstention 2x2: strict, hedged,
  answered and failed for each of the four cells. It shows the two failed
  single-agent turns and the prompt shift.

Every table was kept. The figures repeat the tables rather than replace them, so
the exact counts and the p-values stay in the text.

If more figures are wanted later, the alternative is a Matplotlib script that
reads `paper/evidence/ablation_pairs.csv` and
`paper/evidence/abstention_2x2.csv` and writes column-width PDFs. That keeps the
figures tied to the data files, but it adds files to upload alongside the `.tex`.

Which other tables would make good figures:

- Failure taxonomy: horizontal bars. Citation-only dominates.
- Accuracy by company: bars annotated with n, because the samples are small.
- Retrieval: bars at k = 10 only. Do not draw a line across k, because the two
  runs use different depths and coverage is not comparable across k.

## 9. Limits

The paper must not claim more than this.

- The benchmark is 58 questions over 7 companies and 2 years. It is small.
- Gold is limited to three metrics that can be read from a statement row.
- Retrieval is measured at the page level, not at the answer level.
- Comparison, thematic and portfolio routes were measured for route selection, not
  for answer accuracy.
- The abstention cells have 7 questions each and one cell has 4 completed turns. No
  cell difference is significant.
- Provider and model are fixed at OpenAI `gpt-4o-mini` with
  `text-embedding-3-small`. The results do not transfer to other models without a
  re-run.
