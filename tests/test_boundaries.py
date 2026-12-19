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

EXPECTED_DISTRICTS = 785  # rows in the boundary file
EXPECTED_MISSING = 20  # districts LGD carries that the file has no polygon for
EXPECTED_ANSWERABLE = 736
EXPECTED_STATES = 36
LGD_TOTAL = 790  # LGD's published total, read 2026-12-15

boundary_file = pytest.mark.skipif(
    not default_boundary_path().is_file(),
    reason="needs data/boundaries/LGD_Districts.parquet, which is never committed",
)


@pytest.fixture(scope="module")
def index():
    return load_district_index()


# --- the index loads, despite the key the file invites you to use -----------


def test_the_index_loads_every_row(index):
    """785 rows from the file, plus the 20 districts LGD carries that it has no
    polygon for - which are in the index precisely so that asking for one says
    "created after our boundary data" rather than "no such place"."""
    assert len(index) == EXPECTED_DISTRICTS + EXPECTED_MISSING
    assert sum(1 for d in index if d.status is DistrictStatus.MISSING) == EXPECTED_MISSING
    assert len(index.states) == EXPECTED_STATES


def test_the_counts_reconcile_with_what_lgd_publishes(index):
    """785 file rows, minus the 2 non-LGD PoK rows, minus the 13 rows LGD does
    not carry, plus the 20 districts we lack, is 790 - which is what LGD
    published on 2026-12-15. If this stops holding, something was mis-enumerated."""
    from_file = [d for d in index if d.status is not DistrictStatus.MISSING]
    assert len(from_file) == EXPECTED_DISTRICTS

    not_lgd = sum(1 for d in from_file if not d.administered)
    assert not_lgd == 2  # Muzaffarabad and Mirpur, both dist_lgd = 0

    dropped = sum(
        1 for d in from_file if d.status in (DistrictStatus.ABOLISHED, DistrictStatus.KEY_DEFECT)
    )
    assert dropped == 13

    assert EXPECTED_DISTRICTS - not_lgd - dropped + EXPECTED_MISSING == LGD_TOTAL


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
    # 11 from the file plus the 3 created in the 2025 reorganisation.
    assert len(index.in_state("DELHI")) == 14


def test_normalisation_folds_the_cases_it_is_meant_to():
    assert normalise_name("JAMMU & KASHMIR") == "jammu and kashmir"
    assert normalise_name("Kaimur (Bhabua)") == "kaimur bhabua"
    assert normalise_name("Y.S.R.") == "y s r"
    assert normalise_name("  Surat   District ") == "surat"
    assert slugify("North And Middle Andaman") == "north-and-middle-andaman"


# --- post-vintage changes are refused, not approximated ----------------------


def test_delhi_is_refused_whole(index):
    """Delhi was reorganised from 11 districts to 13 on 2025-12-25, and the
    order maps nine "erstwhile districts" onto the new ones. Not one Delhi
    polygon in the file is current.

    This test exists because the first version of the change table ANSWERED for
    all eleven: it refused Rajasthan and Ladakh, which were the two states Phase 0
    happened to name, and never asked what else had changed."""
    from_file = [d for d in index.in_state("Delhi") if d.status is not DistrictStatus.MISSING]
    assert len(from_file) == 11
    assert not any(d.status.answerable for d in from_file)
    assert index.resolve("Shahdara").status is DistrictStatus.ABOLISHED
    assert index.resolve("Central Delhi").status is DistrictStatus.BOUNDARY_CUT


def test_the_nine_abolished_rajasthan_districts_are_refused(index):
    abolished = [d for d in index.in_state("Rajasthan") if d.status is DistrictStatus.ABOLISHED]
    assert sorted(d.name for d in abolished) == [
        "Anoopgarh",
        "Dudu",
        "Gangapurcity",
        "Jaipur Gramin",
        "Jodhpur Gramin",
        "Kekri",
        "Neem Ka Thana",
        "Sanchor",
        "Shahpura",
    ]
    for district in abolished:
        assert "2024-12-29" in district.status_reason, "the gazette date, not the cabinet date"


def test_the_twelve_rajasthan_districts_that_absorbed_them_are_also_refused(index):
    """The group a naive diff misses entirely: same name, same LGD code, larger
    territory. Nothing about the key changed."""
    cut = [d for d in index.in_state("Rajasthan") if d.status is DistrictStatus.BOUNDARY_CUT]
    assert len(cut) == 12
    assert "Jaipur" in {d.name for d in cut}


def test_rajasthan_districts_that_never_changed_are_answerable_again(index):
    """The first change table refused all 50 because the changes had not been
    enumerated. 29 of them never changed, and refusing them was a cost paid for
    nothing."""
    answerable = [d for d in index.in_state("Rajasthan") if d.status.answerable]
    assert len(answerable) == 29
    assert index.resolve("Udaipur", state="Rajasthan").status.answerable
    assert index.resolve("Barmer").status.answerable


def test_ladakh_has_eight_districts_not_the_seven_phase_0_recorded(index):
    """Sankoo was notified 2026-10-16, after Phase 0 was written. ADR 0006 says
    seven; it is eight."""
    ladakh = index.in_state("Ladakh")
    assert len(ladakh) == 8
    assert index.resolve("Sankoo").status is DistrictStatus.MISSING
    for name in ("Leh", "Kargil"):
        assert index.resolve(name).status is DistrictStatus.BOUNDARY_CUT


def test_a_refused_district_explains_itself_in_its_own_terms(index):
    """Four refusals, four different statements. "Abolished", "we hold the old
    shape" and "created after our data" are not interchangeable apologies."""
    cases = {
        "Shahdara": (DistrictStatus.ABOLISHED, "dissolved"),
        "Leh": (DistrictStatus.BOUNDARY_CUT, "carved out"),
        "Nubra": (DistrictStatus.MISSING, "no polygon"),
        "Mahe": (DistrictStatus.KEY_DEFECT, "LGD district"),
    }
    for name, (status, phrase) in cases.items():
        district = index.resolve(name)
        assert district.status is status, name
        assert not district.status.answerable
        assert phrase in district.status_reason, f"{name}: {district.status_reason}"


def test_the_itanagar_row_is_refused_for_its_key_not_for_a_change(index):
    """Its dist_lgd is 766, which LGD assigns to Mauganj in Madhya Pradesh. A key
    that collides with another state's district cannot be trusted in a join."""
    itanagar = index.resolve("Itanagar capital complex")
    assert itanagar.status is DistrictStatus.KEY_DEFECT
    assert itanagar.dist_lgd == 766
    mauganj = index.resolve("Mauganj")
    assert mauganj.dist_lgd == 766
    assert mauganj.state == "Madhya Pradesh"


def test_a_district_created_after_the_file_says_so_rather_than_not_existing(index):
    for name in ("Hansi", "Kushavati", "Maihar", "Vav-Tharad", "Meluri", "Old Delhi"):
        district = index.resolve(name)
        assert district.status is DistrictStatus.MISSING
        assert "no polygon" in district.status_reason
        assert district.geometry_hash == ""


def test_a_rename_does_not_make_a_district_unanswerable(index):
    """A rename changes no geometry. Refusing one would be refusing a question
    we can answer perfectly well."""
    for typed, expected in [
        ("Sribhumi", "assam/karimganj"),
        ("Dharashiv", "maharashtra/osmanabad"),
        ("Chhatrapati Sambhajinagar", "maharashtra/aurangabad"),
        ("Ahilyanagar", "maharashtra/ahmednagar"),
        ("Bengaluru South", "karnataka/ramanagara"),
    ]:
        district = index.resolve(typed)
        assert district.district_id == expected
        assert district.status.answerable
        assert district.was_renamed
        assert district.label.startswith(district.current_name)


def test_the_odisha_spelling_substitutions_are_dated_not_undated(index):
    """Odisha legally substituted twelve district spellings on 2026-06-22. The
    gazette says it changes no name and it changes no boundary, so these stay
    answerable - but they are recorded with their date rather than buried in an
    undated spelling table."""
    cuttack = index.resolve("Kataka")
    assert cuttack.district_id == "odisha/cuttack"
    assert cuttack.status.answerable
    assert cuttack.renamed_on == "2026-06-22"
    assert index.resolve("Anugola").district_id == "odisha/anugul"


def test_most_districts_are_still_answerable(index):
    answerable = index.answerable
    assert len(answerable) == EXPECTED_ANSWERABLE
    assert len(answerable) / EXPECTED_DISTRICTS > 0.9


def test_an_unchanged_district_is_answerable(index):
    surat = index.resolve("Surat")
    assert surat.status is DistrictStatus.AVAILABLE
    assert surat.status.answerable
    assert surat.status_reason == ""


def test_the_change_table_says_it_has_been_enumerated(index):
    """It said `partial` until P1-13 enumerated the changes against LGD."""
    assert index.vintage["completeness"] == "enumerated"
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
    for entry in raw["abolished"]:
        assert entry.get("effective"), entry["name"]
    for entry in raw["missing"]:
        assert entry.get("created") and entry.get("parent"), entry["name"]
    for entry in raw["key_defect"]:
        assert entry["reason"] and entry["source"]
    assert raw["authority"].startswith("https://lgdirectory.gov.in")
    assert raw["licence"] == "CC0 1.0"


def test_the_change_table_records_what_it_still_cannot_see():
    """Inter-state boundary alterations are not enumerated, and the file says so
    rather than implying the list is exhaustive."""
    raw = yaml.safe_load(CHANGES_PATH.read_text(encoding="utf-8"))
    assert raw["open_questions"]
    assert any("Assam-Arunachal" in q for q in raw["open_questions"])


def test_boundary_cut_is_the_largest_refusal_group(index):
    """And the point of saying so: these are the ones no check on names or codes
    can find, because nothing about the key changed."""
    counts = {status: sum(1 for d in index if d.status is status) for status in DistrictStatus}
    assert counts[DistrictStatus.BOUNDARY_CUT] == 36
    assert counts[DistrictStatus.BOUNDARY_CUT] > counts[DistrictStatus.ABOLISHED]
    assert counts[DistrictStatus.ABOLISHED] == 10
    assert counts[DistrictStatus.KEY_DEFECT] == 3


def test_the_licence_chain_is_still_recorded_as_unproven():
    """ADR 0006 forbids a commercial claim resting on this layer, and P1-13 found
    Survey of India's own terms to be worse, not better. See ADR 0012."""
    raw = yaml.safe_load(CHANGES_PATH.read_text(encoding="utf-8"))
    assert "UNPROVEN" in raw["licence_note"]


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


# --- what "publishing a boundary" is allowed to mean -------------------------


def test_statistics_and_the_map_may_be_published_and_geometry_may_not():
    """ADR 0012, as amended by ADR 0043. A table of numbers keyed to district
    names is not a map of India; the owner decided the explorer may draw the
    map (ADR 0043); the polygons themselves are still not ours to
    redistribute. This lives in code because a document would not stop a later
    phase shipping the polygons in an export."""
    from earth_agent.data.boundaries import PublicationMode, may_publish

    assert may_publish(PublicationMode.STATISTICS) == ""
    assert may_publish(PublicationMode.INTERNAL) == ""
    assert may_publish(PublicationMode.MAP) == ""
    assert may_publish(PublicationMode.GEOMETRY)


def test_a_refused_publication_mode_explains_itself_rather_than_crashing():
    from earth_agent.data.boundaries import (
        PublicationMode,
        may_publish,
        require_publishable,
    )

    assert "Survey of India" in may_publish(PublicationMode.GEOMETRY)
    require_publishable(PublicationMode.STATISTICS)  # does not raise
    with pytest.raises(BoundaryError, match="refusing to publish"):
        require_publishable(PublicationMode.GEOMETRY)


def test_every_publication_mode_has_a_rule():
    """A mode added without a rule would raise KeyError at a call site rather
    than making a decision."""
    from earth_agent.data.boundaries import PublicationMode, may_publish

    for mode in PublicationMode:
        may_publish(mode)


def test_the_attribution_names_the_source_and_the_vintage():
    from earth_agent.data.boundaries import BOUNDARY_ATTRIBUTION

    assert "LGD_Districts" in BOUNDARY_ATTRIBUTION
    assert "CC0" in BOUNDARY_ATTRIBUTION
    assert "2023" in BOUNDARY_ATTRIBUTION
