# Sheet Drift

Compare two CSV exports by a stable ID before replacing or importing a table.
For example, compare the export you sent to a spreadsheet with the file it
returned. Catch missing rows, changed values, header drift, or an ID such as
`00124` that may have come back as `124`.

## Run locally

Requires Python 3.10+ and uses only its standard library.

```sh
python3 sheet_drift.py before.csv after.csv --key sku
python3 sheet_drift.py before.csv after.csv --key sku --after-delimiter ';'
python3 -m unittest -v
```

Files are read locally and never modified. The JSON report includes counts,
column names, and physical line numbers for potential ID damage, but does not
include cell values. IDs are always compared as exact strings. A possible
leading-zero loss is a review hint, not an automatic match or repair. Keys
must be nonblank and unique in both UTF-8 files. The v0.1 implementation loads
both files into memory and is intended for small and medium exports.

## Why this problem

[Microsoft documents](https://support.microsoft.com/en-us/excel/get-started/import-or-export-text-txt-or-csv-files) how opening CSV files can reinterpret formats such as identifiers with leading zeros.
[CSVLint](https://csvlint.io/about) checks whether an individual CSV is readable.
Sheet Drift focuses on the before/after round-trip: what changed even when both
files are structurally valid? Demand and willingness to pay are untested.

The initial implementation was built and tested with AI assistance.
