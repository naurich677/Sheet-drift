"""Compare two UTF-8 CSV exports locally; values are never written to the report."""
import argparse
import csv
import json
import re
import sys
from pathlib import Path


def load(path, keys, delimiter):
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, delimiter=delimiter, strict=True)
        headers = next(reader, [])
        if not headers or any(not h.strip() for h in headers) or len(set(headers)) != len(headers):
            raise ValueError(f"{path}: missing, blank or duplicate headers")
        for key in keys:
            if key not in headers:
                raise ValueError(f"{path}: key column {key!r} is missing")
        offsets = [headers.index(key) for key in keys]
        rows = {}
        line = reader.line_num + 1
        for row in reader:
            if row:
                if len(row) != len(headers):
                    raise ValueError(f"{path}: wrong column count at line {line}")
                value = tuple(row[offset] for offset in offsets)
                if any(not part.strip() for part in value) or value in rows:
                    raise ValueError(f"{path}: blank or duplicate key at line {line}")
                rows[value] = (line, dict(zip(headers, row)))
            line = reader.line_num + 1
    return headers, rows


def compare(before_path, after_path, key, before_delimiter=",", after_delimiter=","):
    """Compare by one column name or a sequence of distinct column names."""
    keys = (key,) if isinstance(key, str) else tuple(key)
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("specify one or more distinct key columns")
    bh, before = load(before_path, keys, before_delimiter)
    ah, after = load(after_path, keys, after_delimiter)
    added = after.keys() - before.keys()
    removed = before.keys() - after.keys()
    shared = [h for h in bh if h not in keys and h in ah]
    changes = {h: 0 for h in shared}
    changed_rows = 0
    for value in before.keys() & after.keys():
        columns = [h for h in shared if before[value][1][h] != after[value][1][h]]
        changed_rows += bool(columns)
        for h in columns:
            changes[h] += 1

    def numeric_groups(rows):
        groups = {}
        for (value,) in rows:
            if re.fullmatch(r"[0-9]+", value):
                groups.setdefault(value.lstrip("0") or "0", []).append(value)
        return groups

    hints = []
    if len(keys) == 1:
        bg, ag = numeric_groups(removed), numeric_groups(added)
        for core in bg.keys() & ag.keys():
            if len(bg[core]) == len(ag[core]) == 1:
                left, right = bg[core][0], ag[core][0]
                if len(left) > len(right) and right == core:
                    hints.append({"before_line": before[(left,)][0], "after_line": after[(right,)][0]})
    return {
        "before_rows": len(before), "after_rows": len(after),
        "added_rows": len(added), "removed_rows": len(removed), "changed_rows": changed_rows,
        "added_columns": [h for h in ah if h not in bh],
        "removed_columns": [h for h in bh if h not in ah],
        "changes_by_column": {h: n for h, n in changes.items() if n},
        "possible_leading_zero_loss": sorted(hints, key=lambda x: x["before_line"]),
    }


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before")
    cli.add_argument("after")
    cli.add_argument("--key", required=True, action="append", metavar="COLUMN",
                     help="Stable row identifier column; repeat for a composite key")
    cli.add_argument("--before-delimiter", choices=[",", ";", "tab"], default=",")
    cli.add_argument("--after-delimiter", choices=[",", ";", "tab"], default=",")
    args = cli.parse_args()
    delim = {",": ",", ";": ";", "tab": "\t"}
    try:
        report = compare(args.before, args.after, args.key, delim[args.before_delimiter], delim[args.after_delimiter])
    except (OSError, UnicodeError, csv.Error, ValueError) as error:
        print(f"sheet-drift: {error}", file=sys.stderr)
        return 2
    print(json.dumps(report, ensure_ascii=False, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
