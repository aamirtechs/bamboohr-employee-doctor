"""Tests for bamboohr_employee_doctor."""

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stderr, redirect_stdout
from datetime import datetime, timezone
from unittest import mock

sys.path.insert(0, os.path.join(os.path.dirname(__file__), ".."))

import bamboohr_employee_doctor as doctor

AS_OF = datetime(2026, 12, 28, tzinfo=timezone.utc)
EXAMPLES = os.path.join(os.path.dirname(__file__), "..", "examples")

HEADER = ["Employee #", "First Name", "Last Name",
          "Work Email", "Department", "Division",
          "Location", "Job Title", "Supervisor",
          "Hire Date", "Termination Date",
          "Employment Status", "Active"]


def audit_text(text, **opt_overrides):
    opts = doctor.default_opts()
    opts.update(opt_overrides)
    records, findings = doctor.parse_csv_text(text, AS_OF, opts)
    findings.extend(doctor.audit(records, AS_OF, opts))
    return records, findings


def audit_rows(header, rows, **opt_overrides):
    lines = [",".join(header)]
    for row in rows:
        cells = []
        for value in row:
            value = str(value)
            if "," in value or '"' in value:
                value = '"%s"' % value.replace('"', '""')
            cells.append(value)
        lines.append(",".join(cells))
    return audit_text("\n".join(lines) + "\n", **opt_overrides)


def emp(number="1001", first="Mira", last="Sample",
        email="mira.sample@example.com",
        department="People", division="Operations",
        location="Austin", title="Chief Executive",
        supervisor="", hire="2018-01-08", term="",
        status="Active", active="Yes"):
    return [number, first, last, email, department,
            division, location, title, supervisor,
            hire, term, status, active]


def second(**overrides):
    values = dict(number="1002", first="Jonas",
                   last="Demo",
                   email="jonas.demo@example.com",
                   department="Engineering",
                   division="Product", title="Engineer",
                   supervisor="Mira Sample",
                   hire="2019-03-04")
    values.update(overrides)
    return emp(**values)


def codes(findings):
    return [item.code for item in findings]


def run_cli(argv):
    out = io.StringIO()
    err = io.StringIO()
    with redirect_stdout(out), redirect_stderr(err):
        code = doctor.main(argv)
    return code, out.getvalue(), err.getvalue()


def write_temp(text):
    handle = tempfile.NamedTemporaryFile(
        "w", suffix=".csv", delete=False, encoding="utf-8")
    handle.write(text)
    handle.close()
    return handle.name


class TestParsingHelpers(unittest.TestCase):
    def test_parse_timestamp_iso_z(self):
        parsed = doctor.parse_timestamp("2026-12-12T09:30:00Z")
        self.assertEqual(parsed.hour, 9)
        self.assertEqual(parsed.tzinfo, timezone.utc)

    def test_parse_timestamp_iso_offset(self):
        parsed = doctor.parse_timestamp(
            "2026-12-12T09:30:00+02:00")
        self.assertEqual(
            parsed.utcoffset().total_seconds(), 7200)

    def test_parse_timestamp_plain_date(self):
        parsed = doctor.parse_timestamp("2026-12-28")
        self.assertEqual((parsed.year, parsed.month,
                          parsed.day), (2026, 12, 28))

    def test_parse_timestamp_month_name(self):
        parsed = doctor.parse_timestamp("December 28, 2026")
        self.assertEqual((parsed.month, parsed.day), (12, 28))

    def test_parse_timestamp_day_month_name(self):
        parsed = doctor.parse_timestamp("28 Dec 2026")
        self.assertEqual((parsed.month, parsed.day), (12, 28))

    def test_parse_timestamp_slash_day_first(self):
        parsed = doctor.parse_timestamp("28/12/2026")
        self.assertEqual((parsed.month, parsed.day), (12, 28))

    def test_parse_timestamp_invalid(self):
        self.assertIsNone(doctor.parse_timestamp("next Friday"))

    def test_parse_timestamp_bad_month(self):
        self.assertIsNone(doctor.parse_timestamp("2026-13-45"))

    def test_parse_timestamp_blank(self):
        self.assertIsNone(doctor.parse_timestamp("  "))

    def test_parse_timestamp_none(self):
        self.assertIsNone(doctor.parse_timestamp(None))

    def test_normalize_header_number_sign(self):
        self.assertEqual(
            doctor.normalize_header("Employee #"),
            "employee number")

    def test_normalize_header_folds(self):
        self.assertEqual(
            doctor.normalize_header("WORK_EMAIL"),
            "work email")
        self.assertEqual(
            doctor.normalize_header("Reports-To"),
            "reports to")

    def test_normalize_header_bom(self):
        self.assertEqual(
            doctor.normalize_header("\ufeffEmployee #"),
            "employee number")

    def test_normalize_value_folds_punctuation(self):
        self.assertEqual(doctor.normalize_value("New York!"),
                         doctor.normalize_value("new-york"))

    def test_normalize_value_none(self):
        self.assertEqual(doctor.normalize_value(None), "")

    def test_classify_status_active(self):
        self.assertEqual(doctor.classify_status("Active"),
                         "active")

    def test_classify_status_inactive_is_terminated(self):
        self.assertEqual(doctor.classify_status("Inactive"),
                         "terminated")

    def test_classify_status_terminated(self):
        self.assertEqual(
            doctor.classify_status("Terminated"),
            "terminated")

    def test_classify_status_on_leave_is_active(self):
        self.assertEqual(doctor.classify_status("On Leave"),
                         "active")

    def test_classify_status_former(self):
        self.assertEqual(
            doctor.classify_status("Former Employee"),
            "terminated")

    def test_classify_status_blank_is_missing(self):
        self.assertEqual(doctor.classify_status(" "),
                         "missing")

    def test_classify_status_unknown(self):
        self.assertEqual(doctor.classify_status("Contractor"),
                         "unknown")

    def test_parse_active_flag_yes_no(self):
        self.assertIs(doctor.parse_active_flag("Yes"), True)
        self.assertIs(doctor.parse_active_flag("No"), False)

    def test_parse_active_flag_true_false(self):
        self.assertIs(doctor.parse_active_flag("TRUE"), True)
        self.assertIs(doctor.parse_active_flag("false"), False)

    def test_parse_active_flag_unknown(self):
        self.assertIsNone(doctor.parse_active_flag("maybe"))

    def test_is_valid_email_good(self):
        self.assertTrue(
            doctor.is_valid_email("mira@example.com"))

    def test_is_valid_email_no_domain_dot(self):
        self.assertFalse(doctor.is_valid_email("mira@example"))

    def test_is_valid_email_no_at(self):
        self.assertFalse(doctor.is_valid_email("mira.example.com"))

    def test_is_valid_email_space(self):
        self.assertFalse(
            doctor.is_valid_email("mira sample@example.com"))

    def test_email_domain(self):
        self.assertEqual(
            doctor.email_domain("Mira@Example.COM"),
            "example.com")

    def test_email_domain_no_at(self):
        self.assertEqual(doctor.email_domain("mira"), "")

    def test_name_keys_plain(self):
        self.assertIn("mira sample",
                      doctor.name_keys("Mira Sample"))

    def test_name_keys_last_first(self):
        self.assertIn("mira sample",
                      doctor.name_keys("Sample, Mira"))

    def test_name_keys_middle_initial_dropped(self):
        self.assertIn("mira sample",
                      doctor.name_keys("Mira J. Sample"))

    def test_name_keys_blank(self):
        self.assertEqual(doctor.name_keys(""), set())

    def test_levenshtein_same(self):
        self.assertEqual(
            doctor.levenshtein("austin", "austin"), 0)

    def test_levenshtein_one_edit(self):
        self.assertEqual(
            doctor.levenshtein("austin", "austn"), 1)

    def test_levenshtein_empty(self):
        self.assertEqual(doctor.levenshtein("", "abc"), 3)

    def test_near_duplicate_case(self):
        self.assertTrue(
            doctor.near_duplicate("Engineering",
                                  "engineering"))

    def test_near_duplicate_punctuation(self):
        self.assertTrue(
            doctor.near_duplicate("New York", "New-York"))

    def test_near_duplicate_one_letter(self):
        self.assertTrue(
            doctor.near_duplicate("Engineering",
                                  "Enginering"))

    def test_near_duplicate_distinct_departments(self):
        self.assertFalse(
            doctor.near_duplicate("Engineering", "Sales"))

    def test_near_duplicate_short_values(self):
        self.assertFalse(doctor.near_duplicate("HR", "IT"))

    def test_near_duplicate_same_value(self):
        self.assertFalse(
            doctor.near_duplicate("Austin", "Austin"))

    def test_supervisor_is_missing_blank(self):
        self.assertTrue(doctor.supervisor_is_missing(""))

    def test_supervisor_is_missing_none_word(self):
        self.assertTrue(doctor.supervisor_is_missing("None"))

    def test_supervisor_is_missing_name(self):
        self.assertFalse(
            doctor.supervisor_is_missing("Mira Sample"))

    def test_risk_level_bands(self):
        self.assertEqual(doctor.risk_level(20), "HIGH")
        self.assertEqual(doctor.risk_level(6), "MEDIUM")
        self.assertEqual(doctor.risk_level(5), "LOW")


class TestParsing(unittest.TestCase):
    def test_alias_headers(self):
        header = ["Employee Number", "Employee Name",
                  "Email", "Dept", "Office", "Title",
                  "Reports To", "Start Date", "End Date",
                  "Status"]
        records, findings = audit_rows(header, [
            ["1", "Mira Sample", "mira@example.com",
             "People", "Austin", "Chief Executive", "",
             "2018-01-08", "", "Active"]])
        self.assertEqual(records[0]["employee_number"], "1")
        self.assertEqual(records[0]["name"], "Mira Sample")
        self.assertEqual(records[0]["department"], "People")
        self.assertEqual(codes(findings), [])

    def test_first_last_name_joined(self):
        records, _ = audit_rows(HEADER, [emp()])
        self.assertEqual(records[0]["name"], "Mira Sample")

    def test_label_falls_back_to_number(self):
        records, _ = audit_rows(
            HEADER, [emp(first="", last="")])
        self.assertEqual(records[0]["label"], "1001")

    def test_malformed_row_reported_and_skipped(self):
        text = ",".join(HEADER) + "\nonly,three,fields\n"
        records, findings = audit_text(text)
        self.assertEqual(records, [])
        self.assertEqual(codes(findings), ["malformed-row"])

    def test_empty_file_rejected(self):
        with self.assertRaises(ValueError):
            doctor.parse_csv_text("", AS_OF)

    def test_blank_header_rejected(self):
        with self.assertRaises(ValueError):
            doctor.parse_csv_text(",,\n1,2,3\n", AS_OF)

    def test_duplicate_column_name_error(self):
        header = HEADER + ["Department"]
        records, findings = audit_rows(
            header, [emp() + ["People"]])
        self.assertIn("duplicate-column-name",
                      codes(findings))

    def test_blank_column_name_warning(self):
        header = HEADER + [""]
        records, findings = audit_rows(
            header, [emp() + ["x"]])
        self.assertIn("blank-column-name", codes(findings))

    def test_skipped_checks_named(self):
        records, findings = audit_rows(
            ["Employee Name"], [["Mira Sample"]])
        skipped = records[0]["skipped_checks"]
        self.assertTrue(any("Employee Number" in note
                            for note in skipped))
        self.assertTrue(any("Supervisor" in note
                            for note in skipped))

    def test_no_skipped_checks_full_header(self):
        records, _ = audit_rows(HEADER, [emp()])
        self.assertEqual(records[0]["skipped_checks"], [])

    def test_bom_header(self):
        text = "\ufeff" + ",".join(HEADER) + "\n" + \
            ",".join(emp()) + "\n"
        records, findings = audit_text(text)
        self.assertEqual(records[0]["employee_number"],
                         "1001")
        self.assertEqual(codes(findings), [])


class TestIdentityChecks(unittest.TestCase):
    def test_clean_pair_no_findings(self):
        _, findings = audit_rows(HEADER, [emp(), second()])
        self.assertEqual(codes(findings), [])

    def test_duplicate_employee_number(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(number="1001")])
        self.assertEqual(codes(findings),
                         ["duplicate-employee-number"])

    def test_duplicate_employee_number_case(self):
        _, findings = audit_rows(
            HEADER, [emp(number="E100"),
                     second(number="e100")])
        self.assertIn("duplicate-employee-number",
                      codes(findings))

    def test_blank_employee_number(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(number="")])
        self.assertEqual(codes(findings),
                         ["blank-employee-number"])

    def test_duplicate_work_email(self):
        _, findings = audit_rows(
            HEADER,
            [emp(), second(email="mira.sample@example.com")])
        self.assertEqual(codes(findings),
                         ["duplicate-work-email"])

    def test_duplicate_work_email_case(self):
        _, findings = audit_rows(
            HEADER,
            [emp(), second(email="MIRA.SAMPLE@example.com")])
        self.assertIn("duplicate-work-email", codes(findings))

    def test_blank_name(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(first="", last="")])
        self.assertIn("blank-name", codes(findings))

    def test_partial_name(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(last="")])
        self.assertIn("partial-name", codes(findings))

    def test_duplicate_full_row(self):
        _, findings = audit_rows(HEADER, [emp(), emp()])
        self.assertIn("duplicate-row", codes(findings))

    def test_whitespace_value(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(department=" Engineering")])
        self.assertIn("whitespace-value", codes(findings))


class TestStatusAndDates(unittest.TestCase):
    def test_terminated_still_active(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(status="Terminated", active="Yes",
                   term="2026-08-31")])
        self.assertEqual(codes(findings),
                         ["terminated-still-active"])

    def test_active_past_termination(self):
        _, findings = audit_rows(HEADER, [
            emp(), second(term="2026-10-15")])
        self.assertEqual(codes(findings),
                         ["active-past-termination"])

    def test_termination_today_is_last_day(self):
        _, findings = audit_rows(HEADER, [
            emp(), second(term="2026-12-28")])
        self.assertEqual(codes(findings), [])

    def test_future_termination_terminated(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(status="Terminated", active="No",
                   term="2027-03-31")])
        self.assertEqual(
            codes(findings),
            ["future-termination-terminated"])

    def test_active_future_termination_warning(self):
        _, findings = audit_rows(HEADER, [
            emp(), second(term="2027-01-29")])
        self.assertEqual(codes(findings),
                         ["active-future-termination"])
        self.assertEqual(findings[0].severity, "warning")

    def test_terminated_missing_termination_date(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(status="Terminated", active="No")])
        self.assertEqual(
            codes(findings),
            ["terminated-missing-termination-date"])

    def test_missing_status(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(status="")])
        self.assertIn("missing-status", codes(findings))

    def test_unknown_status(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(status="Contractor")])
        self.assertIn("unknown-status", codes(findings))

    def test_active_flag_mismatch(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(active="No")])
        self.assertEqual(codes(findings),
                         ["active-flag-mismatch"])

    def test_hire_after_termination(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(hire="2025-06-02", term="2025-05-01",
                   status="Terminated", active="No")])
        self.assertEqual(codes(findings),
                         ["hire-after-termination"])

    def test_hire_same_day_as_termination_ok(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(hire="2025-05-01", term="2025-05-01",
                   status="Terminated", active="No")])
        self.assertEqual(codes(findings), [])

    def test_future_hire(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(hire="2027-02-01")])
        self.assertEqual(codes(findings), ["future-hire"])

    def test_hire_today_ok(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(hire="2026-12-28")])
        self.assertEqual(codes(findings), [])

    def test_missing_hire_date_active(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(hire="")])
        self.assertEqual(codes(findings),
                         ["missing-hire-date"])

    def test_missing_hire_date_terminated_exempt(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(hire="", term="2026-08-31",
                   status="Terminated", active="No")])
        self.assertEqual(codes(findings), [])

    def test_invalid_hire_date(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(hire="not-a-date")])
        self.assertEqual(codes(findings), ["invalid-date"])

    def test_invalid_termination_date(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(term="soon")])
        self.assertEqual(codes(findings), ["invalid-date"])

    def test_status_case_variants(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(status="active")])
        self.assertEqual(codes(findings),
                         ["status-case-variants"])

    def test_status_consistent_case_no_warning(self):
        _, findings = audit_rows(HEADER, [emp(), second()])
        self.assertNotIn("status-case-variants",
                         codes(findings))


class TestMissingFieldsAndEmail(unittest.TestCase):
    def test_missing_department(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(department="")])
        self.assertEqual(codes(findings),
                         ["missing-department"])

    def test_missing_job_title(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(title="")])
        self.assertEqual(codes(findings),
                         ["missing-job-title"])

    def test_missing_location(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(location="")])
        self.assertEqual(codes(findings),
                         ["missing-location"])

    def test_missing_work_email(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(email="")])
        self.assertEqual(codes(findings),
                         ["missing-work-email"])

    def test_missing_fields_terminated_exempt(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(department="", title="", location="",
                   email="", term="2026-08-31",
                   status="Terminated", active="No")])
        self.assertEqual(codes(findings), [])

    def test_invalid_work_email(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(email="jonas.demo@")])
        self.assertEqual(codes(findings),
                         ["invalid-work-email"])

    def test_email_domain_differs(self):
        rows = [emp(), second(),
                second(number="1003", first="Priya",
                       last="Example",
                       email="priya.example@example.com"),
                second(number="1004", first="Tomas",
                       last="Fictional",
                       email="tomas.fictional@example.org")]
        _, findings = audit_rows(HEADER, rows)
        self.assertEqual(codes(findings),
                         ["email-domain-differs"])

    def test_no_majority_no_domain_warning(self):
        rows = [emp(),
                second(email="jonas.demo@example.org"),
                second(number="1003", first="Priya",
                       last="Example",
                       email="priya.example@example.net")]
        _, findings = audit_rows(HEADER, rows)
        self.assertNotIn("email-domain-differs",
                         codes(findings))

    def test_domain_warning_terminated_exempt(self):
        rows = [emp(), second(),
                second(number="1003", first="Priya",
                       last="Example",
                       email="priya.example@example.com"),
                second(number="1004", first="Tomas",
                       last="Fictional",
                       email="tomas.fictional@example.org",
                       term="2026-08-31",
                       status="Terminated", active="No")]
        _, findings = audit_rows(HEADER, rows)
        self.assertEqual(codes(findings), [])

    def test_majority_domain_in_summary(self):
        records, findings = audit_rows(HEADER, [
            emp(), second(),
            second(number="1003", first="Priya",
                   last="Example",
                   email="priya.example@example.com")])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["majority_email_domain"],
                         "example.com")


class TestSupervisorChecks(unittest.TestCase):
    def test_top_of_org_not_flagged(self):
        _, findings = audit_rows(HEADER, [emp(), second()])
        self.assertNotIn("missing-supervisor",
                         codes(findings))

    def test_second_missing_supervisor_warned(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(supervisor="")])
        self.assertEqual(codes(findings),
                         ["missing-supervisor"])

    def test_missing_supervisor_terminated_exempt(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(supervisor="", term="2026-08-31",
                   status="Terminated", active="No")])
        self.assertEqual(codes(findings), [])

    def test_supervisor_not_found(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(supervisor="Ghost Manager")])
        self.assertEqual(codes(findings),
                         ["supervisor-not-found"])

    def test_supervisor_not_found_terminated_exempt(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(supervisor="Ghost Manager",
                   term="2026-08-31", status="Terminated",
                   active="No")])
        self.assertEqual(codes(findings), [])

    def test_supervisor_last_first_matches(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(supervisor="Sample, Mira")])
        self.assertEqual(codes(findings), [])

    def test_supervisor_by_employee_number_value(self):
        _, findings = audit_rows(
            HEADER, [emp(), second(supervisor="1001")])
        self.assertEqual(codes(findings), [])

    def test_supervisor_by_email_value(self):
        _, findings = audit_rows(HEADER, [
            emp(),
            second(supervisor="mira.sample@example.com")])
        self.assertEqual(codes(findings), [])

    def test_supervisor_number_column(self):
        header = HEADER + ["Supervisor Employee Number"]
        rows = [emp() + [""], second(supervisor="") + ["1001"]]
        _, findings = audit_rows(header, rows)
        self.assertEqual(codes(findings), [])

    def test_supervisor_number_column_not_found(self):
        header = HEADER + ["Supervisor Employee Number"]
        rows = [emp() + [""], second(supervisor="") + ["9999"]]
        _, findings = audit_rows(header, rows)
        self.assertEqual(codes(findings),
                         ["supervisor-not-found"])

    def test_ambiguous_supervisor(self):
        rows = [emp(),
                second(number="1003", first="Mira",
                       last="Sample",
                       email="mira.two@example.com"),
                second(supervisor="Mira Sample")]
        _, findings = audit_rows(HEADER, rows)
        self.assertIn("ambiguous-supervisor", codes(findings))

    def test_self_supervision(self):
        _, findings = audit_rows(
            HEADER, [emp(supervisor="Mira Sample"), second()])
        self.assertEqual(codes(findings),
                         ["self-supervision"])

    def test_self_supervision_not_also_cycle(self):
        _, findings = audit_rows(
            HEADER, [emp(supervisor="Mira Sample"), second()])
        self.assertNotIn("reporting-cycle", codes(findings))

    def test_reporting_cycle_three(self):
        rows = [
            emp(supervisor="Erik Fictional"),
            second(supervisor="Mira Sample"),
            second(number="1003", first="Erik",
                   last="Fictional",
                   email="erik.fictional@example.com",
                   supervisor="Jonas Demo"),
        ]
        _, findings = audit_rows(HEADER, rows)
        self.assertEqual(codes(findings), ["reporting-cycle"])

    def test_reporting_cycle_two(self):
        rows = [emp(supervisor="Jonas Demo"),
                second(supervisor="Mira Sample")]
        _, findings = audit_rows(HEADER, rows)
        self.assertEqual(codes(findings), ["reporting-cycle"])

    def test_no_cycle_normal_chain(self):
        rows = [emp(), second(),
                second(number="1003", first="Priya",
                       last="Example",
                       email="priya.example@example.com",
                       supervisor="Jonas Demo")]
        _, findings = audit_rows(HEADER, rows)
        self.assertEqual(codes(findings), [])

    def test_terminated_supervisor(self):
        rows = [
            emp(status="Terminated", active="No",
                term="2026-08-31"),
            second(),
        ]
        _, findings = audit_rows(HEADER, rows)
        self.assertIn("terminated-supervisor", codes(findings))

    def test_terminated_supervisor_terminated_report_ok(self):
        rows = [
            emp(status="Terminated", active="No",
                term="2026-08-31"),
            second(status="Terminated", active="No",
                   term="2026-09-30"),
        ]
        _, findings = audit_rows(HEADER, rows)
        self.assertNotIn("terminated-supervisor",
                         codes(findings))

    def test_past_termination_supervisor_flagged(self):
        rows = [emp(term="2026-08-31"), second()]
        _, findings = audit_rows(HEADER, rows)
        self.assertIn("terminated-supervisor", codes(findings))


class TestSpellingChecks(unittest.TestCase):
    def test_department_near_duplicates(self):
        _, findings = audit_rows(HEADER, [
            emp(department="Engineering"), second(
                department="Enginering")])
        self.assertEqual(
            codes(findings),
            ["department-near-duplicates"])

    def test_location_near_duplicates(self):
        _, findings = audit_rows(HEADER, [
            emp(), second(location="Austn")])
        self.assertEqual(codes(findings),
                         ["location-near-duplicates"])

    def test_division_near_duplicates(self):
        _, findings = audit_rows(HEADER, [
            emp(division="Operations"),
            second(division="Operation")])
        self.assertEqual(codes(findings),
                         ["division-near-duplicates"])

    def test_department_case_variants(self):
        _, findings = audit_rows(HEADER, [
            emp(department="Engineering"),
            second(department="engineering")])
        self.assertIn("department-near-duplicates",
                      codes(findings))

    def test_distinct_departments_no_warning(self):
        _, findings = audit_rows(HEADER, [emp(), second()])
        self.assertNotIn("department-near-duplicates",
                         codes(findings))

    def test_near_duplicate_groups_chain(self):
        groups = doctor._near_duplicate_groups(
            ["Austin", "Austn", "Austnn", "Denver"])
        self.assertEqual(len(groups), 1)
        self.assertEqual(len(groups[0]), 3)


class TestSummaryAndRender(unittest.TestCase):
    def test_health_score_clean(self):
        records, findings = audit_rows(HEADER, [emp()])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["health_score"], 100)

    def test_health_score_formula(self):
        records, findings = audit_rows(
            HEADER, [emp(), second(number="")])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["errors"], 1)
        self.assertEqual(summary["health_score"], 50)

    def test_health_score_floored_at_zero(self):
        rows = [emp(number="")]
        records, findings = audit_rows(HEADER, rows)
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["health_score"], 0)

    def test_summary_counts(self):
        records, findings = audit_rows(HEADER, [
            emp(),
            second(status="Terminated", active="No",
                   term="2026-08-31")])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["employees"], 2)
        self.assertEqual(summary["active_employees"], 1)
        self.assertEqual(summary["terminated_employees"], 1)

    def test_per_record_riskiest_first(self):
        records, findings = audit_rows(
            HEADER, [emp(), second(number="")])
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(summary["per_record"][0]["record"],
                         "Jonas Demo")
        self.assertEqual(summary["per_record"][0]["score"], 10)

    def test_render_text_header(self):
        records, findings = audit_rows(HEADER, [emp()])
        summary = doctor.summarize(records, findings, AS_OF)
        text = doctor.render_text(
            summary, findings, doctor.default_opts(), AS_OF)
        self.assertIn("bamboohr-employee-doctor 1.0.0", text)
        self.assertIn("Health score: 100/100", text)
        self.assertIn("No findings", text)

    def test_render_text_skipped_note(self):
        records, findings = audit_rows(
            ["Employee Name"], [["Mira Sample"]])
        summary = doctor.summarize(records, findings, AS_OF)
        text = doctor.render_text(
            summary, findings, doctor.default_opts(), AS_OF)
        self.assertIn("Skipped checks", text)

    def test_render_json_shape(self):
        records, findings = audit_rows(
            HEADER, [emp(), second(number="")])
        summary = doctor.summarize(records, findings, AS_OF)
        report = json.loads(
            doctor.render_json(summary, findings, AS_OF))
        self.assertEqual(report["tool"],
                         "bamboohr-employee-doctor")
        self.assertEqual(report["summary"]["errors"], 1)
        self.assertEqual(report["findings"][0]["code"],
                         "blank-employee-number")

    def test_render_csv_rows(self):
        records, findings = audit_rows(
            HEADER, [emp(), second(number="")])
        text = doctor.render_csv(findings)
        lines = text.strip().split("\n")
        self.assertEqual(lines[0],
                         "record,code,severity,message")
        self.assertEqual(len(lines), 2)

    def test_cleanup_rows_actions(self):
        records, findings = audit_rows(
            HEADER, [emp(), second(number="")])
        rows = doctor.cleanup_rows(records, findings)
        self.assertEqual(rows[0]["employee"], "Jonas Demo")
        self.assertEqual(rows[0]["employee_number"], "")
        self.assertIn("Assign an employee number",
                      rows[0]["suggested_action"])

    def test_cleanup_errors_first(self):
        records, findings = audit_rows(HEADER, [
            emp(), second(number="", department="")])
        rows = doctor.cleanup_rows(records, findings)
        self.assertEqual(rows[0]["severity"], "error")
        self.assertEqual(rows[1]["severity"], "warning")

    def test_render_cleanup_header(self):
        records, findings = audit_rows(HEADER, [emp()])
        text = doctor.render_cleanup(records, findings)
        self.assertTrue(text.startswith(
            "employee_number,employee,code,severity"))


class TestCli(unittest.TestCase):
    def test_clean_example_exit_0(self):
        code, out, _ = run_cli([
            os.path.join(EXAMPLES, "clean.csv"),
            "--as-of", "2026-12-28"])
        self.assertEqual(code, 0)
        self.assertIn("Health score: 100/100", out)

    def test_sample_example_exit_1(self):
        code, out, _ = run_cli([
            os.path.join(EXAMPLES, "sample.csv"),
            "--as-of", "2026-12-28"])
        self.assertEqual(code, 1)
        self.assertIn("reporting-cycle", out)

    def test_warnings_only_exit_0(self):
        code, out, _ = run_cli([
            os.path.join(EXAMPLES, "warnings-only.csv"),
            "--as-of", "2026-12-28"])
        self.assertEqual(code, 0)
        self.assertIn("Errors: 0", out)

    def test_warnings_only_strict_exit_1(self):
        code, _, _ = run_cli([
            os.path.join(EXAMPLES, "warnings-only.csv"),
            "--as-of", "2026-12-28", "--strict"])
        self.assertEqual(code, 1)

    def test_warnings_only_check_exit_0(self):
        code, _, _ = run_cli([
            os.path.join(EXAMPLES, "warnings-only.csv"),
            "--as-of", "2026-12-28", "--check"])
        self.assertEqual(code, 0)

    def test_fail_on_never_sample_exit_0(self):
        code, _, _ = run_cli([
            os.path.join(EXAMPLES, "sample.csv"),
            "--as-of", "2026-12-28",
            "--fail-on", "never"])
        self.assertEqual(code, 0)

    def test_fail_on_warning_warnings_exit_1(self):
        code, _, _ = run_cli([
            os.path.join(EXAMPLES, "warnings-only.csv"),
            "--as-of", "2026-12-28",
            "--fail-on", "warning"])
        self.assertEqual(code, 1)

    def test_json_flag(self):
        code, out, _ = run_cli([
            os.path.join(EXAMPLES, "clean.csv"),
            "--as-of", "2026-12-28", "--json"])
        self.assertEqual(code, 0)
        report = json.loads(out)
        self.assertEqual(report["summary"]["health_score"],
                         100)

    def test_format_csv(self):
        code, out, _ = run_cli([
            os.path.join(EXAMPLES, "sample.csv"),
            "--as-of", "2026-12-28", "--format", "csv"])
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith(
            "record,code,severity,message"))

    def test_missing_file_exit_2(self):
        code, _, err = run_cli(["/nonexistent/employees.csv"])
        self.assertEqual(code, 2)
        self.assertIn("error:", err)

    def test_bad_as_of_exit_2(self):
        code, _, err = run_cli([
            os.path.join(EXAMPLES, "clean.csv"),
            "--as-of", "not-a-date"])
        self.assertEqual(code, 2)
        self.assertIn("--as-of", err)

    def test_negative_max_examples_exit_2(self):
        code, _, _ = run_cli([
            os.path.join(EXAMPLES, "clean.csv"),
            "--max-examples", "-1"])
        self.assertEqual(code, 2)

    def test_cleanup_out_written(self):
        target = write_temp("")
        code, _, _ = run_cli([
            os.path.join(EXAMPLES, "sample.csv"),
            "--as-of", "2026-12-28",
            "--cleanup-out", target])
        self.assertEqual(code, 1)
        with open(target, encoding="utf-8") as handle:
            text = handle.read()
        self.assertIn("suggested_action", text)
        self.assertIn("reporting-cycle", text)
        os.unlink(target)

    def test_cleanup_out_bad_path_exit_2(self):
        code, _, err = run_cli([
            os.path.join(EXAMPLES, "clean.csv"),
            "--cleanup-out", "/nonexistent-dir/fixes.csv"])
        self.assertEqual(code, 2)
        self.assertIn("cannot write", err)

    def test_out_file_written(self):
        target = write_temp("")
        code, out, _ = run_cli([
            os.path.join(EXAMPLES, "clean.csv"),
            "--as-of", "2026-12-28", "--out", target])
        self.assertEqual(code, 0)
        self.assertEqual(out, "")
        with open(target, encoding="utf-8") as handle:
            self.assertIn("Health score: 100/100",
                          handle.read())
        os.unlink(target)

    def test_stdin_input(self):
        text = ",".join(HEADER) + "\n" + \
            ",".join(emp()) + "\n"
        old_stdin = sys.stdin
        sys.stdin = io.StringIO(text)
        try:
            code, out, _ = run_cli(
                ["-", "--as-of", "2026-12-28"])
        finally:
            sys.stdin = old_stdin
        self.assertEqual(code, 0)
        self.assertIn("Employees: 1", out)

    def test_version_flag(self):
        out = io.StringIO()
        with redirect_stdout(out):
            with self.assertRaises(SystemExit) as caught:
                doctor.main(["--version"])
        self.assertEqual(caught.exception.code, 0)
        self.assertIn("bamboohr-employee-doctor 1.0.0",
                      out.getvalue())

    def test_verbose_shows_all(self):
        rows = [emp()] + [
            second(number=str(2000 + index),
                   first="Person%d" % index,
                   email="person%d@example.com" % index,
                   department="")
            for index in range(7)]
        path = write_temp(
            "\n".join([",".join(HEADER)]
                      + [",".join(row) for row in rows])
            + "\n")
        code, out, _ = run_cli(
            [path, "--as-of", "2026-12-28"])
        self.assertIn("and 2 more", out)
        code, out, _ = run_cli(
            [path, "--as-of", "2026-12-28", "--verbose"])
        self.assertNotIn("and 2 more", out)
        os.unlink(path)


class TestEncoding(unittest.TestCase):
    TEXT = ("Employee #,Name,Work Email\n"
            "1,Zo\u00eb Mu\u00f1oz,not-an-email\n")

    def write(self, encoding):
        handle = tempfile.NamedTemporaryFile(
            suffix=".csv", delete=False)
        self.addCleanup(os.unlink, handle.name)
        with handle:
            handle.write(self.TEXT.encode(encoding))
        return handle.name

    def test_named_encoding_keeps_accents(self):
        for name in ("latin-1", "windows-1252"):
            code, out, err = run_cli(
                [self.write(name), "--encoding", name])
            self.assertEqual((code, err), (1, ""))
            self.assertIn("Zo\u00eb Mu\u00f1oz", out)

    def test_latin1_without_flag_is_a_clean_error(self):
        code, out, err = run_cli([self.write("latin-1")])
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("error: "))
        self.assertIn("utf-8", err)

    def test_default_reads_utf8_with_and_without_bom(self):
        for name in ("utf-8", "utf-8-sig"):
            _, out, err = run_cli([self.write(name)])
            self.assertEqual(err, "")
            self.assertIn("Zo\u00eb Mu\u00f1oz", out)

    def test_unknown_encoding_is_a_usage_error(self):
        # hex is a codec, but not a text encoding
        for name in ("no-such-encoding", "hex"):
            err = io.StringIO()
            with redirect_stderr(err), \
                    self.assertRaises(SystemExit) as caught:
                doctor.main([self.write("utf-8"),
                             "--encoding", name])
            self.assertEqual(caught.exception.code, 2)
            self.assertIn("unknown encoding", err.getvalue())

    def test_stdin_uses_the_named_encoding(self):
        stdin = io.TextIOWrapper(
            io.BytesIO(self.TEXT.encode("latin-1")),
            encoding="utf-8")
        with mock.patch.object(sys, "stdin", stdin):
            _, out, err = run_cli(
                ["-", "--encoding", "latin-1"])
        self.assertEqual(err, "")
        self.assertIn("Zo\u00eb Mu\u00f1oz", out)


class TestExamples(unittest.TestCase):
    def audit_example(self, name):
        path = os.path.join(EXAMPLES, name)
        records, findings = doctor.parse_csv(path, AS_OF)
        findings.extend(doctor.audit(records, AS_OF))
        return records, findings

    def test_clean_example_stats(self):
        records, findings = self.audit_example("clean.csv")
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(len(records), 12)
        self.assertEqual(summary["errors"], 0)
        self.assertEqual(summary["warnings"], 0)
        self.assertEqual(summary["health_score"], 100)

    def test_warnings_example_stats(self):
        records, findings = self.audit_example(
            "warnings-only.csv")
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(len(records), 12)
        self.assertEqual(summary["errors"], 0)
        self.assertEqual(summary["warnings"], 12)
        self.assertEqual(summary["health_score"], 80)

    def test_sample_example_stats(self):
        records, findings = self.audit_example("sample.csv")
        summary = doctor.summarize(records, findings, AS_OF)
        self.assertEqual(len(records), 34)
        self.assertEqual(summary["errors"], 15)
        self.assertEqual(summary["warnings"], 15)
        self.assertEqual(summary["health_score"], 48)

    def test_sample_has_cycle(self):
        _, findings = self.audit_example("sample.csv")
        self.assertIn("reporting-cycle", codes(findings))

    def test_sample_covers_core_checks(self):
        _, findings = self.audit_example("sample.csv")
        found = set(codes(findings))
        for code in ("duplicate-employee-number",
                     "duplicate-work-email",
                     "blank-employee-number",
                     "terminated-still-active",
                     "active-past-termination",
                     "future-termination-terminated",
                     "supervisor-not-found",
                     "self-supervision",
                     "terminated-supervisor",
                     "hire-after-termination",
                     "future-hire",
                     "invalid-work-email",
                     "missing-supervisor",
                     "missing-department",
                     "status-case-variants",
                     "department-near-duplicates",
                     "location-near-duplicates"):
            self.assertIn(code, found)


if __name__ == "__main__":
    unittest.main()
