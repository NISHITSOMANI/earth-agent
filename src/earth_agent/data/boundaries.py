"""District boundaries: the other half of every number this product reports.

A district statistic is *NASA raster x somebody's polygons*. The NASA half is
effectively CC0 and well documented. The polygon half is neither, and ADR 0006
records why: the file we use is CC0-declared, LGD-coded, draws India's full
claimed extent - and has three defects that have to be designed around rather
than patched over.

**The obvious key is not unique.** ``(state_lgd, dist_lgd)`` collides on
``(1, 0)``: Muzaffarabad and Mirpur, both in Jammu & Kashmir, both with no LGD
code because neither is administered by India. A ``UNIQUE`` constraint on that
pair fails at load. So we assign our own key, ``state-slug/district-slug``, and
keep the LGD and Census codes as a non-unique concordance.

**The geometry moves while the key stands still.** Villages and tehsils are
transferred between districts that keep the same LGD code and the same name. A
cache keyed on the code alone would serve a statistic computed for a polygon
that no longer exists, silently - which is exactly the failure this product
claims to catch. So every district carries a hash of its geometry, and the
hashes are committed to the repository: a change in the boundary file then
shows up as a diff in a review, not as a quietly different number.

**The file is stale and cannot be refreshed.** It is a ~2023 vintage. Ladakh has
since gone from 2 districts to 7 and Rajasthan from 50 to 41, and the upstream
service is token-gated, so there is no self-service path to current geometry. We
cannot compute a statistic for a polygon we do not have, so affected districts
are **refused with an explanation**, never approximated. ``district_changes.yaml``
holds what is known; P1-13 completes it.

Loading is split in two on purpose. The attribute index is a small committed CSV
with no geometry, so the API, the tests and CI can all read it without the 34 MB
boundary file and without shapely. Geometry is loaded only by the zonal-statistics
pipeline, which genuinely needs it.
"""

from __future__ import annotations

import csv
import datetime as dt
import re
import unicodedata
from collections.abc import Iterator
from dataclasses import dataclass
from enum import StrEnum
from functools import lru_cache
from pathlib import Path
from typing import TYPE_CHECKING

import yaml

if TYPE_CHECKING:  # pragma: no cover - import only for type checkers
    from shapely.geometry.base import BaseGeometry

__all__ = [
    "BOUNDARY_FILE",
    "BoundaryError",
    "District",
    "DistrictIndex",
    "DistrictStatus",
    "build_index_rows",
    "geometry_hash",
    "get_district_index",
    "load_district_index",
    "load_geometries",
    "normalise_name",
    "slugify",
]

REFERENCE_DIR = Path(__file__).resolve().parent / "reference"
INDEX_PATH = REFERENCE_DIR / "district_index.csv"
ALIASES_PATH = REFERENCE_DIR / "district_aliases.yaml"
CHANGES_PATH = REFERENCE_DIR / "district_changes.yaml"

#: The source polygon file, under ``data/boundaries/``. Never committed.
BOUNDARY_FILE = "LGD_Districts.parquet"

#: Bytes of blake2s digest kept per polygon. 16 bytes is 128 bits, which at 785
#: districts leaves collision probability at the "will not happen" end of
#: negligible, and keeps the committed CSV readable.
HASH_BYTES = 16


class BoundaryError(ValueError):
    """Raised when the district index cannot be loaded or is inconsistent."""


class DistrictStatus(StrEnum):
    """Whether this district can be answered for, and if not, why not.

    Three of the four are refusals with different explanations, and the
    difference matters to a user. "We never had this polygon" and "we have a
    polygon that is now out of date" are not the same apology.
    """

    #: Geometry matches a district that still exists as drawn. Answerable.
    AVAILABLE = "available"
    #: The district was abolished, or its geometry changed, after the file's
    #: vintage. We hold a polygon that no longer describes anything.
    SUPERSEDED = "superseded"
    #: Its state is known to have been reorganised but the affected districts
    #: have not been enumerated yet, so this one cannot be cleared. P1-13.
    SUSPECT = "suspect"
    #: The district exists today but was created after the file's vintage, so
    #: there is no polygon at all. Recorded so the refusal can name it.
    MISSING = "missing"

    @property
    def answerable(self) -> bool:
        return self is DistrictStatus.AVAILABLE


_DIACRITIC_RE = re.compile(r"[̀-ͯ]")
_NOISE_WORDS = re.compile(r"\b(?:district|dist|zilla|zila|jilla|jila)\b")
_NON_ALNUM = re.compile(r"[^a-z0-9]+")


def normalise_name(name: str) -> str:
    """Fold a place name to a comparable form.

    Lower case, no diacritics, ``&`` spelled out, the word "district" and its
    transliterations dropped, everything else reduced to single-spaced
    alphanumerics. This is deliberately *not* fuzzy matching: it collapses
    spelling conventions, not spellings. Fuzzy matching and ambiguity handling
    are P2-02's job, and putting a second, weaker matcher here would mean two
    places deciding what a name means.
    """
    folded = unicodedata.normalize("NFKD", name)
    folded = _DIACRITIC_RE.sub("", folded).lower()
    folded = folded.replace("&", " and ")
    folded = _NON_ALNUM.sub(" ", folded)
    folded = _NOISE_WORDS.sub(" ", folded)
    return " ".join(folded.split())


def slugify(name: str) -> str:
    """A URL-safe, stable token for a name."""
    return normalise_name(name).replace(" ", "-")


def make_district_id(state: str, name: str) -> str:
    """The surrogate key.

    Not ``(state_lgd, dist_lgd)``, which is not unique (ADR 0006). Not the name
    alone, which repeats across states. ``state-slug/district-slug`` is unique
    over all 785 rows, readable in a Parquet file and in a URL, and stable: it
    changes only when the thing it names changes, which is the behaviour we want
    from a key for a polygon that can be redrawn.
    """
    return f"{slugify(state)}/{slugify(name)}"


def geometry_hash(geometry: BaseGeometry) -> str:
    """A stable fingerprint of a polygon.

    Taken from canonically encoded WKB - 2D, ISO flavour, little-endian, no SRID -
    rather than from the bytes as stored, so that a writer that differs only in
    encoding produces the same hash.

    Coordinates are deliberately *not* rounded first. Snapping to a grid with
    ``shapely.set_precision`` was tried and rejected: it takes 16 seconds over
    these 785 polygons, it changed one geometry's type, and it would mask
    centimetre-scale edits. The hash exists to say "this polygon is not the one
    we computed against", and any coordinate change is worth a human look.
    """
    import hashlib

    import shapely

    wkb = shapely.to_wkb(
        geometry,
        output_dimension=2,
        flavor="iso",
        include_srid=False,
        byte_order=1,
    )
    return hashlib.blake2s(wkb, digest_size=HASH_BYTES).hexdigest()


@dataclass(frozen=True, slots=True)
class District:
    """One district as the file draws it, with everything needed to refuse honestly."""

    district_id: str
    name: str
    state: str
    #: The file's own upper-case state spelling, kept for joins back to it.
    state_raw: str
    dist_lgd: int
    state_lgd: int
    stcode11: str
    dtcode11: str
    #: The file's own vintage marker for this row. Mostly ``2011_c``, which is a
    #: warning in itself: the attribute table is keyed to Census 2011 even where
    #: the geometry is newer.
    year_stat: str
    geometry_hash: str
    bbox: tuple[float, float, float, float]
    #: Planar area in square degrees. Not a real area - it is only ever used to
    #: compare polygons with each other, never reported to a user.
    area_deg2: float
    status: DistrictStatus = DistrictStatus.AVAILABLE
    #: Why this district is not answerable, when it is not.
    status_reason: str = ""
    #: Limitation codes that must appear on any answer about this district.
    caveats: tuple[str, ...] = ()
    #: False when India does not administer the territory the polygon covers.
    administered: bool = True

    @property
    def lat_span(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def lon_span(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def label(self) -> str:
        """How this district is named to a user."""
        return f"{self.name}, {self.state}"


def _title_state(raw: str) -> str:
    """``JAMMU & KASHMIR`` -> ``Jammu & Kashmir``; leave real acronyms alone."""
    parts = []
    for word in raw.split():
        if word == "&" or (len(word) <= 3 and word.isupper() and word.isalpha() and word != "AND"):
            parts.append(word)
        else:
            parts.append(word.capitalize() if word.isupper() else word)
    return " ".join(parts)


# --- building the committed index -------------------------------------------


def build_index_rows(boundary_path: Path) -> list[dict[str, str]]:
    """Read the boundary file and produce the rows of the committed index.

    Needs pyarrow and shapely, so it runs on the development machine only. CI
    and the API read the CSV this produces.
    """
    import pyarrow.parquet as pq
    from shapely import from_wkb

    if not boundary_path.is_file():
        raise BoundaryError(
            f"boundary file not found: {boundary_path}\n"
            "Download LGD_Districts.parquet from github.com/ramSeraph/indian_admin_boundaries "
            "into data/boundaries/ (use curl, not Invoke-WebRequest)."
        )

    table = pq.read_table(boundary_path)
    rows: list[dict[str, str]] = []
    for record in table.to_pylist():
        geometry = from_wkb(record["geometry"])
        state_raw = record["stname"].strip()
        name = record["dtname"].strip()
        bbox = record["bbox"]
        rows.append(
            {
                "district_id": make_district_id(state_raw, name),
                "name": name,
                "state": _title_state(state_raw),
                "state_raw": state_raw,
                "dist_lgd": str(record["dist_lgd"]),
                "state_lgd": str(record["state_lgd"]),
                "stcode11": str(record["stcode11"]).strip(),
                "dtcode11": str(record["dtcode11"]).strip(),
                "year_stat": str(record["year_stat"]).strip(),
                "geometry_hash": geometry_hash(geometry),
                "xmin": f"{bbox['xmin']:.6f}",
                "ymin": f"{bbox['ymin']:.6f}",
                "xmax": f"{bbox['xmax']:.6f}",
                "ymax": f"{bbox['ymax']:.6f}",
                "area_deg2": f"{geometry.area:.8f}",
            }
        )
    rows.sort(key=lambda row: row["district_id"])
    return rows


def write_index(rows: list[dict[str, str]], path: Path = INDEX_PATH) -> None:
    """Write the index CSV, with a stable column order and LF line endings."""
    if not rows:
        raise BoundaryError("refusing to write an empty district index")
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8", newline="") as handle:
        writer = csv.DictWriter(handle, fieldnames=list(rows[0]), lineterminator="\n")
        writer.writeheader()
        writer.writerows(rows)


def load_geometries(
    boundary_path: Path | None = None,
    district_ids: set[str] | None = None,
) -> dict[str, BaseGeometry]:
    """Load polygons keyed by district id, optionally only the ones asked for.

    Separate from the index because the index is a 100 KB committed CSV and this
    is a 34 MB read that needs shapely. Only the zonal-statistics pipeline calls it.
    """
    import pyarrow.parquet as pq
    from shapely import from_wkb

    boundary_path = boundary_path or (_boundaries_dir() / BOUNDARY_FILE)
    if not boundary_path.is_file():
        raise BoundaryError(f"boundary file not found: {boundary_path}")

    table = pq.read_table(boundary_path, columns=["stname", "dtname", "geometry"])
    out: dict[str, BaseGeometry] = {}
    for record in table.to_pylist():
        key = make_district_id(record["stname"].strip(), record["dtname"].strip())
        if district_ids is not None and key not in district_ids:
            continue
        out[key] = from_wkb(record["geometry"])
    if district_ids is not None:
        missing = district_ids - out.keys()
        if missing:
            raise BoundaryError(f"no geometry in the boundary file for {sorted(missing)}")
    return out


def _boundaries_dir() -> Path:
    # Imported lazily so that loading the index never pulls in pydantic-settings.
    from earth_agent.config import get_settings

    return get_settings().boundaries_dir


# --- reading the committed index ---------------------------------------------


def _load_aliases(path: Path) -> dict[str, str]:
    """``normalised alias -> district_id``, from the hand-written alias table."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    out: dict[str, str] = {}
    for entry in raw.get("aliases", []):
        canonical = entry["canonical"]
        district_id = make_district_id(canonical["state"], canonical["name"])
        for alias in entry["names"]:
            key = normalise_name(alias)
            if key in out and out[key] != district_id:
                raise BoundaryError(
                    f"alias {alias!r} maps to both {out[key]} and {district_id}; "
                    "an alias that resolves two ways would make the resolver guess"
                )
            out[key] = district_id
    return out


@dataclass(frozen=True, slots=True)
class _Change:
    status: DistrictStatus
    reason: str


def _load_changes(path: Path) -> tuple[dict[str, _Change], list[District], dict]:
    """Post-vintage changes: what is superseded, what is suspect, what is missing."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    by_id: dict[str, _Change] = {}

    for entry in raw.get("superseded", []):
        key = make_district_id(entry["state"], entry["name"])
        by_id[key] = _Change(DistrictStatus.SUPERSEDED, entry["reason"])

    for entry in raw.get("suspect_states", []):
        # Recorded per state rather than per district, because the whole point
        # is that we cannot yet say which districts in it were affected.
        by_id[f"state:{slugify(entry['state'])}"] = _Change(DistrictStatus.SUSPECT, entry["reason"])

    missing: list[District] = []
    for entry in raw.get("missing", []):
        state_raw = entry["state"]
        missing.append(
            District(
                district_id=make_district_id(state_raw, entry["name"]),
                name=entry["name"],
                state=_title_state(state_raw),
                state_raw=state_raw,
                dist_lgd=entry.get("dist_lgd", -1),
                state_lgd=entry.get("state_lgd", -1),
                stcode11="",
                dtcode11="",
                year_stat="",
                geometry_hash="",
                bbox=(0.0, 0.0, 0.0, 0.0),
                area_deg2=0.0,
                status=DistrictStatus.MISSING,
                status_reason=entry["reason"],
            )
        )
    return by_id, missing, raw


class DistrictIndex:
    """Every district the boundary file draws, plus the ones it is missing.

    Lookup returns *all* matches rather than a best guess. Five district names
    repeat across states (Aurangabad, Pratapgarh, Bilaspur, Hamirpur,
    Balrampur), so a bare name is genuinely ambiguous and the caller has to ask.
    Returning a single district here would be the product guessing, which is the
    one thing it promises not to do.
    """

    def __init__(
        self,
        districts: list[District],
        aliases: dict[str, str],
        vintage: dict,
    ) -> None:
        self._by_id = {district.district_id: district for district in districts}
        if len(self._by_id) != len(districts):
            raise BoundaryError("duplicate district ids in the index")
        self._aliases = aliases
        self.vintage = vintage

        self._by_name: dict[str, list[str]] = {}
        for district in districts:
            self._by_name.setdefault(normalise_name(district.name), []).append(district.district_id)

    # --- container behaviour ---------------------------------------------

    def __len__(self) -> int:
        return len(self._by_id)

    def __iter__(self) -> Iterator[District]:
        return iter(self._by_id.values())

    def __contains__(self, district_id: object) -> bool:
        return district_id in self._by_id

    @property
    def answerable(self) -> tuple[District, ...]:
        """The districts a question can actually be answered for."""
        return tuple(d for d in self if d.status.answerable)

    @property
    def states(self) -> tuple[str, ...]:
        return tuple(sorted({district.state for district in self}))

    # --- lookup -----------------------------------------------------------

    def get(self, district_id: str) -> District:
        try:
            return self._by_id[district_id]
        except KeyError:
            raise KeyError(f"no district {district_id!r}") from None

    def lookup(self, name: str, state: str | None = None) -> tuple[District, ...]:
        """Every district matching ``name``, optionally narrowed by state.

        Tries the name as written, then the alias table. Returns a tuple so that
        an ambiguous name is visibly ambiguous rather than silently resolved.
        """
        key = normalise_name(name)
        ids = list(self._by_name.get(key, ()))
        if not ids and key in self._aliases:
            ids = [self._aliases[key]]

        matches = [self._by_id[i] for i in ids if i in self._by_id]
        if state is not None:
            wanted = normalise_name(state)
            matches = [d for d in matches if normalise_name(d.state) == wanted]
        return tuple(matches)

    def resolve(self, name: str, state: str | None = None) -> District:
        """Exactly one district, or an error naming the problem.

        For callers that have already handled ambiguity, or know they are
        looking at an unambiguous name.
        """
        matches = self.lookup(name, state)
        if not matches:
            raise KeyError(f"no district named {name!r}" + (f" in {state}" if state else ""))
        if len(matches) > 1:
            where = ", ".join(sorted(d.state for d in matches))
            raise KeyError(f"{name!r} is ambiguous: it exists in {where}")
        return matches[0]

    def in_state(self, state: str) -> tuple[District, ...]:
        wanted = normalise_name(state)
        return tuple(d for d in self if normalise_name(d.state) == wanted)

    def aliases_for(self, district_id: str) -> tuple[str, ...]:
        return tuple(
            sorted(alias for alias, target in self._aliases.items() if target == district_id)
        )


def load_district_index(
    index_path: Path = INDEX_PATH,
    aliases_path: Path = ALIASES_PATH,
    changes_path: Path = CHANGES_PATH,
) -> DistrictIndex:
    """Read the committed index, apply the change table, and return the index."""
    if not index_path.is_file():
        raise BoundaryError(
            f"district index not found: {index_path}\n"
            "Rebuild it with: python tools/build_district_index.py"
        )

    changes, missing, vintage_raw = _load_changes(changes_path)
    aliases = _load_aliases(aliases_path)
    caveats_by_id = {
        make_district_id(entry["state"], entry["name"]): tuple(entry["caveats"])
        for entry in vintage_raw.get("caveats", [])
    }
    unadministered = {
        make_district_id(entry["state"], entry["name"])
        for entry in vintage_raw.get("unadministered", [])
    }

    districts: list[District] = []
    with index_path.open(encoding="utf-8", newline="") as handle:
        for row in csv.DictReader(handle):
            district_id = row["district_id"]
            change = changes.get(district_id) or changes.get(
                f"state:{district_id.split('/', 1)[0]}"
            )
            districts.append(
                District(
                    district_id=district_id,
                    name=row["name"],
                    state=row["state"],
                    state_raw=row["state_raw"],
                    dist_lgd=int(row["dist_lgd"]),
                    state_lgd=int(row["state_lgd"]),
                    stcode11=row["stcode11"],
                    dtcode11=row["dtcode11"],
                    year_stat=row["year_stat"],
                    geometry_hash=row["geometry_hash"],
                    bbox=(
                        float(row["xmin"]),
                        float(row["ymin"]),
                        float(row["xmax"]),
                        float(row["ymax"]),
                    ),
                    area_deg2=float(row["area_deg2"]),
                    status=change.status if change else DistrictStatus.AVAILABLE,
                    status_reason=change.reason if change else "",
                    caveats=caveats_by_id.get(district_id, ()),
                    administered=district_id not in unadministered,
                )
            )

    if not districts:
        raise BoundaryError(f"district index at {index_path} is empty")

    # An alias or a change entry naming a district that does not exist is dead
    # weight at best and a silent refusal that never fires at worst, so both are
    # checked here rather than discovered by a user getting the wrong answer.
    known = {district.district_id for district in districts}
    dangling = sorted({target for target in aliases.values() if target not in known})
    if dangling:
        raise BoundaryError(
            f"{len(dangling)} alias target(s) name no district in the index: {dangling}"
        )
    for source, label in ((caveats_by_id, "caveat"), (unadministered, "unadministered")):
        stray = sorted(set(source) - known)
        if stray:
            raise BoundaryError(f"{label} entries name no district in the index: {stray}")
    stray_changes = sorted(
        key for key in changes if not key.startswith("state:") and key not in known
    )
    if stray_changes:
        raise BoundaryError(f"change entries name no district in the index: {stray_changes}")

    vintage = {
        "vintage": vintage_raw.get("vintage"),
        "source": vintage_raw.get("source"),
        "licence": vintage_raw.get("licence"),
        "completeness": vintage_raw.get("completeness"),
        "completed_by": vintage_raw.get("completed_by"),
        "checked_on": vintage_raw.get("checked_on"),
    }
    return DistrictIndex(districts + missing, aliases, vintage)


@lru_cache(maxsize=1)
def get_district_index() -> DistrictIndex:
    """The process-wide district index, loaded once."""
    return load_district_index()


def default_boundary_path() -> Path:
    return _boundaries_dir() / BOUNDARY_FILE


def index_is_current(boundary_path: Path | None = None) -> list[str]:
    """Compare the committed index against the real boundary file.

    Returns a list of problems, empty when they agree. This is the check that
    makes the committed hashes worth having: if the upstream file is replaced,
    the geometry hashes change and this reports exactly which districts moved.
    """
    boundary_path = boundary_path or default_boundary_path()
    actual = {row["district_id"]: row for row in build_index_rows(boundary_path)}
    with INDEX_PATH.open(encoding="utf-8", newline="") as handle:
        committed = {row["district_id"]: row for row in csv.DictReader(handle)}

    problems = []
    for gone in sorted(committed.keys() - actual.keys()):
        problems.append(f"{gone}: in the committed index but not in the boundary file")
    for added in sorted(actual.keys() - committed.keys()):
        problems.append(f"{added}: in the boundary file but not in the committed index")
    for district_id in sorted(committed.keys() & actual.keys()):
        if committed[district_id]["geometry_hash"] != actual[district_id]["geometry_hash"]:
            problems.append(
                f"{district_id}: geometry changed "
                f"({committed[district_id]['geometry_hash']} -> "
                f"{actual[district_id]['geometry_hash']})"
            )
    return problems


def vintage_age_days(index: DistrictIndex, today: dt.date) -> int | None:
    """How old the boundary vintage is, in days, for the answer card."""
    vintage = index.vintage.get("vintage")
    if not vintage:
        return None
    return (today - dt.date.fromisoformat(str(vintage))).days
