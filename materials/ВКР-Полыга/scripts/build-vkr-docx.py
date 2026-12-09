"""Сборка «Полыга К.Ю. ВКР 08.12.26.docx»: копия 12.10 + главы 2–4.

Источник 12.10 не изменяется. Рисунки 2.1/2.2/2.5 вставляются из figures/*.png,
остальные placeholder'ы переносятся текстом. Маркеры [ИСТОЧНИК: ...] — серым
курсивом. Скрипт идемпотентен: каждый запуск собирает файл заново из 12.10.
"""

import re
import sys
import tempfile
from collections import Counter
from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt, RGBColor

BASE = Path(__file__).resolve().parent.parent
SRC = BASE / "Полыга К.Ю. ВКР 12.10.26.docx"
DST = BASE / "Полыга К.Ю. ВКР 08.12.26.docx"
DRAFT = BASE / "draft"
FIGURES = {
    "Схема стенд-объекта": "stand-scheme.png",
    "Дерево угроз и индуцированных рисков стенд-объекта": "threat-tree.png",
    "Граф множества сценариев атак": "scenario-set.png",
    "Граф сценариев атак на компоненты кластера": "attack-graph.png",
    "3.1 – Расчётная модель S1 от компрометации legacy-batch до изменения объектов": "ch3-s1.png",
    "3.2 – Расчётная модель S2 с потерей доступности рабочих нагрузок": "ch3-s2.png",
    "3.3 – Расчётная модель S3 с раскрытием секретов etcd": "ch3-s3.png",
    "3.4 – Расчётная модель S4 с выходом из web-frontend и отказом узла": "ch3-s4.png",
    "3.5 – Модели одиннадцати групп сценариев с границами СТАРТ и СТОП": "ch3-all-groups.png",
    "4.1 – Первичный и остаточный риск расчётных сценариев": "ch4-risk-comparison.png",
}
MARKER = re.compile(r"\[(ТАБЛИЦА|РИСУНОК):\s*(.+?)\]")
DASHES = str.maketrans({"—": "–", "―": "–"})
CHAPTER_TITLE = ("2 Создание информационного обеспечения, необходимого и "
                 "достаточного для проактивного риск-анализа инфраструктуры "
                 "контейнеризации Kubernetes")
GRAY = RGBColor(0x80, 0x80, 0x80)
SRC_RE = re.compile(r"(\[ИСТОЧНИК:.*?\])")

stats = {"par": 0, "tbl": 0, "img": 0}

CHAPTER3_TITLE = ("3 Создание аналитического обеспечения проактивной оценки рисков "
                  "нарушения ИБ инфраструктуры контейнеризации Kubernetes")
CHAPTER4_TITLE = ("4 Создание аналитического обеспечения проактивного регулирования "
                  "рисков нарушения ИБ инфраструктуры контейнеризации Kubernetes")


def add_par(doc, anchor, style="Normal"):
    p = doc.add_paragraph(style=style)
    anchor._p.addprevious(p._p)
    stats["par"] += 1
    return p


def add_text_with_markers(p, text, size=None):
    for chunk in SRC_RE.split(text):
        if not chunk:
            continue
        run = p.add_run(chunk)
        if chunk.startswith("[ИСТОЧНИК:"):
            run.italic = True
            run.font.color.rgb = GRAY
        if size:
            run.font.size = size


def add_table(doc, anchor, rows):
    t = doc.add_table(rows=len(rows), cols=len(rows[0]))
    try:
        t.style = doc.styles["Table Grid"]
    except KeyError:
        pass
    anchor._p.addprevious(t._tbl)
    for i, row in enumerate(rows):
        row_props = t.rows[i]._tr.get_or_add_trPr()
        row_props.append(docx.oxml.OxmlElement("w:cantSplit"))
        for j, cell in enumerate(row):
            c = t.cell(i, j)
            c.text = ""
            run = c.paragraphs[0].add_run(cell)
            run.font.size = Pt(12)
            if i == 0:
                run.bold = True
    widths = None
    if rows[0][0] == "CVE":
        widths = [4.1, 1.4, 3.0, 3.8, 3.7]
    elif rows[0][0] == "Ранг и группа":
        widths = [2.4, 3.7, 3.3, 3.3, 3.3]
    if widths and len(widths) == len(rows[0]):
        t.autofit = False
        for col, width in zip(t.columns, widths):
            col.width = Cm(width)
        for row in t.rows:
            for cell, width in zip(row.cells, widths):
                cell.width = Cm(width)
    # повтор строки заголовка на новых страницах
    trPr = t.rows[0]._tr.get_or_add_trPr()
    el = docx.oxml.OxmlElement("w:tblHeader")
    el.set(docx.oxml.ns.qn("w:val"), "true")
    trPr.append(el)
    stats["tbl"] += 1


def parse_table(lines, i):
    rows = []
    while i < len(lines) and lines[i].lstrip().startswith("|"):
        cells = [c.strip() for c in lines[i].strip().strip("|").split("|")]
        if not all(set(c) <= set("-: ") for c in cells):
            rows.append(cells)
        i += 1
    return rows, i


def chapter2_sources():
    return [path for path in sorted(DRAFT.glob("2.*.md"))
            if path.name != "2.5-scenarii-block.md"]


def marker_title(kind, body):
    if kind == "РИСУНОК" and not re.match(r"\d", body):
        return re.split(r"\s+[–-]\s+", body, maxsplit=1)[0].rstrip(".")
    return body


def next_caption(kind, title, chapter2_counts):
    label = kind.capitalize()
    if chapter2_counts is not None:
        chapter2_counts[kind] += 1
        return f"{label} 2.{chapter2_counts[kind]} – {title}"
    prefix = f"{label} " if re.match(r"\d", title) else f"{label} – "
    return prefix + title


def build_subsection(doc, anchor, path, chapter2_counts=None):
    lines = path.read_text(encoding="utf-8").splitlines()
    title_done = False
    sources_mode = False
    i = 0
    while i < len(lines):
        line = lines[i].strip()
        i += 1
        if not line:
            continue
        if not title_done:
            add_text_with_markers(add_par(doc, anchor, "Heading 2"), line)
            title_done = True
            continue
        marker = MARKER.fullmatch(line)
        if marker:
            kind, body = marker.groups()
            title = marker_title(kind, body)
            caption = next_caption(kind, title, chapter2_counts)
            if kind == "ТАБЛИЦА":
                while i < len(lines) and not lines[i].strip():
                    i += 1
                rows, i = parse_table(lines, i)
                if not rows or any(len(row) != len(rows[0]) for row in rows):
                    raise ValueError(f"{path.name}: некорректная таблица «{title}»")
                cap = add_par(doc, anchor)
                cap.alignment = WD_ALIGN_PARAGRAPH.LEFT
                cap.paragraph_format.first_line_indent = Cm(0)
                cap.paragraph_format.keep_with_next = True
                add_text_with_markers(cap, caption)
                add_table(doc, anchor, rows)
            else:
                filename = FIGURES.get(title)
                if filename is None:
                    raise ValueError(f"{path.name}: не указан файл рисунка «{title}»")
                add_figure(doc, anchor, caption, BASE / "figures" / filename)
            continue
        if line.lower().startswith("предлагаемые источники"):
            sources_mode = True
            p = add_par(doc, anchor)
            run = p.add_run("Предлагаемые источники (к проверке)")
            run.bold = True
            run.font.size = Pt(12)
            continue
        if sources_mode and line.startswith("- "):
            p = add_par(doc, anchor)
            p.paragraph_format.first_line_indent = Cm(0)
            add_text_with_markers(p, line[2:], size=Pt(12))
            continue
        line = re.sub(r"^#{1,4}\s*", "", line).replace("`", "")
        add_text_with_markers(add_par(doc, anchor), line)


def add_figure(doc, anchor, caption, image):
    picture = add_par(doc, anchor)
    picture.alignment = WD_ALIGN_PARAGRAPH.CENTER
    picture.paragraph_format.first_line_indent = Cm(0)
    picture.paragraph_format.keep_with_next = True
    picture.add_run().add_picture(str(image), width=Cm(18))
    stats["img"] += 1

    cap = add_par(doc, anchor)
    cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
    cap.paragraph_format.first_line_indent = Cm(0)
    add_text_with_markers(cap, caption)


def normalize_dashes(doc):
    for part in doc.part.package.parts:
        if isinstance(part, docx.opc.part.XmlPart):
            for node in part.element.xpath(".//*[local-name()='t' or local-name()='delText']"):
                if node.text:
                    node.text = node.text.translate(DASHES)


def document_text(doc):
    return "".join(
        node.text or ""
        for part in doc.part.package.parts if isinstance(part, docx.opc.part.XmlPart)
        for node in part.element.xpath(".//*[local-name()='t' or local-name()='delText']")
    )


def main():
    for key in stats:
        stats[key] = 0
    doc = docx.Document(SRC)
    anchor = next((p for p in doc.paragraphs
                   if p.text.strip().upper().startswith("СПИСОК ЛИТЕРАТУРЫ")), None)
    if anchor is None:
        sys.exit("якорь «СПИСОК ЛИТЕРАТУРЫ» не найден")
    anchor.paragraph_format.page_break_before = True

    head = add_par(doc, anchor, "Heading 1")
    head.paragraph_format.page_break_before = True
    head.add_run(CHAPTER_TITLE)

    chapter2_counts = Counter()
    for md in chapter2_sources():
        build_subsection(doc, anchor, md, chapter2_counts)

    for number, title in ((3, CHAPTER3_TITLE), (4, CHAPTER4_TITLE)):
        sources = sorted(DRAFT.glob(f"{number}.*.md"))
        if sources:
            head = add_par(doc, anchor, "Heading 1")
            head.paragraph_format.page_break_before = True
            head.add_run(title)
            for md in sources:
                build_subsection(doc, anchor, md)

    # новые источники главы 2 дописываются в конец списка литературы
    src_file = DRAFT / "gl2-sources.txt"
    if src_file.exists():
        last = next(p for p in reversed(doc.paragraphs) if p.text.strip())
        for line in src_file.read_text(encoding="utf-8").splitlines():
            if not line.strip():
                continue
            p = doc.add_paragraph(style="Normal")
            last._p.addnext(p._p)
            last = p
            p.add_run(line.strip())
            stats["par"] += 1

    normalize_dashes(doc)
    with tempfile.TemporaryDirectory(prefix="vkr-build-", dir=BASE) as folder:
        candidate = Path(folder) / DST.name
        doc.save(candidate)
        check = docx.Document(candidate)
        added_text = document_text(check)
        candidate.replace(DST)
    print(f"файл: {DST}")
    print(f"абзацев добавлено: {stats['par']}, таблиц: {stats['tbl']}, рисунков: {stats['img']}")
    print(f"всего абзацев в документе: {len(check.paragraphs)}, таблиц: {len(check.tables)}")
    print(f"счётчик U+2014 по документу: {added_text.count(chr(0x2014))}")


if __name__ == "__main__":
    main()
