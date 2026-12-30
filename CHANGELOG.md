# Changelog

## Unreleased

* `--encoding NAME` reads an export saved in another
  text encoding, such as `latin-1` or
  `windows-1252`. UTF-8 stays the default.

## 1.0.0 - 2026-12-28

Initial release.

* Offline audit of one BambooHR employee directory
  or custom report CSV export, one employee per row.
  Directory and custom report exports name the same
  fields differently, so header aliases detect each
  field (employee number, name or first and last
  name, work email, department, division, location,
  job title, supervisor, supervisor employee number,
  hire date, termination date, employment status,
  Active flag; `Employee #`, `employee_number`, and
  `Reports To` all match). Checks that cannot apply
  because a column is absent are named as skipped in
  the report. A file with no header row is rejected
  with exit 2.
* Supervisor matching by employee number where a
  supervisor number column or a number-shaped value
  is present, then by work email, then by name, with
  "Last, First", "First Last", and a dropped middle
  initial read as the same person. A supervisor name
  matching several employees is reported as
  ambiguous, never guessed. Reporting line cycles
  are found on the resolved supervisor graph, one
  finding per loop; a self-loop is self-supervision
  only.
* Employment status labels are classified by the
  words they carry: Active, Employed, and On Leave
  read as current; Terminated, Inactive, and Former
  read as terminated; anything else is unknown and
  warned, never guessed. With a missing or unknown
  status, a past termination date or an off Active
  flag reads as terminated, and anything else reads
  as current.
* Errors: duplicate employee numbers and duplicate
  work emails (both case-insensitive), blank
  employee numbers, blank names, terminated
  employees still flagged active, active employees
  with a past termination date, future termination
  dates on terminated employees, supervisors
  matching no employee, self-supervision, reporting
  line cycles, active reports under a terminated
  supervisor, hire dates after termination dates,
  future hire dates versus `--as-of`, invalid work
  emails, unreadable hire and termination dates,
  duplicate full rows, duplicate column names,
  malformed rows.
* Warnings: missing supervisor (beyond the one
  active employee taken as the top of the org
  chart), ambiguous supervisor, missing department,
  job title, location, and work email on active
  employees, work email domain differing from the
  company majority domain (more than half the valid
  work emails, at least three to judge from),
  missing and unknown employment status, Active
  flag against status mismatch, active employees
  with a future termination date, terminated
  employees with no termination date, missing hire
  dates, employment status case variants,
  near-duplicate department, division, and location
  spellings (case, whitespace, and punctuation
  variants, plus one-letter spelling differences),
  partial names, leading or trailing whitespace in
  values, blank column names.
* Dates accept ISO 8601 with or without a timezone
  and the forms spreadsheet round trips produce,
  such as December 28, 2026 and 28/12/2026. A
  termination date on the audit date is a last day,
  not a contradiction.
* Report: employees and columns, health score (100
  minus (100 times errors plus 20 times warnings)
  divided by employees, floored at 0), audit date,
  active and terminated counts, duplicate and blank
  employee number and duplicate work email counts,
  missing and unmatched supervisor, cycle,
  self-supervision, terminated supervisor, and
  invalid work email counts, company majority email
  domain, skipped checks, per-employee health table
  ranked riskiest first, findings by code, findings
  grouped by code.
* Flags: `--format text|json|csv`, `--json`,
  `--check`, `--strict`,
  `--fail-on error|warning|never`, `--as-of`,
  `--cleanup-out` (HR fix list CSV, one finding per
  row with employee number and a suggested action),
  `--verbose`, `--max-examples`, `--out`. Exit
  codes 0 clean at the fail level, 1 findings at or
  above it, 2 file or usage error.
* Examples, every name fictional:
  `examples/clean.csv` (12 employees, health 100,
  exit 0), `examples/warnings-only.csv` (12
  employees, 0 errors, 12 warnings, health 80, exit
  0 by default and 1 with `--strict`),
  `examples/sample.csv` (35 data rows, one
  malformed, 34 employees, 15 errors, 15 warnings,
  health 48, exit 1), all run with
  `--as-of 2026-12-28`.
* Judgment calls: exactly one active employee with
  no supervisor is the top of the org chart and is
  not flagged, and when several have none the first
  in file order is the top; missing-field and
  supervisor warnings apply to current employees
  only, because a terminated record with no work
  email is the normal end state; a future
  termination date on an active employee is a
  planned departure warning, not an error; a
  company split across email domains has no
  majority and draws no domain warnings;
  near-duplicate spellings need a fold match or a
  one-letter difference in a value of at least five
  letters, so short codes never collide.
* Zero dependencies, Python 3.9 or newer. 158 tests.
