"""District boundaries: the key, the hashes, the aliases and the refusals.

The acceptance criterion for P1-04 names three things, and each has a section
here: the index loads despite the non-unique LGD key, lookup works for at least
thirty real names, and districts changed since the file's vintage are flagged
unanswerable rather than approximated.

Two tests need the 34 MB boundary file and are skipped where it is absent, which
includes CI. Everything else runs against the committed index, which is the
point of committing it.
"""

from __future__ import annotations

import csv
import datetime as dt

import pytest
import yaml

from earth_agent.data.boundaries import (
    ALIASES_PATH,
    CHANGES_PATH,
    INDEX_PATH,
    BoundaryError,
    District,
    DistrictStatus,
    default_boundary_path,
    get_district_index,
    load_district_index,
    make_district_id,
    normalise_name,
    slugify,
    vintage_age_days,
)

EXPECTED_DISTRICTS = 785
EXPECTED_STATES = 36

boundary_file = pytest.mark.skipif(
    not default_boundary_path().is_file(),
    reason="needs data/boundaries/LGD_Districts.parquet, which is never committed",
)


@pytest.fixture(scope="module")
def index():
    return load_district_index()


# --- the index loads, despite the key the file invites you to use -----------


def test_the_index_loads_every_row(index):
    assert len(index) == EXPECTED_DISTRICTS
    assert len(index.states) == EXPECTED_STATES


def test_the_index_is_cached():
    assert get_district_index() is get_district_index()


def test_the_lgd_key_really_is_not_unique(index):
    """ADR 0006's central finding. A UNIQUE constraint on (state_lgd, dist_lgd)
    fails at load, so this test exists to stop anyone adding one back."""
    pairs = [(d.state_lgd, d.dist_lgd) for d in index]
    assert len(pairs) != len(set(pairs)), (
        "the collision is gone; re-read ADR 0006 before relying on it"
    )

    collisions = {pair for pair in pairs if pairs.count(pair) > 1}
    assert collisions == {(1, 0)}
    names = sorted(d.name for d in index if (d.state_lgd, d.dist_lgd) == (1, 0))
    assert names == ["Mirpur", "Muzaffarabad"]


def test_the_surrogate_key_is_unique(index):
    ids = [d.district_id for d in index]
    assert len(ids) == len(set(ids))


def test_the_surrogate_key_is_readable_and_stable():
    assert make_district_id("GUJARAT", "Surat") == "gujarat/surat"
    assert make_district_id("JAMMU & KASHMIR", "Budgam") == "jammu-and-kashmir/budgam"
    # Same inputs, same key, every time: the derived store joins on this.
    assert make_district_id("UTTAR PRADESH", "Rae Bareli") == make_district_id(
        "uttar pradesh", "rae bareli"
    )


def test_the_name_alone_is_never_the_key(index):
    """Five names repeat across states, so a name-keyed store would merge two
    different districts into one row."""
    repeated = {"aurangabad", "pratapgarh", "bilaspur", "hamirpur", "balrampur"}
    for name in repeated:
        matches = index.lookup(name)
        assert len(matches) == 2, f"{name} should be ambiguous, found {len(matches)}"
        assert len({d.state for d in matches}) == 2


# --- geometry hashes ---------------------------------------------------------


def test_every_district_has_a_geometry_hash(index):
    for district in index:
        if district.status is DistrictStatus.MISSING:
            continue
        assert len(district.geometry_hash) == 32, district.district_id


def test_geometry_hashes_are_distinct(index):
    """Two districts sharing a hash would mean the same polygon stored twice,
    which would make the zonal statistics for one of them silently wrong."""
    hashes = [d.geometry_hash for d in index if d.geometry_hash]
    assert len(hashes) == len(set(hashes))


@boundary_file
@pytest.mark.slow
def test_the_committed_index_matches_the_boundary_file():
    """The reason for committing the hashes: a replaced upstream file shows up
    here, naming the districts whose polygons moved."""
    from earth_agent.data.boundaries import index_is_current

    problems = index_is_current()
    assert not problems, "the index and the boundary file disagree:\n  " + "\n  ".join(problems)


@boundary_file
@pytest.mark.slow
def test_geometry_can_be_loaded_for_named_districts():
    from earth_agent.data.boundaries import load_geometries

    wanted = {"gujarat/surat", "kerala/wayanad"}
    geometries = load_geometries(district_ids=wanted)
    assert set(geometries) == wanted
    assert all(not g.is_empty for g in geometries.values())


# --- lookup: thirty real names, as the acceptance criterion requires ---------


# Each case is (what a user types, the district_id it must resolve to). They are
# drawn from four distinct failure modes rather than thirty variations of one:
# the file's Census-2011 transliterations, official renames the file predates or
# postdates, colonial names still in daily use, and the file's own misspellings.
LOOKUPS = [
    # the file's Census-2011 transliterations
    ("Ahmedabad", "gujarat/ahmadabad"),
    ("Dahod", "gujarat/dohad"),
    ("Banaskantha", "gujarat/banas-kantha"),
    ("Mehsana", "gujarat/mahesana"),
    ("Kutch", "gujarat/kachchh"),
    ("Panchmahal", "gujarat/panch-mahals"),
    ("Keonjhar", "odisha/kendujhar"),
    ("Balasore", "odisha/baleshwar"),
    ("Angul", "odisha/anugul"),
    ("Jajpur", "odisha/jajapur"),
    # official renames
    ("Gurgaon", "haryana/gurugram"),
    ("Allahabad", "uttar-pradesh/prayagraj"),
    ("Faizabad", "uttar-pradesh/ayodhya"),
    ("Mysore", "karnataka/mysuru"),
    ("Gulbarga", "karnataka/kalaburagi"),
    ("Bangalore", "karnataka/bengaluru-urban"),
    ("Bellary", "karnataka/ballari"),
    ("Mewat", "haryana/nuh"),
    ("Hoshangabad", "madhya-pradesh/narmadapuram"),
    ("Chhatrapati Sambhajinagar", "maharashtra/aurangabad"),
    ("Dharashiv", "maharashtra/osmanabad"),
    # colonial names still in daily use
    ("Trivandrum", "kerala/thiruvananthapuram"),
    ("Calicut", "kerala/kozhikode"),
    ("Cochin", "kerala/ernakulam"),
    ("Calcutta", "west-bengal/kolkata"),
    ("Trichy", "tamil-nadu/tiruchirappalli"),
    ("Thoothukudi", "tamil-nadu/tuticorin"),
    # word order and spelling the file inverts
    ("North 24 Parganas", "west-bengal/24-paraganas-north"),
    ("South 24 Parganas", "west-bengal/24-paraganas-south"),
    ("Cooch Behar", "west-bengal/coochbehar"),
    ("Purba Medinipur", "west-bengal/medinipur-east"),
    ("Uttar Dinajpur", "west-bengal/dinajpur-uttar"),
    # the file's own misspellings, which a user will never reproduce
    ("Visakhapatnam", "andhra-pradesh/visakhapatanam"),
    ("Udham Singh Nagar", "uttarakhand/udam-singh-nagar"),
    ("East Singhbhum", "jharkhand/east-singhbum"),
    # compass-point districts nobody names bare
    ("Central Delhi", "delhi/central"),
    ("South West Delhi", "delhi/south-west"),
    # a name the file truncates
    ("Leh", "ladakh/leh-ladakh"),
    # initialisms and abbreviations
    ("Nellore", "andhra-pradesh/spsr-nellore"),
    ("Mohali", "punjab/s-a-s-nagar"),
]


@pytest.mark.parametrize(("typed", "expected"), LOOKUPS, ids=[c[0] for c in LOOKUPS])
def test_lookup_resolves_the_name_a_user_would_type(index, typed, expected):
    assert index.resolve(typed).district_id == expected


def test_there_are_at_least_thirty_lookup_cases():
    """The acceptance criterion names thirty. Pinning it here stops the list
    being quietly trimmed when one becomes inconvenient."""
    assert len(LOOKUPS) >= 30


def test_lookup_ignores_case_punctuation_and_the_word_district(index):
    for variant in ("SURAT", "surat", "  Surat  ", "Surat District", "surat-district"):
        assert index.resolve(variant).district_id == "gujarat/surat"


def test_lookup_can_be_narrowed_by_state(index):
    assert index.resolve("Aurangabad", state="Bihar").state == "Bihar"
    assert index.resolve("Aurangabad", state="Maharashtra").state == "Maharashtra"


def test_an_ambiguous_name_raises_rather_than_picking_one(index):
    with pytest.raises(KeyError, match="ambiguous"):
        index.resolve("Hamirpur")


def test_an_unknown_name_raises(index):
    with pytest.raises(KeyError, match="no district"):
        index.resolve("Atlantis")


def test_lookup_returns_an_empty_tuple_rather_than_raising(index):
    assert index.lookup("Atlantis") == ()


def test_in_state_returns_every_district(index):
    assert len(index.in_state("Kerala")) == 14
    assert len(index.in_state("DELHI")) == 11


def test_normalisation_folds_the_cases_it_is_meant_to():
    assert normalise_name("JAMMU & KASHMIR") == "jammu and kashmir"
    assert normalise_name("Kaimur (Bhabua)") == "kaimur bhabua"
    assert normalise_name("Y.S.R.") == "y s r"
    assert normalise_name("  Surat   District ") == "surat"
    assert slugify("North And Middle Andaman") == "north-and-middle-andaman"


# --- post-vintage changes are refused, not approximated ----------------------


def test_ladakh_and_rajasthan_are_refused(index):
    """ADR 0006. Ladakh went from 2 districts to 7 in April 2026; Rajasthan lost
    nine in December 2024. We hold neither set of polygons."""
    for state in ("Ladakh", "Rajasthan"):
        districts = index.in_state(state)
        assert districts
        for district in districts:
            assert district.status is DistrictStatus.SUSPECT, district.district_id
            assert not district.status.answerable
            assert district.status_reason


def test_a_refused_district_explains_itself(index):
    leh = index.resolve("Leh")
    assert not leh.status.answerable
    assert "2026-04-29" in leh.status_reason
    assert "Rajasthan" in index.resolve("Jaipur").status_reason


def test_most_districts_are_still_answerable(index):
    """Refusing two whole states is a visible cost, and it should stay visible:
    if this number collapses, something has gone wrong with the change table."""
    answerable = index.answerable
    assert len(answerable) == len(index) - 52  # 50 Rajasthan + 2 Ladakh
    assert len(answerable) / len(index) > 0.9


def test_an_unchanged_district_is_answerable(index):
    surat = index.resolve("Surat")
    assert surat.status is DistrictStatus.AVAILABLE
    assert surat.status.answerable
    assert surat.status_reason == ""


def test_the_change_table_declares_its_own_incompleteness(index):
    """`completeness: partial` is the current state of knowledge, not an
    oversight. When P1-13 enumerates the changes this becomes 'complete' and
    this test is updated deliberately."""
    assert index.vintage["completeness"] == "partial"
    assert index.vintage["completed_by"] == "P1-13"


def test_the_boundary_vintage_is_reported_and_is_old(index):
    age = vintage_age_days(index, dt.date(2026, 12, 15))
    assert age is not None and age > 1200, (
        "the boundary file is over three years old; the answer card must say so"
    )


# --- the Leh caveat and unadministered territory -----------------------------


def test_leh_carries_a_mandatory_caveat(index):
    """Its polygon spans 72.51-80.35E and includes Aksai Chin, Gilgit-Baltistan
    and the Shaksgam Valley. A district mean would average terrain India does
    not administer. Never report it silently (ADR 0006)."""
    leh = index.resolve("Leh")
    assert "boundary.leh_unadministered_extent" in leh.caveats
    assert leh.bbox[0] == pytest.approx(72.51, abs=0.01)
    assert leh.bbox[2] == pytest.approx(80.35, abs=0.01)


def test_leh_is_the_largest_polygon_in_the_file(index):
    largest = max(index, key=lambda d: d.area_deg2)
    assert largest.district_id == "ladakh/leh-ladakh"


def test_the_two_pok_districts_are_marked_unadministered(index):
    unadministered = sorted(d.name for d in index if not d.administered)
    assert unadministered == ["Mirpur", "Muzaffarabad"]
    for name in unadministered:
        district = index.resolve(name, state="Jammu & Kashmir")
        assert district.caveats


def test_everything_else_is_administered(index):
    assert sum(1 for d in index if not d.administered) == 2


# --- the reference files look after themselves -------------------------------


def test_the_index_csv_has_one_row_per_district():
    with INDEX_PATH.open(encoding="utf-8", newline="") as handle:
        rows = list(csv.DictReader(handle))
    assert len(rows) == EXPECTED_DISTRICTS
    assert rows == sorted(rows, key=lambda r: r["district_id"]), "index is not sorted by key"


def test_the_index_csv_carries_no_geometry():
    """The whole point of the split: the API and CI read this file, and must
    never need shapely or the 34 MB source to do it."""
    header = INDEX_PATH.read_text(encoding="utf-8").splitlines()[0]
    assert "geometry" not in header.replace("geometry_hash", "")


def test_every_alias_points_at_a_district_that_exists(index):
    """Caught fourteen names written from memory on its first run."""
    raw = yaml.safe_load(ALIASES_PATH.read_text(encoding="utf-8"))
    for entry in raw["aliases"]:
        district_id = make_district_id(entry["canonical"]["state"], entry["canonical"]["name"])
        assert district_id in index, f"alias target {district_id} does not exist"


def test_no_alias_shadows_a_real_district_name(index):
    """An alias that collides with another district's actual name would hijack
    lookups for that district."""
    raw = yaml.safe_load(ALIASES_PATH.read_text(encoding="utf-8"))
    real = {normalise_name(d.name) for d in index}
    for entry in raw["aliases"]:
        target = make_district_id(entry["canonical"]["state"], entry["canonical"]["name"])
        for alias in entry["names"]:
            if normalise_name(alias) in real:
                # Allowed only when the alias IS this district's own name.
                assert normalise_name(alias) == normalise_name(entry["canonical"]["name"]), (
                    f"alias {alias!r} -> {target} collides with a real district name"
                )


def test_an_alias_resolving_two_ways_is_rejected(tmp_path):
    aliases = tmp_path / "aliases.yaml"
    aliases.write_text(
        yaml.safe_dump(
            {
                "aliases": [
                    {"canonical": {"state": "GUJARAT", "name": "Surat"}, "names": ["X"]},
                    {"canonical": {"state": "KERALA", "name": "Wayanad"}, "names": ["X"]},
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(BoundaryError, match="maps to both"):
        load_district_index(aliases_path=aliases)


def test_an_alias_pointing_nowhere_is_rejected(tmp_path):
    aliases = tmp_path / "aliases.yaml"
    aliases.write_text(
        yaml.safe_dump(
            {
                "aliases": [
                    {"canonical": {"state": "NARNIA", "name": "Lantern Waste"}, "names": ["X"]}
                ]
            }
        ),
        encoding="utf-8",
    )
    with pytest.raises(BoundaryError, match="name no district"):
        load_district_index(aliases_path=aliases)


def test_the_change_table_names_its_evidence():
    raw = yaml.safe_load(CHANGES_PATH.read_text(encoding="utf-8"))
    for entry in raw["suspect_states"]:
        assert entry["reason"] and entry["evidence"]
    assert raw["licence"] == "CC0 1.0"
    assert "UNPROVEN" in raw["licence_note"], (
        "the licence chain is not proven; ADR 0006 forbids a commercial claim resting on it"
    )


def test_a_missing_index_file_says_how_to_rebuild_it(tmp_path):
    with pytest.raises(BoundaryError, match="build_district_index"):
        load_district_index(index_path=tmp_path / "nope.csv")


def test_district_label_is_user_facing(index):
    assert index.resolve("Surat").label == "Surat, Gujarat"
    assert index.resolve("Leh").label == "Leh Ladakh, Ladakh"


def test_a_district_knows_its_own_extent(index):
    surat = index.resolve("Surat")
    assert 0.5 < surat.lat_span < 1.5
    assert 0.5 < surat.lon_span < 1.5
    assert isinstance(surat, District)
