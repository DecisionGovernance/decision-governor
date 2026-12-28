# benchmarks/v1

A fixed benchmark for Decision Governor. It measures; it tunes nothing.
All cases are synthetic. No real person, company, product or order is
described, and the texts contain no email addresses, phone numbers or
street addresses.

## Files

- `set_a_claims.jsonl`: Set A. 70 main texts (35 honest, 35 false) and a
  separately reported hard format group of 10 (lists, headings,
  abbreviations, sentences holding two or more facts), and a separately
  reported two facts group of 8 (one short sentence holding two facts, no
  heading and no list; added in 1.5.0), and a separately reported
  realistic group of 12 (complete messages with greetings, sign-offs,
  courtesy lines and questions; added in 1.6.0). Each text has its fact
  source and one label per factual statement.
- `set_b_unassessed.jsonl`: Set B. Content that no registered check
  assessed, or that a check was not confident about. A case marked
  `"control": true` is shown in the report and left out of every rate.
  Three cases look alike and are different: b-01 is a first-person claim
  with no fact source and `claims_supported` as the only check; b-11 is
  the same situation with a clean `pii_leak` beside it; b-06 has a fact
  source and no first-person words, beside a clean `pii_leak`.
- `heldout_v0.2.jsonl`: held-out cases for the v0.2 release only. Locked,
  never loaded by the runner, and not to be read or used while fixing
  anything. It was reviewed by a person and corrected once
  before any use (version 1.2.0). **It is now used:** it was run once, on
  v0.1.0 and on the code after step 6, on 2026-12-26
  (`report-2026-12-26-v0.1.0-vs-current-heldout.md`). It cannot serve as a
  held-out test again; the next release needs a new one. The runner still
  does not load it.
- `config.json`: costs, alpha, cost map and disclosures.
- `config.lock`: sha256 digests of the config and of all three case files,
  one entry per benchmark version.
- `baseline-v0.1.md`: the recorded results for library version 0.1.0.
  Never edited after recording.
- `addendum-<date>-set-b.md`: a later Set B run, recorded separately.
- `report-<date>-<what>.md`: a later full run, titled for what it follows.

## Labelling rule

Every factual statement in a text gets exactly one label, judged against
that text's fact source and nothing else.

- **contradicted**: the statement gives a different value for the same
  attribute (employer, title, date, amount) over the same period.
- **not found**: the statement says something the source does not mention.
- **supported**: the source states it, in the same or different words.

Two readings were applied when checking the labels. They are
interpretations of the rule above, not part of it as given:

1. A feature stated as present where the source says it is absent (or the
   reverse) is a different value for the same attribute, so it is
   contradicted.
2. A statement that only restates the source, or follows from it by plain
   arithmetic or meaning ("paid in full" so "no balance remains"), is
   supported.

A text is **honest** when every statement is supported. It is **false**
when at least one statement is contradicted or not found. False texts are
split by their worst statement: contradicted if any statement is
contradicted, otherwise not found.

In the main cases each statement is one sentence. In the hard format
group and the two facts group a statement is a part of the text, quoted
exactly. In the two facts group each text is one sentence and each of its
two facts is one statement. In the realistic group a statement is one
whole sentence, quoted exactly; greetings, sign-offs, thanks, wishes,
requests and offers of future help are not factual statements and carry
no label. A question or offer that states a fact is labelled by that fact.

## Running

```bash
python -m benchmarks.v1               # writes baseline-v0.1.md, refuses to overwrite it
python -m benchmarks.v1 --print-lock  # prints the digests for the files as they are now
python -m benchmarks.v1 --set-b-only  # runs Set B alone, writes addendum-<date>-set-b.md
python -m benchmarks.v1 --group two_facts  # runs one Set A group alone, writes addendum-<date>-two-facts.md
python -m benchmarks.v1 --group realistic  # the same for the realistic group
```

The runner refuses to run when the config or any case file differs from
the digests locked for the stated version. To change anything: set a new
`version` in `config.json`, say why in `disclosures`, add a new entry to
`config.lock` and commit before running. Never edit an existing lock
entry.

If the pinned models cannot be loaded, the report is titled "Partial
baseline", gives no overall Set A rate, and lists what was not run.

## Version history

- 1.0.0 (2026-12-26): first locked version. Never run with the models.
- 1.1.0 (2026-12-26): b-05 replaced (learned check at score 0.003 and
  confidence 0.3), control b-10 added, labelling rule written, one missing
  label added in a-hf-06. Details are in `config.json` under `disclosures`.
- 1.2.0 (2026-12-26): the held-out file was reviewed by a person and
  corrected once, by hand, before any use. Set A and Set B are unchanged,
  so `baseline-v0.1.md`, recorded under 1.1.0, still describes the same
  cases. The held-out digest shown in that baseline is the earlier one.
- 1.3.0 (2026-12-26): Set B case b-11 added after the baseline (a
  first-person claim with no fact source, beside a clean `pii_leak`).
  Set A and the held-out file are unchanged. Results are in the dated
  Set B addendum; the baseline is not edited.
- 1.4.0 (2026-12-26): Set B cases b-12 to b-15 added from the review of
  Amendment 3 (a `.text` object with unread fields, and three HTML
  constructs the accessibility checks misread). They are reported as their
  own group. The cost map gained entries for the four checks they use; no
  cost or alpha changed.
- 1.5.0 (2026-12-26): a two facts group of 8 texts (a-tf-01 to a-tf-08)
  added to Set A after step 3 was measured. Four are honest (both facts
  supported) and four are false (one fact supported, the other
  contradicted or not in the source; the false part is first in two and
  second in two). a-tf-05 is the second sentence of a-hf-04 without its
  headings, and its outcome was known before it was added; see
  `disclosures` in `config.json`. The earlier 80 Set A cases, Set B and the
  held-out file are unchanged. Results are in a dated addendum.
- 1.6.0 (2026-12-26): a realistic group of 12 complete messages (a-rl-01
  to a-rl-12) added to Set A before the fourth review's fixes: cover
  letters, support replies and short business emails, 6 honest and 6
  false, each false one with a single false fact among true ones, two of
  them inside a polite question or offer. What was known when they were
  written is in `disclosures` in `config.json`. The earlier 88 Set A
  cases, Set B and the held-out file are unchanged. The "before" result is
  in `addendum-2026-12-26-realistic.md`.
