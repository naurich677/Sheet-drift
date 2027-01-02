# Sheet Drift

Compare two CSV exports by a stable row key before replacing or importing a table.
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
include cell values. Key values are always compared as exact strings. A possible
leading-zero loss is a review hint, not an automatic match or repair. This hint
is automatic for single-column keys; for a composite key it is disabled
unless you explicitly select one component with `--hint-leading-zero-key`.
Sheet Drift loads both files into memory and is intended for small and medium
exports.

### Try a tab-separated example

From the repository root, compare the two included synthetic TSV files:

```sh
python3 sheet_drift.py examples/before.tsv examples/after.tsv --key product-id --before-delimiter tab --after-delimiter tab --watch-column quantity
```

Expect one added row, one removed row, and one changed row. The report locates
one `quantity` change from line 3 to line 2 and a possible leading-zero loss
from line 2 to line 3. Lines count the header as line 1 in each file. The
leading-zero hint does not match the added and removed rows or expose their
values. These sample files are not a marketplace import template.

### Windows quick start (no Git needed)

1. Install [Python for Windows](https://www.python.org/downloads/windows/) 3.10
   or later. Open PowerShell and check that `py --version` reports a supported
   version (see the [Python on Windows guide](https://docs.python.org/3/using/windows.html)).
2. Download [the tested January 1, 2027 source ZIP](https://github.com/naurich677/Sheet-drift/archive/23f8957a88b25d728c3e85799fde86fed6df4b5e.zip)
   and extract it. This pinned snapshot includes the program, tests, and both
   pairs of demo files; it requires neither Git nor additional Python packages.
   This snapshot includes `--allow-change` and `--hint-leading-zero-key`;
   it also includes the Unicode report safeguard described below. Older ZIPs
   may lack these fixes. Use this ZIP for the examples below.
3. Open the extracted folder containing `sheet_drift.py` in File Explorer.
   Type `powershell` in its address bar and press Enter to open PowerShell there.
4. Run:

   ```powershell
   py .\sheet_drift.py .\examples\before.tsv .\examples\after.tsv --key product-id --before-delimiter tab --after-delimiter tab --watch-column quantity --show-row-lines
   ```

The expected counts are `added_rows: 1`, `removed_rows: 1`, and
`changed_rows: 1`. Review the quantity change (lines 3 to 2) and the possible
lost leading zeros (lines 2 to 3) in the two sample files.
The optional lists `added_after_lines: [3]` and `removed_before_lines: [2]`
locate unmatched records in the after and before files respectively. They
are not a proposed match or repair.

To try the supplier-code example from this same extracted folder:

```powershell
py .\sheet_drift.py .\examples\supplier-before.csv .\examples\supplier-after.csv --key record_ref --watch-column supplier_code --exit-code
$LASTEXITCODE
```

Expect two changed rows, no added or removed rows, and exit status 1.
The tool rejects duplicate or blank row keys rather than guessing which
records match.
The report leaves cell values out, but headers and file paths in errors may
still be sensitive. This ZIP was tested with Python on Linux, including an
extracted path with spaces and non-ASCII characters. The PowerShell steps
are documented for Windows; they have not been run on a Windows machine.
The optional GitHub Actions Windows smoke check compares the pinned archive
and current source on a standard Windows Server runner. The first run was
blocked before a runner started; it has been switched to
[manual execution](https://docs.github.com/en/actions/how-tos/manage-workflow-runs/manually-run-a-workflow)
to avoid repeated failed checks. There is no confirmed Windows result yet.

### Run a clean-versus-damaged CSV demo without Git

Use the January 1 ZIP above. In PowerShell, from the extracted folder,
paste the following block to create three small **invented** CSVs in a new
temporary folder (no existing files are overwritten):

```powershell
$demo = Join-Path ([System.IO.Path]::GetTempPath()) ("sheet-drift-demo-" + [guid]::NewGuid().ToString())
New-Item -ItemType Directory -Path $demo | Out-Null
$before = Join-Path $demo "before.csv"
$clean = Join-Path $demo "clean.csv"
$damaged = Join-Path $demo "damaged.csv"
@("SKU,Location,Proposed", "00123,North,6", "00123,South,8") | Set-Content -LiteralPath $before -Encoding ascii
@("SKU,Location,Proposed", "00123,South,8", "00123,North,6") | Set-Content -LiteralPath $clean -Encoding ascii
@("SKU,Location,Proposed", "123,South,8", "123,North,6") | Set-Content -LiteralPath $damaged -Encoding ascii
py .\sheet_drift.py $before $clean --key SKU --key Location --hint-leading-zero-key SKU --show-row-lines --exit-code
$LASTEXITCODE
py .\sheet_drift.py $before $damaged --key SKU --key Location --hint-leading-zero-key SKU --show-row-lines --exit-code
$LASTEXITCODE
```

| Result | Added | Removed | Changed | Possible zero-loss line pairs (before → after) | Exit status |
|---|---:|---:|---:|---|---:|
| Clean (row reorder only) | 0 | 0 | 0 | None | 0 |
| Damaged (both SKUs lost zeros) | 2 | 2 | 0 | 2 → 3, 3 → 2 | 1 |

The damaged report also gives `added_after_lines: [2, 3]` and
`removed_before_lines: [2, 3]`. It never exposes SKU or location values.
A hint is not a matched row, a repair, or a valid-import guarantee.
The demo creates its own files; these three CSVs are not included in the
January 1 archive. The CLI results were verified with Python on Linux;
the PowerShell setup itself has not been run on Windows.

### When one column isn't unique

Repeat `--key` to identify a row by a combination of columns. For example, a
[Shopify All states inventory export](https://help.shopify.com/en/manual/inventory-and-locations/setup/inventory-csv)
has separate rows per location. If every SKU is populated and each SKU/location
pair is unique in your exports:

```sh
python3 sheet_drift.py before.csv after.csv --key SKU --key Location
```

Individual components may repeat, but every component must be nonblank and
the full combination must be unique within each file. If your SKUs are blank
or not unique per location, select other stable columns that uniquely identify
each row.

### Review possible leading-zero loss in a composite key

[Excel can remove leading zeros from numeric-looking codes](https://support.microsoft.com/en-gb/excel/keeping-leading-zeros-and-large-numbers).
[The same SKU can appear at multiple inventory locations](https://help.shopify.com/en/manual/products/details/sku).
If your original and returned files use a unique SKU/location pair, select
the SKU component explicitly:

```sh
python3 sheet_drift.py before.csv after.csv --key SKU --key Location --hint-leading-zero-key SKU --show-row-lines --exit-code
```

For example, these **synthetic** shortened CSVs illustrate lost zeros and a row
reorder (not a complete marketplace import format):

Before:
```csv
SKU,Location,Proposed
00123,North,6
00123,South,8
```
After:
```csv
SKU,Location,Proposed
123,South,8
123,North,6
```

The report still counts two added and two removed rows, no changed rows,
and exit status 1. Its existing `possible_leading_zero_loss` list suggests
reviewing before/after lines 2/3 and 3/2. With no flag this list is empty for
composite keys. The flag accepts exactly one existing composite key column,
once; using it for a single key or a non-key column is an error (status 2).

Only unmatched records are considered. Every other key component must
match exactly. The selected component must consist of ASCII digits, and the
after value must equal the before value with all leading zeros removed
(e.g. `000` becomes `0`). Within each such group there must be exactly one
unmatched record on each side; ambiguous groups yield no hint. This is a
review suggestion, not a match, repair, diagnosis, or import validation.
Neither key values nor cell contents are included, and exit policies and
other report fields are unchanged. The pinned Windows ZIP above supports
this flag.

### Preserve identifiers before saving CSV

In [LibreOffice Calc's Text Import dialog](https://help.libreoffice.org/latest/en-US/text/shared/00/00000208.html?DbPAR=CALC&System=WIN),
select the identifier column in the preview and explicitly set its type to
Text. Turning off special-number detection alone still permits decimal
conversion. In [Excel Power Query's Text/CSV import](https://learn.microsoft.com/en-us/power-query/connectors/text-csv),
you can disable automatic type inference so columns start as text.
Keep the original export, edit a copy, and compare the actual saved CSV,
not just its displayed formatting. These are documented import precautions;
no spreadsheet application round trip has been tested by this demo.

## Why this problem

[Microsoft documents](https://support.microsoft.com/en-us/excel/get-started/import-or-export-text-txt-or-csv-files) how opening CSV files can reinterpret formats such as identifiers with leading zeros.
[CSVLint](https://csvlint.io/about) checks whether an individual CSV is readable.
Sheet Drift focuses on the before/after round-trip: what changed even when both
files are structurally valid? Demand and willingness to pay are untested.

The initial implementation was built and tested with AI assistance.


### Find exactly where selected fields changed

Repeat `--watch-column` to locate changes in important non-key fields. For
example, in two CSV exports with the exact header `Barcodes`:

```sh
python3 sheet_drift.py before.csv after.csv --key SKU --key Variant --watch-column Barcodes
```

The optional `watched_changes` list names each changed field and gives its
1-based physical starting line in both files, including for multiline records.
Entries are sorted by the original line, then column name. It lists only
exactly matched rows and never includes cell values. Watched headers must exist
with the exact spelling in both files; `Barcode` and `Barcodes` are different.
The flag adds detail without filtering the overall counts. Without the flag,
the report is unchanged.

### Check supplier codes after a spreadsheet round trip

Some spreadsheet settings treat a long numeric-looking code or a code with
an embedded E as a number. [Microsoft's conversion settings](https://support.microsoft.com/en-us/excel/data-import-and-analysis-options-in-excel)
describe these risks and how to turn them off. For identity-like fields,
[import them as text](https://support.microsoft.com/en-gb/excel/keeping-leading-zeros-and-large-numbers)
rather than relying on display formatting.

Use a separate stable record reference as the key, and watch the supplier
code instead of using the potentially damaged code as the key:

```sh
python3 sheet_drift.py examples/supplier-before.csv examples/supplier-after.csv --key record_ref --watch-column supplier_code --exit-code
```

These invented fixtures illustrate a 16-digit code losing its last digit's
precision and a code resembling scientific notation changing to its numeric
form. They are not actual Excel exports or a supplier's import template.
The two records also swap order.

Expect two changed rows, zero added or removed rows, and exit status 1.
The `watched_changes` list locates `supplier_code` changes at before/after
lines 2/3 and 3/2. Neither the original values nor their replacements are
included in the report. `possible_leading_zero_loss` is empty: these are
non-key value differences, not leading-zero hints. Sheet Drift does not
diagnose the cause, reconstruct lost digits, or repair either file.

### Locate added and removed rows without exposing their values

An omitted row may matter before an import. For example, [Google Merchant
Center describes removing products from a file-based data source](https://support.google.com/merchants/answer/14968709?hl=en).
To locate unmatched records for review, while keeping row identifiers and
cell values out of the report:

```sh
python3 sheet_drift.py before.csv after.csv --key sku --show-row-lines --exit-code
```

With `--show-row-lines`, `added_after_lines` contains the physical starting
line numbers in the after file of keys absent from the before file, and
`removed_before_lines` lists the corresponding unmatched starting lines in
the before file. Each list is sorted in ascending order and is present even
when empty. The header starts at line 1; quoted multiline records use their
first physical line, and blank lines still count. Composite keys work too.

A difference in the key can therefore produce both an added and a removed
row; the lists do not infer a match or establish that a real importer will
delete or create anything. Large differences produce large lists. Without
the flag, both fields are absent. Counts, leading-zero hints, and exit-status
behavior remain unchanged.

### Find fields that became empty

A cleared field can matter even if other changes are expected. For instance,
[Shopify documents](https://help.shopify.com/en/manual/products/import-export/import-products#considerations-for-overwriting-your-product-details-using-an-import-csv-file)
different handling of a blank optional field and an omitted column when
overwriting products. Compare the exports before importing; do not assume
the same behavior for every importer.

```sh
python3 sheet_drift.py before.csv after.csv --key sku --watch-cleared Vendor
```

Repeat `--watch-cleared` for other non-key columns. The optional
`watched_cleared` list reports a field only when an exact key match changes
a literal nonempty string to an empty string, including whitespace-only
strings becoming empty. A quoted empty field and an unquoted empty field
both parse as empty. Added or removed rows, already-empty cells, and
nonempty-to-nonempty edits are not listed. The exact header must be present
on both sides. Entries give the header and physical starting line in each
file, sorted by the original line and then column; no cell values or keys.
It can be combined with `--watch-column` and `--exit-code` without changing
their behavior or the overall drift counts. Without `--watch-cleared`,
the new field is absent. This detects differences, not how an importer
will process them.

### Check whether shared columns were reordered

```sh
python3 sheet_drift.py before.csv after.csv --key sku --check-column-order
```

With this flag, `column_order_changed` is true only when column names present
in both files appear in a different relative order, including key columns.
Inserting or deleting a column alone is still reported via `added_columns` or
`removed_columns`, not as a reorder. A pure column reorder does not change
row counts or the default exit status. Without the flag, the report is unchanged.

This is useful before a position-sensitive import: [PostgreSQL COPY with
HEADER MATCH](https://www.postgresql.org/docs/18/sql-copy.html) expects the
header to match the target columns in order. Sheet Drift compares two files,
not a database schema, and does not validate COPY compatibility. For example,
it does not distinguish an unquoted empty field from a quoted empty string.

### Use the exit status in scripts

```sh
python3 sheet_drift.py before.csv after.csv --key sku --exit-code
```

With `--exit-code`, valid files produce the same JSON as usual, with status
`0` for no drift or `1` for added, removed, or changed rows, or added or removed columns.
A change in the relative order of shared columns counts only when you also
pass `--check-column-order`. Row order alone does not count. Invalid input
returns `2` and prints an error instead of a JSON report. Without
`--exit-code`, valid comparisons still return `0` even when differences exist.

Use this as a signal to stop and review the report before importing, not as
a guarantee that an import will succeed.

Reports retain readable Unicode when the standard-output encoding supports
it. If a column name cannot be represented (for example, Kazakh `Өнім`
in a legacy code-page pipe), the current CLI emits standard JSON Unicode
escapes, so parsing restores the exact names rather than replacing them or
mistaking an encoding exception for drift. Counts and exit policies are
unchanged. Always check that a captured report parses as JSON as well as
checking its exit status; shell redirection may use a different file
encoding. Restricted stdout codecs have been tested on Linux, not on
Windows; the January 1 pinned ZIP above includes this safeguard.

### Allow intentional changes in specific columns

When editing inventory quantities, you may want to stop a script if any
other column changes. For example, [Shopify's All states inventory CSV](https://help.shopify.com/en/manual/inventory-and-locations/setup/inventory-csv)
uses a new quantity and a separate snapshot of the previous quantity. If the
SKU/location pair uniquely identifies each row in both exports:

```sh
python3 sheet_drift.py before.csv after.csv --key SKU --key Location --exit-code --allow-change "On hand (new)" --watch-cleared "On hand (new)"
```

Repeat `--allow-change` for additional intended non-key columns. It requires
`--exit-code`; every allowed name must exist exactly in both files and must
not be a key column, or the command returns 2. Status 0 means no differences
outside the allowed columns and no added or removed rows or columns, or
shared-column order drift when explicitly checked. Status 1 means there is
such a difference. All JSON counts and details are still printed, including
changes within allowed columns. Existing flags and default behavior remain
unchanged when no allowance is given.

An allowance does **not** validate the values in that column. For example,
Shopify accepts a numeric zero as a proposed update, whereas an empty new
quantity means not to update it. An accidental clear can return status 0
under the column-only policy; inspect the full report, including
`watched_cleared`. Once intended edits are finalized, compare the approved
proposal to the final import copy **without** an allowance to check for
further changes. This is a local file comparison, not an inventory validator
or a guarantee of safe import. The pinned Windows ZIP above supports this
option.
