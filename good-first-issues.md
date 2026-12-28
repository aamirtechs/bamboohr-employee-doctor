# Good first issues

Seeded issues for new contributors. File each one on GitHub with
the `good first issue` and `help wanted` labels.

## 1. Add a --top flag for the per-employee table

Title: Add a --top flag to limit the per-employee health table

Description: The text report prints one row per
employee in the per-employee health table, riskiest
first. That is fine for a small directory, but a
company with thousands of employees gets a table
nobody scrolls, when the cleanup conversation only
needs the riskiest records at the top. Add a
`--top N` flag that prints only the first N rows of
that table in text mode. The summary counts, the
findings, and the JSON and CSV reports stay exactly
as they are, because those are the machine-readable
full record. Without the flag the report is
unchanged.

Difficulty: Easy

Acceptance criteria: running the bundled sample
with `--as-of 2026-12-28 --top 5` prints exactly 5
per-employee table rows, the same first 5 rows as
today, with the summary still reporting 34
employees, 15 errors, 15 warnings, and health 48;
`--top` larger than the employee count prints every
row; a negative `--top` exits 2 with a clean usage
error; running without the flag on the three
bundled examples is byte-identical to today, and
`--json` output is unchanged with or without
`--top`; tests cover the limit, oversized, and
negative cases.


## 2. Support semicolon delimited exports

Title: Add a --delimiter flag for semicolon delimited exports

Description: An employee file re-saved by a European
spreadsheet often arrives semicolon delimited,
because the comma is the decimal separator there.
The audit reads commas only, so such a file parses
as one wide column and every check misfires or is
skipped. Add a `--delimiter CHAR` flag that reads
the CSV with the named delimiter instead, so those
exports audit as the directory they are. Comma stays
the default.

Difficulty: Easy

Acceptance criteria: a semicolon version of the
bundled sample audits with `--delimiter ';'` and
reports the same 34 employees, 15 errors, 15
warnings, and health 48 at `--as-of 2026-12-28`; a
delimiter that is not a single character exits 2
with a clean usage error; running without the flag
on the three bundled examples is byte-identical to
today; tests cover the semicolon, default, and bad
delimiter cases.


## 3. Read re-saved exports in other encodings

Title: Add an --encoding flag for latin-1 and windows-1252 exports

Description: The export is opened as UTF-8 only, so
an employee file re-saved by a spreadsheet in
latin-1 or windows-1252, which is how accented
employee names often arrive from a European Excel,
fails with a decode error and cannot be audited at
all. Add an `--encoding NAME` flag that opens the
CSV with the named encoding instead, so those
exports audit with the names intact. UTF-8 with an
optional byte order mark stays the default.

Difficulty: Easy

Acceptance criteria: a latin-1 fixture with an
accented employee name audits cleanly with
`--encoding latin-1` and the name prints intact;
the same fixture without the flag exits 2 with a
clean decode error instead of a traceback; an
unknown encoding name is a usage error with exit 2;
running without the flag on the three bundled
examples is byte-identical to today; tests cover
the latin-1, default, and unknown cases.


## 4. Add a second-file diff mode

Title: Add a diff mode comparing two employee exports

Description: Add a `--diff OLD.csv` flag that
compares two exports by employee number (falling
back to work email where numbers are blank) and
reports employees added, employees removed, and
employees whose department, job title, location,
supervisor, or employment status changed since the
old export. A monthly directory clean then answers
"what got fixed, who joined, who left, and what did
the cleanup actually close" without a spreadsheet
VLOOKUP session over the most sensitive file in the
company. The normal audit of the new file still
runs.

Difficulty: Medium

Acceptance criteria: diffing the sample against the
clean file lists the added and removed employee
numbers; a department or supervisor change on a
shared employee number is reported with old and new
values; JSON gains a `diff` block; running without
`--diff` is byte-identical to today; tests cover
added, removed, changed, and unchanged.
