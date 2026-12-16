"""Provenance and citation builder (task P2-08).

Acceptance: "output validated against CMR metadata for each product" - done
live in ``tools/verify_citations.py`` and recorded in
``docs/research/p2-08-citation-validation.md`` (all three products matched
CMR exactly on 2026-12-16). These tests cover what that live check cannot:
that the BibTeX and APA strings are built correctly from whatever the
registry says, that the card's facts are assembled correctly from a computed
answer, and that a store built from a stale registry is refused rather than
cited from.
"""

from __future__ import annotations

import dataclasses
import datetime as dt

import pytest

from earth_agent.engine.analysis import analyse
from earth_agent.engine.provenance import (
    ProvenanceError,
    apa_citation,
    bibtex_citation,
    build_provenance,
    citation_key,
)
from earth_agent.engine.source import DailyRow, MemorySource
from earth_agent.registry import get_registry

SURAT = "gujarat/surat"
D = dt.date


def row(day, value, token="V07B"):
    return DailyRow(SURAT, day, value, 61, 61, 1.0, token)


def source_with_provenance(short_name: str, variable: str, rows, latest: dt.date | None = None):
    product = get_registry().get(short_name)
    metadata = {
        "short_name": product.short_name,
        "doi": product.doi,
        "collection_version": product.version,
        "boundary_vintage": "2023-07-01",
        "method": "area-weighted mean of intersecting grid cells, weight = ...",
    }
    source = MemorySource(short_name, variable, rows=rows, provenance=metadata)
    if latest is not None:
        source.rows = [*rows, DailyRow(SURAT, latest, 0.0, 1, 1, 1.0, "V07B")]
    return source


def total_result(**overrides):
    rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(5)]
    source = source_with_provenance("GPM_3IMERGDL", "precipitation", rows)
    spec = {
        "variable": "precipitation",
        "operation": "total",
        "region": {"name": "Surat", "type": "district"},
        "period": {"start": "2023-06-01", "end": "2023-06-05"},
    } | overrides
    return analyse(spec, source=source), source


# --- the registry's own three products: BibTeX and APA shape -------------------------


def test_every_registered_product_builds_both_citation_forms():
    for product in get_registry():
        apa = apa_citation(product)
        bib = bibtex_citation(product)
        assert product.doi in apa
        assert product.citation.title in apa  # APA is plain text: no escaping needed
        assert str(product.citation.release_date.year) in apa
        assert product.doi in bib
        assert product.citation.title.replace("_", r"\_") in bib
        assert bib.startswith(f"@misc{{{citation_key(product)},")
        assert bib.rstrip().endswith("}")


def test_citation_keys_are_unique_across_the_registry():
    keys = [citation_key(p) for p in get_registry()]
    assert len(keys) == len(set(keys))


def test_citation_keys_preserve_version_structure_so_near_misses_cannot_collide():
    """'5.1.24' and '5.12.4' must not both strip down to the same key. Found by review:
    the original stripped punctuation outright instead of collapsing it to a separator."""
    from earth_agent.registry import get_registry as _get_registry  # local import, same source

    product = _get_registry().get("M2SDNXSLV")
    variants = [product.model_copy(update={"version": v}) for v in ("5.1.24", "5.12.4", "51.2.4")]
    keys = [citation_key(p) for p in variants]
    assert len(keys) == len(set(keys)), keys
    assert citation_key(product) == "m2sdnxslv-5-12-4"


class TestBibtexEscaping:
    """M2SDNXSLV's own CMR-verified title already contains underscores; this is not
    a hypothetical input. Found by review."""

    def test_the_real_m2sdnxslv_title_is_escaped_not_left_broken(self):
        product = get_registry().get("M2SDNXSLV")
        assert "_" in product.citation.title  # the premise: this product already has the problem
        bib = bibtex_citation(product)
        assert r"\_" in bib
        # No bare, unescaped underscore sits next to ordinary text (a preceding
        # escaped one, "\_", is fine and expected).
        assert "D_2" not in bib

    @pytest.mark.parametrize(
        "raw,escaped", [("&", r"\&"), ("%", r"\%"), ("#", r"\#"), ("_", r"\_")]
    )
    def test_each_special_character_is_escaped_in_every_text_field(self, raw, escaped):
        product = get_registry().get("GPM_3IMERGDL")
        weird = product.model_copy(
            update={
                "citation": product.citation.model_copy(
                    update={"creators": (f"Weird{raw}Name",), "publisher": f"Pub{raw}lisher"}
                )
            }
        )
        bib = bibtex_citation(weird)
        assert f"Weird{escaped}Name" in bib
        assert f"Pub{escaped}lisher" in bib

    def test_the_doi_and_url_fields_are_never_escaped(self):
        """A DOI is an identifier, not prose; escaping a character inside it would corrupt it."""
        product = get_registry().get("GPM_3IMERGDL")
        bib = bibtex_citation(product)
        assert f"doi          = {{{product.doi}}}," in bib
        assert f"url          = {{https://doi.org/{product.doi}}}," in bib


class TestApaAuthorJoining:
    """APA 7 reference-list form: '&' before the last author, Oxford comma for 3+."""

    def make(self, creators):
        # Product/Citation are pydantic models, not stdlib dataclasses: model_copy, not replace.
        product = get_registry().get("GPM_3IMERGDL")
        return product.model_copy(
            update={"citation": product.citation.model_copy(update={"creators": creators})}
        )

    def test_a_single_author(self):
        assert apa_citation(self.make(("Huffman, G.J.",))).startswith("Huffman, G.J. (")

    def test_two_authors_use_an_ampersand(self):
        text = apa_citation(self.make(("Huffman, G.J.", "Tan, J.")))
        assert "Huffman, G.J., & Tan, J. (" in text

    def test_three_or_more_authors_use_a_comma_list_then_an_ampersand(self):
        text = apa_citation(self.make(("Huffman, G.J.", "Stocker, E.F.", "Tan, J.")))
        assert "Huffman, G.J., Stocker, E.F., & Tan, J. (" in text

    def test_bibtex_joins_every_author_with_and(self):
        text = bibtex_citation(self.make(("Huffman, G.J.", "Stocker, E.F.", "Tan, J.")))
        assert "Huffman, G.J. and Stocker, E.F. and Tan, J." in text


def test_an_editor_is_named_in_both_forms_when_the_registry_has_one():
    product = get_registry().get("GPM_3IMERGDL")  # has an editor
    assert product.citation.editor
    assert product.citation.editor in apa_citation(product)
    assert product.citation.editor in bibtex_citation(product)


def test_no_editor_line_appears_when_the_registry_has_none():
    product = get_registry().get("M2SDNXSLV")  # has no editor
    assert product.citation.editor is None
    assert "Edited by" not in apa_citation(product)
    assert "editor" not in bibtex_citation(product)


def test_creators_are_reproduced_verbatim_not_reformatted():
    """CMR's abbreviated, semicolon-delimited form is the authoritative record (ADR 0020);
    this module must not try to expand or reformat it."""
    product = get_registry().get("GPM_3IMERGDL")
    for creator in product.citation.creators:
        assert creator in apa_citation(product)
        assert creator in bibtex_citation(product)


# --- the card, built from a computed answer -------------------------------------------


class TestProvenanceCard:
    def test_the_citable_line_names_short_name_version_and_doi(self):
        result, source = total_result()
        card = build_provenance(result, source)
        assert card.short_name == "GPM_3IMERGDL"
        assert card.collection_version == "07"
        assert card.doi == "10.5067/GPM/IMERGDL/DAY/07"
        assert "GPM_3IMERGDL" in card.citable
        assert "07" in card.citable
        assert card.doi in card.citable

    def test_the_run_and_quality_tier_come_from_the_computed_result_and_registry(self):
        result, source = total_result()
        card = build_provenance(result, source)
        assert card.run == "late"
        assert card.quality_tier == "provisional"

    def test_the_period_label_is_plain_for_a_non_anomaly(self):
        result, source = total_result()
        card = build_provenance(result, source)
        assert card.period_label == "2023-06-01 to 2023-06-05"

    def test_the_period_label_names_the_baseline_kind_for_an_anomaly(self):
        rows = [row(D(2024, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
        for year in range(2014, 2024):
            rows += [row(D(year, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
        source = source_with_provenance("GPM_3IMERGDL", "precipitation", rows)
        result = analyse(
            {
                "variable": "precipitation",
                "operation": "anomaly",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2024-06-01", "end": "2024-06-05"},
                "baseline": {"first_year": 2014, "last_year": 2023, "kind": "trailing"},
            },
            source=source,
        )
        card = build_provenance(result, source)
        assert "2014-2023" in card.period_label
        assert "trailing baseline" in card.period_label

    @pytest.mark.parametrize(
        ("kind", "first", "last", "phrase"),
        [
            ("reference", 2001, 2020, "reference normal"),
            ("explicit", 2005, 2014, "explicit baseline"),
        ],
    )
    def test_the_period_label_names_every_baseline_kind(self, kind, first, last, phrase):
        rows = [row(D(2024, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
        for year in range(first, last + 1):
            rows += [row(D(year, 6, 1) + dt.timedelta(days=i), 10.0) for i in range(5)]
        source = source_with_provenance("GPM_3IMERGDL", "precipitation", rows)
        result = analyse(
            {
                "variable": "precipitation",
                "operation": "anomaly",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2024-06-01", "end": "2024-06-05"},
                "baseline": {"first_year": first, "last_year": last, "kind": kind},
            },
            source=source,
        )
        card = build_provenance(result, source)
        assert f"{first}-{last}" in card.period_label
        assert phrase in card.period_label

    def test_the_boundary_vintage_comes_from_the_store_not_the_registry(self):
        result, source = total_result()
        card = build_provenance(result, source)
        assert card.boundary_vintage == "2023-07-01"

    def test_limitation_codes_are_every_registered_one_not_gated_to_this_answer(self):
        """Unlike the verifier's per-answer caveat gating, the provenance panel discloses
        everything the registry knows about the product, version-token caveat included even
        when this specific answer never crosses the token boundary."""
        result, source = total_result()
        product = get_registry().get("GPM_3IMERGDL")
        card = build_provenance(result, source)
        assert set(card.limitation_codes) == {limitation.code for limitation in product.limitations}
        assert "imerg.late.version_token_change" in card.limitation_codes

    def test_version_tokens_for_a_plain_total_are_just_the_periods(self):
        rows = [row(D(2024, 6, 1), 10.0, token="V07C")]
        source = source_with_provenance("GPM_3IMERGDL", "precipitation", rows)
        result = analyse(
            {
                "variable": "precipitation",
                "operation": "total",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2024-06-01", "end": "2024-06-01"},
            },
            source=source,
        )
        assert build_provenance(result, source).version_tokens == ("V07C",)

    def test_version_tokens_merge_the_period_and_the_baseline_for_an_anomaly(self):
        """Found by review: the previous version of this test built a plain total, so it
        never actually exercised an anomaly's baseline-token merge at all."""
        rows = [row(D(2024, 6, 1), 10.0, token="V07C")]
        for year in range(2014, 2024):
            rows.append(row(D(year, 6, 1), 10.0, token="V07B"))
        source = source_with_provenance("GPM_3IMERGDL", "precipitation", rows)
        result = analyse(
            {
                "variable": "precipitation",
                "operation": "anomaly",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2024-06-01", "end": "2024-06-01"},
                "baseline": {"first_year": 2014, "last_year": 2023, "kind": "trailing"},
            },
            source=source,
        )
        assert result.version_tokens == ("V07C",)  # the query period alone
        assert result.anomaly.baseline_version_tokens == ("V07B",)  # the baseline windows alone
        # The card merges both: a reader must see every token behind the number.
        assert build_provenance(result, source).version_tokens == ("V07B", "V07C")

    def test_an_empty_store_has_no_cutoff_date_and_says_so(self):
        source = source_with_provenance("GPM_3IMERGDL", "precipitation", [])
        rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(5)]
        result = analyse(
            {
                "variable": "precipitation",
                "operation": "total",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2023-06-01", "end": "2023-06-05"},
            },
            source=source_with_provenance("GPM_3IMERGDL", "precipitation", rows),
        )
        card = build_provenance(result, source)
        assert card.data_cutoff is None
        assert "no data" in card.data_cutoff_source

    def test_the_cutoff_date_is_the_stores_latest_day_not_the_querys_end_date(self):
        rows = [row(D(2023, 6, 1) + dt.timedelta(days=i), 5.0) for i in range(5)]
        source = source_with_provenance(
            "GPM_3IMERGDL", "precipitation", rows, latest=D(2026, 12, 1)
        )
        result = analyse(
            {
                "variable": "precipitation",
                "operation": "total",
                "region": {"name": "Surat", "type": "district"},
                "period": {"start": "2023-06-01", "end": "2023-06-05"},
            },
            source=source,
        )
        card = build_provenance(result, source)
        assert card.data_cutoff == D(2026, 12, 1)
        assert card.data_cutoff != result.spec.period.end


# --- the consistency check: a stale store must not be cited from --------------------


def test_a_store_doi_disagreeing_with_the_registry_is_refused():
    result, source = total_result()
    stale = dataclasses.replace(
        result, store_metadata={**result.store_metadata, "doi": "10.5067/SOME/OLD/DOI"}
    )
    with pytest.raises(ProvenanceError, match="doi"):
        build_provenance(stale, source)


def test_a_store_collection_version_disagreeing_with_the_registry_is_refused():
    result, source = total_result()
    stale = dataclasses.replace(
        result, store_metadata={**result.store_metadata, "collection_version": "06"}
    )
    with pytest.raises(ProvenanceError, match="collection_version"):
        build_provenance(stale, source)


def test_a_consistent_store_builds_without_complaint():
    result, source = total_result()
    build_provenance(result, source)  # must not raise


def test_an_explicitly_passed_source_for_the_wrong_product_is_refused():
    """Found by review: build_provenance trusted an explicitly-passed Source without
    checking it matched the result's product/variable, so its latest_day() could silently
    name a cut-off date for a completely different product."""
    result, _ = total_result()  # GPM_3IMERGDL / precipitation
    wrong_source = source_with_provenance("M2SDNXSLV", "T2MMEAN", [])
    with pytest.raises(ProvenanceError, match="wrong product"):
        build_provenance(result, wrong_source)
