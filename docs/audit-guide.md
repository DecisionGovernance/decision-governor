# Audit guide

How to export a decision log, verify the export, and read the result. For
someone who has to check a bundle they did not produce.

## Export

```console
$ governor audit export --db decisions.db -o q3_bundle
bundle written to q3_bundle (schema 1.2)
```

- `--from` and `--to` take ISO timestamps and limit the records.
- The output folder must be missing or empty. To replace an earlier export
  add `--replace`. A folder holding any file the tool did not write is
  always refused, and export never deletes such a file.
- The new export is built beside the target, read back with verify, and
  moved into place only then. If anything fails, the old export is left as
  it was.
- A log that holds records of several schema versions is written as one
  bundle per version, in `schema-<version>/` folders, with one index,
  `bundles.json`.
- Export never changes the log.

A bundle holds five files: `records.jsonl`, `schema.json`, `pins.json`
(what each check said about its own configuration and models),
`config.json` and `manifest.json`.

## Verify

```console
$ governor audit verify q3_bundle
```

Verify makes four passes: the hashes, the schema of every record, the
recompute, and the report. The recompute uses its own code
(`instrumentation/_recompute.py`), which imports nothing from the engine or
the policy.

## The three outcomes

| Last line | Exit code | Meaning |
|---|---|---|
| `PASS` | 0 | Every verdict in the bundle was recomputed and matched |
| `INCOMPLETE: ...` | 3 | Nothing wrong was found, but at least one verdict was not fully recomputed, or the bundle holds no records |
| `FAIL` | 1 | A problem with the bundle, or a stored value that does not match the recompute |

Treat INCOMPLETE as "not verified", not as "passed".

### When a verdict cannot be fully recomputed

- The costs were redacted from the bundle.
- The policy is a class of your own, which the verifier does not know.

For such a verdict verify checks what the stored fields allow: the verdict
may not be more permissive than the stored per-check decisions and the
assessment rule allow, and `decided_by` must be consistent with them.

Two changes are **not** detected on an INCOMPLETE bundle:

- a verdict loosened where only the gate-level price made it strict;
- per-check decisions rewritten to agree with a loosened verdict.

### What FAIL names

A file whose hash does not match, a missing or unexpected file, a record
that does not fit its schema, a missing or malformed policy parameter, a
bundle the index does not list, or a mismatch such as:

```text
MISMATCH 3f2a...: decision stored='allow' recomputed='abstain'
```

## What a bundle proves

- The hashes are SHA-256 digests kept in the bundle. They are not
  signatures. Anyone who can edit a bundle can re-seal it.
- So the hashes show that the files were not changed by accident or in
  part since they were sealed. They show nothing about who sealed them.
- On a PASS bundle, a changed verdict, score or assessment is found unless
  the other stored fields were changed to agree with it.
- If you need to know who produced a bundle, sign it yourself, or keep its
  `bundle_sha256` (in `manifest.json`) somewhere the producer cannot write.

## Results from models

A check that uses a model is verified from its stored result. The models
are not in the bundle and are not run again. The report says how many such
results there were.

## Redacted exports

```console
$ governor audit export --db decisions.db -o shared_bundle --redact-costs
```

A redacted export holds no cost value in any file. Cost names stay, with
null values. Every number worked out from a cost is removed, and so is any
evidence line, scale path or outcome note whose text prints one. A
redacted bundle under `CVaRPolicy` verifies as INCOMPLETE.

Limits: a score beside its verdict still hints at the range a cost lies
in. A line that happens to contain the same number as a cost is removed
with it.

## Records of different ages

- **Schema 1.0** (written by 0.1.0): no assessment data. Verified under
  the 1.0 rules, with risk as score times confidence. The report says so.
- **Schema 1.1**: assessment data, risk as score times confidence.
- **Schema 1.2** (written by 0.2.0): risk is the score alone, with a
  minimum confidence.

A record is always recomputed under the rule it was written with. When two
verdict costs are within 1e-9 of each other, a 1.2 record must hold the
stricter verdict; for 1.0 and 1.1 records either tied verdict is accepted
and the report says how many records that applied to.

## Personal data

Evidence is masked when a record is written, and again on every exported
copy, with the patterns the library recognises. Three things to know:

- A log written by 0.1.0 can hold personal data unmasked. The export masks
  what the patterns recognise; the log itself still holds it.
- Custom terms in older records are not masked on export, because the
  terms of the gate that wrote them are not known then.
- Personal data that no pattern and no term matches is stored as written.

## Bundles made by 0.1.0

- A bundle exported with `--redact-costs` by 0.1.0 still holds the costs in
  every record. Verify prints a warning for it. Export it again.
- A PASS printed by 0.1.0 for a redacted or custom-policy bundle did not
  recompute its verdicts. Verify it again with 0.2.0.
