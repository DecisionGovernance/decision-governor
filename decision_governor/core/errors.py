"""Typed exceptions. Standard: every message says what the caller should *do*."""
from __future__ import annotations

from collections.abc import Iterable


class GovernorError(Exception):
    """Base class for all Decision Governor errors."""


class IntegrityFailure(GovernorError):
    """Something a verdict depends on is not what it was pinned to be.

    The one kind of error from inside a check that the engine does not turn
    into a not-assessed result: it always propagates out of evaluate() and
    @gate. A model file that does not match its hash is not an outage, and
    carrying on at SCALE would hide it. `checks._models.PinVerificationError`
    is the built-in case.
    """


class NoChecksRegistered(GovernorError):
    def __init__(self) -> None:
        super().__init__(
            "This Governor has no checks: register at least one check with "
            "gov.register() before calling evaluate()."
        )


class UnknownCheck(GovernorError):
    def __init__(self, name: str, registered: Iterable[str]) -> None:
        names = tuple(sorted(registered))
        listing = ", ".join(repr(n) for n in names) if names else "(none)"
        super().__init__(
            f"No check named {name!r} is registered. Registered checks: {listing}. "
            "Pass one of those names, or register the missing check with gov.register()."
        )
        self.name = name
        self.registered = names


class NoLogConfigured(GovernorError):
    def __init__(self) -> None:
        super().__init__(
            "this Governor has no decision log: construct it with "
            "log='decisions.db' (or a Sink) before calling report_outcome()."
        )


class InvalidPolicy(GovernorError):
    """The policy has no judge(), or one of its methods answered with
    something that is not a Decision.

    `returned` is the TYPE NAME of a bad answer, never the answer itself:
    a policy can build its answer from caller text.
    """

    def __init__(
        self, policy: object, missing: str = "judge", returned: str | None = None
    ) -> None:
        if returned is None:
            super().__init__(
                f"{type(policy).__name__} does not satisfy the Policy protocol: it has "
                f"no callable {missing}() method. Implement "
                f"{missing}(check_name, result, context) -> Decision on it, or pass a "
                "ThresholdPolicy instance."
            )
        else:
            allowed_none = " or None" if missing == "judge_gate" else ""
            super().__init__(
                f"{type(policy).__name__}.{missing}() returned a value of type "
                f"{returned} that is not a Decision. Return Decision.ALLOW, "
                f"Decision.SCALE or Decision.ABSTAIN{allowed_none} (the strings "
                "'allow', 'scale' and 'abstain' are accepted and converted). "
                "No verdict was produced and nothing was logged."
            )
        self.missing = missing
        self.returned = returned
