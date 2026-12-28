"""BambooHR employee directory audit CLI.

Reads a BambooHR employee directory or custom report
CSV export (one row per employee: employee number,
name, work email, department, division, location,
job title, supervisor, hire date, termination date,
employment status) and audits it for the HR data rot
BambooHR itself never reports in one place: duplicate
employee numbers and work emails that break payroll
and IT syncs, terminated employees still marked
active, active employees carrying a past termination
date, supervisors who match nobody in the file,
self-supervision, reporting line cycles, active
reports under a terminated supervisor, hire dates
after termination dates or in the future, missing
department, title, location, or work email, invalid
work emails, work email domains that differ from the
company majority domain, employment status values
filed as Active, active, and ACTIVE, department and
location spellings that differ by one letter, and
blank employee numbers.

Employee data is the most sensitive export in the
building, so the audit runs entirely offline on the
file an HR admin already has: no BambooHR login, no
API key, and no network. Nothing leaves the machine.

Directory and custom report exports name the same
fields differently, so header aliases detect each
field (Employee #, Work Email, Reports To, and their
spelling variants). A supervisor value is matched by
employee number where a supervisor number column or
a number-shaped value is present, then by work
email, then by name, with "Last, First" and
"First Last" read as the same person. Checks that
cannot apply to this export, because a column is
absent, are named as skipped in the report, so a
narrow export never reads as a clean full audit.

Each problem is a finding with an employee label
(the name, or the employee number, or the row
number), a check code, a severity (error or
warning), and a message. Errors are contradictions
and badly recorded values; warnings are patterns
worth investigating. By default the run exits 1
when any error is found; --strict also fails on
warnings, and --fail-on never makes the run report
only. --cleanup-out writes the findings as an HR
fix list CSV with a suggested action per row.

A bad row is reported as a finding and skipped, so
one bad row never crashes the run.

Zero dependencies, Python 3.9 or newer, standard
library only.

Usage:
    python3 bamboohr_employee_doctor.py examples/sample.csv --as-of 2026-12-28
    python3 bamboohr_employee_doctor.py employees.csv --json --check
    python3 bamboohr_employee_doctor.py employees.csv --cleanup-out fixes.csv
    cat employees.csv | python3 bamboohr_employee_doctor.py -
"""

import argparse
import csv
import io
import json
import re
import sys
from collections import Counter, defaultdict
from datetime import datetime, timezone

__version__ = "1.0.0"
VERSION = __version__

DEFAULT_MAX_EXAMPLES = 5

# Employment status classification. BambooHR and
# custom reports write Active and Inactive, and
# re-saved files add Terminated, Former, On Leave,
# and friends. A label matching neither set is
# unknown and reported, never guessed. Terminated
# words are checked first, so "Inactive" never reads
# as active through the "active" substring.
STATUS_TERMINATED_WORDS = (
    "terminated", "inactive", "former", "separated",
    "resigned", "retired", "dismissed", "offboarded",
    "archived", "ended", "left", "deceased")
STATUS_ACTIVE_WORDS = (
    "active", "employed", "current", "working",
    "on leave", "leave", "probation", "notice")

# Supervisor values that mean nobody. BambooHR
# exports an empty supervisor as a blank cell, but
# re-saved files and imports write these instead.
NO_PERSON = ("", "none", "-", "n/a", "na",
             "unassigned", "no supervisor")

TRUE_WORDS = ("true", "yes", "y", "1", "active",
              "checked", "x")
FALSE_WORDS = ("false", "no", "n", "0", "inactive",
               "unchecked")

EMAIL_RE = re.compile(
    r"^[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}$")

TIMESTAMP_FORMATS = (
    "%Y-%m-%dT%H:%M:%S",
    "%Y-%m-%d %H:%M:%S",
    "%Y-%m-%d %H:%M",
    "%Y-%m-%d",
    "%d/%b/%y %I:%M %p",
    "%d/%b/%Y %I:%M %p",
    "%d/%b/%y %H:%M",
    "%d/%b/%Y %H:%M",
    "%d/%b/%y",
    "%d/%b/%Y",
    "%d %b %Y %H:%M",
    "%d %b %Y",
    "%b %d %Y %I:%M %p",
    "%b %d %Y %H:%M",
    "%b %d %Y",
    "%B %d %Y %I:%M %p",
    "%B %d %Y",
    "%d %B %Y",
    "%Y/%m/%d %H:%M",
    "%Y/%m/%d",
    "%d/%m/%Y %H:%M",
    "%m/%d/%Y %H:%M",
    "%d/%m/%Y",
    "%m/%d/%Y",
    "%d-%m-%Y",
    "%m-%d-%Y",
    "%d.%m.%Y",
    "%Y.%m.%d",
)

# Canonical field -> accepted header spellings.
# Headers are matched case-insensitively after
# underscores, hyphens, slashes, colons, parentheses,
# and the number sign are folded, so "Employee #",
# "employee_number", and "EMPLOYEE NUMBER" all match.
# The number sign folds to the word "number", which
# is how the aliases below spell it. A field may
# match several columns at once; the first non-empty
# value wins.
FIELD_HEADERS = {
    "employee_number": (
        "employee number", "employee id",
        "employee no", "emp number", "emp id",
        "emp no", "personnel number", "staff number",
        "employee code", "id"),
    "name": (
        "employee name", "full name", "display name",
        "name", "employee"),
    "first_name": ("first name", "firstname",
                   "given name"),
    "last_name": ("last name", "lastname", "surname",
                  "family name"),
    "work_email": (
        "work email", "email", "company email",
        "business email", "work e mail", "e mail",
        "email address", "work email address"),
    "department": ("department", "dept", "team"),
    "division": ("division", "business unit"),
    "location": (
        "location", "work location", "office",
        "site", "office location"),
    "job_title": (
        "job title", "title", "position", "job",
        "role"),
    "supervisor": (
        "supervisor", "supervisor name", "manager",
        "manager name", "reports to",
        "reporting manager", "line manager"),
    "supervisor_number": (
        "supervisor employee number",
        "supervisor number", "supervisor id",
        "manager employee number", "manager number",
        "manager id", "reports to employee number"),
    "hire_date": (
        "hire date", "date hired", "start date",
        "employment start date", "original hire date",
        "hired"),
    "termination_date": (
        "termination date", "date terminated",
        "terminated date", "employment end date",
        "end date", "last day"),
    "status": (
        "employment status", "employee status",
        "status"),
    "active_flag": (
        "active", "is active", "active employee"),
}

# Checks switched off when a column is absent, named
# for the skipped-checks note in the report. Name is
# covered by first and last name columns too, and a
# supervisor number column can stand in for a
# supervisor name column, so those two are judged in
# audit() rather than by this table alone.
SKIPPED_BY_FIELD = (
    ("employee_number",
     "employee number checks (no Employee Number "
     "column)"),
    ("work_email",
     "work email checks (no Work Email column)"),
    ("department",
     "department checks (no Department column)"),
    ("division",
     "division spelling checks (no Division column)"),
    ("location",
     "location checks (no Location column)"),
    ("job_title",
     "job title checks (no Job Title column)"),
    ("hire_date",
     "hire date checks (no Hire Date column)"),
    ("termination_date",
     "termination date checks (no Termination Date "
     "column)"),
    ("status",
     "employment status checks (no Employment "
     "Status column)"),
    ("active_flag",
     "active flag checks (no Active column)"),
)

# Suggested HR action per check code, written into
# the --cleanup-out fix list.
CLEANUP_ACTIONS = {
    "duplicate-employee-number":
        "Give one of the two records a new employee "
        "number, then re-run payroll and IT syncs",
    "duplicate-work-email":
        "Confirm which record owns the mailbox and "
        "correct or merge the other",
    "blank-employee-number":
        "Assign an employee number before the next "
        "payroll or IT sync",
    "blank-name":
        "Fill in the employee name",
    "partial-name":
        "Fill in the missing first or last name",
    "terminated-still-active":
        "Set the record inactive and confirm access "
        "was removed",
    "active-past-termination":
        "Mark the employee terminated or clear the "
        "termination date if they still work here",
    "future-termination-terminated":
        "Reactivate until the termination date, or "
        "correct the termination date",
    "active-future-termination":
        "Confirm the planned departure and the "
        "offboarding checklist",
    "terminated-missing-termination-date":
        "Record the termination date",
    "missing-supervisor":
        "Assign a supervisor, or confirm this is "
        "the top of the org chart",
    "supervisor-not-found":
        "Point the supervisor at an employee in "
        "the directory or fix the spelling",
    "ambiguous-supervisor":
        "Use the supervisor employee number so the "
        "match is unambiguous",
    "self-supervision":
        "Assign the real supervisor",
    "reporting-cycle":
        "Break the cycle by correcting one "
        "supervisor in the loop",
    "terminated-supervisor":
        "Move the active reports to a current "
        "supervisor",
    "hire-after-termination":
        "Correct the hire or termination date",
    "future-hire":
        "Confirm the start date, or correct the "
        "hire date",
    "missing-hire-date":
        "Record the hire date",
    "invalid-date":
        "Rewrite the date as YYYY-MM-DD",
    "missing-department":
        "Assign a department",
    "missing-job-title":
        "Assign a job title",
    "missing-location":
        "Assign a location",
    "missing-work-email":
        "Add the work email or confirm none is "
        "issued",
    "invalid-work-email":
        "Correct the work email address",
    "email-domain-differs":
        "Confirm the mailbox domain, or move the "
        "employee to the company domain",
    "missing-status":
        "Set the employment status",
    "unknown-status":
        "Map the value to Active or Terminated",
    "active-flag-mismatch":
        "Make the Active flag agree with the "
        "employment status",
    "status-case-variants":
        "Pick one spelling of the status value "
        "and use it everywhere",
    "department-near-duplicates":
        "Merge the department spellings into one",
    "division-near-duplicates":
        "Merge the division spellings into one",
    "location-near-duplicates":
        "Merge the location spellings into one",
    "duplicate-row":
        "Delete the duplicated record",
    "duplicate-column-name":
        "Rename one of the duplicated columns in "
        "the report",
    "blank-column-name":
        "Name the column in the report",
    "malformed-row":
        "Fix the row in the source report and "
        "export again",
    "whitespace-value":
        "Trim the leading or trailing whitespace",
}


class Finding:
    """One audit finding for one employee.

    record is the employee label (the name, or the
    employee number, or the row number, or
    "directory" for a whole-file finding); code is
    the check code, for example "reporting-cycle".
    """

    def __init__(self, record, code, severity, message,
                 line=None):
        self.record = record
        self.code = code
        self.severity = severity
        self.message = message
        self.line = line

    def as_dict(self):
        """Return the finding as a plain dict."""
        return {"record": self.record, "code": self.code,
                "severity": self.severity,
                "message": self.message}

    def __str__(self):
        return "%s [%s] %s: %s" % (self.severity.upper(),
                                   self.code, self.record,
                                   self.message)


def parse_timestamp(text):
    """Parse a timestamp string into an aware datetime, or None.

    Accepts ISO 8601 with or without a timezone (a
    trailing Z is handled) plus the date forms
    BambooHR exports and spreadsheet round trips
    produce, such as December 28, 2026 and
    28/12/2026. A naive timestamp is read as UTC.
    Returns None for an empty string or a value that
    matches no known format, so callers can report
    it instead of crashing.
    """
    if text is None:
        return None
    text = text.strip()
    if not text:
        return None
    candidate = text.replace(",", " ")
    candidate = " ".join(candidate.split())
    iso_candidate = text
    if iso_candidate.endswith(("Z", "z")):
        iso_candidate = iso_candidate[:-1] + "+00:00"
    try:
        parsed = datetime.fromisoformat(iso_candidate)
    except ValueError:
        parsed = None
    if parsed is None:
        for fmt in TIMESTAMP_FORMATS:
            try:
                parsed = datetime.strptime(candidate, fmt)
                break
            except ValueError:
                continue
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def normalize_header(name):
    """Normalize a header cell for alias matching.

    The number sign becomes the word "number", so
    "Employee #" matches the "employee number" alias.
    """
    cleaned = name.strip().lower().lstrip("\ufeff")
    cleaned = cleaned.replace("#", " number ")
    for char in "_-()/:.?":
        cleaned = cleaned.replace(char, " ")
    return " ".join(cleaned.split())


def normalize_value(text):
    """Normalize a value for duplicate comparison.

    Lowercases and drops every character that is not
    a letter or digit, so "New York", "NEW YORK!",
    and "new-york" all normalize the same way.
    """
    if text is None:
        return ""
    return "".join(char for char in text.strip().lower()
                   if char.isalnum())


def _clean_label(text):
    """Lowercase a label and fold separators to spaces."""
    if text is None:
        return ""
    return " ".join(text.strip().lower()
                    .replace("-", " ")
                    .replace("_", " ").split())


def classify_status(text):
    """Classify an employment status label.

    Returns "active", "terminated", "missing", or
    "unknown". Terminated words are checked first,
    so "Inactive" is terminated even though it
    contains "active". An unrecognised label is
    "unknown" and reported, never guessed, because
    a custom status value in a BambooHR report is a
    mapping decision for HR, not for this tool.
    """
    cleaned = _clean_label(text)
    if not cleaned:
        return "missing"
    for word in STATUS_TERMINATED_WORDS:
        if word in cleaned:
            return "terminated"
    for word in STATUS_ACTIVE_WORDS:
        if word in cleaned:
            return "active"
    return "unknown"


def parse_active_flag(text):
    """Parse an Active flag cell: True, False, or None."""
    cleaned = text.strip().lower()
    if cleaned in TRUE_WORDS:
        return True
    if cleaned in FALSE_WORDS:
        return False
    return None


def is_valid_email(text):
    """Return True for a plainly valid email address."""
    return bool(EMAIL_RE.match(text.strip()))


def email_domain(text):
    """Return the lowercased domain of an email, or ""."""
    cleaned = text.strip().lower()
    if "@" not in cleaned:
        return ""
    return cleaned.rsplit("@", 1)[1]


def name_keys(text):
    """Return comparison keys for a person's name.

    "Mira Sample", "Sample, Mira", and "MIRA  SAMPLE"
    all produce the same key, because a supervisor
    column and a name column in the same export
    routinely disagree about name order. A middle
    initial is dropped, so "Mira J. Sample" also
    matches "Mira Sample".
    """
    if not text:
        return set()
    cleaned = " ".join(text.strip().lower().split())
    if not cleaned:
        return set()
    keys = {" ".join(cleaned.replace(",", " ").split())}
    if "," in cleaned:
        last, _, rest = cleaned.partition(",")
        keys.add(" ".join((rest + " " + last).split()))
    expanded = set()
    for key in keys:
        parts = [part.strip(".") for part in key.split()]
        parts = [part for part in parts if part]
        if len(parts) >= 3:
            short = [parts[0]] + [
                part for part in parts[1:-1]
                if len(part) > 1] + [parts[-1]]
            expanded.add(" ".join(short))
        expanded.add(" ".join(parts))
    return expanded


def levenshtein(left, right):
    """Return the edit distance between two strings."""
    if left == right:
        return 0
    if not left:
        return len(right)
    if not right:
        return len(left)
    previous = list(range(len(right) + 1))
    for i, left_char in enumerate(left, start=1):
        current = [i]
        for j, right_char in enumerate(right, start=1):
            current.append(min(
                previous[j] + 1,
                current[j - 1] + 1,
                previous[j - 1]
                + (0 if left_char == right_char else 1)))
        previous = current
    return previous[-1]


def near_duplicate(left, right):
    """Return True when two option values look like one.

    Values differing only by case, whitespace, or
    punctuation are near-duplicates, and so are
    spellings one edit apart (two edits for long
    values), the way "Engineering" and "Enginering"
    or "Austin" and "Austn" split a grouped report.
    Short values need the fold to match, so "HR" and
    "IT" never collide.
    """
    if left == right:
        return False
    folded_left = normalize_value(left)
    folded_right = normalize_value(right)
    if not folded_left or not folded_right:
        return False
    if folded_left == folded_right:
        return True
    shortest = min(len(folded_left), len(folded_right))
    if shortest < 5:
        return False
    limit = 2 if shortest >= 10 else 1
    if abs(len(folded_left) - len(folded_right)) > limit:
        return False
    return levenshtein(folded_left,
                       folded_right) <= limit


def supervisor_is_missing(text):
    """Return True when a supervisor value is nobody."""
    if text is None:
        return True
    return text.strip().lower() in NO_PERSON


def default_opts():
    """Return the default audit options."""
    return {
        "max_examples": DEFAULT_MAX_EXAMPLES,
        "verbose": False,
    }


def _field_columns(header):
    """Map canonical fields to column indexes for a header row."""
    normalized = [normalize_header(name) for name in header]
    columns = {}
    for field, spellings in FIELD_HEADERS.items():
        indexes = []
        for spelling in spellings:
            indexes.extend(
                index for index, name in enumerate(normalized)
                if name == spelling)
        if indexes:
            columns[field] = sorted(set(indexes))
    return columns, normalized


def parse_csv_text(text, as_of, opts=None):
    """Parse CSV text and return (records, findings)."""
    reader = csv.reader(io.StringIO(text))
    return _parse_reader(reader, "<text>", as_of, opts)


def parse_csv(path, as_of, opts=None,
              encoding="utf-8-sig"):
    """Parse a BambooHR employee CSV export.

    Returns (records, findings). Rows with the wrong
    number of fields are reported and skipped, never
    a crash. A UTF-8 BOM header is handled. The path
    "-" reads from stdin, whose encoding is the one
    Python chose unless another is named here.
    """
    if path == "-":
        if encoding != "utf-8-sig":
            sys.stdin.reconfigure(encoding=encoding)
        reader = csv.reader(sys.stdin)
        return _parse_reader(reader, "stdin", as_of, opts)
    try:
        handle = open(path, newline="",
                      encoding=encoding)
    except OSError as exc:
        raise ValueError("cannot read %s: %s" % (path, exc))
    with handle:
        reader = csv.reader(handle)
        return _parse_reader(reader, path, as_of, opts)


def _parse_reader(reader, source, as_of, opts):
    """Parse rows from a csv reader into records and findings."""
    if opts is None:
        opts = default_opts()
    findings = []
    records = []
    try:
        header = next(reader)
    except StopIteration:
        raise ValueError("%s is empty, no header row found"
                         % source)
    except csv.Error as exc:
        raise ValueError("%s is not a readable CSV file: %s"
                         % (source, exc))
    header = [name.strip().lstrip("\ufeff")
              for name in header]
    if not header or all(not name for name in header):
        raise ValueError(
            "%s has no header row, so it does not look "
            "like a BambooHR employee export" % source)
    columns, _ = _field_columns(header)
    # Header hygiene: a duplicated or blank column
    # name makes every downstream mapping guesswork.
    seen_headers = {}
    for index, name in enumerate(header):
        if not name:
            findings.append(Finding(
                "directory", "blank-column-name",
                "warning",
                "column %d has a blank name, so imports "
                "and scripts cannot address it by name"
                % (index + 1)))
            continue
        key = normalize_header(name)
        if key in seen_headers:
            findings.append(Finding(
                "directory", "duplicate-column-name",
                "error",
                "column name %r appears more than once "
                "(columns %d and %d), so imports mapping "
                "by name will silently pick one"
                % (name, seen_headers[key] + 1, index + 1)))
        else:
            seen_headers[key] = index

    def cell(row, field):
        """First non-empty scalar value across repeats."""
        for index in columns.get(field, []):
            value = row[index].strip()
            if value:
                return value
        return ""

    for line_number, row in enumerate(reader, start=2):
        if not row:
            continue
        if len(row) != len(header):
            findings.append(Finding(
                "row %d" % line_number, "malformed-row",
                "error",
                "row has %d fields but the header has %d, "
                "so the row was skipped"
                % (len(row), len(header)),
                line=line_number))
            continue
        first = cell(row, "first_name")
        last = cell(row, "last_name")
        name = cell(row, "name")
        if not name and (first or last):
            name = " ".join(
                part for part in (first, last) if part)
        number = cell(row, "employee_number")
        label = name or number or "row %d" % line_number
        record = {
            "label": label,
            "name": name,
            "first_name": first,
            "last_name": last,
            "employee_number": number,
            "work_email": cell(row, "work_email"),
            "department": cell(row, "department"),
            "division": cell(row, "division"),
            "location": cell(row, "location"),
            "job_title": cell(row, "job_title"),
            "supervisor": cell(row, "supervisor"),
            "supervisor_number": cell(
                row, "supervisor_number"),
            "hire_raw": cell(row, "hire_date"),
            "termination_raw": cell(
                row, "termination_date"),
            "status": cell(row, "status"),
            "active_raw": cell(row, "active_flag"),
            "headers": header,
            "values": row,
            "line": line_number,
        }
        record["status_class"] = classify_status(
            record["status"])
        for field in FIELD_HEADERS:
            record["has_%s_column" % field] = \
                field in columns
        records.append(record)
    return records, findings


def _resolve_supervisors(records):
    """Resolve each supervisor value to a record.

    Matching order: supervisor employee number
    column, then a supervisor value that is itself
    an employee number, then a work email, then a
    name. Sets supervisor_record (or None),
    supervisor_ambiguous (the matching records when
    a name fits several employees), and
    supervisor_given (whether a value was present).
    """
    by_number = {}
    by_email = {}
    by_name = defaultdict(list)
    for record in records:
        number = record["employee_number"].strip().lower()
        if number and number not in by_number:
            by_number[number] = record
        email = record["work_email"].strip().lower()
        if email and email not in by_email:
            by_email[email] = record
        for key in name_keys(record["name"]):
            if record not in by_name[key]:
                by_name[key].append(record)
    for record in records:
        record["supervisor_record"] = None
        record["supervisor_ambiguous"] = []
        raw = record["supervisor"]
        number = record["supervisor_number"].strip()
        given = bool(number) or not supervisor_is_missing(raw)
        record["supervisor_given"] = given
        if not given:
            continue
        if number:
            record["supervisor_record"] = by_number.get(
                number.lower())
            continue
        value = raw.strip()
        lowered = value.lower()
        if lowered in by_number:
            record["supervisor_record"] = by_number[lowered]
            continue
        if lowered in by_email:
            record["supervisor_record"] = by_email[lowered]
            continue
        matches = []
        for key in name_keys(value):
            for match in by_name.get(key, []):
                if match not in matches:
                    matches.append(match)
        if len(matches) == 1:
            record["supervisor_record"] = matches[0]
        elif len(matches) > 1:
            record["supervisor_ambiguous"] = matches


def _find_cycles(records):
    """Return reporting line cycles as lists of records.

    Each employee has at most one resolved supervisor,
    so a cycle is a loop in a functional graph. A
    self-loop is self-supervision, reported on its
    own, and never counted here.
    """
    cycles = []
    state = {}  # id(record) -> 1 visiting, 2 done
    for start in records:
        if state.get(id(start)) == 2:
            continue
        path = []
        node = start
        while node is not None \
                and state.get(id(node), 0) == 0:
            state[id(node)] = 1
            path.append(node)
            nxt = node.get("supervisor_record")
            if nxt is node:
                nxt = None
            node = nxt
        if node is not None and state.get(id(node)) == 1 \
                and node in path:
            cycles.append(path[path.index(node):])
        for item in path:
            state[id(item)] = 2
    return cycles


def audit(records, as_of, opts=None):
    """Audit parsed records and return findings."""
    if opts is None:
        opts = default_opts()
    findings = []
    if not records:
        return findings
    header = records[0]["headers"]
    columns, _ = _field_columns(header)
    skipped = []
    for field, note in SKIPPED_BY_FIELD:
        if field not in columns:
            skipped.append(note)
    if "name" not in columns \
            and "first_name" not in columns \
            and "last_name" not in columns:
        skipped.append(
            "name checks (no Employee Name or First "
            "Name column)")
    if "supervisor" not in columns \
            and "supervisor_number" not in columns:
        skipped.append(
            "supervisor checks (no Supervisor or "
            "Reports To column)")
    for record in records:
        record["skipped_checks"] = skipped

    def add(record, code, severity, message):
        findings.append(Finding(record["label"], code,
                                severity, message,
                                line=record["line"]))

    def add_base(code, severity, message):
        findings.append(Finding("directory", code,
                                severity, message))

    # Resolve each employee's state once: parsed
    # dates, the Active flag, and whether the record
    # reads as a current employee. Status decides
    # when it is set; with a missing or unknown
    # status, a past termination date or a No Active
    # flag reads as terminated, and anything else
    # reads as current, so missing-field warnings
    # still apply to records HR has not classified.
    as_of_date = as_of.date()
    for record in records:
        record["hire"] = parse_timestamp(record["hire_raw"])
        record["termination"] = parse_timestamp(
            record["termination_raw"])
        record["active_flag"] = parse_active_flag(
            record["active_raw"]) \
            if record["active_raw"] else None
        term = record["termination"]
        record["past_termination"] = bool(
            term and term.date() < as_of_date)
        status_class = record["status_class"]
        if status_class == "terminated":
            record["is_terminated"] = True
            record["is_active"] = False
        elif status_class == "active":
            record["is_terminated"] = False
            record["is_active"] = True
        else:
            record["is_terminated"] = bool(
                record["past_termination"]
                or record["active_flag"] is False)
            record["is_active"] = not record["is_terminated"]

    _resolve_supervisors(records)

    # Duplicate employee numbers and work emails:
    # the two keys payroll, IT provisioning, and
    # every sync match on.
    if records[0]["has_employee_number_column"]:
        first_number = {}
        for record in records:
            number = record["employee_number"]
            if not number:
                add(record, "blank-employee-number",
                    "error",
                    "employee has no employee number, "
                    "the key payroll and IT syncs match "
                    "on, so this record will be skipped "
                    "or merged by the next sync")
                continue
            key = number.strip().lower()
            original = first_number.get(key)
            if original is None:
                first_number[key] = record
            else:
                add(record, "duplicate-employee-number",
                    "error",
                    "employee number %r duplicates row "
                    "%d (%s), so payroll and IT syncs "
                    "cannot tell the two records apart"
                    % (number, original["line"],
                       original["label"]))
    if records[0]["has_work_email_column"]:
        first_email = {}
        for record in records:
            email = record["work_email"]
            if not email:
                continue
            key = email.strip().lower()
            original = first_email.get(key)
            if original is None:
                first_email[key] = record
            else:
                add(record, "duplicate-work-email",
                    "error",
                    "work email %r duplicates row %d "
                    "(%s), so mail and account "
                    "provisioning point at two people"
                    % (email, original["line"],
                       original["label"]))

    # Duplicate full rows: every cell identical to an
    # earlier employee, the classic double import.
    first_row = {}
    for record in records:
        key = tuple(value.strip()
                    for value in record["values"])
        if all(not value for value in key):
            continue
        original = first_row.get(key)
        if original is None:
            first_row[key] = record
        else:
            add(record, "duplicate-row", "error",
                "row is identical in every column to "
                "row %d, so the employee was imported "
                "or pasted twice" % original["line"])

    # Missing supervisor: exactly one current
    # employee with no supervisor is the top of the
    # org chart and is not flagged. When several
    # have none, the first in file order is taken as
    # the top and the rest are warned, so a clean
    # directory with a CEO stays clean.
    has_supervisor_column = (
        records[0]["has_supervisor_column"]
        or records[0]["has_supervisor_number_column"])
    missing_supervisor = [
        record for record in records
        if has_supervisor_column
        and record["is_active"]
        and not record["supervisor_given"]]
    missing_supervisor_ids = {
        id(record) for record in missing_supervisor[1:]}

    # Company majority email domain: the domain
    # holding more than half the valid work emails,
    # with at least three valid emails to judge from.
    # A company split across domains has no majority
    # and draws no warnings.
    domains = Counter(
        email_domain(record["work_email"])
        for record in records
        if record["work_email"]
        and is_valid_email(record["work_email"]))
    majority_domain = ""
    if domains and sum(domains.values()) >= 3:
        top_domain, top_count = domains.most_common(1)[0]
        if top_count * 2 > sum(domains.values()):
            majority_domain = top_domain
    for record in records:
        record["majority_email_domain"] = majority_domain

    for record in records:
        status_class = record["status_class"]
        hire = record["hire"]
        term = record["termination"]

        # Name checks, when a name column exported.
        if record["has_name_column"] \
                or record["has_first_name_column"] \
                or record["has_last_name_column"]:
            if not record["name"]:
                add(record, "blank-name", "error",
                    "employee has no name, so the "
                    "record cannot be told apart in "
                    "the directory or the org chart")
            elif (record["has_first_name_column"]
                  and record["has_last_name_column"]
                  and bool(record["first_name"])
                  != bool(record["last_name"])):
                add(record, "partial-name", "warning",
                    "only one of first and last name "
                    "is filled in, so sorting and "
                    "matching by name will misfile "
                    "this employee")

        # Status and Active flag agreement.
        if record["has_status_column"]:
            if status_class == "missing":
                add(record, "missing-status", "warning",
                    "employee has no employment "
                    "status, so headcount and access "
                    "reports guess whether they still "
                    "work here")
            elif status_class == "unknown":
                add(record, "unknown-status", "warning",
                    "employment status %r reads as "
                    "neither active nor terminated, "
                    "so headcount reports will "
                    "misfile this employee"
                    % record["status"])
        if status_class == "terminated" \
                and record["active_flag"] is True:
            add(record, "terminated-still-active",
                "error",
                "employment status %r says terminated "
                "but the Active flag is still on, so "
                "access and headcount still count "
                "this person" % record["status"])
        elif status_class == "active" \
                and record["active_flag"] is False:
            add(record, "active-flag-mismatch",
                "warning",
                "employment status %r says active "
                "but the Active flag is off, so "
                "reports disagree about whether "
                "this person works here"
                % record["status"])

        # Termination date against status and the
        # audit date. A termination date today is a
        # last day, not yet a contradiction.
        if term is not None:
            if status_class == "active" \
                    and term.date() < as_of_date:
                add(record, "active-past-termination",
                    "error",
                    "employee is marked active but "
                    "the termination date %s is in "
                    "the past, so a leaver still "
                    "counts as current staff"
                    % term.strftime("%Y-%m-%d"))
            elif status_class == "active" \
                    and term.date() > as_of_date:
                add(record, "active-future-termination",
                    "warning",
                    "active employee has a future "
                    "termination date %s, so confirm "
                    "the planned departure and the "
                    "offboarding checklist"
                    % term.strftime("%Y-%m-%d"))
            elif status_class == "terminated" \
                    and term.date() > as_of_date:
                add(record,
                    "future-termination-terminated",
                    "error",
                    "employee is already marked "
                    "terminated but the termination "
                    "date %s is still in the future, "
                    "so access was cut before the "
                    "last day"
                    % term.strftime("%Y-%m-%d"))
        elif status_class == "terminated" \
                and record["has_termination_date_column"]:
            add(record,
                "terminated-missing-termination-date",
                "warning",
                "employee is marked terminated with "
                "no termination date, so tenure and "
                "leaver reports cannot place the "
                "departure")

        # Hire date checks.
        for label, raw, parsed in (
                ("hire", record["hire_raw"], hire),
                ("termination",
                 record["termination_raw"], term)):
            if raw and parsed is None:
                add(record, "invalid-date", "error",
                    "%s date %r is not a readable "
                    "date, so date filters and tenure "
                    "reports will skip this employee"
                    % (label, raw))
        if hire is not None and term is not None \
                and hire.date() > term.date():
            add(record, "hire-after-termination",
                "error",
                "hire date %s is after termination "
                "date %s, so the employment reads "
                "backwards"
                % (hire.strftime("%Y-%m-%d"),
                   term.strftime("%Y-%m-%d")))
        if hire is not None \
                and hire.date() > as_of_date:
            add(record, "future-hire", "error",
                "hire date %s is after the audit "
                "date %s, so a future starter is "
                "already in the directory as staff"
                % (hire.strftime("%Y-%m-%d"),
                   as_of_date.strftime("%Y-%m-%d")))
        if record["is_active"] \
                and record["has_hire_date_column"] \
                and not record["hire_raw"]:
            add(record, "missing-hire-date", "warning",
                "active employee has no hire date, "
                "so tenure, probation, and anniversary "
                "reports skip this person")

        # Missing fields on current employees.
        # Terminated records are exempt: a leaver
        # with no work email or department is the
        # normal end state, not rot.
        if record["is_active"]:
            if record["has_department_column"] \
                    and not record["department"]:
                add(record, "missing-department",
                    "warning",
                    "active employee has no "
                    "department, so department "
                    "headcount and cost reports miss "
                    "this person")
            if record["has_job_title_column"] \
                    and not record["job_title"]:
                add(record, "missing-job-title",
                    "warning",
                    "active employee has no job "
                    "title, so the org chart and "
                    "title reports show a blank")
            if record["has_location_column"] \
                    and not record["location"]:
                add(record, "missing-location",
                    "warning",
                    "active employee has no "
                    "location, so site headcount "
                    "and office reports miss this "
                    "person")
            if record["has_work_email_column"] \
                    and not record["work_email"]:
                add(record, "missing-work-email",
                    "warning",
                    "active employee has no work "
                    "email, so provisioning and "
                    "company mail skip this person")

        # Work email shape and domain.
        email = record["work_email"]
        if email:
            if not is_valid_email(email):
                add(record, "invalid-work-email",
                    "error",
                    "work email %r is not a valid "
                    "email address, so provisioning "
                    "and company mail will bounce or "
                    "skip this employee" % email)
            elif majority_domain \
                    and record["is_active"] \
                    and email_domain(email) \
                    != majority_domain:
                add(record, "email-domain-differs",
                    "warning",
                    "work email domain %r differs "
                    "from the company majority "
                    "domain %r, which usually means "
                    "a personal mailbox or a "
                    "mistyped domain"
                    % (email_domain(email),
                       majority_domain))

        # Supervisor checks. Missing and unmatched
        # supervisors are judged on current
        # employees; a leaver pointing at a departed
        # manager is history, not rot.
        if has_supervisor_column:
            if id(record) in missing_supervisor_ids:
                add(record, "missing-supervisor",
                    "warning",
                    "active employee has no "
                    "supervisor, and another active "
                    "employee already reads as the "
                    "top of the org chart, so this "
                    "person floats outside it")
            elif record["is_active"] \
                    and record["supervisor_given"] \
                    and record["supervisor_record"] \
                    is None \
                    and not record["supervisor_ambiguous"]:
                shown = record["supervisor_number"] \
                    or record["supervisor"]
                add(record, "supervisor-not-found",
                    "error",
                    "supervisor %r matches no "
                    "employee in this export, so "
                    "the org chart has a dangling "
                    "reporting line" % shown)
            elif record["is_active"] \
                    and record["supervisor_ambiguous"]:
                add(record, "ambiguous-supervisor",
                    "warning",
                    "supervisor %r matches %d "
                    "employees with that name, so "
                    "the reporting line cannot be "
                    "resolved without an employee "
                    "number"
                    % (record["supervisor"],
                       len(record[
                           "supervisor_ambiguous"])))
        supervisor = record["supervisor_record"]
        if supervisor is record:
            add(record, "self-supervision", "error",
                "employee is their own supervisor, "
                "so approvals route back to the "
                "requester")
        elif supervisor is not None \
                and record["is_active"] \
                and (supervisor["is_terminated"]
                     or supervisor["past_termination"]):
            add(record, "terminated-supervisor",
                "error",
                "supervisor %s is terminated but "
                "this active employee still reports "
                "to them, so approvals and reviews "
                "route to a leaver"
                % supervisor["label"])

        # Whitespace in any value.
        whitespace_columns = []
        for index, raw in enumerate(record["values"]):
            if raw != raw.strip() and raw.strip():
                name = header[index] or \
                    "column %d" % (index + 1)
                whitespace_columns.append(name)
        if whitespace_columns:
            add(record, "whitespace-value", "warning",
                "value in %s has leading or trailing "
                "whitespace, so exact-match filters "
                "and lookups miss this employee"
                % ", ".join(repr(name)
                            for name in whitespace_columns))

    # Reporting line cycles, one finding per loop.
    for cycle in _find_cycles(records):
        chain = " -> ".join(
            record["label"] for record in cycle)
        first = cycle[0]
        findings.append(Finding(
            first["label"], "reporting-cycle", "error",
            "reporting line loops through %s and "
            "back to %s, so the org chart has no top "
            "for this branch"
            % (chain, first["label"]),
            line=first["line"]))

    # Whole-file spelling checks: status case
    # variants, and department, division, and
    # location near-duplicates.
    if records[0]["has_status_column"]:
        by_lower = defaultdict(set)
        for record in records:
            if record["status"]:
                by_lower[record["status"].lower()].add(
                    record["status"])
        for key in sorted(by_lower):
            variants = sorted(by_lower[key])
            if len(variants) > 1:
                add_base(
                    "status-case-variants", "warning",
                    "employment status holds %s, "
                    "values that differ only by case, "
                    "so grouped headcount splits one "
                    "status into several"
                    % " and ".join(
                        repr(v) for v in variants))
    for field, code, label in (
            ("department", "department-near-duplicates",
             "department"),
            ("division", "division-near-duplicates",
             "division"),
            ("location", "location-near-duplicates",
             "location")):
        if not records[0]["has_%s_column" % field]:
            continue
        values = sorted({
            record[field] for record in records
            if record[field]})
        for group in _near_duplicate_groups(values):
            add_base(
                code, "warning",
                "%s holds %s, spellings that read "
                "as one %s, so grouped reports split "
                "it into several"
                % (label, " and ".join(
                    repr(v) for v in group), label))
    return findings


def _near_duplicate_groups(values):
    """Group distinct values that are near-duplicates.

    Union-find over near_duplicate pairs, so a chain
    of spellings lands in one group and one finding.
    """
    parent = {value: value for value in values}

    def find(value):
        while parent[value] != value:
            parent[value] = parent[parent[value]]
            value = parent[value]
        return value

    for index, left in enumerate(values):
        for right in values[index + 1:]:
            if near_duplicate(left, right):
                parent[find(left)] = find(right)
    groups = defaultdict(list)
    for value in values:
        groups[find(value)].append(value)
    return [sorted(group) for group in groups.values()
            if len(group) > 1]


def risk_level(score):
    """Return the risk level for a per-employee score."""
    if score >= 20:
        return "HIGH"
    if score >= 6:
        return "MEDIUM"
    return "LOW"


def summarize(records, findings, as_of, opts=None):
    """Return the summary counts for records and findings."""
    if opts is None:
        opts = default_opts()
    errors = [item for item in findings
              if item.severity == "error"]
    warnings = [item for item in findings
                if item.severity == "warning"]
    by_line = defaultdict(lambda: [0, 0])
    for item in findings:
        if item.line is None:
            continue
        if item.severity == "error":
            by_line[item.line][0] += 1
        else:
            by_line[item.line][1] += 1

    per_record = []
    for record in records:
        record_errors, record_warnings = by_line[record["line"]]
        score = 10 * record_errors + 3 * record_warnings
        per_record.append({
            "record": record["label"],
            "employee_number": record["employee_number"],
            "errors": record_errors,
            "warnings": record_warnings,
            "score": score,
            "risk": risk_level(score),
        })
    per_record.sort(key=lambda entry: (-entry["score"],
                                       entry["record"]))

    header = records[0]["headers"] if records else []

    def count_code(code):
        return sum(1 for item in findings if item.code == code)

    skipped = (records[0].get("skipped_checks", [])
               if records else [])
    majority_domain = (records[0].get(
        "majority_email_domain", "") if records else "")
    denom = max(len(records), 1)
    health = max(
        0, 100 - (100 * len(errors)
                  + 20 * len(warnings)) // denom)
    by_code = Counter(item.code for item in findings)
    return {
        "records": len(records),
        "employees": len(records),
        "columns": len(header),
        "active_employees": sum(
            1 for record in records
            if record.get("is_active")),
        "terminated_employees": sum(
            1 for record in records
            if record.get("is_terminated")),
        "findings": len(findings),
        "errors": len(errors),
        "warnings": len(warnings),
        "health_score": health,
        "duplicate_employee_numbers": count_code(
            "duplicate-employee-number"),
        "duplicate_work_emails": count_code(
            "duplicate-work-email"),
        "blank_employee_numbers": count_code(
            "blank-employee-number"),
        "missing_supervisors": count_code(
            "missing-supervisor"),
        "supervisor_not_found": count_code(
            "supervisor-not-found"),
        "reporting_cycles": count_code("reporting-cycle"),
        "self_supervision": count_code("self-supervision"),
        "terminated_supervisors": count_code(
            "terminated-supervisor"),
        "invalid_work_emails": count_code(
            "invalid-work-email"),
        "majority_email_domain": majority_domain,
        "skipped_checks": skipped,
        "findings_by_code": dict(sorted(
            by_code.items(),
            key=lambda item: (-item[1], item[0]))),
        "per_record": per_record,
    }


def render_text(summary, findings, opts, as_of):
    """Render the text report."""
    lines = []
    lines.append("bamboohr-employee-doctor %s" % VERSION)
    lines.append("Employees: %d  Columns: %d"
                 % (summary["employees"],
                    summary["columns"]))
    lines.append("Audit date: %s"
                 % as_of.strftime("%Y-%m-%d %H:%M"))
    lines.append("Health score: %d/100"
                 % summary["health_score"])
    lines.append(
        "Errors: %d  Warnings: %d  Active: %d  "
        "Terminated: %d"
        % (summary["errors"], summary["warnings"],
           summary["active_employees"],
           summary["terminated_employees"]))
    lines.append(
        "Duplicate employee numbers: %d  Duplicate "
        "work emails: %d  Blank employee numbers: %d"
        % (summary["duplicate_employee_numbers"],
           summary["duplicate_work_emails"],
           summary["blank_employee_numbers"]))
    lines.append(
        "Missing supervisors: %d  Supervisor not "
        "found: %d  Reporting cycles: %d"
        % (summary["missing_supervisors"],
           summary["supervisor_not_found"],
           summary["reporting_cycles"]))
    lines.append(
        "Self-supervision: %d  Terminated "
        "supervisors: %d  Invalid work emails: %d"
        % (summary["self_supervision"],
           summary["terminated_supervisors"],
           summary["invalid_work_emails"]))
    lines.append("Majority email domain: %s"
                 % (summary["majority_email_domain"]
                    or "none"))
    if summary["skipped_checks"]:
        lines.append("Skipped checks (no matching column): %s"
                     % "; ".join(summary["skipped_checks"]))
    lines.append("")
    lines.append(
        "Per-employee health table (riskiest first):")
    lines.append("%-32s %-10s %6s %8s %5s %-6s"
                 % ("employee", "number", "errors",
                    "warnings", "score", "risk"))
    for entry in summary["per_record"]:
        lines.append("%-32s %-10s %6d %8d %5d %-6s"
                     % (entry["record"][:32],
                        entry["employee_number"][:10],
                        entry["errors"], entry["warnings"],
                        entry["score"], entry["risk"]))
    if findings:
        lines.append("")
        lines.append("Findings by code:")
        for code, count in \
                summary["findings_by_code"].items():
            lines.append("  %s x%d" % (code, count))
        lines.append("")
        lines.append("Findings:")
        grouped = defaultdict(list)
        for item in findings:
            grouped[(item.severity, item.code)].append(item)
        for (severity, code), group in sorted(
                grouped.items(),
                key=lambda kv: (
                    0 if kv[0][0] == "error" else 1,
                    -len(kv[1]), kv[0][1])):
            lines.append("[%s] %s x%d"
                         % (severity.upper(), code,
                            len(group)))
            if opts["verbose"]:
                shown = group
            else:
                shown = group[:opts["max_examples"]]
            for item in shown:
                lines.append("  %s: %s"
                             % (item.record, item.message))
            if len(group) > len(shown):
                lines.append(
                    "  ... and %d more (use --verbose)"
                    % (len(group) - len(shown)))
    else:
        lines.append("")
        lines.append("No findings. This export is clean.")
    return "\n".join(lines) + "\n"


def render_json(summary, findings, as_of):
    """Render the JSON report."""
    report = {
        "tool": "bamboohr-employee-doctor",
        "version": VERSION,
        "as_of": as_of.strftime("%Y-%m-%dT%H:%M:%S"),
        "summary": summary,
        "findings": [item.as_dict() for item in findings],
    }
    return json.dumps(report, indent=2) + "\n"


def render_csv(findings):
    """Render findings as CSV, one finding per row."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["record", "code", "severity", "message"])
    for item in findings:
        writer.writerow([item.record, item.code,
                         item.severity, item.message])
    return buffer.getvalue()


def cleanup_rows(records, findings):
    """Build HR fix list rows from findings.

    One row per finding, errors first, with the
    employee number where the finding belongs to an
    employee and a suggested action per check code.
    """
    by_line = {record["line"]: record for record in records}
    ordered = sorted(
        findings,
        key=lambda item: (
            0 if item.severity == "error" else 1,
            item.code, item.record))
    rows = []
    for item in ordered:
        record = by_line.get(item.line)
        rows.append({
            "employee_number": (
                record["employee_number"] if record
                else ""),
            "employee": item.record,
            "code": item.code,
            "severity": item.severity,
            "finding": item.message,
            "suggested_action": CLEANUP_ACTIONS.get(
                item.code, "Review and correct in "
                "BambooHR"),
        })
    return rows


def render_cleanup(records, findings):
    """Render the HR fix list as CSV text."""
    buffer = io.StringIO()
    writer = csv.writer(buffer, lineterminator="\n")
    writer.writerow(["employee_number", "employee", "code",
                     "severity", "finding",
                     "suggested_action"])
    for row in cleanup_rows(records, findings):
        writer.writerow([row["employee_number"],
                         row["employee"], row["code"],
                         row["severity"], row["finding"],
                         row["suggested_action"]])
    return buffer.getvalue()


def parse_as_of(text):
    """Parse an --as-of date into an aware datetime, or None."""
    if text is None:
        return datetime.now(timezone.utc)
    return parse_timestamp(text)


def text_encoding(name):
    """Accept the name of a text encoding Python knows."""
    try:
        "".encode(name)
    except (LookupError, ValueError):
        raise argparse.ArgumentTypeError(
            "unknown encoding %r" % name)
    return name


def build_parser():
    """Build the command line parser."""
    parser = argparse.ArgumentParser(
        prog="bamboohr-employee-doctor",
        description="Audit a BambooHR employee "
                    "directory or custom report CSV "
                    "export for duplicate employee "
                    "numbers and work emails, "
                    "terminated employees still "
                    "marked active, dangling and "
                    "cyclic reporting lines, and "
                    "missing department, title, "
                    "location, or work email.")
    parser.add_argument("csv_file",
                        help="BambooHR employee CSV to "
                        "audit, or - to read from stdin")
    parser.add_argument(
        "--encoding", type=text_encoding,
        default="utf-8-sig", metavar="NAME",
        help="text encoding of the CSV, for example "
        "latin-1 or windows-1252 (default: UTF-8, "
        "with or without a byte order mark)")
    parser.add_argument(
        "--as-of", default=None,
        help="date to judge hire and termination "
        "dates against, for example 2026-12-28 "
        "(default: now)")
    parser.add_argument(
        "--format", choices=["text", "json", "csv"],
        default=None,
        help="report format; csv is one finding per "
        "row (default: text)")
    parser.add_argument("--json", action="store_true",
                        help="emit JSON instead of text")
    parser.add_argument("--check", action="store_true",
                        help="exit 1 if any error is found")
    parser.add_argument(
        "--strict", action="store_true",
        help="also exit 1 on warnings")
    parser.add_argument(
        "--fail-on", choices=["error", "warning",
                              "never"],
        default="error",
        help="severity that makes the run exit 1 "
        "(default: error; never is report only)")
    parser.add_argument(
        "--cleanup-out", default=None,
        help="write an HR fix list CSV, one finding "
        "per row with a suggested action")
    parser.add_argument(
        "--verbose", action="store_true",
        help="show every finding, not just examples")
    parser.add_argument(
        "--max-examples", type=int,
        default=DEFAULT_MAX_EXAMPLES,
        help="findings shown per code in the text "
        "report (default: 5)")
    parser.add_argument("--out", default=None,
                        help="write the report to a file")
    parser.add_argument("--version", action="version",
                        version="bamboohr-employee-doctor "
                        + VERSION)
    return parser


def main(argv=None):
    """Run the CLI and return the exit code."""
    args = build_parser().parse_args(argv)
    if args.max_examples < 0:
        print("error: --max-examples must be at least 0",
              file=sys.stderr)
        return 2
    as_of = parse_as_of(args.as_of)
    if as_of is None:
        print("error: --as-of %r is not a readable date"
              % args.as_of, file=sys.stderr)
        return 2
    opts = default_opts()
    opts.update({
        "max_examples": args.max_examples,
        "verbose": args.verbose,
    })
    try:
        records, findings = parse_csv(args.csv_file, as_of,
                                      opts,
                                      args.encoding)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    findings.extend(audit(records, as_of, opts))
    summary = summarize(records, findings, as_of, opts)
    if args.cleanup_out is not None:
        try:
            with open(args.cleanup_out, "w", newline="",
                      encoding="utf-8") as handle:
                handle.write(render_cleanup(records,
                                            findings))
        except OSError as exc:
            print("error: cannot write %s: %s"
                  % (args.cleanup_out, exc),
                  file=sys.stderr)
            return 2
    report_format = args.format or "text"
    if args.json:
        report_format = "json"
    if report_format == "json":
        report = render_json(summary, findings, as_of)
    elif report_format == "csv":
        report = render_csv(findings)
    else:
        report = render_text(summary, findings, opts,
                             as_of)
    if args.out is not None:
        try:
            with open(args.out, "w",
                      encoding="utf-8") as handle:
                handle.write(report)
        except OSError as exc:
            print("error: cannot write %s: %s"
                  % (args.out, exc), file=sys.stderr)
            return 2
    else:
        sys.stdout.write(report)
    fail_on = args.fail_on
    if args.strict:
        fail_on = "warning"
    elif args.check:
        fail_on = "error"
    if fail_on == "never":
        return 0
    if summary["errors"]:
        return 1
    if fail_on == "warning" and summary["warnings"]:
        return 1
    return 0


def main_entry():
    """Console script entry point."""
    sys.exit(main())


if __name__ == "__main__":
    main_entry()
