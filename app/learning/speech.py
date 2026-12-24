"""Read aloud with the server voice (`POST /v1/speech`), chosen by the user on 23/12/2026.

The app splits a message into Vietnamese and English parts (speechParts, same rules on web and
iPad) and sends them here. The voice is OpenAI gpt-4o-mini-tts "marin": a young, bright,
cheerful girl, northern Vietnamese, a little faster than normal. English parts are read by the
same voice as a native American girl.

Every separate call to the voice model sounds a little different, so a message whose Vietnamese
were read in pieces would change voice halfway. Instead ALL its Vietnamese is read in one call,
with "..." (a pause) where each English part goes. The English parts are read at the same time,
one call each. whisper-1 then gives the time of every word in the Vietnamese audio: each English
part is put at the pause after the last Vietnamese word before it.

The MP3 is kept (SpeechAudio), so reading the same text again plays at once and sounds the same.
New audio counts against a daily cap per learner; over it, or when anything fails, the app reads
with the device voice instead.
"""

import array
import asyncio
import hashlib
import io
import json
import logging
import wave
from datetime import UTC, datetime
from typing import Literal

import lameenc
from fastapi import APIRouter, Depends, HTTPException, Response
from openai import AsyncOpenAI, OpenAIError
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession

from app.account.security import current_profile, current_session
from app.config import get_settings
from app.db.models import AuthSession, Profile, SpeechAudio
from app.db.session import get_db
from app.learning.handwriting import _usage_row
from app.learning.routes import require_active

log = logging.getLogger(__name__)
router = APIRouter(prefix="/v1", tags=["speech"])

RATE = 24_000  # the voice model's PCM: 24 kHz, 16-bit, mono
VOICE_VERSION = "marin-2"  # change when the voice or its instructions change: old audio is not reused
MAX_CHARS = 3000

VI_INSTRUCTIONS = (
    "Giọng: một bạn gái trẻ khoảng 16 tuổi, giọng trong trẻo, cao vừa, tươi tắn, như chị học sinh cấp ba "
    "đang chơi đố vui với em nhỏ. Không phải giọng người lớn tuổi, không trầm, không nghiêm. Luôn mỉm cười "
    "khi nói, hồn nhiên, ngữ điệu sinh động; khen thì reo lên vui vẻ. Tiếng Việt giọng miền Bắc chuẩn. "
    "Mỗi chỗ có dấu ba chấm «...» thì DỪNG HẲN khoảng một giây rồi mới đọc tiếp."
)
EN_INSTRUCTIONS = (
    "Voice: a cheerful 16-year-old American girl, a native English speaker, bright and friendly, smiling "
    "while she speaks, playing a word game with a young child. Clear, natural American pronunciation, "
    "very clear on each word so the child can copy it. Not old, not deep, not strict."
)
# USD per minute of audio (gpt-4o-mini-tts ≈ 0.015, whisper-1 0.006), for the daily cost figure.
TTS_PER_MIN = 0.015
WHISPER_PER_MIN = 0.006


class Part(BaseModel):
    lang: Literal["vi", "en"]
    text: str = Field(min_length=1, max_length=MAX_CHARS)


class SpeechIn(BaseModel):
    parts: list[Part] = Field(min_length=1, max_length=60)


class SpeechUnavailable(Exception):
    pass


# ---------------------------------------------------------------- audio helpers


def merged(parts: list[Part]) -> list[tuple[str, str]]:
    """Joins neighbouring parts of the same language and drops empty ones."""
    out: list[tuple[str, str]] = []
    for p in parts:
        text = " ".join(p.text.split())
        if not text:
            continue
        if out and out[-1][0] == p.lang:
            out[-1] = (p.lang, f"{out[-1][1]} {text}")
        else:
            out.append((p.lang, text))
    return out


def cache_key(parts: list[tuple[str, str]]) -> str:
    s = get_settings()
    voice = [VOICE_VERSION, s.speech_model, s.speech_voice, s.speech_speed]
    raw = json.dumps([*voice, parts], ensure_ascii=False)
    return hashlib.sha256(raw.encode()).hexdigest()


def pauses(pcm: bytes, frame_ms: int = 20, threshold: int = 350, min_ms: int = 200) -> list[tuple[int, int]]:
    """Quiet stretches of at least `min_ms`, as (start, end) sample numbers."""
    s = array.array("h", pcm[: len(pcm) // 2 * 2])
    n = RATE * frame_ms // 1000
    runs: list[tuple[int, int]] = []
    start = None
    for i in range(0, len(s) - n + 1, n):
        rms = (sum(x * x for x in s[i : i + n]) / n) ** 0.5
        if rms < threshold:
            start = i if start is None else start
        else:
            if start is not None and (i - start) * 1000 // RATE >= min_ms:
                runs.append((start, i))
            start = None
    return runs


def _norm(word: str) -> str:
    return "".join(ch for ch in word.lower() if ch.isalnum())


def slot_times(vi_parts: list[str], words: list[tuple[str, float]], total: int) -> list[int]:
    """Sample number where each gap between Vietnamese parts falls: the end of the last word of the
    part before it, found in the word timings (whisper can merge or drop a word, so the word is
    looked for near where counting says it is). Without timings: by share of letters."""
    out: list[int] = []
    k = 0
    chars = sum(len(t) for t in vi_parts) or 1
    done = 0
    for text in vi_parts[:-1]:
        k += len(text.split())
        done += len(text)
        last = _norm(text.split()[-1])
        hits = [j for j in range(max(0, k - 6), min(len(words), k + 6)) if _norm(words[j][0]) == last]
        if hits:
            j = min(hits, key=lambda j: abs(j - (k - 1)))
            k = j + 1
            out.append(int(words[j][1] * RATE))
        elif words:
            out.append(int(words[min(k, len(words)) - 1][1] * RATE))
        else:
            out.append(total * done // chars)
    return out


def splice(vi: bytes, en: list[bytes], slots: list[int]) -> bytes:
    """Puts each English clip at its slot, snapped to the nearest pause (within half a second)."""
    runs = pauses(vi)
    gap = b"\x00\x00" * (RATE * 120 // 1000)
    out, pos = b"", 0
    for target, clip in zip(slots, en, strict=True):
        near = [r for r in runs if abs(r[0] - target) < RATE // 2 and r[0] >= pos]
        a, b = min(near, key=lambda r: abs(r[0] - target)) if near else (target, target)
        cut_a = max(pos, min(a + RATE // 20, b))
        out += vi[pos * 2 : cut_a * 2] + gap + clip + gap
        pos = max(b - RATE // 20, cut_a)
    return out + vi[pos * 2 :]


def to_mp3(pcm: bytes) -> bytes:
    enc = lameenc.Encoder()
    enc.set_bit_rate(64)
    enc.set_in_sample_rate(RATE)
    enc.set_channels(1)
    enc.set_quality(2)
    return bytes(enc.encode(pcm) + enc.flush())


def _wav(pcm: bytes) -> bytes:
    buf = io.BytesIO()
    with wave.open(buf, "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(RATE)
        w.writeframes(pcm)
    return buf.getvalue()


# ---------------------------------------------------------------- the voice


async def _pcm(client: AsyncOpenAI, text: str, lang: str) -> bytes:
    s = get_settings()
    r = await client.audio.speech.create(
        model=s.speech_model,
        voice=s.speech_voice,
        input=text,
        instructions=VI_INSTRUCTIONS if lang == "vi" else EN_INSTRUCTIONS,
        speed=s.speech_speed if lang == "vi" else 1.0,
        response_format="pcm",
    )
    return r.content


async def _words(client: AsyncOpenAI, pcm: bytes) -> list[tuple[str, float]]:
    try:
        tr = await client.audio.transcriptions.create(
            model="whisper-1",
            file=("speech.wav", _wav(pcm)),
            language="vi",
            response_format="verbose_json",
            timestamp_granularities=["word"],
        )
    except OpenAIError as e:
        log.warning("speech word timings failed: %s", e)
        return []
    return [(w.word, float(w.end)) for w in (tr.words or [])]


async def synthesize(parts: list[tuple[str, str]]) -> tuple[bytes, float, float]:
    """MP3 of the parts, its length in seconds, and what it cost (USD)."""
    s = get_settings()
    if s.llm_provider != "openai" or not s.openai_api_key:
        raise SpeechUnavailable("no voice configured")
    client = AsyncOpenAI(api_key=s.openai_api_key)
    vi_parts = [t for lang, t in parts if lang == "vi"]
    en_parts = [t for lang, t in parts if lang == "en"]
    try:
        clips = await asyncio.gather(
            *([_pcm(client, " ... ".join(vi_parts), "vi")] if vi_parts else []),
            *(_pcm(client, t, "en") for t in en_parts),
        )
    except OpenAIError as e:
        raise SpeechUnavailable(str(e)) from e
    vi = clips[0] if vi_parts else b""
    en = list(clips[1:] if vi_parts else clips)
    whisper = 0.0
    if not vi_parts:
        pcm = b"".join(en)
    elif not en_parts:
        pcm = vi
    else:
        words = await _words(client, vi)
        whisper = len(vi) / 2 / RATE
        slots = slot_times(vi_parts, words, len(vi) // 2)
        start = parts[0][0] == "en"
        end = parts[-1][0] == "en"
        middle = en[1 if start else 0 : len(en) - (1 if end else 0)]
        pcm = await asyncio.to_thread(splice, vi, middle, slots)
        if start:
            pcm = en[0] + pcm
        if end:
            pcm += en[-1]
    seconds = len(pcm) / 2 / RATE
    cost = sum(len(c) / 2 / RATE for c in clips) / 60 * TTS_PER_MIN + whisper / 60 * WHISPER_PER_MIN
    return await asyncio.to_thread(to_mp3, pcm), seconds, cost


# ---------------------------------------------------------------- route


def daily_limit(session: AuthSession) -> int | None:
    family = session.user.family
    if family.unlimited:
        return None
    s = get_settings()
    return s.trial_daily_speech_reads if family.status == "trial" else s.daily_speech_reads


def _mp3(audio: bytes) -> Response:
    return Response(audio, media_type="audio/mpeg", headers={"Cache-Control": "private, max-age=86400"})


@router.post("/speech")
async def speech(
    body: SpeechIn,
    session: AuthSession = Depends(current_session),
    profile: Profile = Depends(current_profile),
    db: AsyncSession = Depends(get_db),
) -> Response:
    require_active(session)
    parts = merged(body.parts)
    if not parts:
        raise HTTPException(422, "nothing_to_read")
    if sum(len(t) for _, t in parts) > MAX_CHARS:
        raise HTTPException(413, "too_long")
    key = cache_key(parts)
    cached = await db.get(SpeechAudio, key)
    if cached is not None:
        cached.last_used_at = datetime.now(UTC)
        await db.commit()
        return _mp3(cached.audio)

    row = await _usage_row(db, profile.id)
    limit = daily_limit(session)
    if limit is not None and (row.speech_reads or 0) >= limit:
        raise HTTPException(429, "out_of_speech_reads")
    try:
        audio, seconds, cost = await synthesize(parts)
    except SpeechUnavailable as e:
        log.warning("speech failed: %s", e)
        raise HTTPException(503, "speech_unavailable") from e
    row.speech_reads = (row.speech_reads or 0) + 1
    row.cost_usd += cost
    if await db.get(SpeechAudio, key) is None:
        db.add(SpeechAudio(key=key, audio=audio, seconds=seconds))
    await db.commit()
    return _mp3(audio)
