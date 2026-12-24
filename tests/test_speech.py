import array

from app.config import get_settings
from app.learning import speech
from app.learning.speech import RATE, Part, merged, pauses, slot_times, splice, to_mp3
from tests.conftest import learner, login


def tone(seconds: float, level: int = 6000) -> bytes:
    n = int(seconds * RATE)
    return array.array("h", [level if (i // 20) % 2 else -level for i in range(n)]).tobytes()


def hush(seconds: float) -> bytes:
    return b"\x00\x00" * int(seconds * RATE)


def test_merged_joins_neighbours_and_drops_empty():
    parts = [Part(lang="vi", text="Xem  "), Part(lang="vi", text="nhé"), Part(lang="en", text=" green ")]
    assert merged(parts) == [("vi", "Xem nhé"), ("en", "green")]


def test_pauses_finds_quiet_stretches():
    pcm = tone(1) + hush(0.6) + tone(1) + hush(0.1) + tone(0.5)
    runs = pauses(pcm)
    assert len(runs) == 1
    a, b = runs[0]
    assert abs(a / RATE - 1.0) < 0.05 and abs(b / RATE - 1.6) < 0.05


def test_slot_after_the_last_word_even_when_a_word_is_missing():
    vi = ["Nào mình cùng bắt đầu, xem", "là màu gì?", "Đúng rồi!"]
    # whisper dropped "cùng" and split nothing else
    words = [
        ("Nào", 0.3),
        ("mình", 0.6),
        ("bắt", 0.9),
        ("đầu", 1.2),
        ("xem", 1.6),
        ("là", 2.9),
        ("màu", 3.2),
        ("gì", 3.5),
        ("Đúng", 4.8),
        ("rồi", 5.1),
    ]
    assert slot_times(vi, words, 6 * RATE) == [int(1.6 * RATE), int(3.5 * RATE)]


def test_slot_by_share_of_letters_without_timings():
    assert slot_times(["aaaa", "bbbb"], [], 8000) == [4000]


def test_splice_puts_english_into_the_pause():
    vi = tone(1) + hush(0.8) + tone(1)
    out = splice(vi, [tone(0.5, 9000)], [int(1.05 * RATE)])
    s = array.array("h", out)
    # Vietnamese, a short gap, the English clip (louder), a gap, Vietnamese again
    assert len(s) / RATE < len(vi) / 2 / RATE + 0.5 + 0.3
    loud = [i for i, x in enumerate(s) if abs(x) == 9000]
    assert loud and 1.0 < loud[0] / RATE < 1.3


def test_mp3_is_small():
    mp3 = to_mp3(tone(2))
    assert mp3[:3] == b"ID3" or mp3[0] == 0xFF
    assert len(mp3) < 2 * 64_000 / 8 * 1.2


async def test_speech_is_cached_and_capped(client, monkeypatch):
    calls = []

    async def fake(parts):
        calls.append(parts)
        return to_mp3(tone(0.5)), 0.5, 0.0001

    monkeypatch.setattr(speech, "synthesize", fake)
    monkeypatch.setenv("HOCCUNG_TRIAL_DAILY_SPEECH_READS", "1")
    get_settings.cache_clear()
    try:
        await login(client)
        await learner(client)
        body = {"parts": [{"lang": "vi", "text": "Xem"}, {"lang": "en", "text": "green"}]}
        r = await client.post("/v1/speech", json=body)
        assert r.status_code == 200 and r.headers["content-type"] == "audio/mpeg"
        again = await client.post("/v1/speech", json=body)
        assert again.status_code == 200 and again.content == r.content
        assert len(calls) == 1  # the second read came from the cache
        other = await client.post("/v1/speech", json={"parts": [{"lang": "vi", "text": "Chào bạn"}]})
        assert other.status_code == 429 and other.json()["detail"] == "out_of_speech_reads"
    finally:
        get_settings.cache_clear()


async def test_speech_unavailable_without_a_voice(client):
    await login(client)
    await learner(client)
    r = await client.post("/v1/speech", json={"parts": [{"lang": "vi", "text": "Chào bạn"}]})
    assert r.status_code == 503 and r.json()["detail"] == "speech_unavailable"
