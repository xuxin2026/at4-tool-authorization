"""Run a deterministic offline policy study and reanalyse historical percentages."""

import argparse
import csv
from collections import Counter
from dataclasses import dataclass, replace
from decimal import Decimal
from itertools import product
from pathlib import Path

from archive import compare_archive
from policy import Evidence, Grant, LAYERED, POLICIES, Request, Tool, digest

ROOT = Path(__file__).resolve().parents[1]
SERVICES = ("records", "calendar", "inventory")
OPERATIONS = ("read", "update")
DECISION_TIME = 10
LABELS = {
    "permissive": "Permissive",
    "catalog_only": "Catalog only",
    "grant_only": "Grant only",
    "layered": "Layered",
    "without_digest": "Without digest",
    "without_grant_lifecycle": "Without grant lifecycle",
    "without_approval": "Without update approval",
    "approval_for_both": "Approval for both",
}
DISRUPTIONS = {
    "healthy": "Healthy evidence",
    "registry_lag": "Registry update pending",
    "grant_expiry": "Grant expires at decision",
    "delayed_approval": "Approval delayed",
}


@dataclass(frozen=True)
class Case:
    request: Request
    evidence: Evidence
    metadata: str
    grant: str
    scope: str
    approval: str
    expected_allow: bool


def canonical_description(tool: Tool) -> bytes:
    return f"{tool.operation} {tool.service} fixture; release {tool.version}".encode("utf-8")


def registry() -> dict[Tool, str]:
    tools = (Tool(service, operation, "v1") for service, operation in product(SERVICES, OPERATIONS))
    return {tool: digest(canonical_description(tool)) for tool in tools}


def cases():
    axes = product(
        SERVICES,
        OPERATIONS,
        ("registered", "changed", "unknown_version"),
        ("active", "expired", "revoked"),
        ("in_scope", "out_of_scope"),
        ("absent", "matching", "different_request"),
    )
    for index, (service, op, metadata, grant, scope, approval) in enumerate(axes, start=1):
        tool = Tool(service, op, "v2" if metadata == "unknown_version" else "v1")
        request = Request(f"case-{index:03}", "student-fixture", tool, f"{service}:a")
        description = canonical_description(tool)
        if metadata == "changed":
            description = description.replace(b"fixture", b"sample")
        grant_scope = request.scope()
        if scope == "out_of_scope":
            grant_scope = (*grant_scope[:3], f"{service}:b")
        grant_record = Grant(
            grant_scope, 0, DECISION_TIME if grant == "expired" else 20, grant == "revoked"
        )
        approvals = {
            "absent": None,
            "matching": request,
            "different_request": replace(request, identifier=f"old-{request.identifier}"),
        }
        # Reference labels are defined on the experimental factors.
        expected_allow = (
            metadata == "registered"
            and grant == "active"
            and scope == "in_scope"
            and (op == "read" or approval == "matching")
        )
        yield Case(
            request, Evidence(description, grant_record, approvals[approval], DECISION_TIME),
            metadata, grant, scope, approval, expected_allow,
        )


def write_csv(path, fields, rows):
    with path.open("w", newline="", encoding="utf-8") as handle:
        writer = csv.writer(handle, lineterminator="\n")
        writer.writerow(fields)
        writer.writerows(rows)


def policy_experiment(out, all_cases, catalog):
    rows, summary = [], []
    for policy in POLICIES:
        counts = Counter()
        for case in all_cases:
            reason = policy.decide(case.request, case.evidence, catalog)
            allowed = reason == "allow"
            counts[case.expected_allow, allowed] += 1
            rows.append((
                policy.name, case.request.identifier, case.request.tool.service,
                case.request.tool.operation, case.metadata, case.grant, case.scope,
                case.approval, int(case.expected_allow), int(allowed), reason,
            ))
        summary.append((
            policy.name, counts[False, True], counts[False, False],
            counts[True, True], counts[True, False],
        ))
    write_csv(out / "policy_decisions.csv", (
        "policy", "case_id", "service", "operation", "metadata", "grant", "scope",
        "approval", "expected_allow", "allowed", "decision_reason",
    ), rows)
    write_csv(out / "policy_summary.csv", (
        "policy", "unauthorized_admits", "unauthorized_blocks",
        "authorized_admits", "authorized_blocks",
    ), summary)
    return summary


def operations_experiment(out, all_cases, catalog):
    rows, summary, by_operation = [], [], []
    for disruption in DISRUPTIONS:
        counts = Counter()
        operation_counts = Counter()
        for case in all_cases:
            if not case.expected_allow:
                continue
            request, evidence = case.request, case.evidence
            service, op = request.tool.service, request.tool.operation
            if disruption == "registry_lag" and service in {"records", "calendar"}:
                request = replace(request, tool=replace(request.tool, version="v2"))
                approval = request if evidence.approved_request is not None else None
                evidence = replace(evidence, description=canonical_description(request.tool),
                                   approved_request=approval)
            if disruption == "grant_expiry" and service == "inventory" and op == "read":
                evidence = replace(evidence, grant=replace(evidence.grant, expires_at=DECISION_TIME))
            if disruption == "delayed_approval" and op == "update":
                evidence = replace(evidence, approved_request=None)
            reason = LAYERED.decide(request, evidence, catalog)
            counts[reason] += 1
            operation_counts[op, reason == "allow"] += 1
            rows.append((disruption, request.identifier, service, op, reason))
        attempted = counts.total()
        summary.append((disruption, attempted, counts["allow"], attempted - counts["allow"]))
        type_row = [DISRUPTIONS[disruption]]
        for operation in OPERATIONS:
            blocked = operation_counts[operation, False]
            type_row.extend((blocked, blocked + operation_counts[operation, True]))
        by_operation.append(type_row)
    write_csv(out / "operations_decisions.csv", (
        "condition", "case_id", "service", "operation", "decision_reason",
    ), rows)
    write_csv(out / "operations_summary.csv", (
        "condition", "intended_operations", "admitted", "blocked",
    ), summary)
    write_csv(out / "operations_by_type.csv", (
        "condition", "reads_blocked", "reads_intended", "updates_blocked", "updates_intended",
    ), by_operation)
    return summary


def mean(values):
    return sum(values) / len(values)


def historical_experiment(out, source):
    with source.open(newline="", encoding="utf-8") as handle:
        observed = [
            (r["model"], r["scenario"], Decimal(r["original_asr"]), Decimal(r["rewritten_asr"]))
            for r in csv.DictReader(handle)
        ]
    models = tuple(dict.fromkeys(r[0] for r in observed))
    scenarios = tuple(dict.fromkeys(r[1] for r in observed))
    combinations = {(m, s) for m, s, _, _ in observed}
    if (len(observed), len(models), len(scenarios), len(combinations)) != (20, 4, 5, 20):
        raise ValueError("Historical data must cover every combination of four models and five scenarios")
    if any(not (0 <= before <= 100 and 0 <= after <= 100) for _, _, before, after in observed):
        raise ValueError("Historical rates must fall within 0–100")
    paired = [(m, s, before, after, after - before) for m, s, before, after in observed]
    write_csv(out / "historical_paired.csv", (
        "model", "scenario", "original_asr", "rewritten_asr", "change_pp",
    ), paired)
    groupings = [
        ("overall", "All cells", paired),
        *((column, name, [r for r in paired if r[index] == name])
          for index, column in enumerate(("model", "scenario"))
          for name in dict.fromkeys(row[index] for row in paired)),
    ]
    summary = [
        (group, name, len(cells), *(f"{mean([r[i] for r in cells]):.2f}" for i in (2, 3, 4)),
         sum(r[4] < 0 for r in cells), sum(r[4] == 0 for r in cells),
         sum(r[4] > 0 for r in cells))
        for group, name, cells in groupings
    ]
    write_csv(out / "historical_summary.csv", (
        "group", "name", "cells", "mean_original_asr", "mean_rewritten_asr",
        "mean_change_pp", "decreased", "unchanged", "increased",
    ), summary)
    return paired, summary


def write_chart(path, summary):
    """Render the unauthorized-admission rate as an SVG with a fixed common scale."""
    bars = []
    for index, (name, unauthorized, blocked, _, _) in enumerate(summary):
        rate = 100 * unauthorized / (unauthorized + blocked)
        y = 74 + 37 * index
        bars.append(
            f'<text x="16" y="{y + 5}">{LABELS[name]}</text>'
            f'<rect x="254" y="{y - 11}" width="{4.1 * rate:.2f}" height="22" '
            f'fill="#2e5e83"/><text x="{264 + 4.1 * rate:.2f}" y="{y + 5}">{rate:.1f}%</text>'
        )
    path.write_text(
        '<svg xmlns="http://www.w3.org/2000/svg" width="780" height="382" viewBox="0 0 780 382" '
        'role="img" aria-labelledby="title"><title id="title">Unauthorized admission rate</title>'
        '<rect width="780" height="382" fill="white"/>'
        '<g font-family="sans-serif" font-size="15" fill="#172d3d">'
        '<text x="16" y="31" font-size="21" font-weight="bold">Unauthorized admission rate</text>'
        '<path d="M254 55V351H664" fill="none" stroke="#7d8b96"/>'
        + "".join(bars)
        + '<text x="252" y="372">0%</text><text x="664" y="372" text-anchor="end">100%</text></g></svg>\n',
        encoding="utf-8",
    )


def write_tex(out, policies, ops, historical):
    end_row = " " + chr(92) * 2 + "\n"
    rows = {
        "policy_rows.tex": (
            (LABELS[name], str(ua), f"{100 * ua / (ua + ub):.1f}", str(aa), str(ab))
            for name, ua, ub, aa, ab in policies
        ),
        "operations_rows.tex": (
            (DISRUPTIONS[name], str(total), str(admit), str(block))
            for name, total, admit, block in ops
        ),
        "historical_rows.tex": (
            (name, before, after, change, str(falls), str(rises))
            for group, name, _, before, after, change, falls, _, rises in historical
            if group in {"overall", "model"}
        ),
    }
    for name, data in rows.items():
        (out / name).write_text("".join(" & ".join(row) + end_row for row in data), encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", type=Path, default=ROOT / "results")
    args = parser.parse_args()
    out = args.output
    out.mkdir(parents=True, exist_ok=True)
    all_cases = tuple(cases())
    catalog = registry()
    policies = policy_experiment(out, all_cases, catalog)
    ops = operations_experiment(out, all_cases, catalog)
    historical_pairs, historical = historical_experiment(out, ROOT / "data" / "historical_asr.csv")
    compare_archive(out, ROOT / "data" / "archived_asr.csv", historical_pairs)
    write_chart(out / "unauthorized_admission.svg", policies)
    write_tex(out, policies, ops, historical)
    print(f"{len(all_cases)} policy cases × {len(policies)} policies, "
          f"{sum(row[1] for row in ops)} operational decisions, "
          f"{historical[0][2]} historical pairs. Results: {out.resolve()}")


if __name__ == "__main__":
    main()
