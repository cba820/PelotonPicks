"""Chile timezone handling and the betting window."""
from datetime import date, datetime, timedelta

import pytest

from tdf.models import Stage
from tdf.timeutils import LOCAL_TZ, now_local
from vuelta.models import VueltaStage
from vuelta.seed import STAGES_2026
from vuelta.timeutils import europe_to_local


def test_local_timezone_is_chile():
    assert str(LOCAL_TZ) == "America/Santiago"


def test_now_local_is_naive_chile_time():
    value = now_local()
    assert value.tzinfo is None
    reference = datetime.now(LOCAL_TZ).replace(tzinfo=None)
    assert abs(reference - value) < timedelta(seconds=5)


@pytest.mark.parametrize("month, day, expected_hour", [
    (8, 22, 7),   # August: Spain UTC+2, Chile UTC-4 -> 6 h difference
    (9, 5, 7),    # last day before the Chilean DST change
    (9, 6, 8),    # Chile moves to UTC-3 on Sunday 6 September 2026 -> 5 h difference
    (9, 13, 8),   # final stage
])
def test_europe_start_converted_to_chile_across_dst_change(month, day, expected_hour):
    assert europe_to_local(2026, month, day) == datetime(2026, month, day, expected_hour, 0)


def test_europe_to_local_accepts_explicit_hour():
    assert europe_to_local(2026, 8, 30, 12, 30) == datetime(2026, 8, 30, 6, 30)


def test_embedded_calendar_spans_the_dst_change():
    dates = [date(2026, month, day) for _, month, day, *_ in STAGES_2026]
    assert len(dates) == 21
    assert dates[0] == date(2026, 8, 22) and dates[-1] == date(2026, 9, 13)
    assert date(2026, 9, 6) in dates


@pytest.fixture(params=[VueltaStage, Stage], ids=["vuelta", "tdf"])
def stage(request):
    """A stage on 6 September 2026 starting at 08:00 Chile time."""
    return request.param(number=15, date=date(2026, 9, 6),
                         start_time=datetime(2026, 9, 6, 8, 0), is_finished=False)


def test_betting_opens_at_midnight_the_day_before(stage):
    assert stage.voting_opens == datetime(2026, 9, 5, 0, 0)


def test_betting_closes_one_hour_before_start(stage):
    assert stage.voting_deadline == datetime(2026, 9, 6, 7, 0)


@pytest.mark.parametrize("now, is_open, status", [
    (datetime(2026, 9, 4, 23, 59), False, "upcoming"),
    (datetime(2026, 9, 5, 0, 0), True, "open"),
    (datetime(2026, 9, 6, 6, 59), True, "open"),
    (datetime(2026, 9, 6, 7, 0), False, "closed"),
    (datetime(2026, 9, 6, 12, 0), False, "closed"),
])
def test_betting_window_boundaries(stage, now, is_open, status):
    assert stage.is_open_for_voting(now) is is_open
    assert stage.status(now) == status


def test_finished_stage_is_never_open(stage):
    stage.is_finished = True
    assert stage.is_open_for_voting(datetime(2026, 9, 5, 12, 0)) is False
    assert stage.status(datetime(2026, 9, 5, 12, 0)) == "finished"
