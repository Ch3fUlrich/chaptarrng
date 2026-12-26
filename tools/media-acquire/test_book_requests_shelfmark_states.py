"""Tests for Shelfmark delivery state transitions."""

import pytest

from book_requests_shelfmark import DELIVERED, plan_shelfmark_events


def test_delivered_constant():
    assert DELIVERED == {"downloaded", "imported", "available"}


@pytest.mark.parametrize("delivered_state", ["downloaded", "imported", "available"])
@pytest.mark.parametrize(
    "status,delivery_state",
    [
        ("rejected", "none"),
        ("cancelled", "none"),
        ("fulfilled", "error"),
    ],
)
def test_never_downgrade_delivered_request(delivered_state, status, delivery_state):
    # Requirement 2: never downgrade a delivered request (downloaded, imported, available)
    # when Shelfmark says rejected/cancelled/error
    reqs = [
        {"id": 42, "status": status, "delivery_state": delivery_state, "content_type": "epub", "book_data": None},
    ]
    curr = [
        {"request_key": "shelfmark:req:42", "state": delivered_state, "requester": "u1", "media": "ebook"},
    ]
    events = plan_shelfmark_events(reqs, [], curr)
    assert events == []


@pytest.mark.parametrize("delivered_state", ["downloaded", "imported", "available"])
@pytest.mark.parametrize("final_status", ["error", "cancelled"])
def test_never_downgrade_delivered_direct(delivered_state, final_status):
    # Requirement 2 for direct downloads
    direct = [
        {"task_id": "tid-100", "final_status": final_status, "content_type": "epub", "title": "T", "author": "A"},
    ]
    curr = [
        {"request_key": "shelfmark:dl:tid-100", "state": delivered_state, "requester": "u1", "media": "ebook"},
    ]
    events = plan_shelfmark_events([], direct, curr)
    assert events == []


@pytest.mark.parametrize("in_flight_state", ["requested", "grabbed"])
def test_in_flight_can_transition_to_error_or_rejected(in_flight_state):
    # In-flight requests (not yet delivered) SHOULD transition to rejected or no_source
    reqs = [
        {"id": 1, "status": "rejected", "delivery_state": "none", "content_type": "epub", "book_data": None},
        {"id": 2, "status": "cancelled", "delivery_state": "none", "content_type": "epub", "book_data": None},
        {"id": 3, "status": "fulfilled", "delivery_state": "error", "content_type": "epub", "book_data": None},
    ]
    curr = [
        {"request_key": "shelfmark:req:1", "state": in_flight_state, "requester": "u1", "media": "ebook"},
        {"request_key": "shelfmark:req:2", "state": in_flight_state, "requester": "u1", "media": "ebook"},
        {"request_key": "shelfmark:req:3", "state": in_flight_state, "requester": "u1", "media": "ebook"},
    ]
    events = plan_shelfmark_events(reqs, [], curr)
    ev_map = {e[0]: e[1] for e in events}
    assert ev_map["shelfmark:req:1"] == "rejected"
    assert ev_map["shelfmark:req:2"] == "rejected"
    assert ev_map["shelfmark:req:3"] == "no_source"
