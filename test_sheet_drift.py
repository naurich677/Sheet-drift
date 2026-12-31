import json
import os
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

    def run_diff(self, before, after, key="id", **options):
        self.before.write_text(before, encoding="utf-8")
        self.after.write_text(after, encoding="utf-8")
        return compare(self.before, self.after, key, **options)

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

    def test_cli_report_survives_restricted_stdout_encoding(self):
        self.before.write_text("SKU,Орналасу,Өнім\nA1,Астана,Дәптер\n", encoding="utf-8")
        self.after.write_text("SKU,Орналасу,Өнім\nA1,Астана,Қалам\n", encoding="utf-8")
        cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
               str(self.before), str(self.after), "--key", "SKU",
               "--key", "Орналасу", "--watch-column", "Өнім", "--exit-code"]
        expected = compare(self.before, self.after, ("SKU", "Орналасу"),
                           watch_columns=["Өнім"])
        self.assertEqual(expected["changes_by_column"], {"Өнім": 1})
        self.assertEqual(expected["watched_changes"],
                         [{"column": "Өнім", "before_line": 2, "after_line": 2}])
        for encoding in ("utf-8", "ascii", "cp1251", "ascii:replace",
                         "ascii:ignore", "ascii:backslashreplace"):
            for extra, status in [([], 1), (["--allow-change", "Өнім"], 0)]:
                with self.subTest(encoding=encoding, status=status):
                    p = subprocess.run(cmd + extra, capture_output=True,
                                       env={**os.environ, "PYTHONIOENCODING": encoding})
                    self.assertEqual(p.returncode, status)
                    self.assertEqual(p.stderr, b"")
                    decoded = p.stdout.decode(encoding.split(":")[0])
                    self.assertEqual(json.loads(decoded), expected)
                    self.assertEqual(decoded.splitlines(),
                                     json.dumps(expected, ensure_ascii=encoding != "utf-8",
                                                indent=2).splitlines())
                    for value in ("A1", "Астана", "Дәптер", "Қалам"):
                        self.assertNotIn(value, decoded)

    def test_cli_keeps_unicode_when_legacy_stdout_can_encode_it(self):
        self.before.write_text("id,Имя\nA,One\n", encoding="utf-8")
        self.after.write_text("id,Имя\nA,Two\n", encoding="utf-8")
        p = subprocess.run(
            [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
             str(self.before), str(self.after), "--key", "id"],
            env={**os.environ, "PYTHONIOENCODING": "cp1251"}, capture_output=True)
        self.assertEqual(p.returncode, 0)
        self.assertEqual(p.stderr, b"")
        decoded = p.stdout.decode("cp1251")
        self.assertIn('"Имя"', decoded)
        self.assertEqual(json.loads(decoded), compare(self.before, self.after, "id"))

    def test_composite_key_inventory_cli(self):
        self.before.write_text("SKU,Location,On hand (new)\n00124,Ottawa,7\n00124,New York,4\n")
        for quantity, changed in [(7, 0), (9, 1)]:
            with self.subTest(quantity=quantity):
                self.after.write_text(f"Location,On hand (new),SKU\nNew York,4,00124\nOttawa,{quantity},00124\n")
                cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
                       str(self.before), str(self.after), "--key", "SKU", "--key", "Location"]
                p = subprocess.run(cmd, capture_output=True, text=True, check=True)
                r = json.loads(p.stdout)
                self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (0, 0, changed))
                self.assertEqual(r["changes_by_column"], {"On hand (new)": 1} if changed else {})
                self.assertNotIn("Ottawa", p.stdout)
                self.assertNotIn("00124", p.stdout)

    def test_composite_key_rejects_duplicate_tuple_and_blank_part(self):
        header = "SKU,Location,Qty\n"
        for rows in ["00124,Ottawa,1\n00124,Ottawa,2\n",
                     "00124,   ,1\n", ",Ottawa,1\n"]:
            with self.subTest(rows=rows), self.assertRaisesRegex(ValueError, "blank or duplicate key"):
                self.run_diff(header + rows, header, key=("SKU", "Location"))

    def test_composite_key_distinguishes_delimiter_like_text(self):
        r = self.run_diff("a,b,v\na|b,c,1\na,b|c,2\n",
                          "a,b,v\na,b|c,2\na|b,c,1\n", key=("a", "b"))
        self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (0, 0, 0))

    def test_composite_key_never_normalizes_ids(self):
        r = self.run_diff("SKU,Location\n00124,Ottawa\n", "SKU,Location\n124,Ottawa\n",
                          key=("SKU", "Location"))
        self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (1, 1, 0))
        self.assertEqual(r["possible_leading_zero_loss"], [])

    def test_invalid_key_columns(self):
        raw = "SKU,Location\n00124,Ottawa\n"
        with self.assertRaisesRegex(ValueError, "distinct key columns"):
            self.run_diff(raw, raw, key=("SKU", "SKU"))
        with self.assertRaisesRegex(ValueError, "key column 'Location' is missing"):
            self.run_diff(raw, "SKU\n00124\n", key=("SKU", "Location"))


    def test_watch_column_cli_reports_only_requested_cells(self):
        head = "SKU,Variant,Barcodes,Price\n"
        self.before.write_text(head + "A1,Blue,000123,5\nA2,Blue,000222,8\n", encoding="utf-8")
        self.after.write_text(head + "A2,Blue,000222,9\nA1,Blue,123,5\n", encoding="utf-8")
        cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
               str(self.before), str(self.after), "--key", "SKU", "--key", "Variant"]
        plain = json.loads(subprocess.check_output(cmd, text=True, encoding="utf-8"))
        self.assertNotIn("watched_changes", plain)
        out = subprocess.check_output(cmd + ["--watch-column", "Barcodes"], text=True, encoding="utf-8")
        report = json.loads(out)
        self.assertEqual(report.pop("watched_changes"), [
            {"column": "Barcodes", "before_line": 2, "after_line": 3},
        ])
        self.assertEqual(report, plain)
        self.assertEqual(report["changed_rows"], 2)
        self.assertEqual(report["changes_by_column"], {"Barcodes": 1, "Price": 1})
        for cell_value in ("A1", "Blue", "000123", "000222", "123"):
            self.assertNotIn(cell_value, out)
        both = json.loads(subprocess.check_output(
            cmd + ["--watch-column", "Price", "--watch-column", "Barcodes"],
            text=True, encoding="utf-8"))
        self.assertEqual(both["watched_changes"], [
            {"column": "Barcodes", "before_line": 2, "after_line": 3},
            {"column": "Price", "before_line": 3, "after_line": 2},
        ])

    def test_watch_columns_report_multiline_start_and_ignore_unmatched_rows(self):
        r = self.run_diff('id,z,a\nA,"one\ntwo",old\nB,b,c\n',
                          'id,a,z\nC,c,b\n\nA,new,"three\nfour"\n',
                          watch_columns=("z", "a", "z"))
        self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (1, 1, 1))
        self.assertEqual(r["watched_changes"], [
            {"column": "a", "before_line": 2, "after_line": 4},
            {"column": "z", "before_line": 2, "after_line": 4},
        ])

    def test_supplier_code_example_cli(self):
        root = Path(__file__).resolve().parent
        p = subprocess.run([
            sys.executable, str(root / "sheet_drift.py"),
            str(root / "examples/supplier-before.csv"),
            str(root / "examples/supplier-after.csv"),
            "--key", "record_ref", "--watch-column", "supplier_code", "--exit-code",
        ], capture_output=True, text=True, encoding="utf-8")
        self.assertEqual(p.returncode, 1, p.stderr)
        self.assertEqual(p.stderr, "")
        r = json.loads(p.stdout)
        self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (0, 0, 2))
        self.assertEqual(r["changes_by_column"], {"supplier_code": 2})
        self.assertEqual(r["watched_changes"], [
            {"column": "supplier_code", "before_line": 2, "after_line": 3},
            {"column": "supplier_code", "before_line": 3, "after_line": 2},
        ])
        self.assertEqual(r["possible_leading_zero_loss"], [])
        for cell in ("ITEM-A", "ITEM-B", "1234567890123456", "1234567890123450", "123E5", "12300000"):
            self.assertNotIn(cell, p.stdout)

    def test_watch_column_requires_exact_header_on_both_sides(self):
        for before, after in [("Barcodes", "Barcode"), ("Barcode", "Barcodes")]:
            with self.subTest(before=before), self.assertRaisesRegex(
                ValueError, "watched column 'Barcodes' is missing"
            ):
                self.run_diff(f"id,{before}\nA,x\n", f"id,{after}\nA,x\n",
                              watch_columns=("Barcodes",))
        with self.assertRaisesRegex(ValueError, "must not be key columns"):
            self.run_diff("id\nA\n", "id\nA\n", watch_columns=("id",))
        self.assertEqual(self.run_diff("id,Barcodes\nA,x\n", "id,Barcodes\nA,x\n",
                                      watch_columns=("Barcodes",))["watched_changes"], [])

    def test_watch_column_cyrillic_semicolon(self):
        head = "Уникальный_идентификатор;Код_товара;Название_позиции\n"
        report = self.run_diff(head + "314;000123;Көк дәптер\n",
                               head + "314;123;Көк дәптер\n",
                               key="Уникальный_идентификатор",
                               before_delimiter=";", after_delimiter=";",
                               watch_columns=("Код_товара",))
        self.assertEqual((report["added_rows"], report["removed_rows"], report["changed_rows"]),
                         (0, 0, 1))
        self.assertEqual(report["watched_changes"], [
            {"column": "Код_товара", "before_line": 2, "after_line": 2},
        ])
        for value in ("314", "000123", "123", "Көк дәптер"):
            self.assertNotIn(value, json.dumps(report, ensure_ascii=False))


    def test_watch_cleared_literal_empty_multiline_and_reordered(self):
        before = 'id,note,tag\nA,"private\ntext",old\nB,   ,keep\nC,old,\nD,,\nE,removed,old\n'
        after = 'tag,id,note\nkeep,B,\n,F,\n,D,\n,A,\nnew,C,new\n'
        opts = dict(watch_columns=("note",), watch_cleared=("tag", "note", "note"))
        report = self.run_diff(before, after, **opts)
        baseline = self.run_diff(before, after, watch_columns=("note",))
        cleared = report.pop("watched_cleared")
        self.assertEqual(cleared, [
            {"column": "note", "before_line": 2, "after_line": 5},
            {"column": "tag", "before_line": 2, "after_line": 5},
            {"column": "note", "before_line": 4, "after_line": 2},
        ])
        self.assertNotIn("watched_cleared", baseline)
        self.assertEqual(report, baseline)
        self.assertEqual((report["added_rows"], report["removed_rows"], report["changed_rows"]), (1, 1, 3))
        for value in ("private", "old", "removed", "keep"):
            self.assertNotIn(value, json.dumps(cleared))

    def test_watch_cleared_validates_headers_and_keys(self):
        for before, after in [("id,note\nX,a\n", "id,other\nX,b\n"),
                              ("id,other\nX,b\n", "id,note\nX,a\n")]:
            with self.subTest(before=before), self.assertRaisesRegex(ValueError, "watched column 'note' is missing"):
                self.run_diff(before, after, watch_cleared=("note",))
        with self.assertRaisesRegex(ValueError, "must not be key columns"):
            self.run_diff("id,note\nX,a\n", "id,note\nX,\n", watch_cleared=("id",))
        self.assertEqual(self.run_diff("id,note\nX,\n", "id,note\nX, \n",
                                      watch_cleared=("note",))["watched_cleared"], [])

    def test_watch_cleared_cli_status_and_no_cell_values(self):
        cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
               str(self.before), str(self.after), "--key", "id", "--watch-cleared", "note"]
        self.before.write_text("id,note\nPRIVATE-ID,SECRET-VALUE\n")
        self.after.write_text('id,note\nPRIVATE-ID,""\n')
        result = subprocess.run(cmd + ["--exit-code"], capture_output=True, text=True)
        self.assertEqual(result.returncode, 1)
        self.assertEqual(json.loads(result.stdout)["watched_cleared"],
                         [{"column": "note", "before_line": 2, "after_line": 2}])
        self.assertNotIn("PRIVATE-ID", result.stdout)
        self.assertNotIn("SECRET-VALUE", result.stdout)
        plain = subprocess.run(cmd, capture_output=True, text=True)
        self.assertEqual(plain.returncode, 0)
        self.assertEqual(plain.stdout, result.stdout)
        self.after.write_text("id,note\nPRIVATE-ID,SECRET-VALUE\n")
        unchanged = subprocess.run(cmd + ["--exit-code"], capture_output=True, text=True)
        self.assertEqual(unchanged.returncode, 0)
        self.assertEqual(json.loads(unchanged.stdout)["watched_cleared"], [])
        invalid = subprocess.run(cmd + ["--watch-cleared", "absent", "--exit-code"], capture_output=True)
        self.assertEqual(invalid.returncode, 2)
        self.assertEqual(invalid.stdout, b"")

    def test_column_order_cli_is_opt_in_and_does_not_change_row_counts(self):
        self.before.write_text("sku,billing_code,shipping_code\nA1,B01,S02\n", encoding="utf-8")
        self.after.write_text("sku,shipping_code,billing_code\nA1,S02,B01\n", encoding="utf-8")
        cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
               str(self.before), str(self.after), "--key", "sku"]
        baseline = json.loads(subprocess.check_output(cmd, text=True, encoding="utf-8"))
        self.assertNotIn("column_order_changed", baseline)
        output = subprocess.check_output(cmd + ["--check-column-order"], text=True, encoding="utf-8")
        report = json.loads(output)
        self.assertIs(report.pop("column_order_changed"), True)
        self.assertEqual(report, baseline)
        self.assertEqual(report["changed_rows"], 0)
        for value in ("A1", "B01", "S02"):
            self.assertNotIn(value, output)

    def test_column_order_ignores_row_order(self):
        report = self.run_diff("id,a,b\nX,1,2\nY,3,4\n",
                               "id,a,b\nY,3,4\nX,1,2\n", check_column_order=True)
        self.assertIs(report["column_order_changed"], False)
        self.assertEqual(report["changed_rows"], 0)

    def test_column_order_ignores_insertions_and_removals(self):
        for before, after in [
            ("id,a,b\nX,1,2\n", "id,a,inserted,b\nX,1,0,2\n"),
            ("id,a,removed,b\nX,1,0,2\n", "id,a,b\nX,1,2\n"),
        ]:
            with self.subTest(before=before):
                report = self.run_diff(before, after, check_column_order=True)
                self.assertIs(report["column_order_changed"], False)
                self.assertEqual(report["added_columns"], ["inserted"] if "inserted" in after else [])
                self.assertEqual(report["removed_columns"], ["removed"] if "removed" in before else [])

    def test_column_order_counts_keys_even_alongside_schema_changes(self):
        report = self.run_diff("id,a,b,removed\nX,1,2,0\n",
                               "a,added,id,b\n1,0,X,2\n", check_column_order=True)
        self.assertIs(report["column_order_changed"], True)
        self.assertEqual(report["added_columns"], ["added"])
        self.assertEqual(report["removed_columns"], ["removed"])
        self.assertEqual(report["changed_rows"], 0)

    def test_exit_code_cli_keeps_report_and_default_status(self):
        cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
               str(self.before), str(self.after), "--key", "id"]
        cases = [
            ("row order", "id,a\nX,1\nY,2\n", "id,a\nY,2\nX,1\n", [], 0),
            ("cell", "id,a\nX,1\n", "id,a\nX,2\n", [], 1),
            ("added row", "id,a\nX,1\n", "id,a\nX,1\nY,2\n", [], 1),
            ("removed row", "id,a\nX,1\nY,2\n", "id,a\nX,1\n", [], 1),
            ("added column", "id,a\nX,1\n", "id,a,b\nX,1,2\n", [], 1),
            ("removed column", "id,a,b\nX,1,2\n", "id,a\nX,1\n", [], 1),
            ("unchecked header order", "id,a\nX,1\n", "a,id\n1,X\n", [], 0),
            ("checked header order", "id,a\nX,1\n", "a,id\n1,X\n",
             ["--check-column-order"], 1),
        ]
        for label, before, after, flags, expected in cases:
            with self.subTest(case=label):
                self.before.write_text(before, encoding="utf-8")
                self.after.write_text(after, encoding="utf-8")
                baseline = subprocess.run(cmd + flags, capture_output=True)
                flagged = subprocess.run(cmd + flags + ["--exit-code"], capture_output=True)
                self.assertEqual(baseline.returncode, 0)
                self.assertEqual(flagged.returncode, expected)
                self.assertEqual(flagged.stdout, baseline.stdout)
                self.assertEqual(flagged.stderr, b"")
                self.assertIsInstance(json.loads(flagged.stdout), dict)

    def test_show_row_lines_cli_multiline_and_reordered(self):
        self.before.write_text('id,note\nMISS-OLD,"first\nsecond"\nCOMMON-A,a\nCOMMON-B,b\n')
        self.after.write_text('id,note\nCOMMON-B,b\nCOMMON-A,a\nMISS-NEW,secret\n')
        cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
               str(self.before), str(self.after), "--key", "id"]
        baseline = subprocess.run(cmd, capture_output=True, check=True)
        self.assertNotIn("added_after_lines", json.loads(baseline.stdout))
        self.assertNotIn("removed_before_lines", json.loads(baseline.stdout))
        flagged = subprocess.run(cmd + ["--show-row-lines"], capture_output=True, check=True)
        with_exit = subprocess.run(cmd + ["--show-row-lines", "--exit-code"], capture_output=True)
        self.assertEqual(with_exit.returncode, 1)
        self.assertEqual(with_exit.stdout, flagged.stdout)
        self.assertEqual(with_exit.stderr, b"")
        self.assertEqual(flagged.stderr, b"")
        report = json.loads(flagged.stdout)
        self.assertEqual(report.pop("added_after_lines"), [4])
        self.assertEqual(report.pop("removed_before_lines"), [2])
        self.assertEqual(report, json.loads(baseline.stdout))
        self.assertEqual((report["added_rows"], report["removed_rows"], report["changed_rows"]), (1, 1, 0))
        for value in (b"MISS-OLD", b"MISS-NEW", b"COMMON-A", b"COMMON-B", b"secret", b"first", b"second"):
            self.assertNotIn(value, flagged.stdout)

    def test_show_row_lines_sorts_and_counts_blank_physical_lines(self):
        before = 'id,note\nZ,old\n\nA,old\nKEEP,same\n'
        after = 'id,note\nQ,new\n\nKEEP,same\nB,"multi\nline"\n'
        r = self.run_diff(before, after, show_row_lines=True)
        self.assertEqual(r["added_after_lines"], [2, 5])
        self.assertEqual(r["removed_before_lines"], [2, 4])
        self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (2, 2, 0))

    def test_show_row_lines_empty_and_composite(self):
        header = "sku,location,note\n"
        before = header + "001,North,old\n001,South,same\n"
        after = header + "001,South,same\n001,East,new\n"
        r = self.run_diff(before, after, key=("sku", "location"), show_row_lines=True)
        self.assertEqual(r["added_after_lines"], [3])
        self.assertEqual(r["removed_before_lines"], [2])
        for before, after in [(header, header),
                              (header + "A,North,x\nB,South,y\n", header + "B,South,y\nA,North,x\n")]:
            with self.subTest(before=before):
                r = self.run_diff(before, after, key=("sku", "location"), show_row_lines=True)
                self.assertEqual(r["added_after_lines"], [])
                self.assertEqual(r["removed_before_lines"], [])
                self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (0, 0, 0))

    def test_show_row_lines_keeps_hints_and_selected_column_details(self):
        before = "id,note\n001,old\nX,old\n"
        after = "id,note\n1,old\nX,\n"
        opts = dict(watch_columns=("note",), watch_cleared=("note",), check_column_order=True)
        baseline = self.run_diff(before, after, **opts)
        r = self.run_diff(before, after, show_row_lines=True, **opts)
        self.assertEqual(r.pop("added_after_lines"), [2])
        self.assertEqual(r.pop("removed_before_lines"), [2])
        self.assertEqual(r, baseline)
        self.assertEqual(r["possible_leading_zero_loss"], [{"before_line": 2, "after_line": 2}])

    def test_exit_code_cli_rejects_duplicate_keys_without_json(self):
        self.before.write_text("id,a\nX,1\n", encoding="utf-8")
        self.after.write_text("id,a\nX,1\nX,2\n", encoding="utf-8")
        cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
               str(self.before), str(self.after), "--key", "id"]
        for flags in ([], ["--exit-code"]):
            with self.subTest(flags=flags):
                result = subprocess.run(cmd + flags, capture_output=True)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, b"")
                self.assertIn(b"duplicate", result.stderr.lower())

    def policy_cli(self, before, after, flags=(), keys=("id",)):
        self.before.write_text(before, encoding="utf-8")
        self.after.write_text(after, encoding="utf-8")
        cmd = [sys.executable, str(Path(__file__).with_name("sheet_drift.py")),
               str(self.before), str(self.after)]
        for key in keys:
            cmd.extend(["--key", key])
        return subprocess.run(cmd + list(flags), capture_output=True, text=True, encoding="utf-8")

    def test_allowed_changes_keep_full_report(self):
        before = "record_ref,qty_new,qty_snapshot,supplier_code\nITEM-A,4,4,00123\nITEM-B,7,7,00555\n"
        after = "record_ref,qty_new,qty_snapshot,supplier_code\nITEM-B,8,7,00555\nITEM-A,6,4,00123\n"
        flags = ("--exit-code", "--watch-column", "qty_new", "--show-row-lines")
        strict = self.policy_cli(before, after, flags, keys=("record_ref",))
        allowed = self.policy_cli(before, after, flags + ("--allow-change", "qty_new"), keys=("record_ref",))
        self.assertEqual((strict.returncode, allowed.returncode), (1, 0))
        self.assertEqual(strict.stdout, allowed.stdout)
        self.assertEqual(allowed.stderr, "")
        report = json.loads(allowed.stdout)
        self.assertEqual(report["changed_rows"], 2)
        self.assertEqual(report["changes_by_column"], {"qty_new": 2})
        self.assertEqual(report["watched_changes"], [
            {"column": "qty_new", "before_line": 2, "after_line": 3},
            {"column": "qty_new", "before_line": 3, "after_line": 2},
        ])
        for value in ("ITEM-A", "ITEM-B", "00123", "00555"):
            self.assertNotIn(value, allowed.stdout)
        for changed in (after.replace("8,7,00555", "8,8,00555"),
                        after.replace("00123", "123")):
            with self.subTest(changed=changed):
                p = self.policy_cli(before, changed, flags + ("--allow-change", "qty_new"),
                                    keys=("record_ref",))
                self.assertEqual(p.returncode, 1)
                self.assertEqual(p.stderr, "")

    def test_allow_change_never_permits_structural_drift(self):
        before = "id,a,b\n001,old,same\nKEEP,old,same\n"
        cases = [
            ("key", before.replace("001", "1"), ()),
            ("added row", before + "NEW,new,same\n", ()),
            ("removed row", "id,a,b\n001,old,same\n", ()),
            ("added column", "id,a,b,c\n001,new,same,x\nKEEP,old,same,x\n", ()),
            ("removed column", "id,a\n001,new\nKEEP,old\n", ()),
            ("ordered columns", "id,b,a\n001,same,new\nKEEP,same,old\n", ("--check-column-order",)),
        ]
        for label, after, extra in cases:
            with self.subTest(label=label):
                flags = ("--exit-code", "--show-row-lines") + extra
                strict = self.policy_cli(before, after, flags)
                allowed = self.policy_cli(before, after, flags + ("--allow-change", "a"))
                self.assertEqual((strict.returncode, allowed.returncode), (1, 1))
                self.assertEqual(strict.stdout, allowed.stdout)
        unchecked = self.policy_cli(before, cases[-1][1], ("--exit-code", "--allow-change", "a"))
        self.assertEqual(unchecked.returncode, 0)

    def test_allow_change_requires_exact_shared_non_key_header_and_exit_code(self):
        before = "id,a,b\nPRIVATE-ID,secret,same\n"
        cases = [
            (before, before, ("--allow-change", "a")),
            (before, before, ("--exit-code", "--allow-change", "A")),
            (before, before, ("--exit-code", "--allow-change", "id")),
            (before, "id,b\nPRIVATE-ID,same\n", ("--exit-code", "--allow-change", "a")),
            ("id,b\nPRIVATE-ID,same\n", before, ("--exit-code", "--allow-change", "a")),
        ]
        for left, right, flags in cases:
            with self.subTest(flags=flags, left=left, right=right):
                result = self.policy_cli(left, right, flags)
                self.assertEqual(result.returncode, 2)
                self.assertEqual(result.stdout, "")
                self.assertNotIn("PRIVATE-ID", result.stderr)
                self.assertNotIn("secret", result.stderr)
        composite = self.policy_cli(before, before, ("--exit-code", "--allow-change", "a"),
                                   keys=("id", "a"))
        self.assertEqual(composite.returncode, 2)

    def test_allow_change_repeatable_and_no_drift(self):
        before = "id,a,b\nX,old,old\n"
        after = "id,a,b\nX,new,new\n"
        flags = ("--exit-code", "--allow-change", "a", "--allow-change", "b", "--allow-change", "a")
        for right, count in ((before, 0), (after, 1)):
            with self.subTest(right=right):
                p = self.policy_cli(before, right, flags)
                self.assertEqual(p.returncode, 0)
                self.assertEqual(json.loads(p.stdout)["changed_rows"], count)

    def test_allow_change_preserves_cleared_zero_warning(self):
        header = "SKU,Location,On hand (current),On hand (new)\n"
        before = header + "00123,North,6,0\n00123,South,8,\n"
        after = header + "00123,South,8,\n00123,North,6,\n"
        flags = ("--exit-code", "--watch-cleared", "On hand (new)", "--watch-column", "On hand (new)")
        strict = self.policy_cli(before, after, flags, keys=("SKU", "Location"))
        allowed = self.policy_cli(before, after, flags + ("--allow-change", "On hand (new)"),
                                  keys=("SKU", "Location"))
        self.assertEqual((strict.returncode, allowed.returncode), (1, 0))
        self.assertEqual(strict.stdout, allowed.stdout)
        report = json.loads(allowed.stdout)
        self.assertEqual((report["added_rows"], report["removed_rows"], report["changed_rows"]), (0, 0, 1))
        self.assertEqual(report["watched_cleared"], [
            {"column": "On hand (new)", "before_line": 2, "after_line": 3},
        ])
        self.assertEqual(report["watched_changes"], report["watched_cleared"])
        for value in ("00123", "North", "South"):
            self.assertNotIn(value, allowed.stdout)

    def test_composite_quick_start_clean_and_damaged(self):
        before = "SKU,Location,Proposed\n00123,North,6\n00123,South,8\n"
        clean = "SKU,Location,Proposed\n00123,South,8\n00123,North,6\n"
        damaged = "SKU,Location,Proposed\n123,South,8\n123,North,6\n"
        flags = ("--hint-leading-zero-key", "SKU", "--show-row-lines", "--exit-code")
        keys = ("SKU", "Location")
        for after, expected, hints, lines in (
            (clean, 0, [], []),
            (damaged, 1, [{"before_line": 2, "after_line": 3},
                          {"before_line": 3, "after_line": 2}], [2, 3]),
        ):
            with self.subTest(expected=expected):
                p = self.policy_cli(before, after, flags, keys=keys)
                r = json.loads(p.stdout)
                self.assertEqual(p.returncode, expected)
                self.assertEqual(p.stderr, "")
                self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]),
                                 (len(lines), len(lines), 0))
                self.assertEqual(r["possible_leading_zero_loss"], hints)
                self.assertEqual(r["added_after_lines"], lines)
                self.assertEqual(r["removed_before_lines"], lines)
                for value in ("00123", "123", "North", "South"):
                    self.assertNotIn(value, p.stdout)

    def test_composite_zero_hint_is_opt_in_and_only_adds_hints(self):
        before = "SKU,Location,Proposed\n00123,North,6\n00123,South,8\n"
        after = "SKU,Location,Proposed\n123,South,8\n123,North,6\n"
        flags = ("--exit-code", "--show-row-lines", "--allow-change", "Proposed")
        keys = ("SKU", "Location")
        plain = self.policy_cli(before, after, flags, keys=keys)
        result = self.policy_cli(before, after, flags + ("--hint-leading-zero-key", "SKU"), keys=keys)
        self.assertEqual((plain.returncode, result.returncode), (1, 1))
        self.assertEqual(result.stderr, "")
        baseline, report = json.loads(plain.stdout), json.loads(result.stdout)
        self.assertEqual(baseline["possible_leading_zero_loss"], [])
        self.assertEqual(report["possible_leading_zero_loss"], [
            {"before_line": 2, "after_line": 3},
            {"before_line": 3, "after_line": 2},
        ])
        self.assertEqual((report["added_rows"], report["removed_rows"], report["changed_rows"]), (2, 2, 0))
        report["possible_leading_zero_loss"] = []
        self.assertEqual(report, baseline)
        for value in ("00123", "123", "North", "South"):
            self.assertNotIn(value, result.stdout)

    def test_composite_zero_hint_respects_every_other_part_and_multiline(self):
        before = 'Location,SKU,Zone,Note\nNorth,000,Z,"long\ntext"\nSouth,00123,Z,row\nEast,00123,Q,row\n'
        after = 'Zone,Note,SKU,Location\nZ,row,123,South\nZ,row,0,North\nR,row,123,East\n'
        r = self.run_diff(before, after, key=("Location", "SKU", "Zone"),
                          hint_leading_zero_key="SKU", show_row_lines=True)
        self.assertEqual(r["possible_leading_zero_loss"], [
            {"before_line": 2, "after_line": 3},
            {"before_line": 4, "after_line": 2},
        ])
        self.assertEqual((r["added_rows"], r["removed_rows"], r["changed_rows"]), (3, 3, 0))
        self.assertEqual(r["removed_before_lines"], [2, 4, 5])

    def test_composite_zero_hint_suppresses_ambiguous_and_non_ascii_groups(self):
        head = "SKU,Location\n"
        cases = [
            ("00123,N\n0123,N\n", "123,N\n"),
            ("00123,N\n", "123,N\n0123,N\n"),
            ("00123,N\n", "123,S\n"),
            ("00123,N\n", "0123,N\n"),
            ("+00123,N\n", "123,N\n"),
            ("００１２３,N\n", "123,N\n"),
            ("00123,N\n", "１２３,N\n"),
            ("00123,N\n", "00123,N\n"),
            ("123,N\n", "00123,N\n"),
            ("00123,N\n123,N\n", "123,N\n"),
        ]
        for left, right in cases:
            with self.subTest(left=left, right=right):
                report = self.run_diff(head + left, head + right, key=("SKU", "Location"),
                                       hint_leading_zero_key="SKU")
                self.assertEqual(report["possible_leading_zero_loss"], [])

    def test_composite_zero_hint_requires_one_exact_component(self):
        before = "SKU,Location,Note\n00123,N,private\n"
        cases = [
            (("SKU", "Location"), ("--hint-leading-zero-key", "Note")),
            (("SKU", "Location"), ("--hint-leading-zero-key", "sku")),
            (("SKU", "Location"), ("--hint-leading-zero-key", "SKU", "--hint-leading-zero-key", "SKU")),
            (("SKU", "Location"), ("--hint-leading-zero-key", "SKU", "--hint-leading-zero-key", "Location")),
            (("SKU",), ("--hint-leading-zero-key", "SKU")),
        ]
        for keys, flags in cases:
            with self.subTest(keys=keys, flags=flags):
                p = self.policy_cli(before, before, flags, keys=keys)
                self.assertEqual(p.returncode, 2)
                self.assertEqual(p.stdout, "")
                self.assertIn("--hint-leading-zero-key", p.stderr)
                self.assertNotIn("private", p.stderr)
                self.assertNotIn("00123", p.stderr)
        with self.assertRaisesRegex(ValueError, "component of a composite key"):
            self.run_diff(before, before, key=("SKU", "Location"), hint_leading_zero_key="Note")

    def test_composite_zero_hint_empty_and_shared_watch_details(self):
        before = "SKU,Location,Note\n00123,N,secret\nKEEP,S,old\n"
        after = "SKU,Location,Note\n123,N,secret\nKEEP,S,\n"
        report = self.run_diff(before, after, key=("SKU", "Location"),
                               hint_leading_zero_key="SKU", watch_columns=("Note",),
                               watch_cleared=("Note",), allowed_columns=("Note",))
        self.assertEqual(report["possible_leading_zero_loss"], [{"before_line": 2, "after_line": 2}])
        self.assertEqual(report["watched_changes"], [{"column": "Note", "before_line": 3, "after_line": 3}])
        self.assertEqual(report["watched_changes"], report["watched_cleared"])
        self.assertEqual(report["changed_rows"], 1)
        empty = self.run_diff("SKU,Location\n", "SKU,Location\n",
                              key=("SKU", "Location"), hint_leading_zero_key="Location")
        self.assertEqual(empty["possible_leading_zero_loss"], [])


if __name__ == "__main__":
    unittest.main()
