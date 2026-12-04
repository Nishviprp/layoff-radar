import pytest

from layoff_radar.matching import WatchCompany, match_company, name_variants, normalize_name


@pytest.mark.parametrize(
    "raw,expected",
    [
        ("Amazon.com Services, LLC", "amazon com services"),
        ("AT&T Services, Inc.", "at and t services"),
        ("Wells Fargo Bank, N.A.", "wells fargo bank"),
        ("The Home Depot, Inc.", "home depot"),
        ("Nestlé USA, Inc.", "nestle usa"),
        ("INTEL CORPORATION", "intel"),
        ("Acme Co. (Plant 2)", "acme"),
        ("Company", "company"),  # never strip a name down to nothing
        ("", ""),
        (None, ""),
    ],
)
def test_normalize_name(raw, expected):
    assert normalize_name(raw) == expected


def test_dba_variants():
    v = name_variants("XYZ Holdings LLC d/b/a Acme Foods")
    assert "acme foods" in v
    assert "xyz holdings" in v


def _match(company, watch, state=None):
    res = match_company(company, state, watch)
    return res[0] if res else None


WATCH = [
    WatchCompany(name="Amazon", aliases=["Whole Foods Market", "Amazon Web Services"]),
    WatchCompany(name="Meta", aliases=["Meta Platforms"]),
    WatchCompany(name="Intel"),
    WatchCompany(name="Target", exclude=["Target Logistics"]),
    WatchCompany(name="AT&T"),
    WatchCompany(name="Wells Fargo"),
    WatchCompany(name="Johnson & Johnson"),
    WatchCompany(name="IBM"),
    WatchCompany(name="Microsoft"),
    WatchCompany(name="Nestle"),
]


@pytest.mark.parametrize(
    "company,expected_watch",
    [
        ("Amazon.com Services LLC", "Amazon"),
        ("AMAZON FULFILLMENT CENTER", "Amazon"),
        ("Whole Foods Market Group, Inc.", "Amazon"),
        ("Meta Platforms, Inc.", "Meta"),
        ("Intel Corporation", "Intel"),
        ("Target Corporation", "Target"),
        ("AT&T Services, Inc.", "AT&T"),
        ("Wells Fargo Bank, N.A.", "Wells Fargo"),
        ("Johnson & Johnson Services, Inc.", "Johnson & Johnson"),
        ("IBM Corp.", "IBM"),
        ("Microsft Corporation", "Microsoft"),  # typo in the filing
        ("Nestlé USA, Inc.", "Nestle"),
        ("XYZ Staffing LLC dba Amazon Web Services", "Amazon"),
    ],
)
def test_true_matches(company, expected_watch):
    m = _match(company, WATCH)
    assert m is not None, company
    assert m.watch.name == expected_watch


@pytest.mark.parametrize(
    "company",
    [
        "Intelligent Systems Inc",
        "Targeted Marketing LLC",
        "Target Logistics, Inc.",  # explicitly excluded
        "Johnson Controls, Inc.",
        "Metadata Solutions LLC",
        "IBX Corp",
        "Amazing Grace Home Care",
        "Microsemi Corporation",
        "Fargo Wells Pumps",
    ],
)
def test_false_positives_rejected(company):
    assert _match(company, WATCH) is None, company


def test_state_filter():
    watch = [WatchCompany(name="Acme", states=["NJ"])]
    assert _match("Acme Inc", watch, "NJ")
    assert _match("Acme Inc", watch, "CA") is None


def test_short_names_never_fuzzy():
    watch = [WatchCompany(name="GE")]
    assert _match("GE Aerospace", watch)
    assert _match("GEX Management", watch) is None


def test_scores_and_methods():
    watch = [WatchCompany(name="Bluepeak Software")]
    assert _match("Bluepeak Software, Inc.", watch).method == "exact"
    assert _match("Bluepeak Software Cloud LLC", watch).method == "prefix"
    assert _match("Bluepeek Software Inc", watch).method == "fuzzy"


def test_one_word_prefix_scores_lower():
    watch = [WatchCompany(name="Meta")]
    m = _match("Meta Materials Inc", watch)
    assert m and m.score < 95  # flagged as a weaker match the user can exclude
