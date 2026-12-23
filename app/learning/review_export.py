"""Exports each subject's skills and sample questions to hoccung-content/review for teachers.

    uv run python -m app.learning.review_export            # every ready subject
    uv run python -m app.learning.review_export physics    # one subject

Writes review/<subject>.md (to read) and review/<subject>.csv (to annotate in Excel / Google
Sheets: one row per sample question, with columns for the teacher's verdict and comment). The
questions are made by the real generators with fixed seeds, so the file shows exactly what
learners get, and re-running it gives the same file until a generator changes.
"""

import csv
import sys
from collections import defaultdict
from datetime import date

from app.config import get_settings
from app.learning import mastery as mm
from app.learning.generators import generate
from app.learning.grading import ANSWER_FORMAT
from app.learning.select import FOCUS_MIX, HOMEWORK_MIX
from app.learning.skills import READY_SUBJECTS, get_graph

SUBJECT_NAMES = {
    "math": "Toán",
    "physics": "Vật lí",
    "chemistry": "Hoá học",
    "literature": "Ngữ văn",
    "english": "Tiếng Anh",
}
DIFFICULTY = {1: "1 · làm quen", 2: "2 · cơ bản", 3: "3 · nâng cao"}
SEEDS = (1, 2)  # two samples per skill and difficulty

RULES = """\
## Cách Học cùng dùng các câu hỏi này

- **Sinh câu hỏi:** mỗi kỹ năng có một bộ sinh câu hỏi. Số liệu được chọn ngẫu nhiên trong khoảng hợp lý
  của lớp đó; đáp án do máy tính (SymPy) tính từ chính số liệu của câu, không do AI viết. Câu nào đáp án
  không tự kiểm tra được thì không bao giờ được đưa ra.
- **Độ khó:** 1 = làm quen (áp dụng thẳng), 2 = cơ bản (thường có đổi đơn vị hoặc thêm một bước),
  3 = nâng cao (làm ngược công thức hoặc hai bước). Học cùng chọn độ khó theo mức nắm vững của học sinh.
- **Luyện tập:** sai 3 lần thì hiện đáp án. **Bài tập về nhà:** không hiện đáp án cho đến khi làm đúng;
  «Hỏi Học cùng» chỉ gợi ý từng bước.
- **Bài tập về nhà tự trộn:** {weak:.0%} kỹ năng còn yếu (kèm kỹ năng nền nếu nền cũng yếu),
  {current:.0%} bài đang học, {review:.0%} ôn lại theo lịch lặp lại ngắt quãng. Khi phụ huynh chọn một
  kỹ năng: {f_current:.0%} kỹ năng đó, {f_weak:.0%} chỗ yếu, {f_review:.0%} ôn lại.
"""

PHYSICS_RULES = """\
- **Chấm đáp số có đơn vị (Vật lí):** chấp nhận mọi đơn vị cùng loại và tự đổi (45 km/h đúng với 12,5 m/s).
  Thiếu đơn vị: «giá trị đúng nhưng thiếu đơn vị», được nửa điểm. Sai loại đơn vị (N thay cho m/s): báo
  «đơn vị chưa đúng». Lệch đúng một hệ số đổi đơn vị (3,6; 10; 60; 100; 1000; 3600…): nhắc «kiểm tra bước đổi
  đơn vị». Sai số cho phép 0,2 %; câu yêu cầu làm tròn thì cho phép lệch nửa đơn vị của chữ số cuối.
- **Quy ước:** g = 10 m/s² (trừ khi đề cho số khác), dấu phẩy thập phân, lũy thừa của 10 viết 2,5.10^3.
"""

CHEMISTRY_RULES = """\
- **Chấm đáp số có đơn vị (Hoá học):** như Vật lí: chấp nhận đơn vị cùng loại và tự đổi (250 mL đúng với
  0,25 L; 0,5 mol/L đúng với 0,5 M; «nguyên tử», «phân tử» được hiểu là số hạt). Thiếu đơn vị được nửa điểm;
  sai loại đơn vị (mol thay cho M) báo «đơn vị chưa đúng». pH, hoá trị, số oxi hoá, tổng hệ số là số không
  đơn vị. Câu chọn công thức có 4 phương án.
- **Quy ước:** nguyên tử khối làm tròn như sách (Cl = 35,5), mỗi câu ghi rõ nguyên tử khối cần dùng;
  N_A = 6,022.10^23; 1 mol khí ở điều kiện chuẩn (25 °C, 1 bar) chiếm 24,79 L; không khí chứa 20 % thể tích
  oxygen; F = 96 500 C/mol; tên chất theo danh pháp IUPAC như sách mới (sodium, ethanol…).
- **Số liệu:** chọn để đáp án ra số chính xác; chỉ yêu cầu làm tròn khi bản chất bài cho số lẻ (phần trăm,
  K_C, điện phân).
"""

LITERATURE_RULES = """\
- **Nguồn câu hỏi (Ngữ văn):** khi học sinh làm bài, không có câu nào do AI viết ra. Câu hỏi được ghép từ
  các danh sách soạn sẵn trong `hoccung-content/literature/` (từ ngữ, câu ví dụ, thành ngữ, tục ngữ, yếu tố
  Hán Việt, văn bản đọc hiểu, câu hỏi đọc hiểu). Các danh sách này là **bản nháp đầu, soạn với sự hỗ trợ của
  AI**, chưa được giáo viên duyệt. Một mục sai sẽ làm sai nhiều câu: xin thầy cô xem cả các file danh sách,
  không chỉ câu mẫu dưới đây. Thể thơ được tính từ số dòng và số chữ mỗi dòng.
- **Chấm:** câu trắc nghiệm có 4 phương án (một số câu 2–3 phương án), thứ tự phương án được xáo. Câu tự viết
  (ví dụ viết từ trái nghĩa) chấp nhận mọi đáp án trong danh sách, không phân biệt chữ hoa, dấu câu; viết đúng
  từ nhưng sai dấu thanh được nửa điểm và được nhắc chính tả.
- **Luyện viết (viết đoạn, viết bài):** học sinh tự viết theo đề ở cuối file này; AI nhận xét theo 4 điểm của
  bảng kiểm (ý, bố cục, dẫn chứng, diễn đạt) với ba mức Đạt / Gần đạt / Chưa đạt, kèm câu hỏi gợi ý và tối đa
  5 lỗi chính tả. AI được dặn không viết hộ, không đưa đoạn mẫu; nhận xét không phải điểm số và không tính vào
  mức độ nắm vững kỹ năng. Xin thầy cô xem đề, khoảng số chữ và câu hỏi của từng bảng kiểm.
"""

ENGLISH_RULES = """\
- **Nguồn câu hỏi (Tiếng Anh):** khi học sinh làm bài, không có câu nào do AI viết ra. Câu hỏi được ghép từ
  `hoccung-content/english/vocab.yaml` (từ vựng theo chủ đề, kèm nghĩa tiếng Việt) và
  `hoccung-content/english/grammar.yaml` (câu điền chỗ trống, kèm nghĩa). Đây là **bản nháp đầu, soạn với
  sự hỗ trợ của AI**, chưa được giáo viên duyệt: xin thầy cô xem cả hai file, không chỉ câu mẫu dưới đây.
- **Dạng câu:** từ vựng: độ khó 1 hỏi nghĩa của từ tiếng Anh (3 phương án), độ khó 2 hỏi từ tiếng Anh của một
  nghĩa tiếng Việt (4 phương án), độ khó 3 tự gõ từ tiếng Anh. Ngữ pháp: điền chỗ trống, độ khó 1 có 2 phương
  án, độ khó 2 có đủ phương án, độ khó 3 tự gõ (câu đáp dài như chào hỏi, từ để hỏi thì vẫn chọn).
- **Chấm câu tự gõ:** không phân biệt chữ hoa, chữ thường, dấu câu; chấp nhận các cách viết trong danh sách
  (grey/gray, rubber/eraser).
- **Phát âm, nói, viết đoạn:** luyện trong phần trò chuyện với AI, không tính vào mức nắm vững.
"""

SUBJECT_RULES = {
    "physics": PHYSICS_RULES,
    "chemistry": CHEMISTRY_RULES,
    "literature": LITERATURE_RULES,
    "english": ENGLISH_RULES,
}

ORIGIN = {
    "bien_soan": "Học cùng biên soạn",
    "dan_gian": "văn học dân gian",
    "van_ban_goc": "văn bản gốc, **cần đối chiếu với SGK / bản in chuẩn**",
}

ASK_TEACHER = """\
## Thầy cô xem giúp

1. Tên kỹ năng, lớp, học kì và thứ tự có đúng chương trình GDPT 2018 không? Thiếu kỹ năng quan trọng nào?
   (Học cùng chỉ ra bài của học kì 2 từ giữa tháng 1, khi trường đã dạy tới.)
2. Kỹ năng nền (điều kiện trước) có hợp lý không?
3. Câu hỏi mẫu: đề có rõ, đúng thuật ngữ sách giáo khoa, số liệu có thực tế không? Đáp án có đúng không?
4. Độ khó 1–2–3 có tăng dần hợp lý không?
5. «Vững sau ít nhất N câu»: học sinh được coi là vững một kỹ năng khi làm đúng từ 80% số câu gần
   nhất (lần làm đầu tiên của mỗi câu), và đã làm ít nhất N câu. N hiện theo lớp (lớp 1–3: 5,
   lớp 4–5: 6, lớp 6–9: 8, lớp 10–12: 10). Kỹ năng nào cần nhiều hoặc ít câu hơn, thầy cô ghi
   số câu vào cột Góp ý.

Ghi nhận xét vào file **{csv}** (cột «Nhận xét: Đạt / Sửa / Bỏ» và «Góp ý»), mở bằng Excel hoặc Google Sheets.
"""


def export(subject: str) -> tuple[str, str]:
    graph = get_graph(subject)
    maths = get_graph("math")
    out = get_settings().content_dir / "review"
    out.mkdir(exist_ok=True)
    name = SUBJECT_NAMES.get(subject, subject)
    by_grade = defaultdict(list)
    for s in graph.skills:
        by_grade[s.grade].append(s)

    md = [
        f"# Học cùng · {name}: kỹ năng và câu hỏi mẫu để thầy cô xem lại",
        "",
        f"Tạo tự động ngày {date.today():%d/%m/%Y} từ mã nguồn (hoccung-backend, `review_export`). "
        f"{len(graph.skills)} kỹ năng, lớp {min(by_grade)}–{max(by_grade)}, "
        f"{len(SEEDS)} câu mẫu cho mỗi độ khó. Đừng sửa file này trực tiếp: góp ý vào file CSV đi kèm.",
        "",
        ASK_TEACHER.format(csv=f"{subject}.csv"),
        RULES.format(
            weak=HOMEWORK_MIX["weak"],
            current=HOMEWORK_MIX["current"],
            review=HOMEWORK_MIX["review"],
            f_current=FOCUS_MIX["current"],
            f_weak=FOCUS_MIX["weak"],
            f_review=FOCUS_MIX["review"],
        ),
    ]
    extra = SUBJECT_RULES.get(subject)
    if extra:
        md[-1] = md[-1].rstrip("\n")
        md.append(extra)
    if subject == "literature":
        from app.learning.gen_literature import content

        md += ["## Văn bản đọc hiểu", ""]
        for pid, p in content()["passages"].items():
            md += [f"### {p['title']} · {p['author']}", "", f"Mã `{pid}` · Nguồn: {ORIGIN[p['origin']]}", ""]
            lines = p["text"].strip().splitlines()
            md += [f"> {ln}  " if ln.strip() else ">" for ln in lines] + [""]
    rows = []
    for grade in sorted(by_grade):
        md += [f"## Lớp {grade}", ""]
        for s in by_grade[grade]:
            md.append(f"### {s.name}")
            md.append("")
            meta = [f"Mã `{s.code}`", f"Học kì {s.term}", f"Vững sau ít nhất {mm.strong_after(s.code)} câu"]
            if s.prereqs:
                meta.append(f"Cần trước: {', '.join(graph.by_code[p].name for p in s.prereqs)}")
            if s.math_basis:
                meta.append(f"Nền Toán: {', '.join(maths.by_code[p].name for p in s.math_basis)}")
            md += [" · ".join(meta), ""]
            md.append("| Độ khó | Câu hỏi | Đáp án | Công thức |")
            md.append("|---|---|---|---|")
            for d in (1, 2, 3):
                for seed in SEEDS:
                    q = generate(s.code, d, seed)
                    formula = q["data"].get("formula") or q["answer"].get("explain", "")
                    answer = q["answer"]["display"]
                    question = q["prompt"]
                    if q["data"].get("passage"):
                        question = f"[Văn bản: {q['data']['passage']['title']}] " + question
                    if q["kind"] == "text":
                        answer = " / ".join(q["answer"]["accept"])
                    if q["kind"] == "choice":
                        choices = q["data"]["choices"]
                        answer = choices[q["answer"]["index"]]
                        question += " " + "  ".join(f"{'ABCDEFGH'[i]}. {c}" for i, c in enumerate(choices))
                    prompt = question.replace("|", "\\|").replace("\n", " ")
                    md.append(f"| {DIFFICULTY[d]} | {prompt} | {answer} | {formula} |")
                    rows.append(
                        {
                            "Môn": name,
                            "Lớp": grade,
                            "Học kì": s.term,
                            "Vững sau (số câu)": mm.strong_after(s.code),
                            "Mã kỹ năng": s.code,
                            "Kỹ năng": s.name,
                            "Độ khó": d,
                            "Mẫu số": seed,
                            "Câu hỏi": question,
                            "Đáp án": answer,
                            "Công thức / cách giải": formula,
                            "Cách viết đáp án": q["data"].get("answer_format") or ANSWER_FORMAT[q["kind"]],
                            "Nhận xét: Đạt / Sửa / Bỏ": "",
                            "Góp ý": "",
                        }
                    )
            md.append("")
    if subject == "literature":
        md += writing_section()
    md_path = out / f"{subject}.md"
    csv_path = out / f"{subject}.csv"
    md_path.write_text("\n".join(md), encoding="utf-8", newline="\n")
    with csv_path.open("w", encoding="utf-8-sig", newline="") as f:  # BOM: Excel opens it as UTF-8
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)
    return str(md_path), str(csv_path)


def writing_section() -> list[str]:
    """Ngữ văn writing practice: the checklists and the tasks, for teachers to review."""
    import yaml

    from app.learning.writing import tasks

    path = get_settings().content_dir / "literature" / "writing_tasks.yaml"
    checklists = yaml.safe_load(path.read_text(encoding="utf-8"))["checklists"]
    form = {"doan_van": "Đoạn văn", "bai_van": "Bài văn"}
    md = ["## Luyện viết", "", "### Bảng kiểm (AI nhận xét theo các câu hỏi này)", ""]
    for name, points in checklists.items():
        md += [f"**{name}**", ""]
        md += [f"{i}. {p['name']}: {p['ask']}" for i, p in enumerate(points, 1)] + [""]
    md += [
        "### Đề viết",
        "",
        "| Lớp | Dạng | Bảng kiểm | Số chữ | Đề | Văn bản |",
        "|---|---|---|---|---|---|",
    ]
    for t in tasks().values():
        g = f"{t.grades[0]}" if t.grades[0] == t.grades[1] else f"{t.grades[0]}–{t.grades[1]}"
        words = f"{t.words[0]}–{t.words[1]}"
        md.append(f"| {g} | {form[t.form]} | {t.type} | {words} | {t.prompt} | {t.passage or ''} |")
    return md + [""]


def main(argv: list[str]) -> None:
    subjects = argv or list(READY_SUBJECTS)
    for subject in subjects:
        md, csv_file = export(subject)
        print(f"{subject}: {md}, {csv_file}")


if __name__ == "__main__":
    main(sys.argv[1:])
