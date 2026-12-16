"""Provenance and citation: everything an answer card must show about its source (task P2-08).

:func:`build_provenance` turns a computed :class:`~earth_agent.engine.analysis.AnalysisResult`
into a :class:`ProvenanceCard`: dataset short name, version, DOI, run type,
date range, data cut-off date, method, a BibTeX entry and an APA-style
citation. This is what U2 of the implementation plan requires on every answer.

**Citation facts come from the registry, not from the store.** The derived
store's embedded metadata (``AnalysisResult.store_metadata``) carries the
facts that vary per build - short name, collection version, DOI, run, method,
boundary vintage - and this module reads those, as `ADR 0018
<../../../docs/decisions/0018-analysis-and-anomaly-engine.md>`_ already
established for the method string. Full bibliographic detail - creators,
publisher, release date, editor - lives only in the registry's
:class:`~earth_agent.registry.schema.Citation`, taken verbatim from CMR's
``CollectionCitations`` field (ADR 0020 records today's live comparison
against CMR for all three registered products). Building a provenance card
checks that the two sources agree on the facts they share - short name, DOI,
collection version - and refuses rather than silently trusting one over the
other if they do not; a store built from an older registry would otherwise
cite the wrong DOI with nothing to catch it.

**"Data cut-off date" is the store's own latest day, not the query's end
date.** A question about 2015 and a question asked today both draw from the
same store, and a reader deciding how current the *product* is needs to know
how current the *store* is - not reread it off the one query that happened to
be asked. It comes from :meth:`~earth_agent.engine.source.Source.latest_day`,
the same store the answer itself was read from, so it can never name a day
the Source does not actually hold.

See `ADR 0020 <../../../docs/decisions/0020-provenance-and-citations.md>`_.
"""

from __future__ import annotations

import datetime as dt
import re
from dataclasses import dataclass
from typing import TYPE_CHECKING

from earth_agent.engine.spec import BaselineKind, Operation

if TYPE_CHECKING:  # pragma: no cover
    from earth_agent.engine.analysis import AnalysisResult
    from earth_agent.engine.source import Source
    from earth_agent.registry.schema import Citation, Product

__all__ = [
    "ProvenanceCard",
    "ProvenanceError",
    "apa_citation",
    "bibtex_citation",
    "build_provenance",
    "citation_key",
]


class ProvenanceError(RuntimeError):
    """The store's embedded provenance disagrees with the registry it was built from."""


#: Fields the derived store embeds that must match the registry's current
#: entry for the same product. Checked at build time, not assumed.
_SHARED_FIELDS: tuple[tuple[str, str], ...] = (
    ("short_name", "short_name"),
    ("doi", "doi"),
    ("collection_version", "version"),
)


@dataclass(frozen=True, slots=True)
class ProvenanceCard:
    """Everything U2 requires on an answer card about where its number came from."""

    short_name: str
    title: str
    collection_version: str
    doi: str
    run: str
    quality_tier: str
    variable: str
    native_units: str
    display_units: str
    #: The period this specific answer covers, human-readable.
    period_label: str
    #: The newest day the store holds for this product, or ``None`` when unknown.
    data_cutoff: dt.date | None
    #: Where ``data_cutoff`` came from, so "unknown" is never silently blank.
    data_cutoff_source: str
    method: str
    boundary_vintage: str | None
    #: Every processing-run token actually read for this answer.
    version_tokens: tuple[str, ...]
    #: Registry limitation codes for this product and variable, full disclosure -
    #: every one the registry declares, not gated to this specific computation
    #: the way :func:`earth_agent.engine.verify.verify` gates them for an
    #: answer's caveats. A provenance panel documents the product; it is not
    #: judging one number.
    limitation_codes: tuple[str, ...]
    bibtex: str
    apa: str

    @property
    def citable(self) -> str:
        """One line: short name, version and DOI - the minimum U2 and ADR 0005 require."""
        return f"{self.short_name} v{self.collection_version} (DOI: {self.doi})"


# --- building the card -------------------------------------------------------------


def _check_consistency(store_metadata: dict, product: Product) -> None:
    mismatches = [
        f"{store_field}={store_metadata.get(store_field)!r} vs "
        f"registry.{registry_field}={getattr(product, registry_field)!r}"
        for store_field, registry_field in _SHARED_FIELDS
        if store_metadata.get(store_field) != getattr(product, registry_field)
    ]
    if mismatches:
        raise ProvenanceError(
            "the derived store's embedded provenance disagrees with the current registry "
            f"entry for {product.short_name}: {'; '.join(mismatches)}. The store was built "
            "from an older or different registry; rebuild it before citing from it."
        )


def _period_label(result: AnalysisResult) -> str:
    label = result.spec.period.label
    if result.spec.operation is not Operation.ANOMALY or result.anomaly is None:
        return label
    baseline = result.anomaly.baseline
    kind = {
        BaselineKind.REFERENCE: "the reference normal",
        BaselineKind.TRAILING: "a trailing baseline",
        BaselineKind.EXPLICIT: "an explicit baseline",
    }[baseline.kind]
    return f"{label}, against {baseline.label} ({kind})"


def build_provenance(result: AnalysisResult, source: Source | None = None) -> ProvenanceCard:
    """The provenance card for ``result``. Raises :class:`ProvenanceError` on a stale store."""
    from earth_agent.engine.analysis import open_source
    from earth_agent.registry import get_registry

    product = get_registry().get(result.product)
    _check_consistency(result.store_metadata, product)

    if source is None:
        source = open_source(result.spec)
    elif (source.short_name, source.variable) != (product.short_name, result.variable):
        raise ProvenanceError(
            f"this answer is for {product.short_name}/{result.variable}, but the Source "
            f"passed in holds {source.short_name}/{source.variable}; its latest_day() would "
            "name a cut-off date for the wrong product"
        )
    cutoff = source.latest_day()
    cutoff_source = (
        f"latest day held by the {result.product} derived store"
        if cutoff is not None
        else f"the {result.product} derived store holds no data for this variable"
    )

    all_tokens = set(result.version_tokens)
    if result.anomaly is not None:
        all_tokens |= set(result.anomaly.baseline_version_tokens)

    return ProvenanceCard(
        short_name=product.short_name,
        title=product.citation.title,
        collection_version=product.version,
        doi=product.doi,
        run=result.run,
        quality_tier=product.quality_tier.value,
        variable=result.variable,
        native_units=result.native_units,
        display_units=result.units,
        period_label=_period_label(result),
        data_cutoff=cutoff,
        data_cutoff_source=cutoff_source,
        method=result.method,
        boundary_vintage=result.store_metadata.get("boundary_vintage"),
        version_tokens=tuple(sorted(all_tokens)),
        limitation_codes=tuple(limitation.code for limitation in product.limitations),
        bibtex=bibtex_citation(product),
        apa=apa_citation(product),
    )


# --- citations ----------------------------------------------------------------------


#: A run of anything that is not a letter or digit becomes one hyphen, rather
#: than vanishing: "5.1.24" and "5.12.4" must not both become "5124". Found
#: by review - the original stripped punctuation outright, which is not
#: injective over version strings.
_NOT_ALNUM = re.compile(r"[^a-z0-9]+")


def citation_key(product: Product) -> str:
    """A BibTeX key: short name and version, lower-cased, punctuation collapsed to hyphens."""
    version = _NOT_ALNUM.sub("-", product.version.lower()).strip("-")
    return f"{product.short_name.lower()}-{version}" if version else product.short_name.lower()


def _apa_authors(creators: tuple[str, ...]) -> str:
    """APA 7 reference-list author form: an ampersand before the last name, Oxford comma for 3+.

    ``creators`` arrive already ``"Last, F."``-formatted, which is exactly what
    CMR's own ``CollectionCitations[0].Creator`` field gives (ADR 0020) - not
    reformatted here, because CMR's abbreviated form is the authoritative
    record, and inventing a fuller one would be a different kind of wrong.
    """
    if len(creators) == 1:
        return creators[0]
    if len(creators) == 2:
        return f"{creators[0]}, & {creators[1]}"
    return ", ".join(creators[:-1]) + f", & {creators[-1]}"


def apa_citation(product: Product) -> str:
    """APA-style reference-list entry, per ESDS-RFC-055 (phase0-findings.md section 2.1).

    NASA's own GES DISC citation examples place "Edited by {editor}" between the
    title and the publisher, ahead of strict APA 7's own placement for an edited
    work; followed here, since the house style this product cites against is
    GES DISC's, not a generic APA dataset template.
    """
    citation: Citation = product.citation
    authors = _apa_authors(citation.creators)
    edited_by = f"Edited by {citation.editor}. " if citation.editor else ""
    return (
        f"{authors} ({citation.release_date.year}). {citation.title} "
        f"(Version {citation.version}) [Data set]. {edited_by}{citation.publisher}. "
        f"https://doi.org/{product.doi}"
    )


#: Characters BibTeX/LaTeX treat specially in ordinary text, and how to write
#: each one literally. Backslash is listed first and handled as a single pass
#: over the original string (one dict lookup per character, never a sequence
#: of ``str.replace`` calls), so escaping never escapes its own escapes.
_BIBTEX_ESCAPES: dict[str, str] = {
    "\\": r"\textbackslash{}",
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
}


def _escape_bibtex(text: str) -> str:
    """Make ``text`` safe to appear as literal BibTeX/LaTeX text.

    Not cosmetic: M2SDNXSLV's own CMR-verified title contains four
    underscores (``statD_2d_slv_Nx``), which breaks LaTeX compilation
    ("Missing $ inserted") if written unescaped - found by review, on a title
    this module already ships, not a hypothetical one.
    """
    return "".join(_BIBTEX_ESCAPES.get(ch, ch) for ch in text)


def bibtex_citation(product: Product) -> str:
    """A ``@misc`` BibTeX entry. NASA data citations have no canonical BibTeX type.

    Every field is escaped except ``doi`` and ``url``: a DOI is an identifier,
    not prose, and escaping a character inside it would corrupt it rather than
    protect it.
    """
    citation: Citation = product.citation
    lines = [
        f"@misc{{{citation_key(product)},",
        f"  author       = {{{' and '.join(_escape_bibtex(c) for c in citation.creators)}}},",
        f"  title        = {{{{{_escape_bibtex(citation.title)}}}}},",
        f"  year         = {{{citation.release_date.year}}},",
        f"  publisher    = {{{_escape_bibtex(citation.publisher)}}},",
        f"  address      = {{{_escape_bibtex(citation.release_place)}}},",
        f"  version      = {{{_escape_bibtex(citation.version)}}},",
        f"  doi          = {{{product.doi}}},",
        f"  url          = {{https://doi.org/{product.doi}}},",
    ]
    if citation.editor:
        lines.append(f"  editor       = {{{_escape_bibtex(citation.editor)}}},")
    lines[-1] = lines[-1].rstrip(",")
    lines.append("}")
    return "\n".join(lines)
