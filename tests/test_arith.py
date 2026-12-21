from app.orchestrator.arith import checked_note, expressions
from app.orchestrator.tutor import build_input


def test_sums_are_worked_out_exactly():
    assert [(e, str(v)) for e, v in expressions("15 + 27 bằng bao nhiêu? còn 7 cộng 8?")] == [
        ("15 + 27", "42"),
        ("7 + 8", "15"),
    ]
    assert expressions("100 - 7 x 8")[0][1] == 44
    assert expressions("(12 - 4) × 3")[0][1] == 24
    assert "3,75" in checked_note("2,5 + 1,25", None)
    assert "17 : 5 = 3 dư 2" in checked_note("17 : 5 bằng mấy", None)


def test_dates_words_and_algebra_are_left_alone():
    for text in ["ngày 20/12", "lúc 10:30", "mình chưa hiểu", "2x + 3 = 7", "Có 2 tam giác"]:
        assert checked_note(text, None) is None, text


def test_a_bare_number_is_checked_against_the_last_question():
    note = checked_note("43", "Bạn tính **71 - 38** bằng mấy nhé?")
    assert "71 - 38 = 33" in note and "KHÔNG khớp" in note
    assert "khớp (đúng)" in checked_note("33", "71 - 38 = ?")


def test_the_note_goes_to_the_model_before_the_message():
    history = [{"role": "assistant", "content": "46 + 28 bằng mấy?"}]
    items = build_input("grade: 2", history, "74", saver=False)
    assert items[-1] == {"role": "user", "content": "74"}
    assert "46 + 28 = 74" in items[-2]["content"] and "khớp (đúng)" in items[-2]["content"]
