"""States covered by warn-scraper (Big Local News, Apache-2.0)."""

from __future__ import annotations

# Fallback list (warn-scraper 1.2.x). At runtime we ask warn-scraper itself.
_FALLBACK = [
    "AK",
    "AL",
    "AZ",
    "CA",
    "CO",
    "CT",
    "DC",
    "DE",
    "FL",
    "GA",
    "HI",
    "IA",
    "ID",
    "IL",
    "IN",
    "KS",
    "KY",
    "LA",
    "MD",
    "ME",
    "MI",
    "MO",
    "MT",
    "NE",
    "NJ",
    "NM",
    "NY",
    "OH",
    "OK",
    "OR",
    "PA",
    "RI",
    "SC",
    "SD",
    "TN",
    "TX",
    "UT",
    "VA",
    "VT",
    "WA",
    "WI",
]

STATE_NAMES = {
    "AK": "Alaska",
    "AL": "Alabama",
    "AR": "Arkansas",
    "AZ": "Arizona",
    "CA": "California",
    "CO": "Colorado",
    "CT": "Connecticut",
    "DC": "District of Columbia",
    "DE": "Delaware",
    "FL": "Florida",
    "GA": "Georgia",
    "HI": "Hawaii",
    "IA": "Iowa",
    "ID": "Idaho",
    "IL": "Illinois",
    "IN": "Indiana",
    "KS": "Kansas",
    "KY": "Kentucky",
    "LA": "Louisiana",
    "MA": "Massachusetts",
    "MD": "Maryland",
    "ME": "Maine",
    "MI": "Michigan",
    "MN": "Minnesota",
    "MO": "Missouri",
    "MS": "Mississippi",
    "MT": "Montana",
    "NC": "North Carolina",
    "ND": "North Dakota",
    "NE": "Nebraska",
    "NH": "New Hampshire",
    "NJ": "New Jersey",
    "NM": "New Mexico",
    "NV": "Nevada",
    "NY": "New York",
    "OH": "Ohio",
    "OK": "Oklahoma",
    "OR": "Oregon",
    "PA": "Pennsylvania",
    "RI": "Rhode Island",
    "SC": "South Carolina",
    "SD": "South Dakota",
    "TN": "Tennessee",
    "TX": "Texas",
    "UT": "Utah",
    "VA": "Virginia",
    "VT": "Vermont",
    "WA": "Washington",
    "WI": "Wisconsin",
    "WV": "West Virginia",
    "WY": "Wyoming",
}


def supported_states() -> list[str]:
    try:
        from warn import utils  # type: ignore

        states = sorted(s.upper() for s in utils.get_all_scrapers())
        return states or list(_FALLBACK)
    except Exception:  # warn-scraper missing or API changed
        return list(_FALLBACK)


def parse_states(value: str | list[str] | None) -> list[str]:
    """'NJ,ny' / ['NJ'] / 'all' / None -> sorted list of supported codes."""
    supported = supported_states()
    if value is None or value == [] or value == "":
        return supported
    items = value if isinstance(value, list) else str(value).split(",")
    items = [s.strip().upper() for s in items if s.strip()]
    if "ALL" in items:
        return supported
    unknown = [s for s in items if s not in supported]
    if unknown:
        raise ValueError(
            f"Not covered by warn-scraper: {', '.join(unknown)}. Covered: {', '.join(supported)}"
        )
    return sorted(set(items))
