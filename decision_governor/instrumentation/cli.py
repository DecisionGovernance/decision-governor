"""The `governor` console script: audit export | audit verify.

argparse only, no click dependency.

Exit codes of `audit verify`: 0 PASS, 3 INCOMPLETE (nothing wrong found,
but at least one verdict was not fully recomputed, or there were no
records), 1 FAIL. argparse itself uses 2 for a usage error. `audit
export` exits 1 when it refuses to write.
"""
from __future__ import annotations

import argparse
from collections.abc import Sequence

from decision_governor.instrumentation.audit import export_all, verify_all
from decision_governor.instrumentation.errors import ExportRefused
from decision_governor.instrumentation.sinks import SQLiteSink


def main(argv: Sequence[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="governor", description="Decision Governor instrumentation tools."
    )
    sub = parser.add_subparsers(dest="command", required=True)

    audit = sub.add_parser("audit", help="audit bundle tools")
    audit_sub = audit.add_subparsers(dest="audit_command", required=True)

    exp = audit_sub.add_parser("export", help="export an audit bundle")
    exp.add_argument("--db", required=True, help="path to the decision log")
    exp.add_argument("-o", "--out", required=True, help="bundle output directory")
    exp.add_argument("--from", dest="from_ts", default=None, help="ISO lower bound")
    exp.add_argument("--to", dest="to_ts", default=None, help="ISO upper bound")
    exp.add_argument(
        "--redact-costs", action="store_true",
        help="write an export with no cost values: cost names stay, and every "
             "cost, cost-derived number and priced text is removed from the "
             "exported copy of each record (the log is not changed)",
    )
    exp.add_argument(
        "--replace", action="store_true",
        help="replace an export already in the output directory (it is refused "
             "otherwise); files this tool did not write are never deleted",
    )

    ver = audit_sub.add_parser("verify", help="verify an audit bundle")
    ver.add_argument("bundle", help="bundle directory to verify")

    args = parser.parse_args(argv)
    if args.audit_command == "export":
        try:
            bundles = export_all(
                SQLiteSink(args.db), args.out,
                from_ts=args.from_ts, to_ts=args.to_ts,
                redact_costs=args.redact_costs, replace=args.replace,
            )
        except ExportRefused as exc:
            print(f"REFUSED: {exc}")
            return 1
        if len(bundles) > 1:
            print(
                f"the log holds records of schema versions {', '.join(sorted(bundles))}: "
                "one bundle per schema version was written"
            )
        for version, out in sorted(bundles.items()):
            print(f"bundle written to {out} (schema {version})")
        return 0
    results = verify_all(args.bundle)
    for path, result in results.items():
        if len(results) > 1:
            print(f"== {path}")
        print(result.report)
    statuses = {result.status for result in results.values()}
    if len(results) > 1:
        # The last line a reader sees must not be one bundle's own PASS
        # when another result failed.
        counts = [result.status for result in results.values()]
        if "FAIL" in statuses:
            print(f"== overall: FAIL ({counts.count('FAIL')} of {len(counts)} results failed)")
        elif "INCOMPLETE" in statuses:
            print(
                f"== overall: INCOMPLETE ({counts.count('INCOMPLETE')} of "
                f"{len(counts)} results incomplete)"
            )
        else:
            print(f"== overall: every one of {len(counts)} results is ok")
    if "FAIL" in statuses:
        return 1
    return 3 if "INCOMPLETE" in statuses else 0
