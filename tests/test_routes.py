"""Smoke tests for the HTTP routes, using a temporary SQLite database."""
from datetime import timedelta

import pytest

from tdf.extensions import db
from tdf.models import User
from vuelta.models import VueltaPrediction, VueltaStage

from .conftest import PROMOTED_ADMIN_EMAIL, login

PARTICIPANT_PAGES = [
    "/dashboard",
    "/etapas-pasadas",
    "/proximas-etapas",
    "/posiciones",
    "/estadisticas",
    "/reglas",
    "/etapa/1",
]

ADMIN_GET_PAGES = ["/admin/", "/admin/usuarios"]
ADMIN_POST_ACTIONS = ["/admin/actualizar", "/admin/inscritos", "/admin/reabrir-votacion",
                      "/admin/puntajes", "/admin/etapa/1", "/admin/usuarios/1/bloqueo"]
ARCHIVE_PAGES = ["/archivo/tdf2026/dashboard", "/archivo/tdf2026/ranking",
                 "/archivo/tdf2026/admin/"]


def test_app_starts_with_seeded_data(app):
    with app.app_context():
        assert VueltaStage.query.count() == 21
        assert User.query.filter_by(is_admin=True).count() == 1


def test_root_redirects_anonymous_users_to_login(client):
    response = client.get("/")
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/login")


@pytest.mark.parametrize("path", PARTICIPANT_PAGES + ADMIN_GET_PAGES + ["/ceremonia/datos"])
def test_protected_pages_require_login(client, path):
    response = client.get(path)
    assert response.status_code == 302
    assert "/login" in response.headers["Location"]


@pytest.mark.parametrize("path", ["/login", "/register"])
def test_auth_pages_render(client, path):
    assert client.get(path).status_code == 200


def test_register_logs_in_and_redirects_to_dashboard(app, client):
    response = client.post("/register", data={
        "username": "newrider", "email": "NewRider@Example.com",
        "password": "secret123", "password2": "secret123",
    })
    assert response.status_code == 302
    assert response.headers["Location"].endswith("/dashboard")
    assert client.get("/dashboard").status_code == 200

    with app.app_context():
        user = User.query.filter_by(username="newrider").one()
        assert user.email == "newrider@example.com"
        assert not user.is_admin


@pytest.mark.parametrize("form", [
    {"username": "ab", "email": "a@example.com", "password": "secret123", "password2": "secret123"},
    {"username": "valid", "email": "not-an-email", "password": "secret123",
     "password2": "secret123"},
    {"username": "valid", "email": "a@example.com", "password": "123", "password2": "123"},
    {"username": "valid", "email": "a@example.com", "password": "secret123",
     "password2": "different"},
])
def test_register_rejects_invalid_input(app, client, form):
    response = client.post("/register", data=form)
    assert response.status_code == 200
    with app.app_context():
        assert User.query.filter_by(username=form["username"]).first() is None


def test_register_rejects_duplicate_username(client, make_user):
    make_user("taken")
    response = client.post("/register", data={
        "username": "taken", "email": "other@example.com",
        "password": "secret123", "password2": "secret123",
    })
    assert response.status_code == 200


def test_admin_emails_are_promoted_on_register(app, client):
    client.post("/register", data={
        "username": "organizer", "email": PROMOTED_ADMIN_EMAIL,
        "password": "secret123", "password2": "secret123",
    })
    with app.app_context():
        assert User.query.filter_by(username="organizer").one().is_admin


def test_login_with_username_or_email_and_logout(client, make_user):
    make_user("rider", "secret123")

    response = login(client, "rider", "secret123")
    assert response.status_code == 302
    assert client.get("/dashboard").status_code == 200

    assert client.get("/logout").status_code == 302
    assert client.get("/dashboard").status_code == 302

    assert login(client, "rider@example.com", "secret123").status_code == 302


def test_login_with_wrong_password_fails(client, make_user):
    make_user("rider", "secret123")
    response = login(client, "rider", "wrong-password")
    assert response.status_code == 200
    assert client.get("/dashboard").status_code == 302


def test_blocked_user_cannot_log_in(client, make_user):
    make_user("blocked", "secret123", blocked=True)
    response = login(client, "blocked", "secret123")
    assert response.status_code == 200
    assert client.get("/dashboard").status_code == 302


@pytest.mark.parametrize("path", PARTICIPANT_PAGES)
def test_participant_pages_render(user_client, path):
    assert user_client.get(path).status_code == 200


def test_ceremony_data_is_hidden_until_the_race_is_over(user_client):
    response = user_client.get("/ceremonia/datos")
    assert response.status_code == 200
    assert response.get_json() == {"ready": False, "preview": False}


@pytest.mark.parametrize("path", ADMIN_GET_PAGES)
def test_admin_pages_are_forbidden_for_participants(user_client, path):
    assert user_client.get(path).status_code == 403


@pytest.mark.parametrize("path", ADMIN_POST_ACTIONS)
def test_admin_actions_are_forbidden_for_participants(user_client, path):
    assert user_client.post(path).status_code == 403


@pytest.mark.parametrize("path", ARCHIVE_PAGES)
def test_tour_archive_is_hidden_from_participants(user_client, path):
    assert user_client.get(path).status_code == 404


@pytest.mark.parametrize("path", ADMIN_GET_PAGES + ARCHIVE_PAGES + ["/reglas"])
def test_admin_can_open_admin_pages_and_archive(admin_client, path):
    assert admin_client.get(path).status_code == 200


def test_admin_gets_ceremony_preview(admin_client):
    payload = admin_client.get("/ceremonia/datos").get_json()
    assert payload["ready"] is False
    assert payload["preview"] is True
    assert "podium" in payload


def test_bet_is_saved_while_the_stage_is_open(app, user_client, open_stage):
    response = user_client.post(f"/apostar/{open_stage}", data={
        "pick_winner": "Tadej Pogačar", "pick_red": "Primož Roglič",
    })
    assert response.status_code == 302
    with app.app_context():
        prediction = VueltaPrediction.query.filter_by(stage_id=open_stage).one()
        assert prediction.pick_winner == "Tadej Pogačar"
        assert prediction.pick_red == "Primož Roglič"
        assert prediction.pick_green is None


def test_bet_requires_a_stage_winner(app, user_client, open_stage):
    user_client.post(f"/apostar/{open_stage}", data={"pick_red": "Primož Roglič"})
    with app.app_context():
        assert VueltaPrediction.query.count() == 0


def test_bet_is_rejected_after_the_deadline(app, user_client, open_stage):
    from vuelta.timeutils import now_local

    with app.app_context():
        stage = db.session.get(VueltaStage, open_stage)
        stage.start_time = now_local() + timedelta(minutes=30)  # closes 1 h before start
        db.session.commit()

    user_client.post(f"/apostar/{open_stage}", data={"pick_winner": "Tadej Pogačar"})
    with app.app_context():
        assert VueltaPrediction.query.count() == 0


def test_poller_update_closes_stage_and_scores_with_mocked_scraper(app, make_user, monkeypatch):
    import vuelta.scraper
    from vuelta.timeutils import now_local
    from vuelta.updater import update_results

    monkeypatch.setattr(vuelta.scraper, "scrape_results", lambda number: {
        "first_rider": "Tadej Pogačar", "second_rider": "Jonas Vingegaard",
        "third_rider": "Primož Roglič", "red_rider": "Tadej Pogačar",
        "green_rider": None, "blue_rider": None, "white_rider": None,
    } if number == 1 else None)

    user_id = make_user("bettor")
    with app.app_context():
        stage = VueltaStage.query.filter_by(number=1).one()
        stage.start_time = now_local() - timedelta(hours=6)
        db.session.add(VueltaPrediction(user_id=user_id, stage_id=stage.id,
                                        pick_winner="Tadej Pogacar", pick_red="Tadej Pogacar"))
        db.session.commit()

        message = update_results()

        stage = VueltaStage.query.filter_by(number=1).one()
        assert "#1" in message
        assert stage.is_finished
        assert stage.result.green_rider is None
        assert VueltaPrediction.query.one().points == 3 + 1
