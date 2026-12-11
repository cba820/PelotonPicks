"""Scoring rules for both competitions."""
from datetime import date, datetime

import pytest

from tdf import scoring as tdf_scoring
from tdf.extensions import db
from tdf.models import Prediction, Stage, StageResult
from vuelta import scoring as vuelta_scoring
from vuelta.models import (
    VueltaPrediction,
    VueltaScoring,
    VueltaStage,
    VueltaStageResult,
)

PODIUM = {
    "first_rider": "Jonas Vingegaard",
    "second_rider": "Tadej Pogačar",
    "third_rider": "Remco Evenepoel",
}


# ---------------------------------------------------------------------------
# Tour de France 2026 (archived): fixed 3/2/1 + 1 point per jersey
# ---------------------------------------------------------------------------

def _tdf_result(**overrides):
    values = {**PODIUM, "yellow_rider": "Jonas Vingegaard", "green_rider": "Jasper Philipsen",
              "polka_rider": "Lenny Martinez", "white_rider": "Remco Evenepoel"}
    values.update(overrides)
    return StageResult(**values)


@pytest.mark.parametrize("pick, expected", [
    ("Jonas Vingegaard", 3),
    ("Tadej Pogačar", 2),
    ("Remco Evenepoel", 1),
    ("Wout van Aert", 0),
    (None, 0),
])
def test_tdf_stage_podium_points(pick, expected):
    assert tdf_scoring.score_prediction(Prediction(pick_winner=pick), _tdf_result()) == expected


def test_tdf_each_jersey_adds_one_point():
    prediction = Prediction(pick_winner="Nobody", pick_yellow="Jonas Vingegaard",
                            pick_green="Jasper Philipsen", pick_polka="Lenny Martinez",
                            pick_white="Remco Evenepoel")
    assert tdf_scoring.score_prediction(prediction, _tdf_result()) == 4


def test_tdf_full_house_is_seven_points():
    prediction = Prediction(pick_winner="Jonas Vingegaard", pick_yellow="Jonas Vingegaard",
                            pick_green="Jasper Philipsen", pick_polka="Lenny Martinez",
                            pick_white="Remco Evenepoel")
    assert tdf_scoring.score_prediction(prediction, _tdf_result()) == 7


def test_tdf_missing_jersey_result_scores_nothing():
    prediction = Prediction(pick_winner="Nobody", pick_white="Remco Evenepoel")
    assert tdf_scoring.score_prediction(prediction, _tdf_result(white_rider=None)) == 0


def test_tdf_no_result_scores_zero():
    assert tdf_scoring.score_prediction(Prediction(pick_winner="Jonas Vingegaard"), None) == 0


def test_tdf_recompute_stage_points_updates_stored_points(app, make_user):
    user_id = make_user("tdfplayer")
    with app.app_context():
        stage = Stage(number=99, date=date(2026, 7, 30),
                      start_time=datetime(2026, 7, 30, 7, 0), is_finished=True)
        db.session.add(stage)
        db.session.flush()
        prediction = Prediction(user_id=user_id, stage_id=stage.id,
                                pick_winner="tadej pogacar", points=0)
        db.session.add_all([prediction, StageResult(stage=stage, **PODIUM)])
        db.session.commit()

        tdf_scoring.recompute_stage_points(stage)

        assert db.session.get(Prediction, prediction.id).points == 2


# ---------------------------------------------------------------------------
# La Vuelta 2026: points configurable by the admin
# ---------------------------------------------------------------------------

def _scoring(**overrides):
    values = {"points_first": 3, "points_second": 2, "points_third": 1,
              "points_red": 1, "points_green": 1, "points_blue": 1, "points_white": 1}
    values.update(overrides)
    return VueltaScoring(**values)


def _vuelta_result(**overrides):
    values = {**PODIUM, "red_rider": "Jonas Vingegaard", "green_rider": "Mads Pedersen",
              "blue_rider": "Jay Vine", "white_rider": "Isaac del Toro"}
    values.update(overrides)
    return VueltaStageResult(**values)


@pytest.mark.parametrize("pick, expected", [
    ("Jonas Vingegaard", 3),
    ("Tadej Pogačar", 2),
    ("Remco Evenepoel", 1),
    ("Primož Roglič", 0),
])
def test_vuelta_default_podium_points(pick, expected):
    prediction = VueltaPrediction(pick_winner=pick)
    assert vuelta_scoring.score_prediction(prediction, _vuelta_result(), _scoring()) == expected


def test_vuelta_custom_points_per_place_and_jersey():
    config = _scoring(points_first=10, points_red=4, points_blue=7)
    prediction = VueltaPrediction(pick_winner="Jonas Vingegaard", pick_red="Jonas Vingegaard",
                                  pick_green="Wrong Rider", pick_blue="Jay Vine")
    assert vuelta_scoring.score_prediction(prediction, _vuelta_result(), config) == 10 + 4 + 7


def test_vuelta_zero_disables_a_prize():
    config = _scoring(points_first=0, points_green=0)
    prediction = VueltaPrediction(pick_winner="Jonas Vingegaard", pick_green="Mads Pedersen",
                                  pick_white="Isaac del Toro")
    assert vuelta_scoring.score_prediction(prediction, _vuelta_result(), config) == 1


def test_vuelta_max_stage_points_is_winner_plus_four_jerseys():
    assert _scoring().max_stage_points == 3 + 4
    assert _scoring(points_first=5, points_white=0).max_stage_points == 5 + 3


def test_vuelta_prediction_detail_explains_points():
    prediction = VueltaPrediction(pick_winner="Tadej Pogačar", pick_red="Jonas Vingegaard")
    rows = vuelta_scoring.prediction_detail(prediction, _vuelta_result(), _scoring())
    assert rows[0]["hit"] and rows[0]["place"] == "2º" and rows[0]["points"] == 2
    assert [row["points"] for row in rows[1:]] == [1, 0, 0, 0]
    assert sum(row["points"] for row in rows) == 3


def test_vuelta_saving_scoring_recalculates_finished_stages(app, make_user):
    from vuelta.updater import close_stage_manual, save_scoring

    user_id = make_user("vueltaplayer")
    with app.app_context():
        stage = VueltaStage.query.filter_by(number=1).one()
        prediction = VueltaPrediction(user_id=user_id, stage_id=stage.id,
                                      pick_winner="Jonas Vingegaard",
                                      pick_red="Jonas Vingegaard")
        db.session.add(prediction)
        db.session.commit()

        close_stage_manual(stage, {**PODIUM, "red_rider": "Jonas Vingegaard"})
        assert db.session.get(VueltaPrediction, prediction.id).points == 3 + 1

        message, ok = save_scoring({"points_first": "10", "points_red": "0"})
        assert ok, message
        assert db.session.get(VueltaPrediction, prediction.id).points == 10
        assert vuelta_scoring.ranking()[0]["points"] == 10


@pytest.mark.parametrize("form", [
    {"points_first": "abc"},
    {"points_second": "100"},
    {"points_third": "-1"},
])
def test_vuelta_invalid_scoring_is_rejected_and_nothing_changes(app, form):
    from vuelta.updater import save_scoring

    with app.app_context():
        message, ok = save_scoring({**form, "points_red": "9"})
        assert not ok
        assert VueltaScoring.get().points_red == 1


def test_vuelta_ranking_shares_position_on_ties_and_hides_blocked_users(app, make_user):
    alice = make_user("alice")
    bob = make_user("bob")
    carol = make_user("carol")
    make_user("spammer", blocked=True)
    with app.app_context():
        stage = VueltaStage.query.filter_by(number=1).one()
        stage.is_finished = True
        for user_id, points in ((alice, 5), (bob, 5), (carol, 2)):
            db.session.add(VueltaPrediction(user_id=user_id, stage_id=stage.id,
                                            pick_winner="x", points=points))
        db.session.commit()

        rows = {row["user"].username: row for row in vuelta_scoring.ranking()}

    assert "spammer" not in rows
    assert rows["alice"]["position"] == rows["bob"]["position"] == 1
    assert rows["carol"]["position"] == 3
    assert rows["alice"]["played"] == 1
