import csv
from pathlib import Path
import unittest

DATA = Path(__file__).resolve().parents[1] / "data"

TABLES = {
    'entrance_windows': ('frame venue day gate hour scope state count_unit', 'frame'),
    'manual_windows': ('manual frame venue method sampling_probability observed_people shared_source state', 'manual'),
    'scans': ('scan frame ticket family_size rescan_of family_eligible', 'scan'),
    'supplement': ('batch frame manual verified_people received_at state', 'batch'),
    'shared_review': ('review source min_ratio max_ratio issued_at reason', 'review'),
    'planned_distribution': ('edition period_lo period_hi window_scope status audiences issued_at', 'edition'),
    'announced_ranks': ('edition venue rank as_of', 'edition venue'),
}


class SourceDataTests(unittest.TestCase):
    def load(self, name):
        fields, _ = TABLES[name]
        with (DATA / (name + ".csv")).open(encoding="utf-8", newline="") as handle:
            contents = csv.DictReader(handle)
            self.assertEqual(contents.fieldnames, fields.split())
            records = list(contents)
        self.assertTrue(records)
        self.assertTrue(all(None not in row and None not in row.values() for row in records))
        return records

    def test_format_and_record_keys(self):
        for name, (_, key) in TABLES.items():
            with self.subTest(table=name):
                records = self.load(name)
                values = [tuple(row[field] for field in key.split()) for row in records]
                self.assertTrue(all(all(value) for value in values))
                self.assertEqual(len(values), len(set(values)))

    def test_related_source_records(self):
        rows = {name: self.load(name) for name in TABLES}
        self.assertTrue(any(r["rescan_of"] for r in rows["scans"]))
        self.assertTrue(any(r["method"] == "incident" for r in rows["manual_windows"]))
        shared = {r["venue"] for r in rows["manual_windows"] if r["shared_source"] == "team-X"}
        self.assertGreaterEqual(len(shared), 2)
        self.assertTrue(any(r["status"] == "issued" for r in rows["planned_distribution"]))
        self.assertTrue(any(r["state"] == "lost" for r in rows["entrance_windows"]))
