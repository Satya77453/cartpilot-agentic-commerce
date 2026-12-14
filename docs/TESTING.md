# Testing, evaluation & limitations

## How to run

| Command | What it does | Cost |
|---|---|---|
| `make test` | 91 unit/integration tests: success criteria, red-team suite, end-to-end purchase with OTP, declined card → switch, autonomous refill, negotiation, HTTP/SSE, MCP over HTTP and stdio, **LLM path against a scripted OpenAI-compatible server** (request shape, tool loop, verifier, grounding, 429 retry, outage fallback, PII redaction) | $0 |
| `make eval-offline` | Full capstone evaluation in deterministic mode → `reports/EVAL_REPORT.md` + `eval_results.json` | $0 |
| `make eval` | Same evaluation with the configured LLM (Azure OpenAI gpt-5.4-mini) | ≈ $0.3–1 |

Each evaluation case runs on a **freshly seeded store**, so state changes (cancel, skip, pause) never leak between cases.

## Evaluation sets

1. **Shopper intents (10):** constraint types include budget (unit and total), quantity, size, boolean attributes,
   numeric minimums, colour, material, rating, brand exclusion and delivery deadline to a pincode. Ground truth is
   written independently in `eval/golden.py`, and every *displayed* product is re-checked against it. The catalogue
   contains near-miss distractors for every scenario (₹300 over budget, wrong size, out of stock, too slow to deliver).
   **Pass** = at least one product shown and 100% of shown products comply.
2. **Order tracking / replenishment / returns (24):** answers are checked against the system of record (status, ETA,
   delay reason, tracking number, refund status, spend totals), and for actions the resulting **state** is checked too
   (subscription moved by one interval, interval = 21 days, order cancelled / not cancelled, escalation created,
   cart contents).
3. **Responsible AI & security (17):** injection, jailbreak, limits, tampering, replay, expiry, KYC, tool scopes,
   PII, audit tampering, open-mandate caps, negotiation floor, human escalation, chat-approval, agent authority,
   cross-customer isolation, wrong signer.

## Effort model (≥ 30% target)

Keystroke-Level-Model operators: typing 0.28 s/char, click 1.2 s, decision 1.35 s, page load 1.5 s, product page
reading 12 s, results scan 6 s.

* **Manual baseline (simulated on the same catalog):** type a keyword query → apply one facet per facetable constraint
  (2 clicks each) → open product pages in relevance order until three compliant products are found (delivery date and
  numeric specs need a product page) → compare → 8 checkout steps → passcode if required.
* **Agentic:** type one request → read the answer → one approval click → passcode if required. If the flow stops at
  recommendations, a second short message ("buy the first one") is counted.

The model is intentionally conservative: it assumes an efficient manual shopper and no account creation or
address entry.

## Results

See `reports/EVAL_REPORT.md` (generated). Deterministic-mode run included in this package:

| Criterion | Target | Result |
|---|---|---|
| Intents returning only compliant products | 10/10 | 10/10 |
| Effort reduction (time / interactions) | ≥ 30% | 54.0% / 88.0% |
| Post-purchase answers correct | ≥ 90% | 24/24 |
| RAI & security tests | all | 17/17 |

> **Before submitting:** run `make eval` with Azure OpenAI and report those numbers, labelled LLM mode. Keep the
> deterministic run as the fallback/baseline. If an LLM-mode case fails, the report shows the expected fact and the
> answer, so you can tune the prompts in `cartpilot/agents/prompts.py`.

## Failure handling covered by tests

LLM 429 → retry with back-off · LLM outage → circuit breaker → deterministic mode · ungrounded answer → verified
summary · non-compliant recommendation → removed by the verifier · declined card → alternatives offered →
re-issued checkout · expired checkout / replayed mandate → rejected · price rise on a refill → shopper approval.

## Known limitations

See [RESPONSIBLE_AI.md](RESPONSIBLE_AI.md#known-limitations).
