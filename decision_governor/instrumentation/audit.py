"""Audit export and verify: the bundle, and the round-trip that is the
G-4 gate.

The bundle hash recipe (precision trap #2): bundle_sha256 is computed
over the CANONICAL SERIALIZATION of the file-hash mapping — never over
concatenated file bytes — and the manifest states the recipe in-band
("bundle_hash_recipe") so an independent implementer can verify without
reading this source. "Check our math", not "trust our tool".

What the hashes are, and are not. They are plain SHA-256 digests kept in
the bundle itself, not signatures: anyone who can edit a bundle can
re-seal it. They show that the files are the ones the manifest lists and
were not changed by accident or in part. They prove nothing about who
wrote the bundle. What verify adds is the recompute: a re-sealed bundle
still has to be consistent with the decision rules, as far as its stored
fields allow those rules to be re-run. Where they do not (costs redacted,
a policy the verifier does not know), verify says INCOMPLETE, never PASS.
"""
from __future__ import annotations

import json
import math
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import Any

from decision_governor import __version__
from decision_governor.instrumentation import _recompute
from decision_governor.instrumentation.canonical import canonical_bytes, sha256_hex
from decision_governor.instrumentation.errors import ExportRefused
from decision_governor.instrumentation.records import masked_copy, now_iso
from decision_governor.instrumentation.redaction import cost_leftovers, redact_record
from decision_governor.instrumentation.schema import (
    SCHEMA_VERSION,
    SCHEMAS,
    validate_record,
)
from decision_governor.instrumentation.sinks import Sink

BUNDLE_HASH_RECIPE = "sha256(canonical_bytes(files))"
_BUNDLE_FILES = ("records.jsonl", "schema.json", "pins.json", "config.json")
_MANIFEST = "manifest.json"
# The one index of a multi-bundle export: every bundle folder, its schema
# version, record count and bundle hash.
INDEX_NAME = "bundles.json"
INDEX_VERSION = 1
_BUNDLE_DIR_PREFIX = "schema-"
# Every file name an export writes. Nothing else is ever deleted.
_OWN_FILES = frozenset({*_BUNDLE_FILES, _MANIFEST})
HASHES_NOTE = (
    "hashes are not signatures: they show the files are unchanged since they "
    "were sealed, not who sealed them"
)


def bundle_dir_name(version: str) -> str:
    return f"{_BUNDLE_DIR_PREFIX}{version}"


def _looks_like_bundle_folder(path: Path) -> bool:
    """A folder an export would write, or one holding bundle files."""
    if not path.is_dir():
        return False
    if path.name.startswith(_BUNDLE_DIR_PREFIX):
        return True
    return any((path / name).exists() for name in (*_OWN_FILES, INDEX_NAME))


def _existing_export(out: Path) -> tuple[list[Path], list[str]]:
    """(files an earlier export wrote, everything else) inside `out`.

    "Wrote" is decided by name and place only: the bundle files and the
    index at the top level, and the bundle files inside a schema-<v>
    folder. Anything else is somebody else's and is never deleted.
    """
    ours: list[Path] = []
    foreign: list[str] = []
    for child in sorted(out.iterdir()):
        if child.is_file() and (child.name in _OWN_FILES or child.name == INDEX_NAME):
            ours.append(child)
        elif child.is_dir() and child.name.startswith(_BUNDLE_DIR_PREFIX):
            for inner in sorted(child.iterdir()):
                if inner.is_file() and inner.name in _OWN_FILES:
                    ours.append(inner)
                else:
                    foreign.append(f"{child.name}/{inner.name}")
        else:
            foreign.append(child.name)
    return ours, foreign


def _remove_export(folder: Path, files: Iterable[Path]) -> None:
    """Delete exactly `files`, then any folder that became empty."""
    parents = set()
    for path in files:
        parents.add(path.parent)
        path.unlink(missing_ok=True)
    for parent in sorted(parents, key=lambda item: len(item.parts), reverse=True):
        try:
            parent.rmdir()
        except OSError:
            pass  # not empty: something else is in it, leave it
    if folder.exists():
        try:
            folder.rmdir()
        except OSError:
            pass


def _write_export(
    grouped: Mapping[str, list[dict[str, Any]]], out: Path, redact_costs: bool
) -> dict[str, Path]:
    """Write every bundle under `out`, and the index when there are several."""
    if len(grouped) == 1:
        ((version, records),) = grouped.items()
        return {version: _write_bundle(records, out, version, redact_costs)}
    written = {
        version: _write_bundle(records, out / bundle_dir_name(version), version, redact_costs)
        for version, records in sorted(grouped.items())
    }
    entries = []
    for version, path in written.items():
        manifest = json.loads((path / _MANIFEST).read_text(encoding="utf-8"))
        entries.append({
            "path": path.name,
            "schema_version": version,
            "record_count": manifest["record_count"],
            "bundle_sha256": manifest["bundle_sha256"],
        })
    index = {
        "index_version": INDEX_VERSION,
        "tool_version": __version__,
        "exported_at": now_iso(),
        "bundles": entries,
    }
    (out / INDEX_NAME).write_bytes(canonical_bytes(index))
    return written


def export_all(
    sink: Sink,
    out_dir: str | Path,
    from_ts: str | None = None,
    to_ts: str | None = None,
    redact_costs: bool = False,
    replace: bool = False,
) -> dict[str, Path]:
    """Write one audit bundle per record schema version: {version: path}.

    A bundle is single-version, so each can be verified under the rules
    its records were decided under. A log holding one version (the usual
    case) yields one bundle at `out_dir` itself. A log that spans versions
    (a deployment upgraded mid-log) yields `out_dir/schema-<version>/` for
    each, listed in one index, `out_dir/bundles.json`.

    `out_dir` must be missing or empty. A folder that already holds an
    export is refused unless `replace=True`, and a folder holding anything
    this tool did not write is always refused: export never deletes a file
    it did not create, and never leaves an old bundle beside a new one.

    The export is built in a temporary folder beside `out_dir`, read back
    with verify, and only then moved into place. If anything fails before
    that, `out_dir` is exactly as it was. Raises ExportRefused when it
    declines to write.
    """
    out = Path(out_dir)
    ours: list[Path] = []
    if out.exists():
        if not out.is_dir():
            raise ExportRefused(f"{out} exists and is not a folder. Nothing was written.")
        ours, foreign = _existing_export(out)
        if foreign:
            raise ExportRefused(
                f"{out} holds files this tool did not write: {', '.join(foreign)}. "
                "Export never deletes them. Nothing was written: choose a new or "
                "empty folder."
            )
        if ours and not replace:
            raise ExportRefused(
                f"{out} already holds an export. Nothing was written: choose a new "
                "or empty folder, or pass replace=True (--replace on the command "
                "line) to replace it."
            )

    grouped: dict[str, list[dict[str, Any]]] = {}
    for record in sink.query(from_ts=from_ts, to_ts=to_ts):
        declared = record.get("schema_version")
        # A record with an unknown version travels with the current schema,
        # where verify will name it as a problem instead of dropping it.
        version = declared if declared in SCHEMAS else SCHEMA_VERSION
        grouped.setdefault(version, []).append(record)
    if not grouped:
        grouped[SCHEMA_VERSION] = []

    out.parent.mkdir(parents=True, exist_ok=True)
    token = uuid.uuid4().hex[:8]
    stage = out.parent / f".{out.name}.export-{token}.tmp"
    backup = out.parent / f".{out.name}.replaced-{token}.tmp"
    try:
        staged = _write_export(grouped, stage, redact_costs)
        # Read it back before it replaces anything. INCOMPLETE is a fair
        # result for a redacted or empty export; FAIL means it is broken.
        broken = [
            problem
            for result in verify_all(stage).values() if result.status == "FAIL"
            for problem in (*result.problems, *(m["record_id"] for m in result.mismatches))
        ]
        if broken:
            raise ExportRefused(
                "the new export did not read back cleanly, so it was discarded and "
                f"{out} was left as it was: " + "; ".join(str(item) for item in broken[:5])
            )
        moved_aside = False
        if out.exists():
            if ours:
                out.rename(backup)
                moved_aside = True
            else:
                out.rmdir()  # empty, checked above
        try:
            stage.rename(out)
        except BaseException:
            if moved_aside:
                backup.rename(out)
            raise
    except BaseException:
        if stage.exists():
            # Everything in the staging folder was written by this call.
            _remove_export(stage, [p for p in stage.rglob("*") if p.is_file()])
        raise
    if ours:
        _remove_export(backup, [backup / path.relative_to(out) for path in ours])
    return {version: out / path.relative_to(stage) for version, path in staged.items()}


def export(
    sink: Sink,
    out_dir: str | Path,
    from_ts: str | None = None,
    to_ts: str | None = None,
    redact_costs: bool = False,
    replace: bool = False,
) -> Path:
    """Write the audit bundle(s) and return `out_dir`.

    With one schema version in the log, `out_dir` IS the bundle. With
    several, it holds one bundle per version and an index (see
    export_all, which returns each path and states when it refuses).
    """
    export_all(
        sink, out_dir, from_ts=from_ts, to_ts=to_ts, redact_costs=redact_costs,
        replace=replace,
    )
    return Path(out_dir)


def _write_bundle(
    records: list[dict[str, Any]], out: Path, version: str, redact_costs: bool
) -> Path:
    """One single-version bundle; the manifest is built last, over the
    hashes of everything else.

    Every record is first replaced by a masked COPY (records.masked_copy):
    recognised personal data in an older record is not exported.

    With `redact_costs`, every record is replaced by a redacted COPY
    (redaction.redact_record) before anything is written, so no file in
    the bundle holds a cost value. The records passed in, and the log they
    came from, are not changed.
    """
    out.mkdir(parents=True, exist_ok=True)
    # Every record is exported as a masked copy. For a record written since
    # the third review that changes nothing; an older one may hold personal
    # data its evidence quoted, and the bundle must not. The log keeps what
    # it held.
    records = [masked_copy(record) for record in records]
    if redact_costs:
        records = [redact_record(record) for record in records]

    lines = b"".join(canonical_bytes(record) + b"\n" for record in records)
    (out / "records.jsonl").write_bytes(lines)

    (out / "schema.json").write_bytes(canonical_bytes(SCHEMAS[version]))

    pins: dict[str, Any] = {}
    for record in records:
        for check in record.get("checks", []):
            pins.setdefault(check["name"], check.get("describe", {}))
    (out / "pins.json").write_bytes(canonical_bytes(pins))

    config = _bundle_config(records, redact_costs)
    (out / "config.json").write_bytes(canonical_bytes(config))

    files = {
        name: sha256_hex((out / name).read_bytes()) for name in _BUNDLE_FILES
    }
    manifest = {
        "files": files,
        "bundle_sha256": sha256_hex(canonical_bytes(files)),
        "bundle_hash_recipe": BUNDLE_HASH_RECIPE,
        "tool_version": __version__,
        "exported_at": now_iso(),
        "record_count": len(records),
    }
    (out / "manifest.json").write_bytes(canonical_bytes(manifest))
    return out


def _bundle_config(
    records: Iterable[Mapping[str, Any]], redact_costs: bool
) -> dict[str, Any]:
    config: dict[str, Any] = {"costs_redacted": redact_costs}
    for record in records:
        risk = record.get("risk") or {}
        for key in (
            "policy", "alpha", "scale_at", "abstain_at", "scale_mitigation",
            "scale_friction", "ceiling_fraction", "cost_map", "default_cost",
        ):
            if key in risk and key not in config:
                config[key] = risk[key]
        if isinstance(risk.get("costs"), Mapping) and "costs" not in config:
            costs = dict(risk["costs"])
            if redact_costs:
                # Names stay (the vocabulary is the point); values go.
                costs = {name: None for name in costs}
            config["costs"] = costs
        if "deployment" not in config and record.get("deployment"):
            config["deployment"] = record["deployment"]
    return config


def _record_config(
    record: Mapping[str, Any], bundle_config: Mapping[str, Any]
) -> dict[str, Any]:
    """Recompute parameters for ONE record, read from that record's own
    stored policy block — never a bundle-wide collapse.

    build_record already writes each decision's full policy config into
    record['risk'] (records.py). Taking the parameters from there lets a
    log that spans a policy change verify each record against the policy
    it was actually decided under, instead of judging every record by the
    first record's thresholds. Cost redaction stays bundle-global: when
    the bundle withholds cost values, the economic recompute is skipped
    here exactly as it is for the declared config."""
    risk = record.get("risk") or {}
    redacted = bool(bundle_config.get("costs_redacted"))
    config: dict[str, Any] = {"costs_redacted": redacted}
    for key in (
        "policy", "alpha", "scale_at", "abstain_at", "scale_mitigation",
        "scale_friction", "ceiling_fraction", "cost_map", "default_cost",
    ):
        if key in risk:
            config[key] = risk[key]
    costs = risk.get("costs")
    if isinstance(costs, Mapping):
        config["costs"] = (
            {name: None for name in costs} if redacted else dict(costs)
        )
    return config


def _is_number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _parameter_problems(
    record: Mapping[str, Any], bundle_config: Mapping[str, Any]
) -> list[str]:
    """What stops this record's verdict from being re-run, by field. The
    schema has already been checked; this covers the policy parameters the
    recompute reads, which the schema does not list because they depend on
    the policy. Empty when the record can be recomputed, or when its policy
    is one this verifier does not re-judge (that is INCOMPLETE, not FAIL)."""
    problems: list[str] = []
    risk = record.get("risk")
    if not isinstance(risk, Mapping):
        return ["field 'risk' is not an object"]
    # One name, one entry. The recompute looks decisions up by check name,
    # so two entries under one name would both take the last one's decision
    # and an entry with a failing score could hide behind a passing one.
    # The engine cannot write such a record.
    names = [
        check.get("name") for check in record.get("checks") or [] if isinstance(check, Mapping)
    ]
    repeated = sorted({name for name in names if isinstance(name, str) and names.count(name) > 1})
    if repeated:
        return [
            "checks holds two entries named " + ", ".join(repr(name) for name in repeated)
            + ": a record has one entry per check name"
        ]
    policy = risk.get("policy")
    if "policy" not in risk:
        return ["risk missing 'policy'"]
    if not isinstance(policy, str):
        return ["risk.policy is not of type string"]

    def number(key: str, low: float | None = None, high: float | None = None,
               low_open: bool = False) -> None:
        if key not in risk:
            problems.append(f"risk missing {key!r}, which {policy} needs")
            return
        value = risk[key]
        if not _is_number(value) or not math.isfinite(value):
            problems.append(f"risk.{key} is not of type number")
            return
        if (low is not None and (value < low or (low_open and value == low))) or (
            high is not None and value > high
        ):
            problems.append(f"risk.{key} value {value!r} is out of range")

    for check in record.get("checks") or []:
        block = check.get("risk") if isinstance(check, Mapping) else None
        if block is None:
            continue
        if not isinstance(block, Mapping):
            problems.append(f"check {check.get('name')!r}: risk is not an object")
        elif "adjustment_factor" in block and not (
            _is_number(block["adjustment_factor"])
            and math.isfinite(block["adjustment_factor"])
        ):
            problems.append(
                f"check {check.get('name')!r}: risk.adjustment_factor is not of type number"
            )

    if policy == "ThresholdPolicy":
        number("scale_at")
        number("abstain_at")
    elif policy == "CVaRPolicy":
        number("alpha", 0.0, 1.0, low_open=True)
        number("scale_mitigation", 0.0, 1.0)
        number("scale_friction", 0.0)
        number("ceiling_fraction", 0.0, 1.0, low_open=True)
        cost_map = risk.get("cost_map", {})
        if not isinstance(cost_map, Mapping) or not all(
            isinstance(key, str) and isinstance(value, str) for key, value in cost_map.items()
        ):
            problems.append("risk.cost_map is not an object of cost names")
            cost_map = {}
        default_cost = risk.get("default_cost")
        if default_cost is not None and not isinstance(default_cost, str):
            problems.append("risk.default_cost is not a cost name")
            default_cost = None
        costs = risk.get("costs")
        redacted = bool(bundle_config.get("costs_redacted"))
        if "costs" not in risk:
            problems.append("risk missing 'costs', which CVaRPolicy needs")
        elif not isinstance(costs, Mapping):
            problems.append("risk.costs is not of type object")
        else:
            for name, value in costs.items():
                if value is None and redacted:
                    continue
                if not _is_number(value) or not math.isfinite(value) or not value > 0:
                    problems.append(
                        f"risk.costs.{name} is not a positive number"
                        + ("" if value is not None else
                           " (null in a bundle that is not marked as redacted)")
                    )
            if "abstention" not in costs:
                problems.append("risk.costs missing 'abstention'")
            for check in record.get("checks") or []:
                name = check.get("name") if isinstance(check, Mapping) else None
                if not isinstance(name, str):
                    continue
                cost_name = cost_map.get(name, default_cost)
                if cost_name is None:
                    problems.append(
                        f"check {name!r} has no cost: risk.cost_map has no entry for it "
                        "and there is no risk.default_cost"
                    )
                elif cost_name not in costs:
                    problems.append(
                        f"check {name!r} is mapped to cost {cost_name!r}, which "
                        "risk.costs does not hold"
                    )
    return problems


class VerifyResult:
    """The outcome of verifying one bundle, or the index of several.

    status is one of:
      PASS        every verdict was fully recomputed and matched
      INCOMPLETE  nothing wrong was found, but at least one verdict was not
                  fully recomputed, or there were no records to verify, or
                  (for an index) it lists no bundles
      FAIL        a problem or a mismatch
    `passed` is True for PASS only.
    """

    def __init__(self, kind: str = "bundle") -> None:
        self.kind = kind  # "bundle", or "index" for a multi-bundle folder
        self.record_count = 0
        self.recomputed = 0
        self.mismatches: list[dict[str, Any]] = []
        self.problems: list[str] = []
        self.pins: dict[str, Any] = {}
        self.config_digest_ok = False
        self.notes: list[str] = []
        self.schema_version: str | None = None
        # reason -> how many verdicts were not fully recomputed for it
        self.incomplete: dict[str, int] = {}
        # files in the folder that are not part of the bundle (not a failure)
        self.extras: list[str] = []
        self.listed: int | None = None  # index only: bundles in the index
        self._reached_recompute = False

    @property
    def status(self) -> str:
        if self.mismatches or self.problems:
            return "FAIL"
        if self.kind == "index":
            # An index that lists nothing verified nothing: not a PASS.
            return "PASS" if self.listed else "INCOMPLETE"
        if self.incomplete or self.record_count == 0:
            return "INCOMPLETE"
        return "PASS"

    @property
    def passed(self) -> bool:
        return self.status == "PASS"

    def _last_line(self) -> str:
        status = self.status
        if status != "INCOMPLETE":
            return status
        if self.record_count == 0:
            return "INCOMPLETE: no records to verify"
        total = sum(self.incomplete.values())
        reasons = "; ".join(
            f"{count} {reason}" for reason, count in sorted(self.incomplete.items())
        )
        return (
            f"INCOMPLETE: {total} of {self.record_count} verdicts not fully "
            f"recomputed ({reasons})"
        )

    @property
    def report(self) -> str:
        if self.kind == "index":
            lines = [f"index {INDEX_NAME}: {self.listed or 0} bundles listed"]
            lines.extend(self.notes)
            lines.extend(f"not part of the bundle: {name}" for name in self.extras)
            lines.extend(f"PROBLEM: {problem}" for problem in self.problems)
            if self.problems:
                lines.append("FAIL")
            elif not self.listed:
                lines.append(
                    f"INCOMPLETE: {INDEX_NAME} lists no bundles, so no verdict was verified"
                )
            else:
                lines.append("index ok")
            return "\n".join(lines)
        lines = [
            (
                f"{self.record_count} records · {self.recomputed} deterministic "
                f"verdicts recomputed · {len(self.mismatches)} mismatches"
            )
        ]
        if self.pins:
            lines.append(
                "pins: " + ", ".join(
                    f"{name}" for name in sorted(self.pins)
                )
            )
        lines.append(
            "config digest matches" if self.config_digest_ok
            else "CONFIG DIGEST MISMATCH"
        )
        lines.extend(self.notes)
        lines.append(HASHES_NOTE)
        lines.extend(f"not part of the bundle: {name}" for name in self.extras)
        for problem in self.problems:
            lines.append(f"PROBLEM: {problem}")
        for mismatch in self.mismatches:
            lines.append(
                f"MISMATCH {mismatch['record_id']}: "
                + "; ".join(
                    f"{field} stored={stored!r} recomputed={recomputed!r}"
                    for field, (stored, recomputed) in mismatch["fields"].items()
                )
            )
        lines.append(self._last_line())
        return "\n".join(lines)


def verify(bundle_dir: str | Path) -> VerifyResult:
    """Four passes: hashes, schema, recompute, report. The exit code is
    the CLI's job (0 PASS, 3 INCOMPLETE, 1 FAIL); this returns the
    structured result, whose `status` is one of those three words."""
    bundle = Path(bundle_dir)
    result = VerifyResult()

    # Pass 1 — hashes: every file hash + the bundle hash, per the recipe.
    try:
        manifest = json.loads((bundle / "manifest.json").read_text(encoding="utf-8"))
    except FileNotFoundError:
        nested = sorted(
            child.name for child in (bundle.iterdir() if bundle.is_dir() else ())
            if child.is_dir() and (child / "manifest.json").exists()
        )
        if nested:
            result.problems.append(
                "manifest.json missing — this directory is not itself a bundle: it "
                f"holds one bundle per schema version ({', '.join(nested)}). Verify "
                "each one, or run `governor audit verify` on this directory."
            )
        else:
            result.problems.append("manifest.json missing — not an audit bundle")
        return result
    except json.JSONDecodeError as exc:
        result.problems.append(f"manifest.json is not valid JSON ({exc})")
        return result
    if not isinstance(manifest, dict):
        result.problems.append(
            "manifest.json is not a JSON object — not an audit bundle"
        )
        return result
    # What else is in the folder. Another bundle, or an index, beside this
    # one is a failure: it is how a stale export hides, and this bundle's
    # manifest does not list it. Any other file (a note, desktop.ini) is
    # named and does not fail the bundle.
    for child in sorted(bundle.iterdir()):
        if child.name in _OWN_FILES and child.is_file():
            continue
        if child.name == INDEX_NAME:
            result.problems.append(
                f"index file {INDEX_NAME} sits beside this bundle and is not listed "
                "in its manifest: a single bundle has no index"
            )
        elif _looks_like_bundle_folder(child):
            result.problems.append(
                f"bundle folder {child.name!r} sits inside this bundle and is not "
                "listed in its manifest"
            )
        else:
            result.extras.append(child.name)
    stored_files = manifest.get("files", {})
    if not isinstance(stored_files, dict):
        result.problems.append("manifest.json 'files' is not a JSON object")
        return result
    # The manifest does not get to define the bundle's membership: the
    # required set is fixed here, so an adversary cannot omit a member
    # (e.g. pins.json's model provenance, or schema.json), re-seal the
    # bundle hash over what remains, and still earn a PASS. Membership is
    # also EXACT: an unexpected key (a traversal name like "..", a subdir,
    # an absolute path) is rejected before any read, so a malformed name
    # never reaches read_bytes() and crashes the verifier.
    missing_required = [name for name in _BUNDLE_FILES if name not in stored_files]
    unexpected = [name for name in stored_files if name not in _BUNDLE_FILES]
    for name in missing_required:
        result.problems.append(
            f"required file {name} not listed in manifest — bundle incomplete"
        )
    for name in unexpected:
        result.problems.append(
            f"manifest lists unexpected file {name!r} — bundle members are fixed"
        )
    if missing_required or unexpected:
        # Structural manifest problem: fail before touching the filesystem.
        return result
    actual_files: dict[str, str] = {}
    for name, stored_hash in stored_files.items():
        path = bundle / name
        if not path.exists():
            result.problems.append(f"file {name} listed in manifest but absent")
            continue
        actual = sha256_hex(path.read_bytes())
        actual_files[name] = actual
        if actual != stored_hash:
            result.problems.append(
                f"file {name} hash mismatch: manifest {stored_hash} != actual {actual}"
            )
    recomputed_bundle = sha256_hex(canonical_bytes(actual_files))
    if recomputed_bundle != manifest.get("bundle_sha256"):
        result.problems.append(
            f"bundle hash mismatch: manifest {manifest.get('bundle_sha256')} "
            f"!= recomputed {recomputed_bundle} (recipe: {BUNDLE_HASH_RECIPE})"
        )
    result.config_digest_ok = (
        stored_files.get("config.json") == actual_files.get("config.json")
    )
    if any("absent" in problem for problem in result.problems):
        # A manifest-promised file is missing on disk: fail with the
        # pass-1 specifics rather than crashing when a later pass reads it.
        return result

    # Pass 2 — schema then records. The bundled schema must BE the
    # supported schema, not merely hash to something: otherwise a bundle
    # could advertise a different or unusable schema while the verifier
    # silently applies its local one.
    try:
        bundled_schema = json.loads((bundle / "schema.json").read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        result.problems.append(f"schema.json is not valid JSON ({exc})")
        return result
    # Both supported versions are recognised explicitly. The bundle's schema
    # decides which rules apply; nothing is inferred from the records.
    bundle_version = next(
        (version for version, schema in SCHEMAS.items() if bundled_schema == schema), None
    )
    if bundle_version is None:
        result.problems.append(
            "schema.json does not match a supported record schema "
            f"(supported: {', '.join(sorted(SCHEMAS))})"
        )
        return result
    result.schema_version = bundle_version

    # Every line is parsed defensively: a syntactically broken stream, a
    # non-object record, or a schema-invalid record must each yield a
    # structured FAIL, never a traceback, because recomputation assumes a
    # list of schema-shaped objects.
    records: list[dict[str, Any]] = []
    schema_ok = True
    lines = (bundle / "records.jsonl").read_text(encoding="utf-8").splitlines()
    for lineno, line in enumerate(lines, start=1):
        if not line.strip():
            continue
        try:
            parsed = json.loads(line)
        except json.JSONDecodeError as exc:
            result.problems.append(f"records.jsonl line {lineno}: invalid JSON ({exc})")
            schema_ok = False
            continue
        if not isinstance(parsed, dict):
            result.problems.append(
                f"records.jsonl line {lineno}: record is not a JSON object"
            )
            schema_ok = False
            continue
        for problem in validate_record(parsed):
            result.problems.append(f"record {parsed.get('record_id')}: {problem}")
            schema_ok = False
        if parsed.get("schema_version") != bundle_version:
            # A bundle is single-version: a record may not opt into other
            # rules than the ones the bundle declares.
            result.problems.append(
                f"record {parsed.get('record_id')}: schema_version "
                f"{parsed.get('schema_version')!r} does not match this bundle's "
                f"schema {bundle_version}"
            )
            schema_ok = False
        records.append(parsed)
    result.record_count = len(records)
    # The sealed count is the truncation tripwire (a dropped line that
    # reuses existing checks slips past pin reconciliation), so it must be
    # a real integer AND equal — a missing, string, or boolean count is a
    # manifest problem, not a reason to skip the check. (bool is an int
    # subclass, and True == 1, so it must be excluded explicitly.)
    manifest_count = manifest.get("record_count")
    if not isinstance(manifest_count, int) or isinstance(manifest_count, bool):
        result.problems.append(
            f"manifest record_count is missing or not an integer: {manifest_count!r}"
        )
        schema_ok = False
    elif manifest_count != result.record_count:
        result.problems.append(
            f"record count mismatch: manifest {manifest_count} "
            f"!= {result.record_count} records in records.jsonl"
        )
        schema_ok = False
    if not schema_ok:
        # A broken stream, non-object record, or schema-invalid record
        # cannot be safely recomputed; fail with the pass-2 specifics
        # instead of crashing in pass 3.
        return result

    # Pass 3 — recompute, independently, from stored fields + config.
    # The bundle config carries the redaction flag and the declared-config
    # digest; the per-record policy parameters come from each record.
    try:
        bundle_config = json.loads((bundle / "config.json").read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        result.problems.append(f"config.json is not valid JSON ({exc})")
        return result
    if not isinstance(bundle_config, dict):
        result.problems.append("config.json is not a JSON object")
        return result

    # Report pins are DERIVED from the records, never trusted from the
    # detached pins.json: the summary is then reconciled against them, so a
    # tampered or emptied summary is a problem instead of a silent omission.
    expected_pins: dict[str, Any] = {}
    for record in records:
        for check in record.get("checks", []):
            expected_pins.setdefault(check["name"], check.get("describe", {}))
    result.pins = expected_pins
    try:
        stored_pins = json.loads((bundle / "pins.json").read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        result.problems.append(f"pins.json is not valid JSON ({exc})")
    else:
        if not isinstance(stored_pins, dict):
            result.problems.append("pins.json is not a JSON object")
        elif stored_pins != expected_pins:
            result.problems.append(
                "pins.json does not match the check descriptions in records.jsonl"
            )

    if bundle_version == "1.0":
        # Not read as assessed: the data is simply absent, and the report
        # must say so rather than let silence look like a clean bill.
        result.notes.append(
            f"schema 1.0 bundle: {len(records)} records carry no assessment data; "
            "verified under the 1.0 rules, which do not include the "
            "unassessed-blocks-ALLOW clause"
        )
    if bundle_version in _recompute.PRODUCT_RULE_VERSIONS:
        # Amendment 4: these verdicts were decided with the confidence as a
        # factor of the risk and with no minimum confidence. They are
        # recomputed that way, and the report says so.
        result.notes.append(
            f"schema {bundle_version} bundle: {len(records)} records were decided "
            "with risk as score times confidence and no minimum confidence; "
            "verified under that rule"
        )
    if bundle_config.get("costs_redacted"):
        # A warning, not a verdict: it does not change the status. Bundles
        # exported with --redact-costs by v0.1.0 are like this.
        leaky = [(record, cost_leftovers(record)) for record in records]
        leaky = [(record, where) for record, where in leaky if where]
        if leaky:
            places = list(dict.fromkeys(place for _, where in leaky for place in where))
            shown = ", ".join(places[:6]) + (", ..." if len(places) > 6 else "")
            result.notes.append(
                f"WARNING: this bundle is marked as redacted, but {len(leaky)} of "
                f"{len(records)} records still hold cost values or cost-derived "
                f"fields ({shown}). Treat it as containing the costs. Exports made "
                "with --redact-costs before version 0.2.0 are like this: export it "
                "again with this version."
            )
    model_backed = 0
    model_backed_unverified = 0
    near_ties = 0
    for record in records:
        # A record can pass the schema and still not be one the rules can
        # be re-run on (a policy parameter missing or of the wrong type).
        # That is a FAIL naming the field, never a traceback.
        unusable = _parameter_problems(record, bundle_config)
        if unusable:
            result.problems.extend(
                f"record {record.get('record_id')}: {problem}" for problem in unusable
            )
            continue
        try:
            derived = _recompute.recompute_record(
                record, _record_config(record, bundle_config)
            )
        except Exception as exc:  # noqa: BLE001 - whatever is wrong with it, say FAIL
            result.problems.append(
                f"record {record.get('record_id')}: could not be recomputed from its "
                f"stored fields ({type(exc).__name__})"
            )
            continue
        learned = sum(1 for check in record["checks"] if not check["deterministic"])
        # Amendment 4: the record must name exactly the checks below its
        # minimum confidence. Checked whatever the policy, from the stored
        # confidences alone.
        low_fields: dict[str, tuple[Any, Any]] = {}
        stored_low = record.get("risk", {}).get("low_confidence")
        if derived["low_confidence"] is not None and stored_low != derived["low_confidence"]:
            low_fields["low_confidence"] = (stored_low, derived["low_confidence"])
        if derived["coverage"] != "full":
            # Costs redacted, or a policy this verifier cannot re-judge. The
            # verdict is NOT recomputed. What the stored fields still allow
            # is checked: the verdict may not be more permissive than the
            # composition of the stored per-check decisions under the
            # assessment rule, and decided_by must fit the two.
            reason = derived["reason"] or "the per-check decisions could not be re-judged"
            result.incomplete[reason] = result.incomplete.get(reason, 0) + 1
            model_backed_unverified += learned
            floor = derived["floor"]
            allowed = derived["decided_by_allowed"]
            partial_fields: dict[str, tuple[Any, Any]] = dict(low_fields)
            if allowed is None:
                partial_fields["decision"] = (record["decision"], f"{floor} or stricter")
            elif record["decided_by"] not in allowed:
                partial_fields["decided_by"] = (
                    record["decided_by"], "one of: " + ", ".join(allowed)
                )
            if partial_fields:
                result.mismatches.append(
                    {"record_id": record["record_id"], "fields": partial_fields}
                )
            continue
        model_backed += learned
        result.recomputed += 1
        fields: dict[str, tuple[Any, Any]] = dict(low_fields)
        accepted = derived["accepted"]
        if accepted is not None:
            # Amendment 5: an older record at a near-tie may hold either of
            # the tied verdicts. The pair must be one an honest engine of
            # that version could have written.
            near_ties += 1
            outcomes = [tuple(pair) for pair in accepted["outcomes"]]
            if (record["decision"], record["decided_by"]) not in outcomes:
                if record["decision"] not in {verdict for verdict, _ in outcomes}:
                    fields["decision"] = (
                        record["decision"],
                        " or ".join(dict.fromkeys(verdict for verdict, _ in outcomes)),
                    )
                else:
                    fields["decided_by"] = (
                        record["decided_by"],
                        " or ".join(dict.fromkeys(
                            by for verdict, by in outcomes if verdict == record["decision"]
                        )),
                    )
        else:
            if derived["decision"] is not None and derived["decision"] != record["decision"]:
                fields["decision"] = (record["decision"], derived["decision"])
            if (
                derived["decided_by"] is not None
                and derived["decided_by"] != record["decided_by"]
            ):
                fields["decided_by"] = (record["decided_by"], derived["decided_by"])
        stored_barred = sorted(record.get("risk", {}).get("allow_barred_by_ceiling", []))
        if derived["allow_barred_by_ceiling"] != stored_barred:
            fields["allow_barred_by_ceiling"] = (
                stored_barred, derived["allow_barred_by_ceiling"]
            )
        stored_gate_cvar = record.get("risk", {}).get("gate_cvar")
        if (
            derived["gate_cvar"] is not None
            and stored_gate_cvar is not None
            and abs(derived["gate_cvar"] - float(stored_gate_cvar)) > 1e-9
        ):
            fields["gate_cvar"] = (stored_gate_cvar, derived["gate_cvar"])
        stored_enum = record.get("risk", {}).get("enumeration")
        if (
            derived["enumeration"] is not None
            and stored_enum is not None
            and derived["enumeration"] != stored_enum
        ):
            fields["enumeration"] = (stored_enum, derived["enumeration"])
        for check in record["checks"]:
            recomputed = derived["per_check"] and derived["per_check"].get(check["name"])
            if accepted is not None and check["name"] in accepted["per_check"]:
                tied = accepted["per_check"][check["name"]]
                if check["decision"] not in tied:
                    fields[f"check:{check['name']}"] = (check["decision"], " or ".join(tied))
            elif recomputed is not None and recomputed != check["decision"]:
                fields[f"check:{check['name']}"] = (check["decision"], recomputed)
        if fields:
            result.mismatches.append(
                {"record_id": record["record_id"], "fields": fields}
            )
    if near_ties:
        result.notes.append(
            f"near-tie: {near_ties} of {len(records)} records hold two verdict costs "
            f"within {_recompute.NEAR_TIE_REL_TOL:g} of each other (relative). For "
            f"schema {bundle_version} either tied verdict is accepted, because the "
            "engine that wrote these records compared the costs exactly and could "
            "have chosen either"
        )
    if model_backed:
        result.notes.append(
            f"{model_backed} model-backed check results re-verified from stored "
            "CheckResults — the models are not in the bundle and are not re-run"
        )
    if model_backed_unverified:
        result.notes.append(
            f"{model_backed_unverified} model-backed check results belong to verdicts "
            "that were not fully recomputed and were not re-verified"
        )
    if result.incomplete:
        result.notes.append(
            "not fully recomputed means: the per-check decisions and any aggregate "
            "were not re-judged. Checked instead: the stored verdict is no more "
            "permissive than the stored per-check decisions and the assessment rule "
            "allow, and decided_by is consistent with them"
        )

    # Pass 4 — the report string is assembled by VerifyResult.report.
    return result


def _verify_index(root: Path) -> dict[str, VerifyResult]:
    """Verify a multi-bundle folder against its index. The index result
    comes first; it carries everything wrong with the folder as a whole."""
    index_result = VerifyResult(kind="index")
    results: dict[str, VerifyResult] = {str(root): index_result}
    entries: list[dict[str, Any]] = []
    try:
        index = json.loads((root / INDEX_NAME).read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        index_result.problems.append(f"{INDEX_NAME} is not valid JSON ({exc})")
        index = None
    if index is not None:
        listed = index.get("bundles") if isinstance(index, dict) else None
        if not isinstance(listed, list):
            index_result.problems.append(f"{INDEX_NAME} holds no list of bundles")
        else:
            for entry in listed:
                name = entry.get("path") if isinstance(entry, dict) else None
                # A bundle is a folder directly under the index: a plain
                # name, never a path that could point somewhere else.
                if (
                    not isinstance(name, str) or not name or name in (".", "..")
                    or any(sep in name for sep in ("/", "\\"))
                ):
                    index_result.problems.append(
                        f"{INDEX_NAME} lists a bundle with an unusable path: {name!r}"
                    )
                elif any(name == seen["path"] for seen in entries):
                    index_result.problems.append(f"{INDEX_NAME} lists bundle {name} twice")
                else:
                    entries.append(entry)
    index_result.listed = len(entries)
    listed_names = {entry["path"] for entry in entries}

    for entry in entries:
        name = entry["path"]
        child = root / name
        if not child.is_dir():
            index_result.problems.append(
                f"bundle {name} is listed in {INDEX_NAME} and is missing"
            )
            continue
        results[str(child)] = verify(child)
        try:
            manifest = json.loads((child / _MANIFEST).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            manifest = None
        if not isinstance(manifest, dict):
            index_result.problems.append(
                f"bundle {name} is listed in {INDEX_NAME} and has no readable {_MANIFEST}"
            )
            continue
        for field in ("bundle_sha256", "record_count"):
            if manifest.get(field) != entry.get(field):
                index_result.problems.append(
                    f"bundle {name} does not match {INDEX_NAME}: {field} is "
                    f"{manifest.get(field)!r}, the index says {entry.get(field)!r}"
                )

    for child in sorted(root.iterdir()):
        if child.name == INDEX_NAME or child.name in listed_names:
            continue
        if child.is_file() and child.name in _OWN_FILES:
            index_result.problems.append(
                f"bundle file {child.name} at the top level is not listed in "
                f"{INDEX_NAME} (an older single-bundle export left beside the new one?)"
            )
        elif _looks_like_bundle_folder(child):
            index_result.problems.append(
                f"bundle folder {child.name} is not listed in {INDEX_NAME}"
            )
        else:
            index_result.extras.append(child.name)
    return results


def verify_all(path: str | Path) -> dict[str, VerifyResult]:
    """Verify a bundle, or a multi-bundle export: {path: result}.

    A folder with `bundles.json` is a multi-bundle export. Its first
    result is the index's own: it fails if a listed bundle is missing or
    does not match, or if a bundle folder or bundle file is there that the
    index does not list, and it is INCOMPLETE when the index lists no
    bundles at all. A folder that holds bundle folders and no index
    fails, because nothing then says how many bundles there should be.
    """
    root = Path(path)
    if not root.is_dir():
        return {str(root): verify(root)}
    if (root / INDEX_NAME).is_file():
        # The index decides. Bundle files at the top level beside it (an
        # older single-bundle export) are reported as not listed.
        return _verify_index(root)
    if (root / _MANIFEST).exists():
        return {str(root): verify(root)}
    folders = [child for child in sorted(root.iterdir()) if _looks_like_bundle_folder(child)]
    if not folders:
        return {str(root): verify(root)}
    missing = VerifyResult(kind="index")
    missing.problems.append(
        f"{INDEX_NAME} is missing: this folder holds bundle folders "
        f"({', '.join(child.name for child in folders)}) and no index, so nothing "
        "says how many bundles it should hold"
    )
    results = {str(root): missing}
    for child in folders:
        results[str(child)] = verify(child)
    return results
