import asyncio
import io
from datetime import datetime
from types import SimpleNamespace

import pytest

from rakim import messages
from rakim.announce import run
from rakim.announcements import MAX_DELAY, AnnouncementQueue, parse_when
from rakim.daily_topic import LIMA
from rakim.events.announcements import publish_due

NOW = datetime(2026, 12, 24, 20, 0, tzinfo=LIMA)


@pytest.fixture
def queue(tmp_path):
    return AnnouncementQueue(tmp_path / "announcements")


class FakeBot:
    def __init__(self, queue, fail_in=None):
        self.announcements = queue
        self.settings = SimpleNamespace(log_channel_id=99)
        self.fail_in = fail_in
        self.sent = []

    async def send(self, channel_id, **kwargs):
        if channel_id == self.fail_in:
            raise RuntimeError("sin permiso")
        if "file" in kwargs:
            kwargs["file"] = (kwargs["file"].filename, kwargs["file"].fp.read())
        self.sent.append((channel_id, kwargs))


def test_times_are_in_lima():
    assert parse_when("", NOW) == NOW
    assert parse_when("21:30", NOW) == datetime(2026, 12, 24, 21, 30, tzinfo=LIMA)
    # La medianoche que viene es la del día siguiente.
    assert parse_when("00:00", NOW) == datetime(2026, 12, 25, tzinfo=LIMA)
    assert parse_when("2026-12-31 18:00", NOW) == datetime(
        2026, 12, 31, 18, tzinfo=LIMA
    )


@pytest.mark.parametrize("text", ["25:00", "mañana", "2026-12-24 19:00"])
def test_rejects_wrong_or_past_times(text):
    with pytest.raises(ValueError):
        parse_when(text, NOW)


def test_rejects_what_discord_would_not_accept(queue):
    for args in [(1, " ", 0), (1, "x" * 2001, 0), (1, "hola", 0, "v.mp4", b"")]:
        with pytest.raises(ValueError):
            queue.add(*args)
    assert queue.pending() == []


def test_survives_a_restart_and_sorts_by_time(queue):
    late = queue.add(1, "después ☕", 200)
    soon = queue.add(1, "antes", 100)
    assert AnnouncementQueue(queue.folder).pending() == [soon, late]


def test_cancel_removes_the_attachment_too(queue):
    item = queue.add(1, "hola", 100, "v.mp4", b"video")
    assert queue.cancel(item.id)
    assert not queue.cancel(item.id)
    assert list(queue.folder.iterdir()) == []


def test_an_unreadable_entry_does_not_block_the_rest(queue):
    item = queue.add(1, "hola", 100)
    (queue.folder / "roto.json").write_text("{")
    assert queue.pending() == [item]
    assert queue.pending() == [item]


def test_publishes_once_and_only_when_due(queue):
    queue.add(1, "ahora", 100, "v.mp4", b"video")
    later = queue.add(1, "después", 500)
    bot = FakeBot(queue)
    asyncio.run(publish_due(bot, 101))
    asyncio.run(publish_due(bot, 102))
    assert bot.sent == [(1, {"content": "ahora", "file": ("v.mp4", b"video")})]
    assert queue.pending() == [later]
    assert not list(queue.folder.glob("*.bin"))


def test_too_late_is_reported_instead_of_published(queue):
    queue.add(1, "medianoche", 100)
    bot = FakeBot(queue)
    asyncio.run(publish_due(bot, 101 + MAX_DELAY))
    [(channel, sent)] = bot.sent
    assert channel == 99
    assert sent["embed"].description == "medianoche"


def test_a_failed_send_is_reported_and_does_not_stop_the_others(queue):
    queue.add(1, "falla", 100)
    queue.add(2, "sale", 101)
    bot = FakeBot(queue, fail_in=1)
    asyncio.run(publish_due(bot, 102))
    assert [c for c, _ in bot.sent] == [99, 2]
    assert queue.pending() == []


def test_console_adds_lists_and_cancels(queue, monkeypatch, capsys):
    stdin = SimpleNamespace(buffer=io.BytesIO(b"video"))
    monkeypatch.setattr("sys.stdin", stdin)
    run(queue, ["add", "--channel", "7", "--file-name", "v.mp4", "¡Hola! 🎄"])
    [item] = queue.pending()
    assert (item.channel_id, item.text) == (7, "¡Hola! 🎄")
    assert queue.attachment(item).read_bytes() == b"video"
    run(queue, ["list"])
    assert "¡Hola! 🎄" in capsys.readouterr().out
    run(queue, ["cancel", item.id])
    assert queue.pending() == []
    with pytest.raises(SystemExit):
        run(queue, ["cancel", item.id])


def test_the_list_fits_in_a_discord_message(queue):
    for n in range(30):
        queue.add(10**19, "x" * 2000, n, "v.mp4", b"video")
    text = messages.announcement_list(queue.pending())
    assert len(text) <= 2000
    assert "Y 20 más" in text
