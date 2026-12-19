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
    "BOUNDARY_ATTRIBUTION",
    "BOUNDARY_FILE",
    "BoundaryError",
    "District",
    "DistrictIndex",
    "DistrictStatus",
    "PublicationMode",
    "build_index_rows",
    "geometry_hash",
    "get_district_index",
    "load_district_index",
    "load_geometries",
    "may_publish",
    "normalise_name",
    "require_publishable",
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

    The three refusals are kept apart because the apology differs, and a user can
    tell which one they are reading. "This district was abolished", "this
    district still exists but we hold its old shape" and "this district was
    created after our boundary data" are three different statements, and only the
    second one is invisible to a check on names and codes.
    """

    #: Geometry matches a district that still exists as drawn. Answerable.
    AVAILABLE = "available"
    #: Abolished since the file's vintage: the polygon describes nothing.
    ABOLISHED = "abolished"
    #: Still exists under the same name and LGD code, but territory was carved
    #: out of it, so the polygon over-covers. The largest group, and the one a
    #: code-level diff cannot find, because nothing about the key changed.
    BOUNDARY_CUT = "boundary_cut"
    #: The row itself is unsound, independently of any change: a key that belongs
    #: to another state's district, or a Census unit LGD never carried.
    KEY_DEFECT = "key_defect"
    #: Known to exist today, with no polygon here at all.
    MISSING = "missing"
    #: Its state is known to have changed but the affected districts have not been
    #: enumerated. Unused since P1-13 enumerated them; kept because the next
    #: reorganisation will need it before the enumeration catches up.
    SUSPECT = "suspect"

    @property
    def answerable(self) -> bool:
        return self is DistrictStatus.AVAILABLE


class PublicationMode(StrEnum):
    """The three different things "publishing a boundary" can mean.

    India's statutes do not treat these alike, and neither may we. Writing the
    distinction into a document would not stop a later phase shipping the
    polygons in an export, so it is written here, where a call site has to name
    which one it is doing. See ADR 0012.
    """

    #: A number keyed to a district name. Not a map of India under the DST
    #: Guidelines or the Criminal Law Amendment Act, and not regulated by either.
    #: This is the product's main output, and it ships.
    STATISTICS = "statistics"
    #: A rendered map or web map. Squarely within DST Guidelines clause 8(xiii)
    #: and CLA 1961 s.2(2). Permitted only from a source whose depiction and
    #: licence are both settled, which the current layer's is not.
    MAP = "map"
    #: The polygons themselves, offered for download. What the Survey of India
    #: Copyright Policy and the portal's cart terms actually speak against.
    GEOMETRY = "geometry"
    #: Holding geometry and computing with it. Expressly free under clause
    #: 8(ii)(1): storage and processing need no approval at all.
    INTERNAL = "internal"


#: What each mode is permitted to do today, and why not where it is not. Flipping
#: MAP or GEOMETRY to permitted is a decision with a paper trail behind it
#: (ADR 0012), not a code change somebody makes while adding a feature.
#:
#: MAP was flipped on 2026-12-19 by the owner's decision, recorded with its
#: risks in ADR 0043: the explorer draws the district map from this layer,
#: which shows India's full claimed extent, with the attribution and a "not an
#: authenticated Survey of India map" notice on every view. GEOMETRY stays
#: refused: the browser gets a simplified, projected drawing, never the polygons.
_PUBLICATION_RULES: dict[PublicationMode, str] = {
    PublicationMode.STATISTICS: "",
    PublicationMode.INTERNAL: "",
    PublicationMode.MAP: "",
    PublicationMode.GEOMETRY: (
        "The boundary polygons are not ours to redistribute. The Survey of India "
        "Copyright Policy prohibits reproduction without written permission, and the "
        "portal's cart terms include an undertaking not to resell the data. Serving "
        "statistics computed FROM the geometry is a different act and is permitted. "
        "See ADR 0012."
    ),
}


def may_publish(mode: PublicationMode) -> str:
    """Empty string when this is permitted today, or the reason it is not.

    Returns a reason rather than raising, so a caller can surface it to a user as
    an honest explanation instead of a stack trace.
    """
    return _PUBLICATION_RULES[mode]


def require_publishable(mode: PublicationMode) -> None:
    """Raise unless ``mode`` is permitted. For call sites that cannot continue."""
    reason = may_publish(mode)
    if reason:
        raise BoundaryError(f"refusing to publish boundary data as {mode.value}: {reason}")


#: Attribution accompanying any boundary-derived figure or map, under every
#: reading of the terms. It costs nothing and is required on all of them.
BOUNDARY_ATTRIBUTION = (
    "District boundaries: LGD_Districts (ramSeraph/indian_admin_boundaries, CC0 1.0), "
    "derived from the Local Government Directory. Vintage approximately 2023-07; "
    "districts changed since then are refused rather than approximated."
)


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
    #: The district's current official name, when it has been renamed since the
    #: file was made. A rename changes no geometry, so a renamed district stays
    #: answerable and simply says so.
    current_name: str = ""
    #: When that rename took effect.
    renamed_on: str = ""

    @property
    def lat_span(self) -> float:
        return self.bbox[3] - self.bbox[1]

    @property
    def lon_span(self) -> float:
        return self.bbox[2] - self.bbox[0]

    @property
    def label(self) -> str:
        """How this district is named to a user: its current name, where it has one."""
        return f"{self.current_name or self.name}, {self.state}"

    @property
    def was_renamed(self) -> bool:
        return bool(self.current_name) and self.current_name != self.name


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
    """What the change table says about one district."""

    status: DistrictStatus
    reason: str
    current_name: str = ""
    renamed_on: str = ""


def _fill(template: str, entry: dict) -> str:
    try:
        return template.format(**entry)
    except (KeyError, IndexError):
        return template


def _load_changes(path: Path) -> tuple[dict[str, _Change], list[District], dict]:
    """Post-vintage changes, in the four kinds the refusal messages distinguish."""
    raw = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
    by_id: dict[str, _Change] = {}

    def key(entry: dict) -> str:
        return make_district_id(entry["state"], entry["name"])

    abolished_defaults = raw.get("abolished_defaults") or {}
    for entry in raw.get("abolished", []):
        reason = entry.get("reason") or abolished_defaults.get("reason", "")
        authority = entry.get("authority") or abolished_defaults.get("authority", "")
        by_id[key(entry)] = _Change(
            DistrictStatus.ABOLISHED,
            f"{reason} Abolished {entry['effective']}. {authority}".strip(),
        )

    cut_reasons = raw.get("boundary_cut_reasons") or {}
    for entry in raw.get("boundary_cut", []):
        district_id = key(entry)
        # Most specific first: the district, then its state, then a generic line.
        reason = (
            entry.get("reason")
            or cut_reasons.get(district_id)
            or cut_reasons.get(district_id.split("/", 1)[0])
            or (
                "Territory was carved out of this district after the boundary file "
                "was made, so the polygon stored here covers more ground than the "
                "district does today."
            )
        )
        by_id[district_id] = _Change(DistrictStatus.BOUNDARY_CUT, reason)

    for entry in raw.get("key_defect", []):
        by_id[key(entry)] = _Change(DistrictStatus.KEY_DEFECT, entry["reason"])

    for entry in raw.get("renamed", []):
        district_id = key(entry)
        # A rename changes no geometry, so it must not override a real refusal.
        if district_id in by_id:
            continue
        by_id[district_id] = _Change(
            DistrictStatus.AVAILABLE,
            "",
            current_name=entry.get("new_name", ""),
            renamed_on=str(entry.get("effective", "")),
        )

    for entry in raw.get("suspect_states", []):
        by_id[f"state:{slugify(entry['state'])}"] = _Change(DistrictStatus.SUSPECT, entry["reason"])

    template = raw.get("missing_reason_template", "")
    missing: list[District] = []
    for entry in raw.get("missing", []):
        state_raw = entry["state"]
        missing.append(
            District(
                district_id=key(entry),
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
                status_reason=entry.get("reason") or _fill(template, entry),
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
                    current_name=change.current_name if change else "",
                    renamed_on=change.renamed_on if change else "",
                )
            )

    if not districts:
        raise BoundaryError(f"district index at {index_path} is empty")

    # A district's CURRENT official name is aliased automatically from the change
    # table rather than copied into the alias file. Copying would mean two places
    # to update and one of them eventually forgotten - and the failure would be
    # silent: a user asking for "Sribhumi" would be told no such district exists,
    # when we hold its polygon and it is perfectly answerable.
    for district in districts:
        if not district.was_renamed:
            continue
        alias = normalise_name(district.current_name)
        if alias not in aliases:
            aliases[alias] = district.district_id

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
