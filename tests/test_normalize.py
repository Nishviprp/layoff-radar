from datetime import date

import pytest

from layoff_radar.warn import map_columns, normalize_rows, parse_date, parse_int


def test_map_columns_nj():
    cols = map_columns(["Company", "City", "Month Posted", "Effective Date", "Workforce Affected"])
    assert cols == {
        "company": "Company",
        "notice_date": "Month Posted",
        "effective_date": "Effective Date",
        "employees": "Workforce Affected",
        "location": "City",
    }


def test_map_columns_ignores_total_at_location():
    cols = map_columns(
        [
            "Company Name",
            "Date Received",
            "Total number of employees at the location",
            "Total number of jobs impacted",
            "Layoff Date(s)",
            "County",
            "Type of company action",
        ]
    )
    assert cols["employees"] == "Total number of jobs impacted"
    assert cols["notice_date"] == "Date Received"
    assert cols["effective_date"] == "Layoff Date(s)"
    assert cols["layoff_type"] == "Type of company action"
    assert cols["location"] == "County"


def test_map_columns_generic_ca_style():
    cols = map_columns(
        [
            "Notice Date",
            "Effective Date",
            "Received Date",
            "Company",
            "City",
            "County",
            "No. Of Employees",
            "Layoff/Closure",
        ]
    )
    assert cols["company"] == "Company"
    assert cols["notice_date"] == "Notice Date"
    assert cols["employees"] == "No. Of Employees"
    assert cols["layoff_type"] == "Layoff/Closure"


@pytest.mark.parametrize(
    "value,expected",
    [
        ("01/15/2025", date(2025, 1, 15)),
        ("2025-01-15", date(2025, 1, 15)),
        ("January 15, 2025", date(2025, 1, 15)),
        ("1/15/2025 - 3/30/2025", date(2025, 1, 15)),
        ("Starting 2/3/2025", date(2025, 2, 3)),
        ("45672", date(2025, 1, 15)),  # Excel serial
        ("January 2024", date(2024, 1, 1)),
        ("TBD", None),
        ("", None),
        ("March 3", None),  # no year -> don't guess
        ("12/31/1960", None),  # before the WARN Act
        (date(2024, 5, 1), date(2024, 5, 1)),
    ],
)
def test_parse_date(value, expected):
    assert parse_date(value, today=date(2026, 12, 3)) == expected


@pytest.mark.parametrize(
    "value,expected",
    [("1,234", 1234), ("125 employees", 125), (80, 80), ("Unknown", None), (None, None), ("", None)],
)
def test_parse_int(value, expected):
    assert parse_int(value) == expected


def test_normalize_rows_skips_blank_companies_and_keeps_raw():
    rows = [
        {"Company": "Acme Inc.", "City": "Newark", "Effective Date": "3/1/2026", "Workforce Affected": "75"},
        {"Company": "  ", "City": "", "Effective Date": "", "Workforce Affected": ""},
    ]
    out = normalize_rows(rows, "nj")
    assert len(out) == 1
    n = out[0]
    assert (n.state, n.company_norm, n.employees, n.effective_date) == ("NJ", "acme", 75, date(2026, 3, 1))
    assert n.raw["City"] == "Newark"


def test_normalize_rows_requires_company_column():
    with pytest.raises(ValueError):
        normalize_rows([{"Foo": "1"}], "NJ")


def test_fingerprint_stable():
    rows = [{"Company": "Acme Inc.", "Effective Date": "3/1/2026", "Workforce Affected": "75"}]
    assert normalize_rows(rows, "NJ")[0].fingerprint == normalize_rows(rows, "NJ")[0].fingerprint


@pytest.mark.parametrize(
    "value,expected",
    [
        ("8/10/26  9/10/26", date(2026, 8, 10)),
        ("10/1/26-10/13/26", date(2026, 10, 1)),
        ("7/16/2024-9/20/2024; 1/6/2025", date(2024, 7, 16)),
        ("2026-04-10 00:00:00", date(2026, 4, 10)),
        ("9/6/204", None),  # typo in the source
        ("3030-08-23 00:00:00", None),  # typo year far in the future
        ("Temp layoff", None),
        ("TBA", None),
    ],
)
def test_parse_date_real_nj_values(value, expected):
    assert parse_date(value, today=date(2026, 12, 3)) == expected


def test_nj_month_only_notice_date_is_inferred():
    # Real NJ format: "Month Posted" has no year.
    rows = [
        {
            "Company": "Lifetime Brands",
            "City": "Robbinsville",
            "Month Posted": "January",
            "Effective Date": "4/10/26 - 11/26/26",
            "Workforce Affected": "140",
        },
        {
            "Company": "Sanofi-Aventis",
            "City": "Bridgewater",
            "Month Posted": "December",
            "Effective Date": "2005-02-15 00:00:00",
            "Workforce Affected": "689",
        },
        {
            "Company": "Universal Folding Box",
            "City": "Hoboken",
            "Month Posted": "December",
            "Effective Date": "TBD",
            "Workforce Affected": "-",
        },
    ]
    a, b, c = normalize_rows(rows, "NJ")
    assert (a.notice_date, a.notice_date_estimated) == (date(2026, 1, 1), True)
    assert (b.notice_date, b.effective_date) == (date(2004, 12, 1), date(2005, 2, 15))
    assert (c.notice_date, c.employees) == (None, None)  # no layoff date -> don't guess the year


def test_fingerprint_comes_from_source_row():
    row = {"Company": "Acme Inc.", "Effective Date": "3/1/2026", "Workforce Affected": "75"}
    a = normalize_rows([row], "NJ")[0]
    b = normalize_rows([{**row, "Company": " Acme Inc. "}], "NJ")[0]
    c = normalize_rows([row], "NY")[0]
    assert a.fingerprint == b.fingerprint != c.fingerprint
