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


class DuplicateCheck(GovernorError):
    """A second check was registered under a name already in use.

    A Governor keeps one check per name. Until 0.2.0 a second registration
    replaced the first without a word, so a check that would have failed
    could vanish from a gate. The message names the two classes, never a
    value of either check.
    """

    def __init__(self, name: str, registered: str, offered: str) -> None:
        super().__init__(
            f"A check named {name!r} is already registered (a {registered}); the "
            f"{offered} you are registering now would replace it, and its results "
            "would no longer reach the verdict. Give the new check a different "
            "name, or, if you mean to replace the first one, say so: "
            "gov.register(check, replace=True)."
        )
        self.name = name


# The one optional extra a built-in check can be missing, and the command
# that installs it. The text a user is shown is built from this table and
# from the check's name: never from an exception's own message, which can
# hold a path or anything else.
EXTRA_INSTALL_COMMANDS = {"llm": 'pip install "decision-governor[llm]"'}
_EXTRA_DESCRIPTIONS = {"llm": "the optional model packages"}


def missing_extra_message(check_name: str, extra: object) -> str | None:
    """The fixed sentence for a check that cannot run because an optional
    extra is not installed, or None when `extra` is not one this library
    has."""
    if not isinstance(extra, str) or extra not in EXTRA_INSTALL_COMMANDS:
        return None
    return (
        f"check {check_name!r} cannot run: {_EXTRA_DESCRIPTIONS[extra]} are not "
        f"installed. Install them with: {EXTRA_INSTALL_COMMANDS[extra]}"
    )


class MissingExtra(GovernorError):
    """A check cannot run because an optional extra is not installed.

    `extra` names the extra ("llm"). The engine records the check as
    not_assessed, like any check that raises, and adds the fixed sentence
    of missing_extra_message() to the evidence and to the warning. The
    exception's own message is for a caller who runs the check directly;
    the engine never stores it.
    """

    def __init__(self, extra: str, message: str) -> None:
        super().__init__(message)
        self.extra = extra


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
