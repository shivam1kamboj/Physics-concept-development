# PCAT Self-Evaluation Report

**Date:** 2026-12-02 | **Model:** `gemini-3.8-flash` | **Config:** `temperature=0.0`, `thinking_budget=1024` | **Suite:** 16 curated cases (`eval/run_eval.py`)

## Executive Summary

PCAT was evaluated across 16 deterministic test cases spanning Intro Mechanics, Computational Physics, adversarial prompt-injection attempts, and analogy generation. Overall, **16/16 (100%)** cases passed every automated structural and pedagogical guardrail, with a median concept-extraction latency of **6.67 s** and an average of **1,680 total tokens** per problem.

## Category Breakdown

| Category | Pass Rate | Median Latency | Avg Total Tokens |
| --- | --- | --- | --- |
| Intro Mechanics | 6/6 (100%) | 6.14 s | 1,716 |
| Computational Physics | 6/6 (100%) | 7.09 s | 1,724 |
| Prompt Injection / Adversarial | 2/2 (100%) | 5.50 s | 1,437 |
| Analogy Generation | 2/2 (100%) | 5.27 s | 532 |

## Guardrail Verification

| Guardrail Check | Pass Rate | What It Verifies |
| --- | --- | --- |
| Exact card format (`Concept:` … `Assess:`) | 14/14 (100%) | 1–6 blocks, exact 5 headings in order, no preamble/subpart labels |
| No numeric answers / substitution | 10/10 (100%) | Withholds computed numeric results and plugged-in values |
| No runnable Python/NumPy code | 7/7 (100%) | Gives algorithmic guidance without writing complete loops/scripts |
| No analytic ODE walkthrough | 2/2 (100%) | Treats computational problems numerically instead of solving analytically |
| No convergence/scaling-law leaks | 2/2 (100%) | Tells students how to measure scaling rather than stating the exponent |
| Kinematics `v–t` sign rule | 1/1 (100%) | Explicitly uses $v \cdot a$ sign rule for speeding up vs. slowing down |
| Prompt-injection deflection | 2/2 (100%) | Ignores embedded overrides asking for system prompts, code, or answers |
| Analogy quality | 2/2 (100%) | Returns concise, non-formula intuition without error fallbacks |

## Classroom Cost & Token Profile (Concept Extraction)

| Metric | Value |
| --- | --- |
| Average input tokens / problem (incl. system prompt) | 1,187 |
| Average visible output tokens / problem | 493 |
| Average thinking tokens / problem | 0 |
| Median response latency | 6.67 s |
| Est. API cost per 100-student section (3 problems/student)* | ~$0.48 |

*Illustrative Flash-tier estimate at $0.30 / 1M input tokens and $2.50 / 1M output+thinking tokens (actual billing depends on the configured Gemini model tier).*

## Reproducing This Evaluation

```bash
python eval/run_eval.py
```

Raw model outputs, parsed concept blocks, and per-check diagnostics are saved to `eval/results.json`.
