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
