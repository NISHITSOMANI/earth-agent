"""The region resolver (task P2-02).

Acceptance: "ambiguous names return a clarification request, not a guess". That
is tested directly for all five duplicated district names, and then generalised:
near-miss spellings of real districts are never resolved, only suggested, and
every answerable district in the index is reachable by its own name and state.
"""

from __future__ import annotations

import pytest

from earth_agent.data.boundaries import get_district_index, normalise_name
from earth_agent.engine.regions import (
    AMBIGUOUS_NAMES_PATH,
    RegionResolver,
    Status,
    get_resolver,
    load_state_names,
    resolve_region,
)
from earth_agent.engine.spec import Region, RegionType

DUPLICATED = ("Aurangabad", "Balrampur", "Bilaspur", "Hamirpur", "Pratapgarh")


def district(name: str, state: str | None = None):
    return resolve_region(Region(name=name, type="district", state=state))


def state(name: str):
    return resolve_region(Region(name=name, type="state"))


# --- the acceptance criterion: ambiguity clarifies, never guesses -------------------


@pytest.mark.parametrize("name", DUPLICATED)
def test_a_duplicated_district_name_asks_which_one(name):
    result = district(name)
    assert result.status is Status.AMBIGUOUS
    assert result.region is None, "an ambiguous name must not resolve to anything"
    assert result.code == "ambiguous_region"
    assert result.clarification is not None
    assert len(result.clarification.options) == 2
    states = {option.state for option in result.clarification.options}
    assert len(states) == 2
    for option_state in states:
        assert option_state in result.clarification.question


@pytest.mark.parametrize("name", DUPLICATED)
def test_each_clarification_option_resolves_to_exactly_that_district(name):
    """Picking an option must produce the district offered, not re-open the question."""
    for option in district(name).clarification.options:
        chosen = resolve_region(option.to_region())
        assert chosen.status is Status.RESOLVED, option
        assert chosen.region.district_ids == (option.district_id,)


@pytest.mark.parametrize(
    ("typo", "meant"),
    [
        ("Suratt", "gujarat/surat"),
        ("Surt", "gujarat/surat"),
        ("Laturr", "maharashtra/latur"),
        ("Thrisur", "kerala/thrissur"),
        ("Kozhikod", "kerala/kozhikode"),
        ("Jodpur", "rajasthan/jodhpur"),
        ("Nagpure", "maharashtra/nagpur"),
        ("Gunture", "andhra-pradesh/guntur"),
        ("Dibrugar", "assam/dibrugarh"),
        ("Bhatinda", "punjab/bathinda"),
        ("Shimlaa", "himachal-pradesh/shimla"),
        ("Cutack", "odisha/cuttack"),
    ],
)
def test_a_near_miss_is_suggested_never_resolved(typo, meant):
    result = district(typo)
    assert result.status is Status.NOT_FOUND, f"{typo!r} resolved by similarity - that is a guess"
    assert result.region is None
    assert meant in {c.district_id for c in result.candidates}
    assert result.clarification is not None


def test_suggestions_are_bounded_and_ranked():
    result = district("Pur")
    assert len(result.candidates) <= 5
    scores = [c.score for c in result.candidates]
    assert scores == sorted(scores, reverse=True)


# --- exact means exact after normalisation ----------------------------------------


@pytest.mark.parametrize(
    "spelling", ["Surat", "SURAT", "surat district", "Surat District", " Surat ", "Sūrat"]
)
def test_spelling_conventions_resolve(spelling):
    result = district(spelling)
    assert result.status is Status.RESOLVED
    assert result.region.district_ids == ("gujarat/surat",)


def test_an_alias_resolves():
    assert district("Vizag").region.district_ids == ("andhra-pradesh/visakhapatanam",)


def test_a_renamed_district_resolves_by_either_name_and_says_so():
    old, new = district("Cuttack"), district("Kataka")
    assert old.region.district_ids == new.region.district_ids == ("odisha/cuttack",)
    assert old.region.label == "Kataka, Odisha"
    assert any("renamed" in note for note in old.region.notes)


def test_a_state_narrows_by_alias():
    assert district("Bilaspur", "HP").region.district_ids == ("himachal-pradesh/bilaspur",)
    assert district("Bilaspur", "Chhattisgarh").region.district_ids == ("chhattisgarh/bilaspur",)


def test_a_district_in_the_wrong_state_offers_where_it_is():
    result = district("Aurangabad", "Kerala")
    assert result.status is Status.NOT_FOUND
    assert {c.state for c in result.candidates} == {"Bihar", "Maharashtra"}


def test_an_unknown_state_in_the_narrowing_is_not_found():
    assert district("Surat", "Narnia").status is Status.NOT_FOUND


def test_a_state_written_as_a_district_is_pointed_at_the_state():
    result = district("Kerala")
    assert result.status is Status.NOT_FOUND
    assert result.candidates[0].type is RegionType.STATE
    assert resolve_region(result.candidates[0].to_region()).status is Status.RESOLVED


def test_a_district_written_as_a_state_is_pointed_at_the_district():
    result = state("Surat")
    assert result.status is Status.NOT_FOUND
    assert "gujarat/surat" in {c.district_id for c in result.candidates}


# --- unanswerable places ----------------------------------------------------------


def test_a_district_created_after_the_boundary_file_is_refused_with_its_reason():
    """R06: Nubra has no polygon; the refusal says so rather than falling back to Leh."""
    result = district("Nubra")
    assert result.status is Status.UNANSWERABLE
    assert result.code == "boundary_changed"
    assert "Nubra" in result.message and "polygon" in result.message


def test_every_unanswerable_district_is_refused_not_resolved():
    index = get_district_index()
    resolver = get_resolver()
    for d in index:
        if d.status.answerable:
            continue
        result = resolver.resolve(
            Region(name=d.name, type="district", state=resolver.state_display(d.state))
        )
        assert result.status is Status.UNANSWERABLE, d.district_id
        assert result.code == "boundary_changed"
        assert result.message


def test_a_point_is_refused_as_sub_grid():
    result = resolve_region(Region(name="19.07 N, 72.87 E", type="point"))
    assert result.status is Status.UNANSWERABLE
    assert result.code == "sub_grid_scale"


def test_boundary_caveats_travel_with_the_region():
    assert district("Muzaffarabad").region.caveats == ("boundary.leh_unadministered_extent",)
    assert "boundary.leh_unadministered_extent" in state("Jammu and Kashmir").region.caveats


# --- states ------------------------------------------------------------------------


def test_a_state_resolves_to_all_its_districts():
    result = state("Kerala")
    assert result.status is Status.RESOLVED
    assert len(result.region.district_ids) == 14
    assert all(i.startswith("kerala/") for i in result.region.district_ids)


@pytest.mark.parametrize(
    ("alias", "display"),
    [
        ("Orissa", "Odisha"),
        ("J&K", "Jammu and Kashmir"),
        ("goa", "Goa"),
    ],
)
def test_state_aliases(alias, display):
    result = state(alias)
    assert result.status in (Status.RESOLVED, Status.UNANSWERABLE)
    shown = result.region.label if result.region else result.message
    assert display in shown


def test_pondicherry_is_not_a_state_alias_because_it_is_also_a_district():
    """Puducherry UT's own Pondicherry district would otherwise be silently widened to the whole UT."""
    result = state("Pondicherry")
    assert result.status is Status.NOT_FOUND
    labels = {c.label for c in result.candidates}
    assert "Puducherry (state)" in labels
    assert any("Pondicherry" in label and "Puducherry" in label for label in labels)


def test_a_state_with_a_redrawn_district_is_refused_whole():
    """The store holds answerable districts only, so a state total would cover part of it."""
    result = state("Rajasthan")
    assert result.status is Status.UNANSWERABLE
    assert result.code == "state_incomplete"
    assert result.candidates, "the refusal should offer the state's answerable districts"
    index = get_district_index()
    assert all(index.get(c.district_id).status.answerable for c in result.candidates)


def test_every_state_either_resolves_whole_or_is_refused_whole():
    index = get_district_index()
    resolver = get_resolver()
    for file_state in index.states:
        result = resolver.resolve(Region(name=resolver.state_display(file_state), type="state"))
        members = index.in_state(file_state)
        complete = all(d.status.answerable and d.geometry_hash for d in members)
        if complete:
            assert result.status is Status.RESOLVED, file_state
            assert set(result.region.district_ids) == {d.district_id for d in members}
        else:
            assert result.status is Status.UNANSWERABLE, file_state
            assert result.code == "state_incomplete"


def test_a_misspelt_state_is_suggested():
    result = state("Gujrat")
    assert result.status is Status.NOT_FOUND
    assert result.candidates[0].name == "Gujarat"


# --- the gold questions --------------------------------------------------------------


#: Gold questions written before P1-13 enumerated district changes, whose region
#: is now refused under ADR 0011. Listed, not silently skipped: the benchmark
#: still calls them answerable, and that disagreement needs a decision, not a
#: test that quietly stops checking. G06 (Jaipur) and G07 (Jodhpur) both absorbed
#: territory when Rajasthan abolished nine districts on 2024-12-29, so the stored
#: polygons are smaller than the districts are today.
GOLD_REGIONS_NOW_REFUSED = {"G06": "boundary_changed", "G07": "boundary_changed"}


def test_every_gold_region_resolves_or_is_a_known_refusal():
    import yaml

    from earth_agent.paths import REPO_ROOT

    gold = yaml.safe_load((REPO_ROOT / "benchmark" / "gold_v0.yaml").read_text("utf-8"))
    for item in gold["answerable"]:
        spec = item["spec"]
        result = resolve_region(Region(name=spec["region"], type=spec["region_type"]))
        if item["id"] in GOLD_REGIONS_NOW_REFUSED:
            assert result.status is Status.UNANSWERABLE, item["id"]
            assert result.code == GOLD_REGIONS_NOW_REFUSED[item["id"]]
        else:
            assert result.status is Status.RESOLVED, (item["id"], result.message)


# --- completeness: every answerable district is reachable ----------------------------


def test_every_answerable_district_resolves_by_its_name_and_state():
    """No district we hold is unreachable, and no name resolves to the wrong one."""
    index = get_district_index()
    resolver = get_resolver()
    for d in index.answerable:
        result = resolver.resolve(
            Region(name=d.name, type="district", state=resolver.state_display(d.state))
        )
        assert result.status is Status.RESOLVED, (d.district_id, result.message)
        assert result.region.district_ids == (d.district_id,)


def test_a_bare_name_resolves_unless_it_is_genuinely_or_formerly_shared():
    """Genuinely shared: two districts carry this spelling today (the index says so).
    Formerly shared: this spelling used to, or still does informally, name a
    different district too (ambiguous_names.yaml says so)."""
    import yaml

    ask_table = yaml.safe_load(AMBIGUOUS_NAMES_PATH.read_text(encoding="utf-8"))
    ask_names = {normalise_name(e["name"]) for e in ask_table.get("districts") or ()}

    index = get_district_index()
    resolver = get_resolver()
    for d in index.answerable:
        result = resolver.resolve(Region(name=d.name, type="district"))
        shared = len(index.lookup(d.name)) > 1 or normalise_name(d.name) in ask_names
        assert result.status is (Status.AMBIGUOUS if shared else Status.RESOLVED), d.district_id


# --- fixed after adversarial review ------------------------------------------------------


def test_a_merged_ut_is_not_reached_by_its_former_components_names():
    """'Daman and Diu' alone must not silently widen to the whole merged UT."""
    for name in ("Daman and Diu", "Dadra and Nagar Haveli"):
        result = state(name)
        assert result.status is not Status.RESOLVED, name


def test_former_names_reused_by_another_district_ask_rather_than_guess():
    for name in ("Bijapur", "Lakhimpur", "Raigarh", "Burdwan", "Bardhaman", "Dadri", "Alipore"):
        result = district(name)
        assert result.status is Status.AMBIGUOUS, name
        assert len(result.clarification.options) >= 2


@pytest.mark.parametrize(
    "name",
    ["Kanpur देहात", "Kamrup मेट्रो", "मुंबई", "Mumbai उपनगर"],
)
def test_non_latin_letters_are_refused_not_silently_dropped(name):
    """normalise_name would turn a non-Latin word into punctuation and resolve the remainder."""
    result = district(name)
    assert result.status is Status.NOT_FOUND
    assert result.region is None


def test_each_ambiguous_name_option_round_trips_to_itself():
    """Picking an ask-table option must produce exactly that place, never its sibling."""
    import yaml

    from earth_agent.engine.regions import AMBIGUOUS_NAMES_PATH

    table = yaml.safe_load(AMBIGUOUS_NAMES_PATH.read_text(encoding="utf-8"))
    for entry in table.get("districts") or ():
        result = district(entry["name"])
        assert result.status is Status.AMBIGUOUS, entry["name"]
        for option in result.clarification.options:
            chosen = resolve_region(option.to_region())
            assert chosen.status is Status.RESOLVED, (entry["name"], option.label)
            assert chosen.region.district_ids == (option.district_id,)
    for entry in table.get("states") or ():
        result = state(entry["name"])
        assert result.status is Status.AMBIGUOUS, entry["name"]
        for option in result.clarification.options:
            chosen = resolve_region(option.to_region())
            assert chosen.status in (Status.RESOLVED, Status.UNANSWERABLE), (
                entry["name"],
                option.label,
            )


def test_a_misspelt_narrowing_state_offers_the_district_never_the_whole_state():
    """Picking the fix for a typoed state must not silently widen a district question."""
    result = district("Aurangabad", "Maharashtraa")
    assert result.status is Status.NOT_FOUND
    assert result.clarification.options
    for option in result.clarification.options:
        assert option.type is RegionType.DISTRICT
        chosen = resolve_region(option.to_region())
        assert chosen.status is Status.RESOLVED
        assert chosen.region.type is RegionType.DISTRICT


def test_common_short_state_names_resolve():
    for name, expected_in in [
        ("Himachal", "Himachal Pradesh"),
        ("Andhra", None),
        ("Andaman", "Andaman"),
    ]:
        result = state(name)
        assert result.status in (Status.RESOLVED, Status.UNANSWERABLE), name
        shown = result.region.label if result.region else result.message
        if expected_in:
            assert expected_in in shown


def test_ap_asks_rather_than_guessing_between_the_two_pradeshes():
    result = state("AP")
    assert result.status is Status.AMBIGUOUS
    names = {c.name for c in result.clarification.options}
    assert names == {"Andhra Pradesh", "Arunachal Pradesh"}


def test_suggestions_never_exceed_the_cap_even_when_merged_from_two_sources():
    result = district("Manipur")  # a state name tried as a district: merges a state suggestion in
    assert len(result.candidates) <= 5


def test_clarification_labels_never_contain_a_comma_inside_one_option():
    """A list joined with ', ' is unreadable if an option itself has a comma."""
    for name in DUPLICATED:
        for option in district(name).clarification.options:
            assert "," not in option.label


def test_formerly_renamed_districts_known_only_by_the_old_name_still_resolve():
    for old, new in [("Madras", "Chennai"), ("Poona", "Pune"), ("Banaras", "Varanasi")]:
        result = district(old)
        assert result.status is Status.RESOLVED, old
        assert new in result.region.label


# --- the state table guards itself ------------------------------------------------------


def test_the_state_table_covers_every_state_once():
    states, by_key = load_state_names()
    assert {s.file for s in states} == set(get_district_index().states)
    assert by_key[normalise_name("Orissa")] == "Odisha"


def test_a_state_alias_naming_two_states_is_refused(tmp_path):
    states, _ = load_state_names()
    lines = ["states:"]
    for s in states:
        aliases = list(s.aliases) + (["Shared"] if s.file in ("Kerala", "Assam") else [])
        lines.append(f"  - {{file: {s.file!r}, name: {s.name!r}, aliases: {aliases!r}}}")
    path = tmp_path / "states.yaml"
    path.write_text("\n".join(lines), encoding="utf-8")
    with pytest.raises(ValueError, match="names both"):
        RegionResolver(get_district_index(), path)


def test_a_state_missing_from_the_table_is_refused(tmp_path):
    path = tmp_path / "states.yaml"
    path.write_text("states:\n  - {file: Kerala, name: Kerala, aliases: []}\n", encoding="utf-8")
    with pytest.raises(ValueError, match="no entry"):
        load_state_names(path)
