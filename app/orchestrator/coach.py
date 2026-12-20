"""Keeping the tutor in the lead: notes the server adds to a turn so the model guides instead of
waiting. The model sees them as developer messages (tutor.build_input), never the learner.

- `opening_note`: the session has just opened and the learner has said nothing yet; the tutor
  speaks first, with something concrete to work on.
- `stuck_note`: the learner's last messages say they do not understand; the more messages in a
  row, the more different the next explanation must be (smaller step → picture or real-life
  example → a simpler similar problem solved together, then back to the original).
"""

import re

_CONFUSED = re.compile(
    r"(không|ko|k|kh|chưa|chẳng|chả|vẫn)\s*(hiểu|hiu|biết|bít|làm được|ra)"
    r"|khó quá|khó hiểu|chịu\b|bó tay|rối quá|giải thích lại|nói lại|là sao|nghĩa là gì|tại sao lại"
    r"|i don'?t (get|understand|know)|confus|no idea",
    re.IGNORECASE,
)
_ONLY_PUZZLED = re.compile(r"^\s*(hả|hở|sao|sao ạ|ủa|gì|gì cơ|\?+|…|\.\.\.)\s*[?!.…]*\s*$", re.IGNORECASE)


def is_confused(text: str) -> bool:
    """The learner says they do not understand or cannot go on."""
    return bool(_CONFUSED.search(text) or _ONLY_PUZZLED.match(text))


def stuck_streak(user_texts: list[str]) -> int:
    """How many of the learner's messages in a row, ending with the latest, say they are stuck."""
    n = 0
    for t in reversed(user_texts):
        if not is_confused(t):
            break
        n += 1
    return n


def stuck_note(streak: int) -> str | None:
    if streak <= 0:
        return None
    if streak == 1:
        return (
            "COACH: the learner says they do not understand. Do not repeat or reword your last "
            "explanation. First find out exactly what is unclear with ONE tiny question (the words "
            "in the problem? where to start? one step?), and give a smaller first step they can do "
            "now. Put those possibilities in the suggest block (e.g. «Mình chưa hiểu đề», «Mình "
            "không biết bắt đầu từ đâu», «Mình chưa hiểu bước 2»)."
        )
    if streak == 2:
        return (
            "COACH: the learner has been stuck for 2 messages in a row. Say «Mình thử giải thích "
            "cách khác nhé» and explain it in a completely different way from before: draw it (a "
            "visual) or use a real-life example with small, friendly numbers (use their interests "
            "from learner_notes). Then ask one very easy question about it."
        )
    return (
        f"COACH: the learner has been stuck for {streak} messages in a row. Tell them warmly it is "
        "fine to find this hard. Make a simpler problem of the same kind and solve it together: "
        "you do the first steps out loud, they do only the last small step. Then go back to the "
        "original problem and let them try its first step the same way. Do not give up on the "
        "problem and do not move to another topic."
    )


def opening_note(linked: bool) -> str:
    if linked:
        return (
            "COACH: the learner has just opened this chat from the question in linked_question and "
            "has not written anything yet. Speak first: one short friendly sentence, then look at "
            "their own attempt (learner_answers, wrong_step) and point to where it went wrong, or "
            "if they had not answered, give the first small step. End with one easy question about "
            "that step. Homework rules apply as usual."
        )
    return (
        "COACH: the learner has just opened a new session of this subject and has not written "
        "anything yet. Speak first, like a teacher starting a lesson: greet them by name in one "
        "short sentence, then propose ONE concrete thing to work on now, chosen from the LEARNER "
        "PROFILE in this order: review_due, recent_mistakes or weak_skills, then the next topic "
        "of their grade (never a not_taught_yet topic). Start right away with a first small "
        "question or exercise on it, so they can answer at once. In the suggest block offer an "
        "answer to it, «Mình muốn hỏi bài khác» and one other topic idea. Keep it short."
    )
