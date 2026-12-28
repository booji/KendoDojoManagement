"""The maintainer script that refreshes the bundled FIK affiliate list (#613).

Parsed against a trimmed, redacted copy of
https://www.kendo-fik.org/organization/affiliate saved in tests/fixtures: the
live page is fetched only when a maintainer runs the script.
"""

import io
from pathlib import Path

import pytest

from app.federations.fik_catalogue import FikAffiliate, load, validate
from scripts import update_fik_affiliates
from scripts.update_fik_affiliates import LayoutError, parse_affiliates

_PAGE = (Path(__file__).parent / "fixtures" / "fik_affiliate_page.html").read_text(
    encoding="utf-8"
)


def _by_key(affiliates: list[FikAffiliate]) -> dict[str, FikAffiliate]:
    return {a.source_key: a for a in affiliates}


def test_parses_every_entry_on_the_saved_page() -> None:
    affiliates = parse_affiliates(_PAGE)

    assert len(affiliates) == 13
    assert _by_key(affiliates)["HU"].name == "Hungarian Kendo, Iaido & Jodo Federation"
    assert _by_key(affiliates)["ZA"].model_dump() == {
        "source_key": "ZA",
        "name": "South African Kendo Federation",
        "iso_code": "ZA",
        "continental_grouping": "Africa",
        "website": "https://www.sakf.co.za",
        "type": "National",
    }


def test_parsed_affiliates_pass_the_schema_check() -> None:
    validate(parse_affiliates(_PAGE))


def test_hawaii_is_a_us_subdivision_and_its_bare_url_gets_https() -> None:
    hawaii = _by_key(parse_affiliates(_PAGE))["US-HI"]

    assert hawaii.name == "Hawaii Kendo Federation"
    assert hawaii.continental_grouping == "Pan-Am"
    assert hawaii.website == "https://www.hawaiikendofederation.org"


def test_special_status_affiliates() -> None:
    affiliates = _by_key(parse_affiliates(_PAGE))

    assert affiliates["AW"].type == "Special Status"
    assert affiliates["MO"].type == "Special Status"
    assert affiliates["MO"].continental_grouping == "Asia"


def test_continental_and_international_bodies_have_no_iso_code() -> None:
    affiliates = _by_key(parse_affiliates(_PAGE))

    assert affiliates["fik"].model_dump() == {
        "source_key": "fik",
        "name": "International Kendo Federation",
        "iso_code": None,
        "continental_grouping": "Global",
        "website": "https://www.kendo-fik.org",
        "type": "Global Body",
    }
    assert affiliates["ekf"].name == "European Kendo Federation"
    assert affiliates["ekf"].type == "Regional Body"
    assert affiliates["ekf"].website == "https://www.ekf-eu.com"
    assert affiliates["lakc"].name == "Latin American Kendo Confederation"
    assert affiliates["lakc"].continental_grouping == "Pan-Am"


def test_homepage_variants() -> None:
    affiliates = _by_key(parse_affiliates(_PAGE))

    assert affiliates["CO"].website == "https://kendocolombia.org/"  # plain text
    assert affiliates["HU"].website == "https://www.kendo.hu"  # first of three
    assert affiliates["CN"].website is None  # no Homepage field at all


def test_no_officials_are_kept() -> None:
    text = repr(parse_affiliates(_PAGE))

    assert "REDACTED" not in text
    assert "President" not in text


def test_unknown_country_heading_fails_loudly() -> None:
    page = _PAGE.replace(">GREAT BRITAIN</h5>", ">ATLANTIS</h5>")

    with pytest.raises(LayoutError, match="ATLANTIS"):
        parse_affiliates(page)


def test_a_page_without_the_list_fails_loudly() -> None:
    with pytest.raises(LayoutError):
        parse_affiliates("<html><body>Maintenance</body></html>")


def test_an_entry_without_a_name_fails_loudly() -> None:
    page = _PAGE.replace(
        "<dt>Name of the organization:</dt>\n<dd>Hungarian Kendo, Iaido &amp; Jodo Federation</dd>",
        "",
        1,
    )
    assert page != _PAGE

    with pytest.raises(LayoutError, match="HUNGARY"):
        parse_affiliates(page)


def test_the_written_file_is_the_list_that_load_reads(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    path = tmp_path / "affiliates.json"
    monkeypatch.setattr(update_fik_affiliates, "CATALOGUE_PATH", path)
    monkeypatch.setattr(
        "urllib.request.urlopen", lambda *_, **__: io.BytesIO(_PAGE.encode())
    )

    update_fik_affiliates.main()

    assert load(path) == parse_affiliates(_PAGE)
    # The layout a maintainer reviews as a diff.
    assert """
  {
    "source_key": "ZA",
    "name": "South African Kendo Federation",
    "iso_code": "ZA",
    "continental_grouping": "Africa",
    "website": "https://www.sakf.co.za",
    "type": "National"
  },
""" in path.read_text(encoding="utf-8")
