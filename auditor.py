"""Audit an IT asset inventory CSV for common record problems.

Portfolio project by Jay Doshi. Reads an inventory export with the
columns asset_tag, device_type, serial_number, assigned_to, location,
status, warranty_end, and last_seen, then reports duplicate tags or
serial numbers, devices in use with nobody assigned, missing serials
or locations, expired or soon to expire warranties, and devices that
have not been seen in a long time. Standard library only.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import sys
from collections import Counter
from dataclasses import dataclass
from datetime import date
from pathlib import Path

REQUIRED_COLUMNS = ("asset_tag", "device_type", "serial_number",
                    "assigned_to", "location", "status",
                    "warranty_end", "last_seen")
VALID_STATUSES = ("in-use", "in-stock", "in-repair", "retired")


@dataclass
class Asset:
    asset_tag: str
    device_type: str
    serial_number: str
    assigned_to: str
    location: str
    status: str
    warranty_end: date | None
    last_seen: date | None


@dataclass
class Finding:
    asset_tag: str
    issue: str
    severity: str = "warning"  # warning or critical


def parse_date(raw: str, line: int, column: str) -> date | None:
    raw = raw.strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        raise ValueError(
            f"Line {line}: {column} must be YYYY-MM-DD, got {raw!r}")


def load_assets(path: str | Path) -> list[Asset]:
    with open(path, newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None:
            raise ValueError("CSV file is empty or has no header row")
        missing = [c for c in REQUIRED_COLUMNS if c not in reader.fieldnames]
        if missing:
            raise ValueError(f"Missing required column(s): {', '.join(missing)}")
        assets: list[Asset] = []
        for line, row in enumerate(reader, start=2):
            values = {c: (row.get(c) or "").strip() for c in REQUIRED_COLUMNS}
            if not any(values.values()):
                continue
            if not values["asset_tag"]:
                raise ValueError(f"Line {line}: asset_tag is required")
            assets.append(Asset(
                asset_tag=values["asset_tag"],
                device_type=values["device_type"] or "unknown",
                serial_number=values["serial_number"],
                assigned_to=values["assigned_to"],
                location=values["location"],
                status=values["status"].lower().replace("_", "-").replace(" ", "-"),
                warranty_end=parse_date(values["warranty_end"], line, "warranty_end"),
                last_seen=parse_date(values["last_seen"], line, "last_seen"),
            ))
    if not assets:
        raise ValueError("No assets found in CSV")
    return assets


def audit(assets: list[Asset], as_of: date | None = None,
          warranty_days: int = 90, stale_days: int = 180) -> list[Finding]:
    """Return one finding per problem, in inventory order.

    Retired devices are only checked for duplicate tags and serials,
    since nobody needs a warranty or a location for a device that has
    already left service.
    """
    as_of = as_of or date.today()
    tag_counts = Counter(a.asset_tag for a in assets)
    serial_counts = Counter(a.serial_number for a in assets if a.serial_number)
    findings: list[Finding] = []
    for asset in assets:
        tag = asset.asset_tag
        if tag_counts[tag] > 1:
            findings.append(Finding(tag, "duplicate asset tag", "critical"))
        if asset.serial_number and serial_counts[asset.serial_number] > 1:
            findings.append(Finding(
                tag, f"duplicate serial number: {asset.serial_number}",
                "critical"))
        if asset.status == "retired":
            continue
        if asset.status not in VALID_STATUSES:
            findings.append(Finding(
                tag, f"unknown status: {asset.status or '(blank)'} "
                     f"(allowed: {', '.join(VALID_STATUSES)})"))
        if not asset.serial_number:
            findings.append(Finding(tag, "missing serial number"))
        if not asset.location:
            findings.append(Finding(tag, "missing location"))
        if asset.status == "in-use" and not asset.assigned_to:
            findings.append(Finding(
                tag, "in use but not assigned to anyone", "critical"))
        if asset.warranty_end is None:
            findings.append(Finding(tag, "missing warranty end date"))
        elif asset.warranty_end < as_of:
            findings.append(Finding(
                tag, f"warranty expired on {asset.warranty_end.isoformat()}"))
        elif (asset.warranty_end - as_of).days <= warranty_days:
            days = (asset.warranty_end - as_of).days
            findings.append(Finding(
                tag, f"warranty expires in {days} days "
                     f"({asset.warranty_end.isoformat()})"))
        if asset.status == "in-use":
            if asset.last_seen is None:
                findings.append(Finding(tag, "in use but never seen"))
            elif (as_of - asset.last_seen).days > stale_days:
                days = (as_of - asset.last_seen).days
                findings.append(Finding(
                    tag, f"not seen in {days} days "
                         f"(last seen {asset.last_seen.isoformat()})"))
    return findings


def summary(assets: list[Asset], findings: list[Finding]) -> dict:
    flagged = {f.asset_tag for f in findings}
    return {
        "assets": len(assets),
        "clean": len(assets) - len(flagged),
        "findings": len(findings),
        "critical": sum(1 for f in findings if f.severity == "critical"),
        "by_status": dict(sorted(Counter(a.status for a in assets).items())),
    }


def format_report(assets: list[Asset], findings: list[Finding],
                  as_of: date) -> str:
    stats = summary(assets, findings)
    lines = [
        "Asset inventory audit",
        "=====================",
        f"As of   : {as_of.isoformat()}",
        f"Assets  : {stats['assets']}",
        f"Clean   : {stats['clean']}",
        f"Findings: {stats['findings']} ({stats['critical']} critical)",
        "",
    ]
    if not findings:
        lines.append("No problems found. Every record looks complete.")
    else:
        for finding in findings:
            marker = "CRITICAL" if finding.severity == "critical" else "warning"
            lines.append(f"  [{marker}] {finding.asset_tag}: {finding.issue}")
    return "\n".join(lines) + "\n"


def to_json(assets: list[Asset], findings: list[Finding], as_of: date) -> str:
    payload = {
        "as_of": as_of.isoformat(),
        "summary": summary(assets, findings),
        "findings": [
            {"asset_tag": f.asset_tag, "issue": f.issue,
             "severity": f.severity}
            for f in findings
        ],
    }
    return json.dumps(payload, indent=2) + "\n"



def findings_to_csv(assets: list[Asset], findings: list[Finding]) -> str:
    """Return findings as CSV text, one row per finding.

    Each row carries the asset details a ticket needs (type, owner,
    location, status) next to the issue, so the export can be
    imported or sent to whoever owns the records without a lookup.
    A clean inventory still produces the header row.
    """
    by_tag = {}
    for asset in assets:
        by_tag.setdefault(asset.asset_tag, asset)
    buffer = io.StringIO()
    writer = csv.writer(buffer)
    writer.writerow(["asset_tag", "device_type", "assigned_to",
                     "location", "status", "severity", "issue"])
    for finding in findings:
        asset = by_tag.get(finding.asset_tag)
        writer.writerow([
            finding.asset_tag,
            asset.device_type if asset else "",
            asset.assigned_to if asset else "",
            asset.location if asset else "",
            asset.status if asset else "",
            finding.severity,
            finding.issue,
        ])
    return buffer.getvalue()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Audit an IT asset inventory CSV")
    parser.add_argument("file", help="Inventory CSV (columns: "
                        + ", ".join(REQUIRED_COLUMNS) + ")")
    parser.add_argument("--as-of", help="Audit date, YYYY-MM-DD "
                        "(default: today). Useful for repeatable reports.")
    parser.add_argument("--warranty-days", type=int, default=90,
                        help="Warn when a warranty ends within this many "
                             "days (default: 90)")
    parser.add_argument("--stale-days", type=int, default=180,
                        help="Warn when an in-use device was last seen more "
                             "than this many days ago (default: 180)")
    parser.add_argument("--json", action="store_true",
                        help="Print JSON instead of the text report")
    parser.add_argument("--csv-out", metavar="PATH",
                        help="Also write findings to this CSV file, "
                             "one row per finding, for ticket imports")
    args = parser.parse_args(argv)

    if args.warranty_days < 0 or args.stale_days < 0:
        print("Error: day thresholds cannot be negative", file=sys.stderr)
        return 2
    try:
        as_of = date.fromisoformat(args.as_of) if args.as_of else date.today()
    except ValueError:
        print(f"Error: --as-of must be YYYY-MM-DD, got {args.as_of!r}",
              file=sys.stderr)
        return 2
    try:
        assets = load_assets(args.file)
    except (OSError, ValueError) as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 2

    findings = audit(assets, as_of=as_of,
                     warranty_days=args.warranty_days,
                     stale_days=args.stale_days)
    if args.csv_out:
        try:
            Path(args.csv_out).write_text(
                findings_to_csv(assets, findings), encoding="utf-8")
        except OSError as exc:
            print(f"Error: could not write CSV: {exc}", file=sys.stderr)
            return 2
    if args.json:
        print(to_json(assets, findings, as_of), end="")
    else:
        print(format_report(assets, findings, as_of), end="")
    # Exit 1 when anything needs attention, 2 for bad input above.
    return 1 if findings else 0


if __name__ == "__main__":
    sys.exit(main())
