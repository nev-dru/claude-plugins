# Evals and statistics jargon

For prompts that ask an agent to measure, compare or claim an improvement. These stop "it's better" from resting on one run.

Each entry: **Phrase** — what it means. *Example:* a sample prompt.

## Contents
1. Designing an eval
2. Measuring a detector (lint rule, alert, classifier)
3. Is the difference real?
4. Traps in reading data
5. Performance numbers

---

## 1. Designing an eval

**Baseline** — the number to beat, measured the same way.
*Example:* "Before changing anything, record a baseline on the same eval set."

**Golden set / held-out set** — fixed examples with known-good answers, never used for tuning.
*Example:* "Build a 50-case golden set from real MR comments. Hold out 20 that we never tune against."

**Ablation** — remove one piece at a time to see what each contributes.
*Example:* "Run an ablation on the prompt: drop each section in turn and report the score change."

**Paired comparison** — run both versions on the same inputs and compare case by case.
*Example:* "Paired comparison of old vs. new prompt on the same 100 cases. Show wins, losses and ties."

**Rubric** — written scoring criteria with an anchored example for each score.
*Example:* "Write a 1–5 rubric for review-comment quality, with one example per score."

**LLM-as-judge with judge calibration** — a model grades outputs; check its grades against human labels first.
*Example:* "Use an LLM judge, but first calibrate it against 30 cases I've labeled and report agreement."

**Inter-rater agreement (Cohen's kappa)** — how much two graders agree beyond chance.
*Example:* "Report Cohen's kappa between the judge and my labels."

**Error analysis** — read the failures and group them by cause before fixing anything.
*Example:* "Do error analysis on the 23 failures. Cluster them into failure modes with counts."

**Regression eval** — every fixed failure becomes a permanent test case.
*Example:* "Add each fixed failure to the regression eval."

**Data leakage / contamination** — the answer is visible in the input, or test cases leaked into what was tuned on.
*Example:* "Check the eval for leakage: can any case be solved from the file name or a comment alone?"

**Ceiling effect / saturation** — scores so high the eval can't tell versions apart.
*Example:* "We're at 98%. Is this a ceiling effect? Propose harder cases."

**Goodhart's law** — a measure that becomes a target stops measuring what you cared about.
*Example:* "Apply Goodhart's law: how could the agent raise this score without doing better work?"

## 2. Measuring a detector

**Confusion matrix** — true and false positives and negatives in one 2×2 table.
*Example:* "Give me the confusion matrix for this lint rule across the 40 services."

**Precision and recall** — of what it flagged, how much was right; of what it should have flagged, how much it caught.
*Example:* "Report precision and recall separately. Don't merge them into accuracy."

**Base rate** — how common the thing is to begin with; at a low base rate even an accurate detector produces mostly false alarms.
*Example:* "What's the base rate of this bug? Given that, what share of alerts will be real?"

**False positive budget** — the noise level at which people start ignoring the tool.
*Example:* "Set a false positive budget of 1 in 10. Tighten the rule until it meets that."

**Threshold sweep / PR curve** — the trade-off at every cutoff, not one chosen point.
*Example:* "Sweep the threshold and plot the precision-recall curve."

**Calibration** — when it says 80% confident, it's right about 80% of the time.
*Example:* "Bucket the judge's answers by stated confidence and compare to actual accuracy."

## 3. Is the difference real?

**Run-to-run variance** — the same setup scores differently each time; measure that noise first.
*Example:* "Run the baseline 5 times and report the spread before comparing anything."

**Confidence interval** — a range around the number, not just the number.
*Example:* "Report pass rate with a 95% confidence interval."

**Bootstrap** — resample the results to get that interval without assuming a distribution.
*Example:* "Bootstrap the difference in pass rate with 10,000 resamples."

**Effect size** — how big the difference is, not just whether it exists.
*Example:* "Report effect size alongside significance. Is this worth the added complexity?"

**Sample size / power analysis** — how many cases are needed to detect a difference of a given size.
*Example:* "How many eval cases do we need to detect a 5-point improvement reliably?"

**Minimum detectable effect** — the smallest change the current setup could detect.
*Example:* "With 50 cases, what's the minimum detectable effect? Is a 3-point gain just noise?"

**Multiple comparisons** — test 20 variants and one will look good by chance.
*Example:* "We tried 12 prompt variants. Correct for multiple comparisons before declaring a winner."

**Pre-register the metric** — decide what counts as success before looking at results.
*Example:* "State the success metric and threshold now, before running the experiment."

**Regression to the mean** — an extreme result tends to look more normal next time, whatever you changed.
*Example:* "We fixed the worst-scoring service and it improved. Rule out regression to the mean."

## 4. Traps in reading data

**Simpson's paradox** — a trend in the total that reverses inside every subgroup.
*Example:* "Break the result down by service and app version. Check for Simpson's paradox."

**Survivorship bias** — only the cases that made it into the data get counted.
*Example:* "These are only incidents that got a postmortem. What does survivorship bias hide?"

**Selection bias** — the sample isn't representative of what you care about.
*Example:* "The eval cases came from one team's repos. How does selection bias limit the conclusion?"

**Confounder** — a third factor driving both things.
*Example:* "Errors dropped after the deploy, but so did traffic. List the confounders."

**Cherry-picking** — showing only the good examples.
*Example:* "Show me 10 randomly sampled outputs, not the best ones."

## 5. Performance numbers

**Percentiles, not averages (p50/p95/p99)** — averages hide the slow tail.
*Example:* "Report p50, p95 and p99. Never the mean."

**Tail latency** — the slowest requests, which at scale many users hit.
*Example:* "What drives tail latency here? Look at p99.9, not p50."

**Coordinated omission** — a load tester that waits on slow responses under-reports how bad it was.
*Example:* "Does this load test suffer from coordinated omission? Use a fixed arrival rate."

**Warm-up vs. steady state** — discard the cold start.
*Example:* "Throw away the first 30 seconds as warm-up and measure steady state."

**benchstat** — Go's tool for comparing benchmark runs with significance.
*Example:* "Run each benchmark with -count=10 and compare with benchstat. Report only significant changes."

**Error budget (SLO)** — how much failure is allowed before reliability work takes priority.
*Example:* "Given a 99.9% SLO, how much error budget does this rollout risk?"

**Flake rate** — how often a test fails with no code change.
*Example:* "Run the suite 50 times and report the flake rate per test."
