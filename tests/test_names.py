"""Rider name handling: comparison normalization and scraper parsing helpers."""
import pytest

from tdf.scoring import _norm
from vuelta.models import VueltaPrediction, VueltaScoring, VueltaStageResult
from vuelta.scoring import score_prediction
from vuelta.scraper import _normalize_type, _parse_result_lines, rider_name


@pytest.mark.parametrize("a, b", [
    ("Pogačar", "Pogacar"),
    ("Tadej Pogačar", "tadej pogacar"),
    ("  Primož Roglič ", "PRIMOZ ROGLIC"),
    ("João Almeida", "Joao Almeida"),
    ("Kévin Vauquelin", "Kevin Vauquelin"),
])
def test_norm_ignores_accents_case_and_surrounding_spaces(a, b):
    assert _norm(a) == _norm(b)


def test_norm_keeps_different_riders_different():
    assert _norm("Jonas Vingegaard") != _norm("Jonas Abrahamsen")


@pytest.mark.parametrize("value", [None, "", "   "])
def test_norm_handles_empty_values(value):
    assert _norm(value) == ""


@pytest.mark.xfail(strict=True, reason="NFKD does not decompose ligatures such as 'æ' into 'ae'")
def test_norm_ligatures_are_a_known_limitation():
    assert _norm("Træen") == _norm("Traen")


def test_accent_insensitive_match_scores_points():
    config = VueltaScoring(points_first=3, points_second=2, points_third=1,
                           points_red=1, points_green=1, points_blue=1, points_white=1)
    result = VueltaStageResult(first_rider="Tadej Pogačar", red_rider="Primož Roglič")
    prediction = VueltaPrediction(pick_winner="tadej pogacar", pick_red="Primoz Roglic")
    assert score_prediction(prediction, result, config) == 3 + 1


@pytest.mark.parametrize("href, display, expected", [
    ("rider/primoz-roglic", "ROGLIČ Primož", "Primož Roglič"),
    ("rider/tadej-pogacar", "POGAČAR Tadej", "Tadej Pogačar"),
    ("rider/wout-van-aert", "VAN AERT Wout", "Wout van Aert"),
    ("rider/finn-fisher-black", "FISHER-BLACK Finn", "Finn Fisher-Black"),
    ("", "Some Rider", "Some Rider"),
])
def test_rider_name_combines_url_order_with_display_accents(href, display, expected):
    assert rider_name(href, display) == expected


def test_parse_result_lines_strips_country_and_time():
    text = ("1. Tadej Pogačar (svn) 4:10:45\n"
            "2. Jonas Vingegaard (den) s.t.\n"
            "3. Remco Evenepoel +0:12\n"
            "Not a result line")
    assert _parse_result_lines(text) == ["Tadej Pogačar", "Jonas Vingegaard", "Remco Evenepoel"]


@pytest.mark.parametrize("raw, expected", [
    ("Flat", "flat"),
    ("hils", "hills"),
    ("Mountains", "mountains"),
    ("ITT", "ITT"),
    ("TTT", "TTT"),
    ("", None),
])
def test_normalize_stage_type(raw, expected):
    assert _normalize_type(raw) == expected
