"""Compare two UTF-8 CSV exports locally; values are never written to the report."""
import argparse
import csv
import json
import re
import sys
from pathlib import Path


def load(path, keys, delimiter, watch_columns=(), *, allowed_columns=()):
    with Path(path).open(encoding="utf-8-sig", newline="") as source:
        reader = csv.reader(source, delimiter=delimiter, strict=True)
        headers = next(reader, [])
        if not headers or any(not h.strip() for h in headers) or len(set(headers)) != len(headers):
            raise ValueError(f"{path}: missing, blank or duplicate headers")
        for key in keys:
            if key not in headers:
                raise ValueError(f"{path}: key column {key!r} is missing")
        for column in watch_columns:
            if column not in headers:
                raise ValueError(f"{path}: watched column {column!r} is missing")
        for column in allowed_columns:
            if column not in headers:
                raise ValueError(f"{path}: allowed column {column!r} is missing")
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


def compare(before_path, after_path, key, before_delimiter=",", after_delimiter=",", *,
            watch_columns=(), check_column_order=False, watch_cleared=(), show_row_lines=False,
            allowed_columns=(), hint_leading_zero_key=None):
    """Compare by one column name or a sequence of distinct column names."""
    keys = (key,) if isinstance(key, str) else tuple(key)
    if not keys or len(set(keys)) != len(keys):
        raise ValueError("specify one or more distinct key columns")
    if hint_leading_zero_key is not None:
        if len(keys) < 2 or hint_leading_zero_key not in keys:
            raise ValueError("--hint-leading-zero-key requires one component of a composite key")
        hint_offset = keys.index(hint_leading_zero_key)
    else:
        hint_offset = 0 if len(keys) == 1 else None
    watched = set(watch_columns)
    cleared = set(watch_cleared)
    selected = watched | cleared
    if selected.intersection(keys):
        raise ValueError("watched columns must not be key columns")
    allowed = sorted(set(allowed_columns))
    if set(allowed).intersection(keys):
        raise ValueError("allowed columns must not be key columns")
    bh, before = load(before_path, keys, before_delimiter, sorted(selected), allowed_columns=allowed)
    ah, after = load(after_path, keys, after_delimiter, sorted(selected), allowed_columns=allowed)
    added = after.keys() - before.keys()
    removed = before.keys() - after.keys()
    shared = [h for h in bh if h not in keys and h in ah]
    changes = {h: 0 for h in shared}
    changed_rows = 0
    watched_changes = []
    cleared_changes = []
    for value in before.keys() & after.keys():
        columns = [h for h in shared if before[value][1][h] != after[value][1][h]]
        changed_rows += bool(columns)
        for h in columns:
            changes[h] += 1
            if h in watched:
                watched_changes.append({
                    "column": h,
                    "before_line": before[value][0],
                    "after_line": after[value][0],
                })

            if h in cleared and before[value][1][h] != "" and after[value][1][h] == "":
                cleared_changes.append({
                    "column": h,
                    "before_line": before[value][0],
                    "after_line": after[value][0],
                })

    def numeric_groups(rows, offset):
        groups = {}
        for identity in rows:
            value = identity[offset]
            if re.fullmatch(r"[0-9]+", value):
                core = value.lstrip("0") or "0"
                group = identity[:offset] + (core,) + identity[offset + 1:]
                groups.setdefault(group, []).append(identity)
        return groups

    hints = []
    if hint_offset is not None:
        bg, ag = numeric_groups(removed, hint_offset), numeric_groups(added, hint_offset)
        for group in bg.keys() & ag.keys():
            if len(bg[group]) == len(ag[group]) == 1:
                left, right = bg[group][0], ag[group][0]
                if len(left[hint_offset]) > len(right[hint_offset]) and right[hint_offset] == group[hint_offset]:
                    hints.append({"before_line": before[left][0], "after_line": after[right][0]})
    report = {
        "before_rows": len(before), "after_rows": len(after),
        "added_rows": len(added), "removed_rows": len(removed), "changed_rows": changed_rows,
        "added_columns": [h for h in ah if h not in bh],
        "removed_columns": [h for h in bh if h not in ah],
        "changes_by_column": {h: n for h, n in changes.items() if n},
        "possible_leading_zero_loss": sorted(hints, key=lambda x: x["before_line"]),
    }
    if show_row_lines:
        report["added_after_lines"] = sorted(after[value][0] for value in added)
        report["removed_before_lines"] = sorted(before[value][0] for value in removed)
    if check_column_order:
        common_headers = set(bh).intersection(ah)
        report["column_order_changed"] = (
            [h for h in bh if h in common_headers] !=
            [h for h in ah if h in common_headers]
        )
    if watched:
        report["watched_changes"] = sorted(
            watched_changes, key=lambda x: (x["before_line"], x["column"])
        )
    if cleared:
        report["watched_cleared"] = sorted(
            cleared_changes, key=lambda x: (x["before_line"], x["column"])
        )
    return report


def main():
    cli = argparse.ArgumentParser(description=__doc__)
    cli.add_argument("before")
    cli.add_argument("after")
    cli.add_argument("--key", required=True, action="append", metavar="COLUMN",
                     help="Stable row identifier column; repeat for a composite key")
    cli.add_argument("--hint-leading-zero-key", action="append", default=[], metavar="COLUMN",
                     help="Check one explicitly chosen composite key component for possible leading-zero loss")
    cli.add_argument("--watch-column", action="append", default=[], metavar="COLUMN",
                     help="Locate changes in a non-key column; repeat to watch more columns")
    cli.add_argument("--watch-cleared", action="append", default=[], metavar="COLUMN",
                     help="Locate nonempty-to-empty changes in a non-key column; repeat as needed")
    cli.add_argument("--show-row-lines", action="store_true",
                     help="Locate unmatched added and removed rows by physical starting line")
    cli.add_argument("--check-column-order", action="store_true",
                     help="Report changes to the relative order of shared column names")
    cli.add_argument("--exit-code", action="store_true",
                     help="Return 1 if the report finds drift; still print the same JSON")
    cli.add_argument("--allow-change", action="append", default=[], metavar="COLUMN",
                     help="Permit cell changes in this non-key column for --exit-code only; repeat as needed")
    cli.add_argument("--before-delimiter", choices=[",", ";", "tab"], default=",")
    cli.add_argument("--after-delimiter", choices=[",", ";", "tab"], default=",")
    args = cli.parse_args()
    if len(args.hint_leading_zero_key) > 1:
        cli.error("--hint-leading-zero-key may be specified only once")
    if args.allow_change and not args.exit_code:
        cli.error("--allow-change requires --exit-code")
    delim = {",": ",", ";": ";", "tab": "\t"}
    try:
        report = compare(args.before, args.after, args.key,
                         delim[args.before_delimiter], delim[args.after_delimiter],
                         watch_columns=args.watch_column, watch_cleared=args.watch_cleared,
                         check_column_order=args.check_column_order,
                         show_row_lines=args.show_row_lines, allowed_columns=args.allow_change,
                         hint_leading_zero_key=(args.hint_leading_zero_key[0]
                                                if args.hint_leading_zero_key else None))
    except (OSError, UnicodeError, csv.Error, ValueError) as error:
        print(f"sheet-drift: {error}", file=sys.stderr)
        return 2
    # Preserve readable Unicode where stdout supports it. Check strictly before
    # writing so a legacy pipe encoding cannot drop or replace column names.
    output = json.dumps(report, ensure_ascii=False, indent=2)
    if sys.stdout.encoding:
        try:
            output.encode(sys.stdout.encoding, errors="strict")
        except UnicodeEncodeError:
            output = json.dumps(report, ensure_ascii=True, indent=2)
    print(output)
    if args.exit_code:
        structural_drift = any(report.get(field) for field in (
            "added_rows", "removed_rows", "added_columns", "removed_columns",
            "column_order_changed",
        ))
        unexpected_changes = set(report["changes_by_column"]) - set(args.allow_change)
        if structural_drift or unexpected_changes:
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
