import base64
import io

import zxingcpp
from PIL import Image, ImageDraw

from app.config import get_settings
from app.learning.handwriting import choice_answer, decode_image, read_sheet_code
from tests.conftest import learner, login


def png(draw: bool = True, size=(600, 240), transparent: bool = True) -> str:
    img = Image.new("RGBA" if transparent else "RGB", size, (0, 0, 0, 0) if transparent else "white")
    if draw:
        ImageDraw.Draw(img).line([(40, 200), (120, 40), (200, 200)], fill=(20, 20, 40, 255), width=8)
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return base64.b64encode(buf.getvalue()).decode()


def sheet_photo(code: str | None) -> str:
    page = Image.new("RGB", (1240, 1754), "white")
    d = ImageDraw.Draw(page)
    d.rectangle([80, 400, 1160, 700], outline="black", width=3)
    d.text((100, 420), "Cau 1", fill="black")
    if code:
        qr = zxingcpp.write_barcode_to_image(
            zxingcpp.create_barcode(code, zxingcpp.BarcodeFormat.QRCode), scale=6
        )
        page.paste(Image.fromarray(qr) if not isinstance(qr, Image.Image) else qr, (960, 80))
    buf = io.BytesIO()
    page.save(buf, format="JPEG", quality=90)
    return base64.b64encode(buf.getvalue()).decode()


async def setup(client):
    await login(client)
    return await learner(client)


async def practice_item(client, skill="m8.pythagoras") -> dict:
    r = await client.post("/v1/practice/next", json={"skill": skill})
    assert r.status_code == 201, r.text
    return r.json()


async def homework(client, count=3) -> dict:
    r = await client.post("/v1/homework", json={"subject": "math", "count": count})
    assert r.status_code == 201, r.text
    return r.json()


# ---------------------------------------------------------------- pictures


def test_decode_flattens_transparency_and_shrinks():
    img = decode_image("data:image/png;base64," + png(size=(3000, 1000)), 1200)
    assert img.mode == "RGB" and max(img.size) == 1200
    assert img.getpixel((5, 5)) == (255, 255, 255)


def test_sheet_code_is_read_from_a_photo():
    code = read_sheet_code(decode_image(sheet_photo("hoccung:hw:abcdef0123456789:5-8"), 2000))
    assert code is not None and code.homework_id == "abcdef0123456789" and (code.first, code.last) == (5, 8)
    assert read_sheet_code(decode_image(sheet_photo(None), 2000)) is None
    assert read_sheet_code(decode_image(sheet_photo("https://example.com"), 2000)) is None


def test_choice_letters_map_to_indexes():
    class It:
        data = {"choices": ["1", "2", "3"]}

    assert choice_answer(It, "b") == "1"
    assert choice_answer(It, "C.") == "2"
    assert choice_answer(It, "D") is None
    assert choice_answer(It, "12") is None


# ---------------------------------------------------------------- writing pad


async def test_ink_read_fills_an_answer_that_is_then_graded(client):
    await setup(client)
    item = await practice_item(client)
    r = await client.post(f"/v1/items/{item['id']}/ink", json={"image": png()})
    assert r.status_code == 200, r.text
    body = r.json()
    assert body == {
        "text": "17",
        "tex": "17",
        "unreadable": False,
        "usage": {"ink_reads_left": 39, "sheet_pages_left": 6},
    }
    # Reading does not grade or use AI turns: the learner submits it like a typed answer.
    budget = (await client.get("/v1/budget")).json()
    assert budget["full_used"] == 0
    r = await client.post(f"/v1/items/{item['id']}/attempts", json={"answer": body["text"]})
    assert r.json()["status"] == "graded"


async def test_blank_pad_is_not_sent_or_counted(client):
    await setup(client)
    item = await practice_item(client)
    r = await client.post(f"/v1/items/{item['id']}/ink", json={"image": png(draw=False)})
    assert r.json()["unreadable"] is True
    assert r.json()["usage"]["ink_reads_left"] == 40


async def test_ink_rejects_bad_pictures_and_other_learners_items(client):
    await setup(client)
    item = await practice_item(client)
    r = await client.post(f"/v1/items/{item['id']}/ink", json={"image": "bm90IGFuIGltYWdlIGF0IGFsbA=="})
    assert r.status_code == 422 and r.json()["detail"] == "image_invalid"
    r = await client.post(f"/v1/items/{item['id']}/ink", json={"image": "%%%%" * 10})
    assert r.status_code == 422
    r = await client.post(f"/v1/items/{item['id']}/ink", json={"image": png(), "target": "essay"})
    assert r.status_code == 422

    await login(client, "other@example.com")
    await learner(client)
    r = await client.post(f"/v1/items/{item['id']}/ink", json={"image": png()})
    assert r.status_code == 404


async def test_ink_daily_cap(client, monkeypatch):
    monkeypatch.setenv("HOCCUNG_TRIAL_DAILY_INK_READS", "2")
    get_settings.cache_clear()
    try:
        await setup(client)
        item = await practice_item(client)
        for _ in range(2):
            assert (
                await client.post(f"/v1/items/{item['id']}/ink", json={"image": png()})
            ).status_code == 200
        r = await client.post(f"/v1/items/{item['id']}/ink", json={"image": png()})
        assert r.status_code == 429 and r.json()["detail"] == "out_of_ink_reads"
    finally:
        get_settings.cache_clear()


# ---------------------------------------------------------------- worksheet photos


async def test_scan_reads_the_questions_named_by_the_qr_code(client):
    await setup(client)
    hw = await homework(client, count=4)
    r = await client.post(
        f"/v1/homework/{hw['id']}/scan", json={"image": sheet_photo(f"hoccung:hw:{hw['id']}:2-3")}
    )
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["sheet_code"] == {"first": 2, "last": 3}
    assert [a["number"] for a in body["answers"]] == [2, 3]
    assert [a["item_id"] for a in body["answers"]] == [hw["items"][1]["id"], hw["items"][2]["id"]]
    assert body["usage"]["sheet_pages_left"] == 5

    # Each answer is then submitted as a normal homework attempt.
    a = body["answers"][0]
    r = await client.post(
        f"/v1/items/{a['item_id']}/attempts",
        json={"answer": a["answer"] or "0", "steps": a["steps"], "homework_id": hw["id"]},
    )
    assert r.status_code == 200 and r.json()["status"] in ("graded", "invalid")


async def test_scan_without_a_code_reads_the_whole_set(client):
    await setup(client)
    hw = await homework(client, count=3)
    r = await client.post(f"/v1/homework/{hw['id']}/scan", json={"image": sheet_photo(None)})
    assert r.status_code == 200
    assert r.json()["sheet_code"] is None
    assert [a["number"] for a in r.json()["answers"]] == [1, 2, 3]


async def test_scan_refuses_another_sheet(client):
    await setup(client)
    hw = await homework(client)
    other = await homework(client)
    r = await client.post(
        f"/v1/homework/{hw['id']}/scan", json={"image": sheet_photo(f"hoccung:hw:{other['id']}:1-3")}
    )
    assert r.status_code == 422 and r.json()["detail"] == "wrong_sheet"
    r = await client.post(
        f"/v1/homework/{hw['id']}/scan", json={"image": sheet_photo(f"hoccung:hw:{hw['id']}:9-12")}
    )
    assert r.status_code == 422 and r.json()["detail"] == "wrong_sheet"
    r = await client.post("/v1/homework/nope/scan", json={"image": sheet_photo(None)})
    assert r.status_code == 404


async def test_scan_daily_cap(client, monkeypatch):
    monkeypatch.setenv("HOCCUNG_TRIAL_DAILY_SHEET_PAGES", "1")
    get_settings.cache_clear()
    try:
        await setup(client)
        hw = await homework(client)
        assert (
            await client.post(f"/v1/homework/{hw['id']}/scan", json={"image": sheet_photo(None)})
        ).status_code == 200
        r = await client.post(f"/v1/homework/{hw['id']}/scan", json={"image": sheet_photo(None)})
        assert r.status_code == 429 and r.json()["detail"] == "out_of_sheet_scans"
    finally:
        get_settings.cache_clear()
