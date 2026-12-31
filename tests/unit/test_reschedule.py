from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo

import pytest

from app.services.booking import Scheduler
from app.services.reschedule import parse_reschedule_time, stated_service_day
from app.workflow.graph import ShramiiGraph

KOLKATA = ZoneInfo("Asia/Kolkata")
NOW = datetime(2026, 12, 28, 15, tzinfo=KOLKATA)
TOMORROW = NOW.replace(hour=10) + timedelta(days=1)


@pytest.mark.parametrize("message", [
    "Tomorrow at 10 AM",
    "कल सुबह 10 बजे",
    "Please move it to 2026-12-29 at 10:00",
])
def test_exact_day_and_time(message):
    assert parse_reschedule_time(message, NOW) == TOMORROW


@pytest.mark.parametrize("message", [
    "Tomorrow 10 AM or 11 AM", "Tomorrow around 9", "Tomorrow 11 PM",
    "कल सुबह 10 बजे मत करना", "Today at 10 AM", "2026-02-30 at 10:00",
])
def test_unclear_invalid_and_past_times_abstain(message):
    assert parse_reschedule_time(message, NOW) is None


def test_service_day_rejects_naive_reference_time():
    assert stated_service_day("today", NOW.replace(tzinfo=None)) is None


def test_service_day_and_time_share_kolkata_day_for_aware_utc_reference():
    received_at = datetime(2026, 12, 28, 18, 30, tzinfo=timezone.utc)

    assert stated_service_day("today", received_at) == datetime(2026, 12, 29).date()
    assert parse_reschedule_time("today at 10 AM", received_at) == datetime(
        2026, 12, 29, 10, tzinfo=KOLKATA
    )


def test_simulated_reschedule_only_moves_after_valid_follow_up_and_replays():
    scheduler = Scheduler(clock=lambda: NOW)
    old = scheduler.claim_slot("tech", TOMORROW, "customer", "create").slot
    graph = ShramiiGraph(scheduler=scheduler)
    request = {
        "session_id": "reschedule-window", "channel": "call", "customer_id": "customer",
        "technician_id": "tech", "scheduled_at": TOMORROW, "requested_at": NOW,
        "call_response": {"dtmf": "3", "visit_id": old.slot_id},
    }
    ambiguous = graph.run({
        **request, "raw_message": "Maybe afternoon", "new_scheduled_at": TOMORROW + timedelta(hours=1),
    })
    assert ambiguous.get("_clarification_asked")
    assert scheduler._active_for_technician_at("tech", TOMORROW).status == "confirmed"
    valid = {**request, "raw_message": "कल सुबह 11 बजे"}
    moved = graph.run(valid)
    retry = graph.run(valid)
    assert moved["_booking_mutated"] and not retry["_booking_mutated"]
    assert moved["visit_id"] == retry["visit_id"]
    assert scheduler._active_for_technician_at("tech", TOMORROW).status == "cancelled"


@pytest.mark.parametrize(("text", "day", "hour"), [
    ("tomorrow 10:00", 29, 10),
    ("tomorrow at 1 PM", 29, 13),
    ("kal subah 10 baje", 29, 10),
    ("2026-12-30 13:00", 30, 13),
    ("30 Dec at 13:00 IST", 30, 13),
    ("tomorrow at noon", 29, 12),
])
def test_reviewer_time_variants(text, day, hour):
    assert parse_reschedule_time(text, NOW) == datetime(2026, 12, day, hour, tzinfo=KOLKATA)


@pytest.mark.parametrize("text", [
    "tomorrow 10:60", "tomorrow 110:00", "2026-12-30 06:00",
    "tomorrow 10:00 EST", "31 Nov at 13:00 IST",
    "tomorrow 10:00 and 11:00", "kal subah 10 ya 11 baje",
])
def test_reviewer_rejects_invalid_and_ambiguous_times(text):
    assert parse_reschedule_time(text, NOW) is None
