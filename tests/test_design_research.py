"""Native research cards and live, turn-bound replies. No network or credentials."""

import asyncio
import base64
import io
import json
import socket
from uuid import uuid4

import pytest

from mccad import design_research as research
from mccad.codex_session import Server


def sample():
    return research.share_design_finding(
        "Which direction?",
        "One layout has more room.",
        "https://example.org/conditions#page=4",
        "https://example.org/drawing.png",
        [
            research.Direction(label="A", tradeoff="Small", sketch="0,50 100,50;1,1 5,5"),
            research.Direction(label="B", tradeoff="Large", sketch="50,50 33,4"),
        ],
    )


def test_decision_and_sketch_validation():
    assert len(sample()["choices"]) == 2
    bad = research.Direction(label="A", tradeoff="Size", sketch="5,3 101,23")
    other = bad.model_copy(update={"label": "B"})
    for choices in [[bad], [bad, bad], [bad, other]]:
        with pytest.raises(ValueError):
            research.share_design_finding("Choose", "Fact", "https://example.org", choices=choices)


@pytest.mark.parametrize(
    "url",
    [
        "file:///tmp/image",
        "http://example.org",
        "https://localhost",
        "https://name:token@example.org",
        "https://example.org:22/",
    ],
)
def test_only_public_https(url):
    with pytest.raises(ValueError):
        research.public_url(url)


@pytest.mark.parametrize(
    "ip", ["127.0.0.1", "192.168.0.2", "169.254.169.254", "::1", "::ffff:127.0.0.1"]
)
def test_no_private_addresses_or_mixed_dns(monkeypatch, ip):
    def resolve(*args, **kwargs):
        return [(None, 0, 0, None, (addr, 443)) for addr in ("1.1.1.1", ip)]

    monkeypatch.setattr(socket, "getaddrinfo", resolve)
    with pytest.raises(ValueError):
        research.public_address("example.org")


def test_decode_small_raster_only(monkeypatch):
    image = pytest.importorskip("PIL.Image")
    buf = io.BytesIO()
    image.new("RGB", (1600, 800)).save(buf, "PNG")
    monkeypatch.setattr(research, "picture", lambda *_: buf.getvalue())
    result = image.open(io.BytesIO(base64.b64decode(research.thumbnail("image"))))
    assert result.size == (900, 450) and result.format == "JPEG"
    monkeypatch.setattr(research, "picture", lambda *_: b"<html></html>")
    assert research.thumbnail("bad") is None


@pytest.mark.parametrize("accepted", [False, True])
def test_steer_receipt_and_findings_are_scoped_and_not_replayed(accepted, monkeypatch):
    events = []
    sent = []
    token = uuid4()

    class Child:
        def __init__(self):
            self.stdin = self
            self.stdout = asyncio.StreamReader()

        def write(self, data):
            sent.append(json.loads(data))

        async def drain(self):
            pass

        def feed(self, **data):
            self.stdout.feed_data(json.dumps(data).encode() + b"\n")

    async def trial():
        child = Child()
        owner = Server(child, lambda tag, **content: events.append((tag, content)))
        owner.turn = "active"
        owner.thread = "one"
        for _ in range(2):
            await owner.steer({"id": str(token), "text": "Change direction."})
        child.feed(id=sent[0]["id"], result={"turnId": "active" if accepted else "old"})
        item = {
            "id": "card1",
            "type": "mcpToolCall",
            "server": "mccad",
            "tool": "share_design_finding",
            "result": {"structuredContent": sample()},
        }
        for thread in ("other", "one", "one"):
            child.feed(
                method="item/completed",
                params={"turnId": "active", "threadId": thread, "item": item},
            )
        child.feed(
            method="turn/completed",
            params={"threadId": "one", "turn": {"status": "completed", "id": "active"}},
        )
        await owner.stream()

    monkeypatch.setattr(research, "thumbnail", lambda url: "raster")
    asyncio.run(trial())
    assert len(sent) == 1 and sent[0]["params"]["expectedTurnId"] == "active"
    assert sent[0]["params"]["threadId"] == "one" and sent[0]["method"] == "turn/steer"
    assert events[0] == ("steer_reply", {"id": str(token), "accepted": accepted})
    assert len([d for e, d in events if e == "research_finding"]) == 1
    assert [d for e, d in events if e == "research_image"] == [{"key": "card1", "jpeg": "raster"}]
