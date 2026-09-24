"""Payload-shape tests for the collection endpoints."""

from __future__ import annotations

import json
from datetime import datetime
from typing import Any
from uuid import UUID

import httpx

from entrolytics import AsyncEntrolytics, Entrolytics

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
