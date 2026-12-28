"""Decision Governor: allow / scale / abstain governance for AI outputs and actions."""
from decision_governor.core.engine import Governor, gate
from decision_governor.core.errors import (
    DuplicateCheck,
    GovernorError,
    InvalidPolicy,
    NoChecksRegistered,
    NoLogConfigured,
    UnknownCheck,
)
from decision_governor.core.policy import Policy, ThresholdPolicy
from decision_governor.core.results import CheckRecord, GateResult, Verdict
from decision_governor.core.types import Assessment, Check, CheckResult, Decision, Evidence

__version__ = "0.2.0"
__all__ = [
    "Assessment",
    "Check",
    "CheckRecord",
    "CheckResult",
    "Decision",
    "DuplicateCheck",
    "Evidence",
    "GateResult",
    "Governor",
    "GovernorError",
    "InvalidPolicy",
    "NoChecksRegistered",
    "NoLogConfigured",
    "Policy",
    "ThresholdPolicy",
    "UnknownCheck",
    "Verdict",
    "__version__",
    "gate",
]
