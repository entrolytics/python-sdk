"""Payload-shape tests for the collection endpoints."""

from __future__ import annotations

import json
from datetime import UTC, datetime, tzinfo
from typing import Any, Self
from uuid import UUID

import httpx
import pytest

import entrolytics.client as client_module
from entrolytics import AsyncEntrolytics, Entrolytics
from entrolytics.client import _derive_session_id, _derive_visitor_id

WEBSITE_ID = "6f1c7c8e-5d3b-4f5a-9d1e-2b6f0c9a7e41"


def _recording_transport(bodies: list[dict[str, Any]]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        bodies.append(json.loads(request.content))
        return httpx.Response(202)

    return httpx.MockTransport(handler)


def _sync_client(bodies: list[dict[str, Any]]) -> Entrolytics:
    client = Entrolytics(api_key="ent_test", host="https://api.example.test")
    client._client = httpx.Client(base_url=client.host, transport=_recording_transport(bodies))
    return client


def _assert_event_identity(payload: dict[str, Any]) -> None:
    UUID(payload["eventId"])
    assert datetime.fromisoformat(payload["timestamp"]).utcoffset() is not None


def test_track_vital_sends_event_id_timestamp_and_absolute_url() -> None:
    bodies: list[dict[str, Any]] = []
    client = _sync_client(bodies)

    client.track_vital(WEBSITE_ID, "LCP", 1200.0, "good", path="/pricing")

    payload = bodies[0]
    _assert_event_identity(payload)
    assert payload["url"] == "https://api.example.test/vital"
    assert payload["metricName"] == "LCP"


def test_track_form_event_sends_event_id_and_timestamp() -> None:
    bodies: list[dict[str, Any]] = []
    client = _sync_client(bodies)

    client.track_form_event(WEBSITE_ID, "start", "signup", "/signup")

    _assert_event_identity(bodies[0])
    assert bodies[0]["formId"] == "signup"


def test_visitor_id_is_stable_per_client_and_overridable() -> None:
    bodies: list[dict[str, Any]] = []
    client = _sync_client(bodies)
    caller_visitor = "0b8f6a52-3c1d-4e7f-8a9b-1c2d3e4f5a6b"

    client.track(WEBSITE_ID, "signup")
    client.page_view(WEBSITE_ID, "/pricing")
    client.identify(WEBSITE_ID, "user-1")
    client.track_vital(WEBSITE_ID, "CLS", 0.1, "good")
    client.track_form_event(WEBSITE_ID, "submit", "signup", "/signup")
    client.track(WEBSITE_ID, "signup", visitor_id=caller_visitor)

    assert {body["visitorId"] for body in bodies[:5]} == {client.visitor_id}
    assert bodies[5]["visitorId"] == caller_visitor
    assert len({body["eventId"] for body in bodies}) == len(bodies)


async def test_async_client_sends_event_id_timestamp_and_stable_visitor() -> None:
    bodies: list[dict[str, Any]] = []
    client = AsyncEntrolytics(api_key="ent_test", host="https://api.example.test")
    client._client = httpx.AsyncClient(base_url=client.host, transport=_recording_transport(bodies))

    await client.track_vital(WEBSITE_ID, "INP", 80.0, "good")
    await client.track_form_event(WEBSITE_ID, "start", "signup", "/signup")
    await client.close()

    for payload in bodies:
        _assert_event_identity(payload)
        assert payload["visitorId"] == client.visitor_id


def _recording_requests(requests: list[httpx.Request]) -> httpx.MockTransport:
    def handler(request: httpx.Request) -> httpx.Response:
        requests.append(request)
        return httpx.Response(202)

    return httpx.MockTransport(handler)


def test_request_bound_events_identify_each_visitor_across_clients() -> None:
    # Django's helpers build a new client per call; the visitor must not change with it.
    requests: list[httpx.Request] = []

    def fresh_client() -> Entrolytics:
        client = Entrolytics(api_key="ent_test", host="https://api.example.test")
        client._client = httpx.Client(base_url=client.host, transport=_recording_requests(requests))
        return client

    browser = "Mozilla/5.0 (Macintosh) Safari/605.1.15"
    fresh_client().page_view(WEBSITE_ID, "/", ip_address="203.0.113.7", user_agent=browser)
    fresh_client().track(WEBSITE_ID, "signup", ip_address="203.0.113.7", user_agent=browser)
    fresh_client().page_view(WEBSITE_ID, "/", ip_address="198.51.100.4", user_agent=browser)

    visitors = [json.loads(request.content)["visitorId"] for request in requests]
    assert visitors[0] == visitors[1]
    assert visitors[2] != visitors[0]
    assert UUID(visitors[0]).version == 4


def test_visitor_user_agent_is_forwarded_for_bot_screening() -> None:
    requests: list[httpx.Request] = []
    client = Entrolytics(api_key="ent_test", host="https://api.example.test")
    client._client = httpx.Client(base_url=client.host, transport=_recording_requests(requests))
    crawler = "Googlebot/2.1 (+http://www.google.com/bot.html)"

    client.page_view(WEBSITE_ID, "/", ip_address="203.0.113.7", user_agent=crawler)

    headers = requests[0].headers
    assert headers["X-Forwarded-User-Agent"] == crawler
    assert headers["X-Forwarded-For"] == "203.0.113.7"
    assert headers["User-Agent"] != crawler


IP = "203.0.113.7"
BROWSER = "Mozilla/5.0 (Macintosh) Safari/605.1.15"
# Shared with every Entrolytics SDK: key ent_test, WEBSITE_ID, IP and BROWSER.
VISITOR_2026_09_24 = "cb36ddfc-3c30-41b4-8d6a-f3928d890509"
SESSION_2026_09_24T14_30 = "6e75928f-813d-49ee-a4dc-5d2e299d7eb2"
SESSION_2026_09_24T15_00 = "f656564a-ee6c-4cc1-8309-0b69c73bfd3d"
WINDOWS = [
    (datetime(2026, 9, 24, 14, 30, 0, tzinfo=UTC), SESSION_2026_09_24T14_30),
    (datetime(2026, 9, 24, 14, 47, 0, tzinfo=UTC), SESSION_2026_09_24T14_30),
    (datetime(2026, 9, 24, 14, 59, 59, tzinfo=UTC), SESSION_2026_09_24T14_30),
    (datetime(2026, 9, 24, 15, 0, 0, tzinfo=UTC), SESSION_2026_09_24T15_00),
]


def _freeze_clock(monkeypatch: pytest.MonkeyPatch, moment: datetime) -> None:
    class FrozenDatetime(datetime):
        @classmethod
        def now(cls, tz: tzinfo | None = None) -> Self:
            return cls.fromtimestamp(moment.timestamp(), tz)

    monkeypatch.setattr(client_module, "datetime", FrozenDatetime)


def test_derived_ids_match_the_cross_sdk_vectors() -> None:
    day = datetime(2026, 9, 24, tzinfo=UTC)
    assert _derive_visitor_id("ent_test", WEBSITE_ID, IP, BROWSER, day) == VISITOR_2026_09_24

    for moment, expected in WINDOWS:
        assert _derive_session_id("ent_test", WEBSITE_ID, IP, BROWSER, moment) == expected


def test_request_bound_events_share_a_session_per_30_minute_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bodies: list[dict[str, Any]] = []
    client = _sync_client(bodies)

    for moment, _ in WINDOWS:
        _freeze_clock(monkeypatch, moment)
        client.page_view(WEBSITE_ID, "/", ip_address=IP, user_agent=BROWSER)
        client.track(WEBSITE_ID, "signup", ip_address=IP, user_agent=BROWSER)

    assert [body["sessionId"] for body in bodies] == [
        expected for _, expected in WINDOWS for _ in range(2)
    ]
    assert bodies[0]["timestamp"] == "2026-09-24T14:30:00+00:00"


async def test_async_request_bound_events_share_a_session_per_30_minute_window(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    bodies: list[dict[str, Any]] = []
    client = AsyncEntrolytics(api_key="ent_test", host="https://api.example.test")
    client._client = httpx.AsyncClient(base_url=client.host, transport=_recording_transport(bodies))

    for moment, _ in WINDOWS:
        _freeze_clock(monkeypatch, moment)
        await client.page_view(WEBSITE_ID, "/", ip_address=IP, user_agent=BROWSER)
        await client.track(WEBSITE_ID, "signup", ip_address=IP, user_agent=BROWSER)
    await client.close()

    assert [body["sessionId"] for body in bodies] == [
        expected for _, expected in WINDOWS for _ in range(2)
    ]


def test_explicit_session_id_wins_and_no_visitor_context_keeps_a_new_id_per_call() -> None:
    bodies: list[dict[str, Any]] = []
    client = _sync_client(bodies)
    caller_session = "1d2c3b4a-5f6e-4d7c-8b9a-0f1e2d3c4b5a"

    client.track(WEBSITE_ID, "signup", session_id=caller_session, ip_address=IP, user_agent=BROWSER)
    client.track(WEBSITE_ID, "signup")
    client.track(WEBSITE_ID, "signup")

    assert bodies[0]["sessionId"] == caller_session
    assert bodies[1]["sessionId"] != bodies[2]["sessionId"]


CALLER_VISITOR = "0b8f6a52-3c1d-4e7f-8a9b-1c2d3e4f5a6b"


def test_collect_events_declare_how_long_the_visitor_id_lasts() -> None:
    bodies: list[dict[str, Any]] = []
    client = _sync_client(bodies)

    client.page_view(WEBSITE_ID, "/", ip_address=IP, user_agent=BROWSER)
    client.track(WEBSITE_ID, "signup", user_agent=BROWSER)
    client.track(WEBSITE_ID, "signup", visitor_id=CALLER_VISITOR, ip_address=IP)
    client.identify(WEBSITE_ID, "user-1", visitor_id=CALLER_VISITOR)
    client.track(WEBSITE_ID, "signup")
    client.page_view(WEBSITE_ID, "/")
    client.identify(WEBSITE_ID, "user-1")
    client.track_vital(WEBSITE_ID, "CLS", 0.1, "good", visitor_id=CALLER_VISITOR)
    client.track_form_event(WEBSITE_ID, "submit", "signup", "/signup", visitor_id=CALLER_VISITOR)

    assert [body.get("visitorIdScope") for body in bodies[:7]] == [
        "daily",
        "daily",
        "persistent",
        "persistent",
        None,
        None,
        None,
    ]
    # /collect/vitals and /collect/forms do not accept the field.
    assert all("visitorIdScope" not in body for body in bodies[7:])


async def test_async_collect_events_declare_how_long_the_visitor_id_lasts() -> None:
    bodies: list[dict[str, Any]] = []
    client = AsyncEntrolytics(api_key="ent_test", host="https://api.example.test")
    client._client = httpx.AsyncClient(base_url=client.host, transport=_recording_transport(bodies))

    await client.page_view(WEBSITE_ID, "/", ip_address=IP, user_agent=BROWSER)
    await client.track(WEBSITE_ID, "signup", visitor_id=CALLER_VISITOR)
    await client.identify(WEBSITE_ID, "user-1", visitor_id=CALLER_VISITOR)
    await client.track(WEBSITE_ID, "signup")
    await client.identify(WEBSITE_ID, "user-1")
    await client.close()

    assert [body.get("visitorIdScope") for body in bodies] == [
        "daily",
        "persistent",
        "persistent",
        None,
        None,
    ]


def test_flask_page_views_carry_a_daily_visitor_id() -> None:
    from flask import Flask

    from entrolytics.flask import FlaskEntrolytics

    app = Flask(__name__)
    app.config.update(
        ENTROLYTICS_WEBSITE_ID=WEBSITE_ID,
        ENTROLYTICS_API_KEY="ent_test",
        ENTROLYTICS_HOST="https://api.example.test",
        ENTROLYTICS_AUTO_TRACK=True,
    )
    extension = FlaskEntrolytics(app)
    bodies: list[dict[str, Any]] = []
    assert extension.client is not None
    extension.client._client = httpx.Client(
        base_url="https://api.example.test", transport=_recording_transport(bodies)
    )
    app.add_url_rule("/", "index", lambda: "ok")

    app.test_client().get("/", headers={"User-Agent": BROWSER, "X-Forwarded-For": IP})

    assert bodies[0]["visitorIdScope"] == "daily"
