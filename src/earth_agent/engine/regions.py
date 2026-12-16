"""Region resolver: a name as a user wrote it, in; districts to compute over, out (task P2-02).

The resolver's one promise is the product's: **it never guesses.** A name that
matches one answerable district resolves. Anything else comes back as something
the caller has to act on:

* ``AMBIGUOUS`` - the name is real but means more than one place: five district
  names repeat across states (Aurangabad, Balrampur, Bilaspur, Hamirpur,
  Pratapgarh), and ``ambiguous_names.yaml`` holds the ambiguity the boundary file
  cannot see - former names now used by another district (Bijapur), split
  districts (Burdwan, East Sikkim), shared abbreviations (AP). The result
  carries a clarification and its options; each option round-trips, through
  ``to_region()``, to exactly the place it offers.
* ``NOT_FOUND`` - nothing matches exactly. Near misses ("Suratt", "Chattisgar")
  are offered as suggestions, **never** resolved silently: a fuzzy match that is
  right 95% of the time is a confidently wrong number with perfect-looking
  provenance the other 5%.
* ``UNANSWERABLE`` - the place exists but cannot be answered for: a district
  abolished or redrawn since the boundary file was made (ADR 0011), or a state
  containing one. The reason is the district's own, from the change table.

**Exact means exact after normalisation.** ``normalise_name`` folds case,
diacritics, punctuation, "&" and the word "district", and the alias tables add
renames and alternate spellings. That is spelling, not similarity, and it is the
only thing allowed to resolve a name. One thing normalisation must never do is
*drop* a word: a name containing letters outside the Latin alphabet is refused,
because ``normalise_name`` would treat "देहात" in "Kanpur देहात" as punctuation
and resolve the remainder to Kanpur *Nagar*.

**A state is answered only if every one of its districts is.** The derived store
holds answerable districts only (P1-06). A state with a redrawn district inside
it would otherwise be averaged over part of its own area and labelled with its
whole name - the quiet approximation this product exists to refuse. Eleven
states are affected today; ADR 0017 records why and what would lift it.
"""

from __future__ import annotations

import difflib
import re
import unicodedata
from dataclasses import dataclass, field
from enum import StrEnum
from functools import lru_cache
from pathlib import Path

import yaml

from earth_agent.data.boundaries import (
    District,
    DistrictIndex,
    DistrictStatus,
    get_district_index,
    make_district_id,
    normalise_name,
)
from earth_agent.engine.spec import Region, RegionType

__all__ = [
    "FUZZY_CUTOFF",
    "MAX_SUGGESTIONS",
    "Candidate",
    "Clarification",
    "RegionResolver",
    "Resolution",
    "ResolvedRegion",
    "StateName",
    "Status",
    "get_resolver",
    "load_state_names",
    "resolve_region",
]

REFERENCE_DIR = Path(__file__).resolve().parent.parent / "data" / "reference"
STATE_NAMES_PATH = REFERENCE_DIR / "state_names.yaml"
AMBIGUOUS_NAMES_PATH = REFERENCE_DIR / "ambiguous_names.yaml"

#: difflib similarity at or above which a name is worth *suggesting*. Never used
#: to resolve. 0.75 catches one dropped or doubled letter in a six-letter name
#: ("Suratt", "Surt") without suggesting unrelated places.
FUZZY_CUTOFF = 0.75

#: At most this many suggestions. A list of twenty is not a question anyone can answer.
MAX_SUGGESTIONS = 5

#: Words around a state name that do not change which state it is.
_STATE_NOISE = re.compile(
    r"^(?:state of|union territory of|ut of)\s+|\s+(?:state|ut|union territory)$"
)
#: "u p" (from "U.P.") -> "up": a run of single letters is an abbreviation.
_SPACED_LETTERS = re.compile(r"\b(?:[a-z] )+[a-z]\b")


class Status(StrEnum):
    RESOLVED = "resolved"
    AMBIGUOUS = "ambiguous"
    NOT_FOUND = "not_found"
    UNANSWERABLE = "unanswerable"


@dataclass(frozen=True, slots=True)
class StateName:
    """One state as the index spells it, and as a user is shown it."""

    file: str
    name: str
    aliases: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Candidate:
    """A place the user might have meant. Turning one into a spec region is the caller's choice."""

    type: RegionType
    name: str
    state: str | None
    #: "Aurangabad (Bihar)", "Kerala (state)": no commas, so a list of them reads.
    label: str
    #: 1.0 for an exact match; the difflib ratio for a suggestion.
    score: float = 1.0
    district_id: str | None = None

    def to_region(self) -> Region:
        """The spec region that selects exactly this candidate."""
        return Region(name=self.name, type=self.type, state=self.state)


@dataclass(frozen=True, slots=True)
class Clarification:
    """What to ask the user, and the answers they can give."""

    question: str
    options: tuple[Candidate, ...]


@dataclass(frozen=True, slots=True)
class ResolvedRegion:
    """The districts a question is computed over, and how to name them."""

    type: RegionType
    #: The name shown to a user: the current official name where there is one.
    label: str
    state: str
    district_ids: tuple[str, ...]
    #: Boundary caveat codes from every constituent district, deduplicated.
    caveats: tuple[str, ...] = ()
    #: Plain-language notes that must reach the answer card (renames, for now).
    notes: tuple[str, ...] = ()


@dataclass(frozen=True, slots=True)
class Resolution:
    """The resolver's answer. ``region`` is set exactly when ``status`` is RESOLVED."""

    status: Status
    query: Region
    region: ResolvedRegion | None = None
    #: A stable reason code, matching the benchmark's where one applies.
    code: str = ""
    message: str = ""
    clarification: Clarification | None = None
    candidates: tuple[Candidate, ...] = field(default=())

    @property
    def resolved(self) -> bool:
        return self.status is Status.RESOLVED


# --- names ---------------------------------------------------------------------------


def has_non_latin_letters(name: str) -> bool:
    """True if ``name`` holds a letter ``normalise_name`` would silently drop.

    Diacritics on Latin letters are fine ("Sūrat"); a letter from another script
    is not, because normalisation turns it into a word separator.
    """
    folded = unicodedata.normalize("NFKD", name)
    return any(
        unicodedata.category(ch).startswith("L") and not ch.isascii()
        for ch in folded
        if not unicodedata.combining(ch)
    )


def state_key(name: str) -> str:
    """Normalise a state name, also folding "U.P." and "Kerala state"."""
    key = normalise_name(name)
    key = _SPACED_LETTERS.sub(lambda m: m.group(0).replace(" ", ""), key)
    return _STATE_NOISE.sub("", key).strip()


# --- the reference tables ----------------------------------------------------------------


def load_state_names(path: Path = STATE_NAMES_PATH, index: DistrictIndex | None = None):
    """Read the state table and check it against the district index.

    Every state the index holds must be named exactly once; no alias may name
    two states; and no alias may also be a district's name or alias, because a
    name meaning both a state and one of its parts must be asked about, not
    resolved by whichever region type the planner happened to choose. Each
    failure would surface as a real state reported missing or the wrong place
    answered, so each fails here.
    """
    index = index or get_district_index()
    raw = yaml.safe_load(path.read_text(encoding="utf-8"))
    states = [
        StateName(file=e["file"], name=e["name"], aliases=tuple(e.get("aliases") or ()))
        for e in raw["states"]
    ]

    files = [s.file for s in states]
    problems: list[str] = []
    if sorted(files) != sorted(set(files)):
        problems.append("a state appears twice")
    missing = sorted(set(index.states) - set(files))
    extra = sorted(set(files) - set(index.states))
    if missing:
        problems.append(f"states in the district index with no entry: {missing}")
    if extra:
        problems.append(f"entries naming no state in the district index: {extra}")

    district_keys = set()
    for district in index:
        district_keys.add(normalise_name(district.name))
        if district.current_name:
            district_keys.add(normalise_name(district.current_name))
        district_keys.update(index.aliases_for(district.district_id))

    by_key: dict[str, str] = {}
    for state in states:
        for spelling in (state.file, state.name, *state.aliases):
            key = state_key(spelling)
            owner = by_key.setdefault(key, state.file)
            if owner != state.file:
                problems.append(f"{spelling!r} names both {owner!r} and {state.file!r}")
        for alias in state.aliases:
            if normalise_name(alias) in district_keys:
                problems.append(
                    f"state alias {alias!r} is also a district name; a name that means both "
                    "must be asked about, so it cannot be a state alias"
                )
    if problems:
        raise ValueError(f"{path.name}: " + "; ".join(problems))
    return states, by_key


def load_ambiguous_names(
    path: Path, index: DistrictIndex, state_keys: dict[str, str]
) -> tuple[dict[str, tuple[str, ...]], dict[str, tuple[str, ...]]]:
    """``(district_key -> district ids, state_key -> state file names)``, validated."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    problems: list[str] = []

    districts: dict[str, tuple[str, ...]] = {}
    for entry in raw.get("districts") or ():
        ids = tuple(make_district_id(t["state"], t["name"]) for t in entry["targets"])
        unknown = [i for i in ids if i not in index]
        if unknown:
            problems.append(f"{entry['name']!r} targets districts not in the index: {unknown}")
        if len(set(ids)) < 2:
            problems.append(f"{entry['name']!r} has fewer than two targets, so it is not ambiguous")
        districts[normalise_name(entry["name"])] = ids

    states: dict[str, tuple[str, ...]] = {}
    for entry in raw.get("states") or ():
        files = []
        for target in entry["targets"]:
            owner = state_keys.get(state_key(target))
            if owner is None:
                problems.append(f"state {entry['name']!r} targets unknown state {target!r}")
            else:
                files.append(owner)
        key = state_key(entry["name"])
        if key in state_keys:
            problems.append(f"{entry['name']!r} is ambiguous but also a state alias")
        states[key] = tuple(files)

    if problems:
        raise ValueError(f"{path.name}: " + "; ".join(problems))
    return districts, states


# --- the resolver ------------------------------------------------------------------------


class RegionResolver:
    """Resolves spec regions against one district index. Build one per index."""

    def __init__(
        self,
        index: DistrictIndex,
        state_names_path: Path = STATE_NAMES_PATH,
        ambiguous_names_path: Path = AMBIGUOUS_NAMES_PATH,
    ) -> None:
        self.index = index
        states, self._state_key = load_state_names(state_names_path, index)
        self._state_display = {s.file: s.name for s in states}
        self._ask_districts, self._ask_states = load_ambiguous_names(
            ambiguous_names_path, index, self._state_key
        )

        # Every exact spelling of every district: its own name, its aliases, and
        # its current official name. Used for suggestions only.
        self._district_spellings: dict[str, set[str]] = {}
        for district in index:
            for spelling in (
                normalise_name(district.name),
                normalise_name(district.current_name) if district.current_name else "",
                *index.aliases_for(district.district_id),
            ):
                if spelling:
                    self._district_spellings.setdefault(spelling, set()).add(district.district_id)

    # --- public ---------------------------------------------------------------

    def resolve(self, region: Region) -> Resolution:
        if region.type is RegionType.POINT:
            return Resolution(
                Status.UNANSWERABLE,
                region,
                code="sub_grid_scale",
                message="a point is finer than any registered product resolves; "
                "ask about the district or state it lies in",
            )
        for written in (region.name, region.state or ""):
            if has_non_latin_letters(written):
                return Resolution(
                    Status.NOT_FOUND,
                    region,
                    code="region_not_found",
                    message=f"{written!r} contains letters outside the Latin alphabet",
                    clarification=Clarification(
                        f"Please write {written!r} in English (Latin) letters, as it appears in "
                        "official records - for example 'Kanpur Dehat'.",
                        (),
                    ),
                )
        if region.type is RegionType.STATE:
            return self._resolve_state(region)
        return self._resolve_district(region)

    def state_display(self, file_state: str) -> str:
        """The user-facing name for a state as the index spells it."""
        return self._state_display.get(file_state, file_state)

    # --- candidates ----------------------------------------------------------------

    def _district_candidate(self, district: District, score: float = 1.0) -> Candidate:
        state = self.state_display(district.state)
        # A user who typed "Aurangabad" must recognise the option that means it.
        shown = (
            f"{district.current_name} (formerly {district.name})"
            if district.was_renamed
            else district.name
        )
        return Candidate(
            type=RegionType.DISTRICT,
            name=district.current_name or district.name,
            state=state,
            label=f"{shown} ({state})",
            score=score,
            district_id=district.district_id,
        )

    def _state_candidate(self, file_state: str, score: float = 1.0) -> Candidate:
        display = self.state_display(file_state)
        return Candidate(
            type=RegionType.STATE, name=display, state=None, label=f"{display} (state)", score=score
        )

    def _file_state_for(self, state: str) -> str | None:
        return self._state_key.get(state_key(state))

    # --- districts --------------------------------------------------------------

    def _matches(self, name: str) -> tuple[District, ...]:
        """Every district ``name`` can mean: the ask table first, then the index."""
        key = normalise_name(name)
        if key in self._ask_districts:
            return tuple(self.index.get(i) for i in self._ask_districts[key])
        return self.index.lookup(name)

    def _resolve_district(self, region: Region) -> Resolution:
        everywhere = self._matches(region.name)

        if region.state is not None:
            file_state = self._file_state_for(region.state)
            if file_state is None:
                return self._narrowing_state_not_found(region, everywhere)
            matches = tuple(d for d in everywhere if d.state == file_state)
            if not matches:
                elsewhere = tuple(self._district_candidate(d) for d in everywhere)
                if elsewhere:
                    shown = self.state_display(file_state)
                    return Resolution(
                        Status.NOT_FOUND,
                        region,
                        code="region_not_found",
                        message=f"there is no {region.name} in {shown}; the name exists as "
                        + _or_list([c.label for c in elsewhere]),
                        clarification=Clarification(
                            f"There is no {region.name} in {shown}. "
                            f"Did you mean {_or_list([c.label for c in elsewhere])}?",
                            elsewhere,
                        ),
                        candidates=elsewhere,
                    )
                return self._district_not_found(region, prefer_state=file_state)
        else:
            matches = everywhere

        if not matches:
            return self._district_not_found(region)

        if len(matches) > 1:
            options = tuple(
                sorted((self._district_candidate(d) for d in matches), key=lambda c: c.label)
            )
            return Resolution(
                Status.AMBIGUOUS,
                region,
                code="ambiguous_region",
                message=f"{region.name!r} can mean {len(options)} districts: "
                + "; ".join(c.label for c in options),
                clarification=Clarification(
                    f"{region.name} can mean more than one district. "
                    f"Which do you mean: {_or_list([c.label for c in options])}?",
                    options,
                ),
                candidates=options,
            )

        district = matches[0]
        if not district.status.answerable:
            return Resolution(
                Status.UNANSWERABLE,
                region,
                code="boundary_changed",
                message=district.status_reason
                or f"{district.label} cannot be answered for ({district.status.value})",
                candidates=(self._district_candidate(district),),
            )

        notes: list[str] = []
        if district.was_renamed:
            notes.append(
                f"{district.name} was officially renamed {district.current_name}"
                + (f" on {district.renamed_on}" if district.renamed_on else "")
                + "; the boundary is unchanged."
            )
        return Resolution(
            Status.RESOLVED,
            region,
            region=ResolvedRegion(
                type=RegionType.DISTRICT,
                label=f"{district.current_name or district.name}, "
                f"{self.state_display(district.state)}",
                state=self.state_display(district.state),
                district_ids=(district.district_id,),
                caveats=tuple(district.caveats),
                notes=tuple(notes),
            ),
        )

    def _narrowing_state_not_found(
        self, region: Region, everywhere: tuple[District, ...]
    ) -> Resolution:
        """The district name may be fine and the *state* misspelt.

        Every option offered is a district carrying the user's district name -
        never a state, because picking a state option would silently widen a
        district question into a state question.
        """
        assert region.state is not None
        suggested_states = [c.name for c in self._suggest_states(region.state)]
        in_suggested = [d for d in everywhere if self.state_display(d.state) in suggested_states]
        chosen = in_suggested or list(everywhere)
        options = tuple(self._district_candidate(d) for d in chosen)[:MAX_SUGGESTIONS]
        if not options:
            options = self._suggest_districts(region.name)
        question = (
            f"No state is named {region.state!r}. Did you mean {_or_list([c.label for c in options])}?"
            if options
            else f"No state is named {region.state!r}, and no district is named {region.name!r}."
        )
        return Resolution(
            Status.NOT_FOUND,
            region,
            code="region_not_found",
            message=f"no state is named {region.state!r}",
            clarification=Clarification(question, options),
            candidates=options,
        )

    def _district_not_found(self, region: Region, prefer_state: str | None = None) -> Resolution:
        suggestions = self._suggest_districts(region.name, prefer_state)
        # A state written where a district was expected ("rainfall in Kerala
        # district") is a common, honest mistake, and worth naming exactly.
        as_state = self._file_state_for(region.name)
        if as_state is not None:
            suggestions = (self._state_candidate(as_state), *suggestions)
        return _not_found(region, "district", suggestions[:MAX_SUGGESTIONS])

    def _suggest_districts(
        self, name: str, prefer_state: str | None = None
    ) -> tuple[Candidate, ...]:
        key = normalise_name(name)
        scored: dict[str, float] = {}
        for spelling in difflib.get_close_matches(
            key, self._district_spellings, n=MAX_SUGGESTIONS * 4, cutoff=FUZZY_CUTOFF
        ):
            score = difflib.SequenceMatcher(None, key, spelling).ratio()
            for district_id in self._district_spellings[spelling]:
                scored[district_id] = max(scored.get(district_id, 0.0), score)

        def rank(item: tuple[str, float]) -> tuple[bool, float, str]:
            district_id, score = item
            outside = prefer_state is not None and self.index.get(district_id).state != prefer_state
            return (outside, -score, district_id)

        ranked = sorted(scored.items(), key=rank)[:MAX_SUGGESTIONS]
        return tuple(
            self._district_candidate(self.index.get(district_id), round(score, 3))
            for district_id, score in ranked
        )

    # --- states ------------------------------------------------------------------

    def _resolve_state(self, region: Region) -> Resolution:
        key = state_key(region.name)
        if key in self._ask_states:
            options = tuple(self._state_candidate(f) for f in self._ask_states[key])
            return Resolution(
                Status.AMBIGUOUS,
                region,
                code="ambiguous_region",
                message=f"{region.name!r} can mean " + "; ".join(c.label for c in options),
                clarification=Clarification(
                    f"{region.name} can mean more than one state. "
                    f"Which do you mean: {_or_list([c.label for c in options])}?",
                    options,
                ),
                candidates=options,
            )

        file_state = self._file_state_for(region.name)
        if file_state is None:
            return self._state_not_found(region)

        districts = self.index.in_state(file_state)
        display = self.state_display(file_state)
        usable = [d for d in districts if d.status.answerable and d.geometry_hash]
        if len(usable) != len(districts):
            return Resolution(
                Status.UNANSWERABLE,
                region,
                code="state_incomplete",
                message=_state_incomplete_message(display, districts, usable),
                candidates=tuple(
                    self._district_candidate(d) for d in sorted(usable, key=lambda d: d.name)
                ),
            )

        caveats = sorted({code for d in districts for code in d.caveats})
        return Resolution(
            Status.RESOLVED,
            region,
            region=ResolvedRegion(
                type=RegionType.STATE,
                label=display,
                state=display,
                district_ids=tuple(sorted(d.district_id for d in districts)),
                caveats=tuple(caveats),
            ),
        )

    def _suggest_states(self, name: str) -> tuple[Candidate, ...]:
        key = state_key(name)
        seen: dict[str, float] = {}
        for spelling in difflib.get_close_matches(
            key, self._state_key, n=MAX_SUGGESTIONS * 4, cutoff=FUZZY_CUTOFF
        ):
            owner = self._state_key[spelling]
            score = difflib.SequenceMatcher(None, key, spelling).ratio()
            seen[owner] = max(seen.get(owner, 0.0), score)
        ranked = sorted(seen.items(), key=lambda item: (-item[1], item[0]))[:MAX_SUGGESTIONS]
        return tuple(self._state_candidate(owner, round(score, 3)) for owner, score in ranked)

    def _state_not_found(self, region: Region) -> Resolution:
        suggestions = self._suggest_states(region.name)
        # A district written where a state was expected.
        as_district = tuple(self._district_candidate(d) for d in self._matches(region.name))
        merged = (*suggestions, *as_district)[:MAX_SUGGESTIONS]
        return _not_found(region, "state", merged)


def _state_incomplete_message(
    display: str, districts: tuple[District, ...], usable: list[District]
) -> str:
    """Why a state cannot be answered whole, in terms true of *this* state."""
    by_status: dict[DistrictStatus, list[str]] = {}
    for d in districts:
        if not (d.status.answerable and d.geometry_hash):
            by_status.setdefault(d.status, []).append(d.current_name or d.name)
    phrases = {
        DistrictStatus.ABOLISHED: "abolished",
        DistrictStatus.BOUNDARY_CUT: "redrawn",
        DistrictStatus.MISSING: "created after the boundary file, with no polygon",
        DistrictStatus.KEY_DEFECT: "unsound in the boundary file",
        DistrictStatus.SUSPECT: "possibly changed",
    }
    parts = [
        f"{len(names)} {phrases.get(status, status.value)} ({', '.join(sorted(names))})"
        for status, names in sorted(by_status.items(), key=lambda item: item[0].value)
    ]
    current = sum(1 for d in districts if d.status is not DistrictStatus.ABOLISHED)
    message = (
        f"{display} cannot be answered as a whole. Of its {current} current districts, the "
        f"boundary data has changed for some: {'; '.join(parts)}. A figure over the districts "
        f"that remain would describe part of {display} under its whole name."
    )
    if usable:
        message += " Ask about one of its other districts instead."
    else:
        message += f" None of {display}'s districts can be answered today."
    return message


def _or_list(items: list[str]) -> str:
    if len(items) <= 1:
        return "".join(items)
    return ", ".join(items[:-1]) + " or " + items[-1]


def _not_found(region: Region, kind: str, suggestions: tuple[Candidate, ...]) -> Resolution:
    if suggestions:
        question = (
            f"No {kind} is named {region.name!r}. "
            f"Did you mean {_or_list([c.label for c in suggestions])}?"
        )
    else:
        question = f"No {kind} is named {region.name!r}. Which district or state did you mean?"
    return Resolution(
        Status.NOT_FOUND,
        region,
        code="region_not_found",
        message=f"no {kind} is named {region.name!r}",
        clarification=Clarification(question, suggestions),
        candidates=suggestions,
    )


@lru_cache(maxsize=1)
def get_resolver() -> RegionResolver:
    """The process-wide resolver over the committed district index."""
    return RegionResolver(get_district_index())


def resolve_region(region: Region) -> Resolution:
    """Resolve ``region`` against the committed district index."""
    return get_resolver().resolve(region)
