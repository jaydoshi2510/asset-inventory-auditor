import csv
import io
import json
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import date
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from auditor import (audit, findings_to_csv, load_assets, main,
                     summary, to_json)

SAMPLE = Path(__file__).resolve().parent.parent / "data" / "sample_assets.csv"
AS_OF = date(2026, 12, 23)
HEADER = ("asset_tag,device_type,serial_number,assigned_to,location,"
          "status,warranty_end,last_seen\n")


def write_csv(text):
    fh = tempfile.NamedTemporaryFile("w", suffix=".csv", delete=False)
    fh.write(text)
    fh.close()
    return fh.name


class TestLoad(unittest.TestCase):
    def test_loads_sample(self):
        assets = load_assets(SAMPLE)
        self.assertEqual(len(assets), 8)
        self.assertEqual(assets[0].asset_tag, "LT-1001")
        self.assertEqual(assets[0].warranty_end, date(2027, 6, 30))

    def test_missing_column_raises(self):
        path = write_csv("asset_tag,status\nLT-1,in-use\n")
        with self.assertRaises(ValueError):
            load_assets(path)

    def test_bad_date_raises_with_line(self):
        path = write_csv(HEADER + "LT-1,laptop,SN1,Jay,Office,in-use,"
                                  "30-06-2027,2026-12-20\n")
        with self.assertRaises(ValueError) as ctx:
            load_assets(path)
        self.assertIn("warranty_end", str(ctx.exception))

    def test_blank_tag_raises(self):
        path = write_csv(HEADER + ",laptop,SN1,Jay,Office,in-use,"
                                  "2027-06-30,2026-12-20\n")
        with self.assertRaises(ValueError):
            load_assets(path)

    def test_status_is_normalized(self):
        path = write_csv(HEADER + "LT-1,laptop,SN1,Jay,Office,In Use,"
                                  "2027-06-30,2026-12-20\n")
        self.assertEqual(load_assets(path)[0].status, "in-use")


class TestAudit(unittest.TestCase):
    def setUp(self):
        self.assets = load_assets(SAMPLE)
        self.findings = audit(self.assets, as_of=AS_OF)
        self.issues = {(f.asset_tag, f.issue) for f in self.findings}

    def test_clean_asset_has_no_findings(self):
        self.assertNotIn("LT-1001", {f.asset_tag for f in self.findings})

    def test_retired_asset_is_skipped(self):
        self.assertNotIn("LT-0990", {f.asset_tag for f in self.findings})

    def test_unassigned_in_use_is_critical(self):
        hits = [f for f in self.findings
                if f.asset_tag == "LT-1002" and "not assigned" in f.issue]
        self.assertEqual(len(hits), 1)
        self.assertEqual(hits[0].severity, "critical")

    def test_duplicate_serial_flagged_on_both(self):
        tags = {f.asset_tag for f in self.findings
                if "duplicate serial" in f.issue}
        self.assertEqual(tags, {"LT-1002", "LT-1003"})

    def test_warranty_expired_and_expiring_soon(self):
        text = " ".join(f.issue for f in self.findings)
        self.assertIn("warranty expired on 2026-09-01", text)
        self.assertIn("warranty expires in 23 days", text)

    def test_missing_fields_flagged(self):
        text = " ".join(f.issue for f in self.findings)
        self.assertIn("missing serial number", text)
        self.assertIn("missing location", text)
        self.assertIn("missing warranty end date", text)

    def test_stale_device_flagged(self):
        hits = [f for f in self.findings if "not seen in" in f.issue]
        self.assertEqual([f.asset_tag for f in hits], ["LT-1003"])

    def test_summary_counts(self):
        stats = summary(self.assets, self.findings)
        self.assertEqual(stats["assets"], 8)
        self.assertEqual(stats["clean"], 2)
        self.assertGreaterEqual(stats["critical"], 3)

    def test_wider_warranty_window_catches_more(self):
        narrow = audit(self.assets, as_of=AS_OF, warranty_days=10)
        wide = audit(self.assets, as_of=AS_OF, warranty_days=400)
        self.assertGreater(len(wide), len(narrow))


class TestCli(unittest.TestCase):
    def run_main(self, argv):
        out, err = io.StringIO(), io.StringIO()
        with redirect_stdout(out), redirect_stderr(err):
            code = main(argv)
        return code, out.getvalue(), err.getvalue()

    def test_sample_exits_1_with_report(self):
        code, out, _ = self.run_main([str(SAMPLE), "--as-of", "2026-12-23"])
        self.assertEqual(code, 1)
        self.assertIn("Asset inventory audit", out)
        self.assertIn("LT-1002", out)

    def test_json_output_parses(self):
        code, out, _ = self.run_main(
            [str(SAMPLE), "--as-of", "2026-12-23", "--json"])
        self.assertEqual(code, 1)
        payload = json.loads(out)
        self.assertEqual(payload["summary"]["assets"], 8)
        self.assertTrue(payload["findings"])

    def test_clean_inventory_exits_0(self):
        path = write_csv(HEADER + "LT-1,laptop,SN1,Jay,Office,in-use,"
                                  "2028-06-30,2026-12-20\n")
        code, out, _ = self.run_main([path, "--as-of", "2026-12-23"])
        self.assertEqual(code, 0)
        self.assertIn("No problems found", out)

    def test_bad_file_and_bad_date_exit_2(self):
        self.assertEqual(self.run_main(["/nonexistent/assets.csv"])[0], 2)
        self.assertEqual(
            self.run_main([str(SAMPLE), "--as-of", "23-12-2026"])[0], 2)


class TestCsvExport(unittest.TestCase):
    def setUp(self):
        self.assets = load_assets(SAMPLE)
        self.findings = audit(self.assets, as_of=AS_OF)

    def test_csv_has_header_and_one_row_per_finding(self):
        rows = list(csv.reader(io.StringIO(
            findings_to_csv(self.assets, self.findings))))
        self.assertEqual(rows[0], ["asset_tag", "device_type",
                                   "assigned_to", "location", "status",
                                   "severity", "issue"])
        self.assertEqual(len(rows) - 1, len(self.findings))

    def test_csv_row_carries_asset_details(self):
        rows = list(csv.DictReader(io.StringIO(
            findings_to_csv(self.assets, self.findings))))
        critical = [r for r in rows if r["severity"] == "critical"]
        self.assertTrue(critical)
        self.assertTrue(all(r["device_type"] for r in rows))

    def test_clean_inventory_exports_header_only(self):
        path = write_csv(HEADER + "LT-1,laptop,SN1,Jay,Office,in-use,"
                                  "2028-06-30,2026-12-20\n")
        assets = load_assets(path)
        rows = list(csv.reader(io.StringIO(
            findings_to_csv(assets, audit(assets, as_of=AS_OF)))))
        self.assertEqual(len(rows), 1)

    def test_cli_writes_csv_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_path = str(Path(tmp) / "findings.csv")
            out, err = io.StringIO(), io.StringIO()
            with redirect_stdout(out), redirect_stderr(err):
                code = main([str(SAMPLE), "--as-of", "2026-12-23",
                             "--csv-out", out_path])
            self.assertEqual(code, 1)
            rows = list(csv.reader(io.StringIO(
                Path(out_path).read_text(encoding="utf-8"))))
            self.assertGreater(len(rows), 1)


if __name__ == "__main__":
    unittest.main()
