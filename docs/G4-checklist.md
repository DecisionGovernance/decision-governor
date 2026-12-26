# Card G-4 — execution record (Instrumentation)

**Registry window: Aug 1–4. Gate: the audit round-trip. Floor card (only actuarial.py may descope, to experimental status).**

## Execution checklist

Record writer (log.py):
- [x] DecisionLog bound via Governor(log=...) — the G-1 seam consumed, no caller changes
- [x] Record serializes to frozen schema v1.0; risk block includes gate_cvar, decided_by
      (per_check|aggregate|ceiling), allow_barred_by_ceiling, ceiling_fraction,
      enumeration mode (exact_2k|comonotonic_bound)
- [x] context_digest = sha256 over canonical JSON (sorted keys); raw context NEVER stored — test asserts absence
- [x] Check entries reference describe() output (model pins ride along)
- [x] Sink protocol (write/read/query) + SQLiteSink (default) + JsonlSink; Postgres confirmed OUT (parking)
- [x] Atomic per-record writes; LogWriteError is loud; verdict still returns to caller

Outcome callback:
- [x] report_outcome(record_id, ok, detail) — idempotent, last-write-wins, revision counter
- [x] UnknownRecord actionable error; conventional keys documented (user_edit_distance, employer_response)

Audit CLI (the `governor` console script):
- [x] export: records.jsonl + schema.json + pins.json + config.json (--redact-costs flag) + manifest.json (per-file sha256 + bundle sha256 + tool version + timestamp)
- [x] verify: hash recompute → schema validation → deterministic re-derivation incl.
      max(D_det,D_all) and ceiling logic → stored-vs-recomputed comparison
- [x] Output format exactly: "N records · N deterministic verdicts recomputed · M mismatches · pins listed · config digest matches · PASS/FAIL"; exit 0 only on PASS
- [x] Verify states explicitly: model-backed checks re-verified from stored results, not re-run

Monitor hook:
- [x] gov.monitor(sink, every=...) — rates by decision, per-check triggers, abstention-trend flag,
      outcome-reported fraction, credibility-weighted context rates (Z shown)
- [x] TelegramSink (HTTP, no SDK) + CallbackSink for tests; scheduling documented as caller's job

actuarial.py (EXPERIMENTAL marker in module docstring):
- [x] ibnr_ultimate: chain-ladder over reporting delays; factors exposed; synthetic-data tests
- [x] time_to_outcome: Kaplan-Meier with censoring; median + dormant-after quantile;
      docstring states "Cox covariates: v0.2"

## Gate (run and record)

- [x] Round-trip: suite-exported bundle verifies with ZERO mismatches
- [x] Mutation test: flipped decision in copied bundle is CAUGHT (record_id + fields printed)

**Gate result:** PASS — **Date:** July 28, 2026 (four days ahead of the Aug 1–4 window) — **Descopes taken:** none (actuarial stayed in, experimental as planned; Postgres was pre-parked)

**Notes / resolutions (with reasons):**

1. Module naming: the record writer landed as instrumentation/canonical.py
   + records.py + sinks.py rather than a single log.py — canonical
   serialization needed to be its own import-from-both-sides module
   (precision trap #1), which pulled the split. Behavior as specified.
2. Enumeration mode values are "exact" | "comonotonic_bound" (not
   "exact_2k") — the record's meaning is identical; the walkthrough's
   name for the exact mode carried an implementation detail (2^k) the
   field doesn't need.
3. "Verdict still returns to caller" refined per the walkthrough: a
   failed write RAISES LogWriteError with the fully-formed verdict
   attached (err.verdict) — loud, but not lossy. A caller who catches
   it still has the decision.
4. Monitor is a pure function (snapshot over sink.query()) plus
   notification sinks, not gov.monitor(every=...) — per the walkthrough
   refinement: scheduling is the caller's job (cron example in the
   docstring), so the SDK owns arithmetic, not timers.
5. decided_by tri-state landed as committed at Sunday Review 1: the
   engine emits per_check | aggregate | ceiling with the
   most-structural-wins precedence (ceiling = the no-deterministic-
   evidence cap exclusively), and the three per-value fixtures exist —
   including the subtle per_check case where the deontic bar makes the
   per-check verdict stricter than the gate's economic argmin.
6. The verifier is an independent re-derivation (_recompute.py imports
   pure math only, never the Governor or risk.cvar) — a verifier that
   shares the engine's code shares its bugs. The mutation test proves
   the recompute pass catches a flipped decision even when the
   adversary regenerates all manifest hashes; the plain-tamper case is
   caught by pass 1.
7. bundle_sha256 recipe is stated in-band
   ("bundle_hash_recipe": "sha256(canonical_bytes(files))") and a test
   re-derives it from the manifest alone — "check our math", not
   "trust our tool".
8. Robustness fix found by the suite: verify() on a bundle missing a
   manifest-listed file now fails with pass-1 specifics instead of
   crashing in pass 3.
9. The compliance profile flipped as designed: decision_logging joined
   SDK_CAPABILITIES, its RMF rows (MEASURE-2.8, MANAGE-4.1) render
   covered, and the G-3 honesty test now asserts the flip; the
   adversarial toolkit stays not_covered until G-5 is real.

Gate evidence (July 28, 2026): full suite 123 passed, ruff clean, mypy
clean (strict on core/ and risk/), coverage 95%. The round-trip bundle
contains one record per decided_by value, a reported outcome
(revision-counted), and a model-backed check re-verified from stored
results; verify reports zero mismatches and PASS; the mutation test
FAILs naming the tampered record and the differing field. The fintech
demo's "N records · 0 mismatches" line is now a runnable artifact.

## Addendum, December 26, 2026: verify has three outcomes

The acceptance line above reads "PASS/FAIL". Since this date `governor
audit verify` returns one of three outcomes, by the maintainer's direction
(no registry amendment: the record schema and every frozen contract are
unchanged).

- PASS, exit 0: every verdict in the bundle was fully recomputed and matched.
- INCOMPLETE, exit 3: nothing wrong was found, but at least one verdict was
  not fully recomputed (costs redacted, a custom policy class, a check with
  no mapped cost), or the bundle holds no records. The last line of the
  report gives the count and the reason.
- FAIL, exit 1: a problem or a mismatch.

Why: review item "resolution 1" above (a flipped decision is caught even
when the manifest is regenerated) held only for bundles whose verdicts were
recomputed. On a redacted or custom-policy bundle nothing was recomputed and
the report still said PASS. Four cases were reproduced first, each printing
PASS: a stored ABSTAIN changed to ALLOW and re-sealed, with redacted costs
and with a custom policy; a custom-policy SCALE holding a not_assessed check
changed to ALLOW; a stale single bundle left beside per-version bundles; and
a per-version bundle with its manifest deleted.

Resolution: `tests/test_verify_complete.py` (52 tests), and a fixture test
for the README's audit console block in `tests/test_readme.py`. Export refuses a
non-empty folder without `--replace`, builds and reads back the new export
before swapping it in, and never deletes a file it did not write. A
multi-bundle export carries one index, `bundles.json`. The hashes are
stated to be digests, not signatures, in the report and the README.

Gate evidence (December 26, 2026): full suite 586 passed, ruff clean, mypy
clean, coverage 95%. 25 mutations of the new verify and export paths were
applied to a temporary copy; 24 were caught on the first run, the one
survivor (the no-assessed-deterministic ceiling inside the floor) got a
test, and was then caught.

Found here: `--redact-costs` (the flag in the export line of the
deliverables above) removed cost values from `config.json` only. The
records still carried them, so the G-4 deliverable "config.json
(--redact-costs flag)" was met as written and did not do what its name
says.

## Addendum, December 26, 2026: redacted exports hold no costs

Resolution of the finding above. With `--redact-costs`, each record is
copied and redacted by allowlist before the bundle is written; the log is
not changed. `tests/test_redaction.py` (29 tests) exports with costs
7777.25 and 3.125 and searches every file in the bundle for them and for
every value derived from them. Verify warns, without changing its status,
when a bundle marked as redacted still holds costs. Redacted bundles made
by v0.1.0 contain the costs and are to be exported again (CHANGELOG,
Security). No record schema change was needed.

Gate evidence (December 26, 2026): full suite 615 passed, ruff clean, mypy
clean, coverage 95%. 17 mutations of the redaction paths were applied to a
temporary copy; 13 were caught on the first run, and the 4 survivors (scale
path, derived values in evidence, a price inside a kept text field, a
signed number) each got a test and were then caught.

Registry Amendment 4 (December 26, 2026): record schema 1.2. The risk
block carries `min_confidence` and `low_confidence` (each check below the
minimum, with its confidence). Verify recomputes 1.0 and 1.1 bundles with
score times confidence and 1.2 bundles with the score alone, and says which
in its report; a real 1.1 bundle from commit 169b4ec is kept as a fixture.
The minimum-confidence clause and the stored list are checked on every 1.2
record, including INCOMPLETE bundles. Thirteen tests that named 1.1 as the
current version now name 1.2. Evidence: full suite 981 passed; 29 mutations
of the new paths applied to a temporary copy, all caught by
`tests/test_confidence.py`.

Monitor (December 26, 2026): `snapshot()` counts not-assessed, partial and
low-confidence results per check, so an LLM judge outage or a check that
raised is visible. No record schema change. Full suite 1044 passed.
