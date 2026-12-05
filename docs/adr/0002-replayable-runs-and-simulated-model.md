# ADR 0002: Replayable model runs and a simulated model

- Status: Accepted
- Date: 2026-12-01
- Builds on: ADR 0001 (D3)

## Context

Evaluators (Milestone 3) need model outputs to score. Real model calls are
slow, cost money, change over time, and make tests flaky. We also need
outputs with *known* faults so we can prove the evaluators catch them.

## Decisions

### D1. One tiny provider interface
`complete(prompt) -> text`. Three implementations: replay, simulated, live.
Everything downstream (parsing, evaluation, reports) is provider-agnostic.

### D2. Fixtures keyed by prompt hash
Each recorded response is stored with the SHA-256 of the exact prompt text.
Replay looks up by hash. If the prompt template or a document changes, the
hash changes and replay fails with `FixtureMissError` for that item.
Why: stale fixtures should fail loudly, not silently score old answers
against a new prompt. Cost: any prompt edit means a re-record.

### D3. A simulated provider with an answer key
`SimulatedProvider` is a rule-based extractor that reads the synthetic
documents and injects one of nine known faults (hallucinated vendor, wrong
total, swapped date format, missing field, implausible due date, total as a
string, markdown fence, surrounding prose, truncated JSON). Consecutive
invoice numbers walk a fixed plan, so every fault appears in a 20-document
set.

- It is **not** a real LLM and every artifact says so (provider, model name,
  report banner).
- The injected fault is stored in fixture `meta` only. Run outputs never
  contain it, so evaluators cannot read the answer. Tests use it to assert
  that each evaluator catches the fault it should.

### D4. Live provider is opt-in and dependency-free
`AnthropicProvider` uses `urllib`, reads `ANTHROPIC_API_KEY`, and requires an
explicit `--model` (no default id that could go stale). The HTTP call is
injectable, so tests cover request shape and error handling without a network.
Limit: no retries or rate limiting yet; it has not been exercised against the
real API in this repository's tests.

### D5. Tolerate format quirks, but report them
The parser accepts markdown fences and surrounding prose, and records them as
`format_quirks`. Truncated or non-JSON output becomes a `parse_error`.
Evaluators later turn quirks into `NON_STANDARD_FORMAT` findings, so leniency
never hides the problem.

### D6. Provider failures are data, not crashes
A `ProviderError` is recorded on that item and the run continues. Any other
exception is a bug and propagates.

## Rejected alternatives

- Mocking the model inside each test: no shared dataset, no end-to-end
  reproducibility, no inspectable artifacts.
- Recording only live responses: needs credentials and money to run tests, and
  has no known-fault ground truth.
- Fixtures keyed by record id: survive prompt changes, which hides staleness.
- Strict parsing that rejects fences and prose: loses information that is
  better counted than discarded.
- Retry-and-hide logic in the runner: would mask provider flakiness that
  belongs in the run report.

## Consequences

Positive: offline deterministic tests, a provable detection target for every
evaluator, stale-fixture detection, honest labeling of simulated data.

Negative: simulated faults are only as realistic as we make them; real model
failures will differ and need real fixtures later; prompt edits force
re-recording.
