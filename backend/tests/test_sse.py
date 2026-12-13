import json
import asyncio

import pytest

from app.services.events import emit
from app.worker import run_once


pytestmark = pytest.mark.anyio


def parse_events(body):
    for frame in body.strip().split("\n\n"):
        if not frame:
            continue
        fields = dict(line.split(": ", 1) for line in frame.splitlines())
        yield int(fields["id"]), fields["event"], json.loads(fields["data"])


async def test_live_stream_delivers_all_events_and_closes(client, queued_run, session_factory, settings):
    async with asyncio.timeout(15):
        response, _ = await asyncio.gather(
            client.get(f"/runs/{queued_run}/events"),
            asyncio.to_thread(run_once, session_factory, settings),
        )
    assert response.status_code == 200
    assert response.headers["content-type"].startswith("text/event-stream")
    events = list(parse_events(response.text))
    assert [seq for seq, _, _ in events] == list(range(1, len(events) + 1))
    assert all(name == "progress" and event["seq"] == seq for seq, name, event in events)
    assert all(event["level"] == "info" for _, _, event in events)
    assert all(event["run_id"] == queued_run and event["timestamp"].endswith("Z") for _, _, event in events)
    assert events[0][2]["status"] == "queued" and events[-1][2]["status"] == "completed"


@pytest.mark.parametrize(
    ("query", "header", "expected"),
    [("", {}, [1, 2, 3, 4, 5]), ("?after_seq=3", {}, [4, 5]),
     ("?after_seq=1", {"Last-Event-ID": "3"}, [4, 5]), ("?after_seq=5", {}, [])],
)
async def test_terminal_replay(client, queued_run, session_factory, query, header, expected):
    with session_factory.begin() as session:
        for status in ("planning", "coding", "testing", "completed"):
            emit(session, queued_run, status, 0, status, level="warn" if status == "testing" else "info")
    async with asyncio.timeout(3):
        response = await client.get(f"/runs/{queued_run}/events{query}", headers=header)
    assert response.status_code == 200
    events = list(parse_events(response.text))
    assert [seq for seq, _, _ in events] == expected
    assert [event["level"] for _, _, event in events] == [
        "warn" if seq == 4 else "info" for seq in expected
    ]


async def test_invalid_cursor(client, queued_run):
    response = await client.get(f"/runs/{queued_run}/events?after_seq=-1")
    assert response.status_code == 422
    assert response.json()["error"]["code"] == "VALIDATION_ERROR"


async def test_parallel_event_writes_have_contiguous_sequences(queued_run, session_factory):
    def append_event(index):
        with session_factory.begin() as session:
            return emit(session, queued_run, "coding", 0, f"progress {index}").seq

    sequences = await asyncio.gather(*(asyncio.to_thread(append_event, index) for index in range(12)))
    assert sorted(sequences) == list(range(2, 14))


async def test_consecutive_duplicate_events_are_suppressed(queued_run, session_factory):
    with session_factory.begin() as session:
        first = emit(session, queued_run, "planning", 0, "planning")
        duplicate = emit(session, queued_run, "planning", 0, "planning", level="warn")
        other = emit(session, queued_run, "planning", 0, "other")
        resumed = emit(session, queued_run, "planning", 0, "planning")
    assert duplicate is None
    assert [first.seq, other.seq, resumed.seq] == [2, 3, 4]
