# Asset Inventory Auditor

A small Python CLI that checks an IT asset inventory CSV for the record
problems that cause trouble later: duplicate asset tags or serial
numbers, devices in use with nobody assigned, missing serials or
locations, warranties that have expired or end soon, and devices that
have not been seen in months.

*Portfolio project by Jay Doshi, built to demonstrate IT support and
asset management basics. The sample inventory is made up, not from a
real workplace.*

## Why I built it

In IT support, a messy inventory means a laptop nobody can find, a
warranty claim that fails because coverage lapsed, or two devices
sharing one serial number in the system. This tool reads one export
and lists every problem in a single pass, sorted by asset tag, so the
fix list can go straight to whoever owns the records.

## What it checks

- Duplicate asset tags and duplicate serial numbers (critical)
- Devices marked in use with no one assigned (critical)
- Missing serial number, location, or warranty end date
- Warranty already expired, or ending within 90 days by default
- In-use devices not seen in 180 days by default, which often means
  lost, shelved, or never returned
- Unknown status values, so `inuse` or `active` get flagged instead
  of quietly splitting reports. Allowed: `in-use`, `in-stock`,
  `in-repair`, `retired`
- Retired devices are skipped for everything except duplicates, since
  nobody needs a warranty date for a device that already left service

## Tech

Python 3.10+ standard library only. No external dependencies.

## Usage

Input CSV columns: `asset_tag, device_type, serial_number,
assigned_to, location, status, warranty_end, last_seen`, with dates in
`YYYY-MM-DD` format. Sample data is in `data/sample_assets.csv`.

```bash
git clone https://github.com/jaydoshi2510/asset-inventory-auditor.git
cd asset-inventory-auditor
python3 auditor.py data/sample_assets.csv --as-of 2026-12-23
```

Real output from the sample file:

```text
Asset inventory audit
=====================
As of   : 2026-12-23
Assets  : 8
Clean   : 2
Findings: 10 (3 critical)

  [CRITICAL] LT-1002: duplicate serial number: SN-8842
  [CRITICAL] LT-1002: in use but not assigned to anyone
  [warning] LT-1002: warranty expires in 23 days (2027-01-15)
  [CRITICAL] LT-1003: duplicate serial number: SN-8842
  [warning] LT-1003: warranty expired on 2026-09-01
  [warning] LT-1003: not seen in 227 days (last seen 2026-05-10)
  [warning] MN-2001: missing serial number
  [warning] DK-3001: missing location
  [warning] LT-1004: missing location
  [warning] PH-4001: missing warranty end date
```

The `--as-of` flag pins the audit date so a report can be repeated
later and give the same answer. Without it, the tool uses today.

More options:

```bash
python3 auditor.py data/sample_assets.csv --json
python3 auditor.py data/sample_assets.csv --warranty-days 30 --stale-days 90
python3 auditor.py data/sample_assets.csv --csv-out findings.csv
```

The `--csv-out` flag also writes one row per finding to a CSV file
with the asset type, owner, location, and status next to each issue,
ready for a ticket import or to send to whoever owns the records.
The text or JSON report still prints as usual.

Exit codes: 0 when every record is clean, 1 when findings exist, 2 for
a missing or invalid file. That makes it easy to run on a schedule.

## Tests

```bash
python3 -m unittest discover -s tests -v
```

22 tests cover CSV loading and validation, duplicate detection,
unassigned devices, warranty windows, stale devices, retired device
handling, summary counts, JSON output, CSV export, and CLI exit
codes.

## Project structure

```text
auditor.py                  # loader, audit rules, report, CLI
data/sample_assets.csv      # made up sample inventory
tests/test_auditor.py       # unit and CLI tests
```

## What this demonstrates

IT asset management basics applied to a support problem: why clean
records matter for warranty claims and device recovery, defensive
parsing of messy exports with clear line level errors, and a small CLI
with script friendly exit codes. Built as a portfolio project with
simulated data.

## Future improvements

- Age check based on purchase date, to plan refresh cycles
- Owner summary showing how many devices each person holds

## License

MIT, see [LICENSE](LICENSE).
