import json
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest

from sheet_drift import compare


class ExportTests(unittest.TestCase):
    def setUp(self):
        area = TemporaryDirectory()
        self.addCleanup(area.cleanup)
        self.before = Path(area.name) / "before.csv"
        self.after = Path(area.name) / "after.csv"

    def run_diff(self, before, after, **options):
        self.before.write_text(before, encoding="utf-8")
        self.after.write_text(after, encoding="utf-8")
        return compare(self.before, self.after, "id", **options)

    def test_reorder_is_not_change(self):
        r = self.run_diff("id,name\nA,One\nB,Two\n", "name,id\nTwo,B\nOne,A\n")
        self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (0, 0, 0))

    def test_zero_loss_is_a_hint_not_a_match(self):
        r = self.run_diff("id,price\n001,10\nX,12\n", "id;price\n1;10\nX;14\n", after_delimiter=";")
        self.assertEqual(r["possible_leading_zero_loss"], [{"before_line": 2, "after_line": 2}])
        self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (1, 1, 1))

    def test_ambiguous_hint_is_suppressed(self):
        r = self.run_diff("id\n01\n001\n", "id\n1\n")
        self.assertEqual(r["possible_leading_zero_loss"], [])

    def test_utf8_bom_and_multiline(self):
        r = self.run_diff('\ufeffid,notes\nX,"a\nb"\n001,c\n', 'id,notes\nX,"a\nb"\n1,c\n')
        self.assertEqual(r["possible_leading_zero_loss"], [{"before_line": 4, "after_line": 4}])

    def test_rejects_bad_rows(self):
        for invalid in ["id,v\nX\n", "id,v\nX,a\nX,b\n", "id,v\n,a\n", "id,id\nX,a\n", 'id,v\nX,"unfinished\n']:
            with self.subTest(invalid=invalid):
                with self.assertRaises((ValueError, __import__("csv").Error)):
                    self.run_diff(invalid, "id,v\n")

    def test_reports_schema_changes_without_values(self):
        r = self.run_diff("id,gone,v\nkeep,x,secret\n", "id,new,v\nkeep,y,changed\n")
        self.assertEqual(r["added_columns"], ["new"])
        self.assertEqual(r["removed_columns"], ["gone"])
        self.assertEqual(r["changes_by_column"], {"v": 1})
        self.assertNotIn("secret", json.dumps(r))

    def test_cli_with_real_files(self):
        self.before.write_text("id,price\n001,10\n")
        self.after.write_text("id;price\n1;10\n")
        p = subprocess.run([sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
                            str(self.before), str(self.after), "--key", "id", "--after-delimiter", ";"],
                           capture_output=True, text=True, check=True)
        self.assertEqual(json.loads(p.stdout)["possible_leading_zero_loss"][0]["after_line"], 2)


if __name__ == "__main__":
    unittest.main()
