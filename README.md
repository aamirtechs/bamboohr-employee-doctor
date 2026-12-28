# bamboohr-employee-doctor

[![License: MIT](https://img.shields.io/badge/License-MIT-yellow.svg)](https://github.com/aamirtechs/bamboohr-employee-doctor/blob/main/LICENSE) [![PRs Welcome](https://img.shields.io/badge/PRs-welcome-brightgreen.svg)](https://github.com/aamirtechs/bamboohr-employee-doctor/issues)

A zero-dependency Python CLI that audits a BambooHR
employee directory or custom report CSV export
offline. BambooHR will happily keep two employees
with the same employee number, a terminated employee
still marked active, an active employee carrying a
termination date from October, a supervisor who
matches nobody in the directory, a reporting line
that loops through three managers and back to the
first, active reports still approving through a
manager who left in August, a hire date after the
termination date, a work email on a personal domain,
a Status field holding `Active`, `active`, and
`ACTIVE` as if they were three values, departments
filed as `Engineering` and `Enginering`, and an
employee with no employee number at all, and nobody
notices until payroll, IT provisioning, the org
chart, or the headcount report stops adding up.
BambooHR's own reports chart the directory as
recorded. This tool audits the export itself for the
contradictions.

Employee data is the most sensitive export in the
building, so the audit runs on your own machine, in
CI, or inside a cleanup script, with no BambooHR
login, no API key, and no network. No employee data
leaves the machine, which is the only acceptable
shape for a file holding every name, work email,
manager, and termination date in the company.

## Try it in your browser

No install needed:
[aamirtechs.github.io/bamboohr-employee-doctor](https://aamirtechs.github.io/bamboohr-employee-doctor/)
runs the same audit 100% in your browser, with the
bundled sample loaded. Nothing is uploaded.

## Install

Requires Python 3.9 or newer. No dependencies beyond
the standard library.

```bash
pip install bamboohr-employee-doctor
```

Or run it straight from the source checkout:

```bash
python3 bamboohr_employee_doctor.py examples/sample.csv --as-of 2026-12-28
```

## Input

One employee per row, as a BambooHR employee
directory export or a custom report CSV writes it.
Directory and custom report exports name the same
fields differently, so header aliases detect each
field: `Employee #`, `Employee Number`, or
`Employee ID` for the employee number, `Employee
Name` or `First Name` plus `Last Name` for the
name, `Work Email` or `Email`, `Department` or
`Dept`, `Division`, `Location` or `Office`,
`Job Title` or `Title`, `Supervisor`, `Manager`, or
`Reports To`, a `Supervisor Employee Number` column
where the report carries one, `Hire Date` or
`Start Date`, `Termination Date` or `End Date`,
`Employment Status` or `Status`, and an `Active`
flag column where present. Header matching is
case-insensitive, and underscores, hyphens, slashes,
parentheses, and the number sign fold away, so
`employee_number` and `Employee #` match the same
field.

A supervisor value is matched by employee number
first (a supervisor number column, or a supervisor
cell that is itself an employee number), then by
work email, then by name. `Sample, Mira`,
`Mira Sample`, and `Mira J. Sample` all read as the
same person, because a supervisor column and a name
column in the same export routinely disagree about
name order. A name matching several employees is
reported as ambiguous instead of guessed.

Employment status labels are classified by the words
they carry: Active, Employed, and On Leave read as
current; Terminated, Inactive, and Former read as
terminated; anything else is reported as unknown,
never guessed, because mapping a custom status value
is an HR decision. With a missing or unknown status,
a past termination date or an off Active flag reads
as terminated, and anything else reads as current.

Checks that cannot apply to this export, because a
column is absent, are named as skipped in the
report, so a narrow export never reads as a clean
full audit.

Dates accept ISO 8601 with or without a timezone and
the forms spreadsheet round trips produce, such as
`December 28, 2026`, `28 Dec 2026`, and `28/12/2026`.

Hire and termination dates are judged as of now by
default. `--as-of YYYY-MM-DD` pins the audit date,
which is how the bundled examples are run below so
their numbers never drift.

## Usage

```bash
# Audit an employee export (exit 1 if any error is found)
python3 bamboohr_employee_doctor.py employees.csv

# CI gate: fail on warnings too
python3 bamboohr_employee_doctor.py employees.csv --strict

# HR fix list: one finding per row, with a suggested action
python3 bamboohr_employee_doctor.py employees.csv --cleanup-out fixes.csv

# Machine-readable findings for a fixing spreadsheet
python3 bamboohr_employee_doctor.py employees.csv --format csv --out findings.csv
python3 bamboohr_employee_doctor.py employees.csv --json

# Read from stdin
cat employees.csv | python3 bamboohr_employee_doctor.py -
```

| Flag | Default | Meaning |
| --- | --- | --- |
| `csv_file` | required | BambooHR employee CSV path, or `-` for stdin |
| `--encoding NAME` | UTF-8 | Text encoding of the CSV, such as `latin-1` or `windows-1252` |
| `--as-of YYYY-MM-DD` | now | Judge hire and termination dates as of this date |
| `--format text\|json\|csv` | `text` | Report format; csv is one finding per row |
| `--json` | off | Shortcut for `--format json` |
| `--check` | off | CI gate: exit 1 when any error is found |
| `--strict` | off | Exit 1 on warnings as well as errors |
| `--fail-on error\|warning\|never` | `error` | Fail level; `--strict` and `--check` override it |
| `--cleanup-out FILE` | off | Write an HR fix list CSV with a suggested action per finding |
| `--verbose` | off | Show every finding, not just examples |
| `--max-examples N` | `5` | Example findings per check code in text mode |
| `--out FILE` | stdout | Write the report to a file |

Exit codes: 0 clean at the fail level, 1 findings at
or above the fail level, 2 file or usage error
(missing file, no header row, or an unreadable
`--as-of` date).

## Example

Real output from the bundled messy sample
(`examples/sample.csv`, 35 data rows, one of them
malformed, so 34 employees; every name in the
bundled examples is fictional), first 45 lines:

```text
bamboohr-employee-doctor 1.0.0
Employees: 34  Columns: 13
Audit date: 2026-12-28 00:00
Health score: 48/100
Errors: 15  Warnings: 15  Active: 30  Terminated: 4
Duplicate employee numbers: 1  Duplicate work emails: 1  Blank employee numbers: 1
Missing supervisors: 1  Supervisor not found: 1  Reporting cycles: 1
Self-supervision: 1  Terminated supervisors: 1  Invalid work emails: 1
Majority email domain: example.com

Per-employee health table (riskiest first):
employee                         number     errors warnings score risk
Carl Demo                        3014            1        0    10 MEDIUM
Faye Sample                      3017            1        0    10 MEDIUM
Felix Fictional                  3008            1        0    10 MEDIUM
Glen Demo                        3018            1        0    10 MEDIUM
Hana Example                     3019            1        0    10 MEDIUM
Hugo Demo                        3010            1        0    10 MEDIUM
Iris Example                     3011            1        0    10 MEDIUM
Lena Sample                      3002            1        0    10 MEDIUM
Nina Example                                     1        0    10 MEDIUM
Omar Demo                        3006            1        0    10 MEDIUM
Paul Fictional                   3012            1        0    10 MEDIUM
Ruth Sample                      3013            1        0    10 MEDIUM
Sara Sample                      3009            1        0    10 MEDIUM
Tara Example                     3031            1        0    10 MEDIUM
Ivan Fictional                   3020            0        1     3 LOW
Jade Sample                      3021            0        1     3 LOW
Kurt Demo                        3022            0        1     3 LOW
Lila Example                     3023            0        1     3 LOW
Milo Fictional                   3024            0        1     3 LOW
Nora Sample                      3025            0        1     3 LOW
Otto Demo                        3026            0        1     3 LOW
Pia Example                      3027            0        1     3 LOW
Quinn Fictional                  3028            0        1     3 LOW
Rosa Sample                      3029            0        1     3 LOW
Sven Demo                        3030            0        1     3 LOW
Uma Fictional                    3032            0        1     3 LOW
Dana Example                     3015            0        0     0 LOW
Erik Fictional                   3016            0        0     0 LOW
Jonas Demo                       3002            0        0     0 LOW
Mira Sample                      3001            0        0     0 LOW
Priya Example                    3003            0        0     0 LOW
Tomas Fictional                  3004            0        0     0 LOW
Vera Sample                      3033            0        0     0 LOW
```

Every finding then prints grouped by code, with the
employee and what is wrong. The sample exits 1. Its
15 errors and 15 warnings cover most checks in the
tool: a duplicate employee number, a duplicate work
email, a blank employee number, a terminated
employee still flagged active, an active employee
with a past termination date, a future termination
date on a terminated employee, a supervisor who
matches nobody, self-supervision, a three-person
reporting cycle, an active report under a
terminated supervisor, a hire date after the
termination date, a future hire date, an invalid
work email, an unreadable hire date, and a malformed
row, plus warnings for a missing supervisor,
department, job title, location, work email, hire
date, and employment status, an unknown status, an
Active flag disagreeing with the status, an active
employee with a future termination date, a
terminated employee with no termination date, a
work email domain differing from the company
majority domain, employment status case variants,
and near-duplicate department and location
spellings.

The same run with `--cleanup-out fixes.csv` writes
the HR fix list, one finding per row with a
suggested action. Its first rows:

```text
employee_number,employee,code,severity,finding,suggested_action
3010,Hugo Demo,active-past-termination,error,"employee is marked active but the termination date 2026-10-15 is in the past, so a leaver still counts as current staff",Mark the employee terminated or clear the termination date if they still work here
,Nina Example,blank-employee-number,error,"employee has no employee number, the key payroll and IT syncs match on, so this record will be skipped or merged by the next sync",Assign an employee number before the next payroll or IT sync
```

The other bundled examples:

* `examples/clean.csv`: 12 employees, 0 errors, 0
  warnings, health 100/100, exit 0. A small directory
  with one chief executive at the top of the org
  chart, consistent status values, departments,
  titles, locations, and work emails on every active
  employee, and one terminated employee with a past
  termination date.
* `examples/warnings-only.csv`: 12 employees, 0
  errors, 12 warnings (employment status case
  variants, near-duplicate department and location
  spellings, a missing department, job title,
  location, work email, hire date, supervisor, and
  employment status, an active employee with a
  future termination date, and a work email domain
  differing from the majority), health 80/100, exit
  0 by default and 1 with `--strict`.

## What it checks

Errors:

* `duplicate-employee-number`: the same employee
  number on two records, compared
  case-insensitively, so payroll and IT syncs
  cannot tell them apart.
* `duplicate-work-email`: the same work email on
  two records, so mail and account provisioning
  point at two people.
* `blank-employee-number`: an employee with no
  employee number, the key every payroll and IT
  sync depends on.
* `blank-name`: an employee with no name at all.
* `terminated-still-active`: employment status
  says terminated but the Active flag is still on,
  so access and headcount still count the person.
* `active-past-termination`: an employee marked
  active whose termination date is already past,
  so a leaver still counts as current staff.
* `future-termination-terminated`: an employee
  already marked terminated whose termination date
  is still in the future, so access was cut before
  the last day.
* `supervisor-not-found`: a supervisor value,
  matched by employee number, work email, and
  name, that fits no employee in the export, so
  the org chart has a dangling reporting line.
* `self-supervision`: an employee who is their own
  supervisor, so approvals route back to the
  requester.
* `reporting-cycle`: a reporting line that loops,
  one finding per loop, naming the whole chain.
* `terminated-supervisor`: an active employee
  still reporting to a terminated supervisor, so
  approvals and reviews route to a leaver.
* `hire-after-termination`: a hire date after the
  termination date, so the employment reads
  backwards.
* `future-hire`: a hire date after the audit date,
  so a future starter is already in the directory
  as staff.
* `invalid-work-email`: a work email that is not a
  valid email address.
* `invalid-date`: a hire or termination date that
  does not parse, so date filters and tenure
  reports skip the employee.
* `duplicate-row`: a row identical in every column
  to an earlier one, the classic double import.
* `duplicate-column-name`: the same column name
  twice, so imports mapping by name silently pick
  one.
* `malformed-row`: more or fewer cells than the
  header, the sign of an unquoted comma shifting
  the columns. The row is skipped and reported.

Warnings:

* `missing-supervisor`: an active employee with no
  supervisor beyond the one taken as the top of
  the org chart.
* `ambiguous-supervisor`: a supervisor name that
  matches several employees, so the reporting
  line cannot be resolved without an employee
  number.
* `missing-department`, `missing-job-title`,
  `missing-location`, `missing-work-email`: an
  active employee missing the field, so grouped
  reports and provisioning miss the person.
* `email-domain-differs`: a work email domain
  differing from the company majority domain,
  which usually means a personal mailbox or a
  mistyped domain.
* `missing-status`, `unknown-status`: an employee
  with no employment status, or a value reading as
  neither active nor terminated.
* `active-flag-mismatch`: status says active but
  the Active flag is off.
* `active-future-termination`: an active employee
  with a future termination date, a planned
  departure to confirm against the offboarding
  checklist.
* `terminated-missing-termination-date`: a
  terminated employee with no termination date,
  so leaver reports cannot place the departure.
* `missing-hire-date`: an active employee with no
  hire date, so tenure and anniversary reports
  skip the person.
* `status-case-variants`: employment status values
  such as `Active` and `active` that differ only
  by case, so grouped headcount splits one status
  into several.
* `department-near-duplicates`,
  `division-near-duplicates`,
  `location-near-duplicates`: spellings such as
  `Engineering` and `Enginering`, or `Austin` and
  `Austn`, that read as one value, so grouped
  reports split it into several. Case, whitespace,
  and punctuation variants count, and so does a
  one-letter spelling difference.
* `partial-name`: only one of first and last name
  filled in.
* `whitespace-value`: leading or trailing
  whitespace in a value, so exact-match filters
  miss the employee.
* `blank-column-name`: a column with no name, so
  imports and scripts cannot address it by name.

The health score is 100 minus (100 times errors plus
20 times warnings) divided by employees, floored
at 0.

## Judgment calls

* Exactly one active employee with no supervisor is
  the top of the org chart and is not flagged.
  When several have none, the first in file order
  is taken as the top and the rest are warned, so
  a clean directory with a chief executive stays
  clean and a directory full of floaters still
  surfaces.
* Missing department, title, location, work email,
  hire date, and supervisor are judged on current
  employees only. A terminated record with no work
  email or department is the normal end state, not
  rot, and a leaver pointing at a departed manager
  is history.
* A termination date today is a last day, not yet a
  contradiction: an active employee is flagged
  only when the date is already past, and a
  terminated employee only when it is still in the
  future. An active employee with a future
  termination date is a warning, not an error,
  because a planned departure is legitimate.
* The company majority email domain must hold more
  than half the valid work emails, with at least
  three valid emails to judge from. A company split
  across domains has no majority and draws no
  warnings, and terminated employees are exempt
  because a leaver mailbox is often forwarded.
* Near-duplicate spellings need a fold match (case,
  whitespace, or punctuation) or a one-letter
  difference in a value of at least five letters,
  two letters for long values, so short codes such
  as `HR` and `IT` never collide and genuinely
  different departments stay separate.
* An unknown employment status is warned and read
  by its termination date and Active flag, never
  silently mapped, because a custom status value
  is an HR mapping decision.
* Supervisor matching prefers the employee number
  over the name, because names repeat and change;
  an ambiguous name is reported with the match
  count instead of guessed.

## Development

```bash
python3 -m unittest discover -s tests
```

163 tests, standard library only.

## License

MIT. See [LICENSE](LICENSE).
