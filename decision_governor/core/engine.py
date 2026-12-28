"""Card G-1: the Governor, decision composition, and the @gate decorator.

Composition guarantees (proved by property tests, not asserted):
deterministic, order-invariant, and tighten-only. The consequence, read
out loud: a learned component can be the reason an action was
*constrained*, never the reason one was *authorized*.
"""
from __future__ import annotations

import functools
import uuid
import warnings
from collections.abc import Callable, Mapping, MutableMapping, Sequence
from dataclasses import replace
from typing import Any, ParamSpec

from decision_governor.core import masking
from decision_governor.core.errors import (
    DuplicateCheck,
    IntegrityFailure,
    InvalidPolicy,
    MissingExtra,
    NoChecksRegistered,
    NoLogConfigured,
    UnknownCheck,
    missing_extra_message,
)
from decision_governor.core.policy import (
    DEFAULT_MIN_CONFIDENCE,
    Policy,
    ThresholdPolicy,
    checked_min_confidence,
)
from decision_governor.core.results import CheckRecord, GateResult, Verdict
from decision_governor.core.types import Assessment, Check, CheckResult, Decision

P = ParamSpec("P")

# Strict severity order: composing verdicts means taking the worst.
_SEVERITY = {Decision.ALLOW: 0, Decision.SCALE: 1, Decision.ABSTAIN: 2}


def _worst(decisions: Sequence[Decision], default: Decision) -> Decision:
    if not decisions:
        return default
    return max(decisions, key=lambda d: _SEVERITY[d])


def _has_assessed_deterministic(records: Sequence[CheckRecord]) -> bool:
    return any(
        r.deterministic and r.result.assessment is Assessment.ASSESSED for r in records
    )


def _has_unassessed(records: Sequence[CheckRecord]) -> bool:
    return any(
        r.result.assessment in (Assessment.PARTIAL, Assessment.NOT_ASSESSED)
        for r in records
    )


def _min_confidence(policy: Any) -> float:
    """The minimum the policy declares, or the default when it declares
    none. Read at every evaluation, so it is the value in force."""
    declared = getattr(policy, "min_confidence", None)
    if declared is None:
        return DEFAULT_MIN_CONFIDENCE
    return checked_min_confidence(declared)


def _failed(check_name: str, what: str, hint: str | None = None) -> CheckResult:
    """The result recorded for a check that gave no usable result.

    Score 0: a failure is not evidence of a violation. Confidence 0 and
    not_assessed: it is not evidence of anything, and not_assessed is what
    keeps the gate from ALLOW under any policy. `what` names a type and
    nothing else. An exception message, or a value a check returned, can
    hold private data, and evidence is stored in the log.

    `hint` is a fixed sentence written in this library (what to install
    when an optional extra is missing), never text from the exception. It
    is added to the warning and stored as a second evidence line.
    """
    try:
        # For the developer: the traceback is gone, so say that it happened.
        warnings.warn(
            f"check {check_name!r} {what}; it is recorded as not_assessed and "
            "the gate cannot return ALLOW" + (f". {hint}" if hint else ""),
            RuntimeWarning,
            stacklevel=4,
        )
    except Warning:
        # Warnings turned into errors (python -W error) must not turn this
        # path back into a crash: the result below is still recorded.
        pass
    return CheckResult(
        score=0.0,
        confidence=0.0,
        evidence=[
            f"n/a: check {what}; the output was not assessed",
            *([f"n/a: {hint}"] if hint else []),
        ],
        assessment=Assessment.NOT_ASSESSED,
    )


def _run_check(check: Check, output: Any, context: Mapping[str, Any]) -> CheckResult:
    """Run one check so that a failure inside it neither crashes the
    evaluation nor passes.

    A check that raises, or that returns anything other than a CheckResult,
    is recorded as score 0, confidence 0, not_assessed. Two things still
    propagate: an IntegrityFailure (a pinned model file that does not match
    its hash), and anything that is not an Exception (KeyboardInterrupt,
    SystemExit, GeneratorExit).

    Not covered: a check that hangs. There is no timeout here.
    """
    try:
        result = check.run(output, context)
    except IntegrityFailure:
        raise
    except MissingExtra as exc:
        # An optional extra is not installed. Still not_assessed, so the
        # gate is SCALE at least; the user is also told what to install,
        # in the library's own words and not the exception's.
        return _failed(
            check.name, f"raised {type(exc).__name__}",
            hint=missing_extra_message(check.name, getattr(exc, "extra", None)),
        )
    except Exception as exc:  # noqa: BLE001 - any failure of a check is not_assessed
        return _failed(check.name, f"raised {type(exc).__name__}")
    if not isinstance(result, CheckResult):
        return _failed(
            check.name, f"returned {type(result).__name__}, not a CheckResult"
        )
    return result


def _unstorable(check_name: str, result: CheckResult, what: str) -> CheckResult:
    """The result recorded when a check's evidence cannot be stored masked.

    The evidence is replaced by one line that names a type and nothing
    else, and the result is not_assessed, so the gate cannot return ALLOW.
    Unlike a check that raised, this check did return a score: it is kept,
    with its confidence, so a result that was going to ABSTAIN still does.
    Unmasked text is never stored as a fallback.
    """
    try:
        warnings.warn(
            f"check {check_name!r} {what}; its evidence is not stored, it is "
            "recorded as not_assessed and the gate cannot return ALLOW",
            RuntimeWarning,
            stacklevel=4,
        )
    except Warning:
        pass
    return CheckResult(
        score=result.score,
        confidence=result.confidence,
        evidence=[
            (
                f"n/a: check {what}; its evidence was not stored and the output "
                "counts as not assessed"
            )
        ],
        assessment=Assessment.NOT_ASSESSED,
    )


def _masked(
    check_name: str, result: CheckResult, terms: Sequence[str] | None, terms_failure: str
) -> CheckResult:
    """`result` with every evidence line masked: the one place evidence
    passes on its way to a verdict, a reason, the log and an export, for
    built-in and custom checks alike.

    Evidence that is not a list of strings, and evidence that cannot be
    masked, is not stored: see _unstorable.
    """
    if terms is None:
        return _unstorable(
            check_name, result,
            f"evidence could not be masked ({terms_failure}: the gate's custom "
            "terms could not be read)",
        )
    evidence = result.evidence
    if not isinstance(evidence, list):
        return _unstorable(
            check_name, result,
            f"returned evidence of type {type(evidence).__name__}, not a list of strings",
        )
    for item in evidence:
        if not isinstance(item, str):
            return _unstorable(
                check_name, result,
                f"returned evidence holding a {type(item).__name__}, not a list of strings",
            )
    try:
        masked = [masking.mask_text(line, terms) for line in evidence]
    except IntegrityFailure:
        raise
    except Exception as exc:  # noqa: BLE001 - whatever stops masking, nothing unmasked is stored
        return _unstorable(
            check_name, result, f"evidence could not be masked ({type(exc).__name__})"
        )
    if masked == evidence:
        return result
    return replace(result, evidence=masked)


def _described(check: Check) -> dict[str, Any]:
    """What the log stores about a check's configuration. The verdict is
    already formed when this runs: a describe() that raises, or that
    returns something that is not a mapping, must lose neither the verdict
    nor the record. The stored entry then names a type and nothing else
    (a message or a returned value can hold private data). An
    IntegrityFailure still propagates."""
    plain = {"name": check.name, "deterministic": check.deterministic}
    describe_fn = getattr(check, "describe", None)
    if not callable(describe_fn):
        return plain
    try:
        described = describe_fn()
    except IntegrityFailure:
        raise
    except Exception as exc:  # noqa: BLE001 - the verdict and its record come first
        return {**plain, "n/a": f"describe() raised {type(exc).__name__}"}
    if not isinstance(described, Mapping):
        return {
            **plain,
            "n/a": f"describe() returned a {type(described).__name__}, not a mapping",
        }
    return dict(described)


def _as_decision(answer: Any, policy: Any, method: str) -> Decision:
    """A policy's answer as a Decision, before any rule reads it.

    A policy that answers "allow" (a string equal to Decision.ALLOW, and
    not that object) used to pass every `is Decision.ALLOW` test in the
    composition unseen, so the not_assessed and low_confidence clauses did
    not apply to it. A string naming a decision is converted. Anything
    else is not an answer: InvalidPolicy, naming the type and not the value.
    """
    if isinstance(answer, Decision):
        return answer
    if isinstance(answer, str):
        try:
            return Decision(answer)
        except ValueError:
            pass
    raise InvalidPolicy(policy, missing=method, returned=type(answer).__name__)


def _compose(records: Sequence[CheckRecord]) -> Decision:
    det = [r.decision for r in records if r.deterministic]
    nondet = [r.decision for r in records if not r.deterministic]

    # Base comes from deterministic evidence only; with none, ALLOW is
    # unreachable — absence of proof is not permission, ceiling SCALE.
    # Amendment 3: a deterministic check that did not ASSESS the output is
    # not evidence. Its judgment can still escalate, but without at least
    # one assessed deterministic result the ceiling applies.
    if not _has_assessed_deterministic(records):
        det = [*det, Decision.SCALE]
    base = _worst(det, default=Decision.SCALE)

    # Learned checks may only escalate; their absence escalates nothing.
    escalation = _worst(nondet, default=Decision.ALLOW)

    return _worst([base, escalation], default=base)


class Governor:
    """Registry of checks plus the evaluate() that composes their verdicts.

    A check that raises or returns no CheckResult does not end the
    evaluation: see _run_check. Errors from the policy, from an unknown or
    missing check and from the log write are not check failures and still
    raise. A policy whose answer is not a Decision raises InvalidPolicy.

    Every check's evidence is masked here, once, before the policy, the
    verdict, the log or an export sees it: see _masked and core/masking.py.
    """

    def __init__(
        self,
        policy: Policy | None = None,
        log: Any = None,
        deployment: str = "default",
    ) -> None:
        chosen: Policy = policy if policy is not None else ThresholdPolicy()
        if not callable(getattr(chosen, "judge", None)):
            raise InvalidPolicy(chosen, missing="judge")
        self.policy = chosen
        if log is not None:
            # The G-4 seam, now live: Sink object, path string (SQLite),
            # or None. Lazy import keeps core importable on its own.
            from decision_governor.instrumentation.sinks import resolve_sink

            self.log = resolve_sink(log)
        else:
            self.log = None
        self.deployment = deployment
        self._registry: dict[str, Check] = {}

    def register(self, check: Check, *, replace: bool = False) -> None:
        """Add `check` to this Governor under its name.

        One name holds one check. Registering a different check under a
        name already in use raises DuplicateCheck and changes nothing:
        until 0.2.0 it replaced the first check without a word, and a check
        that would have failed could vanish from a gate. Registering the
        same object again is harmless. To replace a check on purpose, pass
        replace=True (keyword only).
        """
        existing = self._registry.get(check.name)
        if existing is not None and existing is not check and not replace:
            raise DuplicateCheck(check.name, type(existing).__name__, type(check).__name__)
        self._registry[check.name] = check

    def evaluate(
        self,
        output: Any,
        context: Mapping[str, Any] | None = None,
        scale_path: str | None = None,
        *,
        checks: Sequence[str] | None = None,
    ) -> Verdict:
        # Frozen positional API: (output, context, scale_path). checks is
        # keyword-only so it can never shadow a positional scale_path.
        if not self._registry:
            raise NoChecksRegistered()
        ctx: Mapping[str, Any] = context if context is not None else {}
        if not isinstance(ctx, MutableMapping):
            # A policy records what it priced in context["risk"], and the
            # log record and the verifier read it from there. A read-only
            # mapping (MappingProxyType) cannot take it, so the record then
            # lacked the history factor and could not be verified. The
            # evaluation works on a copy; the caller's mapping is not
            # touched, and the digest is of the same keys and values.
            ctx = dict(ctx)

        if checks is not None:
            for name in checks:
                if name not in self._registry:
                    raise UnknownCheck(name, self._registry)
            names = sorted(set(checks))
        else:
            names = sorted(self._registry)
        # Sorted-name order makes order-invariance trivially true.
        selected = [self._registry[name] for name in names]
        min_confidence = _min_confidence(self.policy)

        # Every custom term known to this gate: the context's, and those of
        # every registered check, selected or not. If they cannot be read,
        # nothing can be masked, and no evidence is stored.
        terms: tuple[str, ...] | None
        terms_failure = ""
        try:
            terms = masking.gate_terms(ctx, self._registry.values())
        except Exception as exc:  # noqa: BLE001 - unreadable terms must not store unmasked text
            terms, terms_failure = None, type(exc).__name__

        records: list[CheckRecord] = []
        for check in selected:
            # The terms are readable by the check while it runs, so one
            # that cuts text can mask the whole text first.
            with masking.active_terms(terms or ()):
                result = _run_check(check, output, ctx)
            result = _masked(check.name, result, terms, terms_failure)
            judged = _as_decision(self.policy.judge(check.name, result, ctx), self.policy, "judge")
            records.append(CheckRecord(check.name, check.deterministic, result, judged))

        per_check_decision = _compose(records)
        decision = per_check_decision
        aggregate_reason: str | None = None
        aggregate_binds = False
        # Aggregate seam: a policy may also judge the gate's combined
        # exposure across all selected checks (CVaRPolicy does; per-check
        # judging alone cannot price aggregate tail risk). Deterministic
        # records must be evaluated independently: a buggy policy must not
        # use a learned record's presence to relax that deterministic result.
        judge_gate = getattr(self.policy, "judge_gate", None)
        if callable(judge_gate):
            deterministic_records = [record for record in records if record.deterministic]
            if deterministic_records:
                deterministic_context = dict(ctx)
                deterministic_gate = judge_gate(deterministic_records, deterministic_context)
                deterministic_risk = deterministic_context.get("risk", {}).get("__gate__")
            else:
                # No deterministic evidence can support ALLOW, even if a
                # policy's empty-set aggregate happens to return it.
                deterministic_gate = Decision.SCALE
                deterministic_risk = None

            all_gate = judge_gate(records, ctx)
            if deterministic_gate is None:
                deterministic_gate = Decision.ALLOW
            else:
                deterministic_gate = _as_decision(deterministic_gate, self.policy, "judge_gate")
            if all_gate is None:
                all_gate = Decision.ALLOW
            else:
                all_gate = _as_decision(all_gate, self.policy, "judge_gate")
            candidates = [per_check_decision, deterministic_gate, all_gate]
            decision = _worst(candidates, default=per_check_decision)
            aggregate_binds = (
                max(_SEVERITY[deterministic_gate], _SEVERITY[all_gate])
                == _SEVERITY[decision]
            )

            if _SEVERITY[decision] > _SEVERITY[per_check_decision]:
                risk = ctx.get("risk", {}).get("__gate__")
                if _SEVERITY[deterministic_gate] > _SEVERITY[all_gate]:
                    risk = deterministic_risk
                if isinstance(risk, Mapping):
                    if isinstance(ctx, MutableMapping):
                        ctx.setdefault("risk", {})["__gate__"] = dict(risk)
                        ctx["risk"]["__gate__"]["decided_by"] = "aggregate"
                    tail = risk.get("gate_cvar")
                    abstention = risk.get("cost_abstain")
                    checks_count = risk.get("checks")
                    assumption = risk.get("assumption")
                    if all(value is not None for value in (tail, abstention, checks_count, assumption)):
                        aggregate_reason = (
                            f"gate tail cost {tail:.1f} vs abstention {abstention:.1f} "
                            f"({checks_count} checks, {assumption})"
                        )
        # decided_by (Sunday Review 1 clarification, extended by Registry
        # Amendment 3 to four values and by Amendment 4 to five): which
        # mechanism was DECISIVE, most
        # structural first when several bind at the final severity —
        # ceiling > aggregate > per_check, where "ceiling" means the
        # engine's SCALE cap when no deterministic check ASSESSED the
        # output, exclusively (the policy's CVaR bar remains the per-check
        # allow_barred_by_ceiling fact in the risk block). ALLOW verdicts
        # are always per_check: nothing constrained, so nothing "bound".
        # The fourth value, "not_assessed", is set further down and only
        # when that clause is what turned an ALLOW into a SCALE.
        has_deterministic = _has_assessed_deterministic(records)
        if _SEVERITY[decision] == 0:
            decided_by = "per_check"
        elif not has_deterministic and decision is Decision.SCALE:
            decided_by = "ceiling"
        elif aggregate_binds:
            decided_by = "aggregate"
        else:
            decided_by = "per_check"

        # Amendment 3, the fourth composition clause: unassessed is not
        # passed. A partial or not-assessed result from ANY selected check
        # makes ALLOW unreachable, whatever the policy priced. It only ever
        # raises ALLOW to SCALE, so stricter verdicts are untouched, and
        # decided_by names it only when it is what changed the verdict.
        if decision is Decision.ALLOW and _has_unassessed(records):
            decision = Decision.SCALE
            decided_by = "not_assessed"

        # Amendment 4, the fifth composition clause: a check that is less
        # sure than the policy requires cannot be beside an ALLOW, whether
        # it is deterministic or learned. Like the clause above it only
        # raises ALLOW to SCALE, and decided_by names it only when it is
        # what changed the verdict; the record lists every such check
        # whatever the verdict.
        if decision is Decision.ALLOW and any(
            r.result.confidence < min_confidence for r in records
        ):
            decision = Decision.SCALE
            decided_by = "low_confidence"

        if aggregate_reason is not None:
            # A custom policy can put caller text in the block this sentence
            # is built from. It is shown in reasons and stored in the log.
            try:
                if terms is None:
                    raise masking.MaskingError(terms_failure)
                aggregate_reason = masking.mask_text(aggregate_reason, terms)
            except Exception as exc:  # noqa: BLE001 - never shown unmasked
                aggregate_reason = (
                    "aggregate reason not shown: it could not be masked "
                    f"({type(exc).__name__})"
                )

        verdict = Verdict(
            record_id=str(uuid.uuid4()),
            decision=decision,
            records=tuple(records),
            # Only on SCALE: a scale_path on ALLOW/ABSTAIN would mislead.
            scale_path=scale_path if decision is Decision.SCALE else None,
            aggregate_reason=aggregate_reason,
            decided_by=decided_by,
            min_confidence=min_confidence,
        )
        if self.log is not None:
            # Loud, but not lossy: the verdict is fully formed before the
            # write attempt; on failure it rides out on the error.
            from decision_governor.instrumentation.errors import LogWriteError
            from decision_governor.instrumentation.records import build_record

            describes = {check.name: _described(check) for check in selected}
            try:
                self.log.write(
                    build_record(
                        verdict, self.policy, ctx, self.deployment, describes,
                        mask_terms=terms,
                    )
                )
            except Exception as exc:
                raise LogWriteError(verdict, exc) from exc
        return verdict

    def report_outcome(
        self,
        record_id: str,
        ok: bool,
        detail: Mapping[str, Any] | None = None,
    ) -> dict[str, Any]:
        """Amend the stored record's execution outcome (the system's only
        mutation; provenance, never a recomputation input)."""
        if self.log is None:
            raise NoLogConfigured()
        from decision_governor.instrumentation.outcomes import report_outcome

        # The detail is stored. It is masked with the patterns and the terms
        # of the registered checks; the custom_terms of the evaluation's own
        # context are not known here.
        terms: tuple[str, ...] | None
        try:
            terms = masking.gate_terms({}, self._registry.values())
        except Exception:  # noqa: BLE001 - unreadable terms: the detail is not stored
            terms = None
        return report_outcome(self.log, record_id, ok, detail, mask_terms=terms)


def gate(
    gov: Governor,
    checks: Sequence[str] | None = None,
    scale_path: str | None = None,
    facts: Callable[[Mapping[str, Any]], Any] | None = None,
) -> Callable[[Callable[P, Any]], Callable[P, GateResult]]:
    """Sugar over evaluate() — thin on purpose, so the imperative and
    decorated paths can never diverge.

    `facts` extracts the fact source from the wrapped function's kwargs;
    this is how claims_supported gets its ground truth in G-3 without the
    gate knowing anything about NLI.

    The wrapped function runs first, so whatever it does has been done
    before any check looks at its output. A check that fails then gives a
    GateResult whose verdict is SCALE at least (see _run_check); read the
    decision before using the output. An exception from the function
    itself, from `facts`, or an IntegrityFailure from a check propagates.
    """

    def decorator(fn: Callable[P, Any]) -> Callable[P, GateResult]:
        @functools.wraps(fn)
        def wrapper(*args: P.args, **kwargs: P.kwargs) -> GateResult:
            output = fn(*args, **kwargs)
            context: dict[str, Any] = {"gate": fn.__name__, "kwargs": kwargs}
            if facts is not None:
                context["facts"] = facts(kwargs)
            return GateResult(
                output, gov.evaluate(output, context, scale_path, checks=checks)
            )

        return wrapper

    return decorator
