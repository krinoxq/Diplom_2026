"""Сборка «Полыга К.Ю. ВКР 08.12.26.docx»: копия 12.10 + глава 2 из черновиков.

Источник 12.10 не изменяется. Рисунки 2.1/2.2/2.5 вставляются из figures/*.png,
остальные placeholder'ы переносятся текстом. Маркеры [ИСТОЧНИК: ...] — серым
курсивом. Скрипт идемпотентен: каждый запуск собирает файл заново из 12.10.
"""

import re
import shutil
import sys
from pathlib import Path

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.shared import Cm, Pt, RGBColor

BASE = Path(__file__).resolve().parent.parent
SRC = BASE / "Полыга К.Ю. ВКР 12.10.26.docx"
DST = BASE / "Полыга К.Ю. ВКР 08.12.26.docx"
DRAFT = BASE / "draft"
FIGURES = {
    "2.1": [BASE / "figures" / "stand-scheme.png"],
    "2.2": [BASE / "figures" / "threat-tree.png"],
    "2.5": [BASE / "figures" / "attack-graph.png",
            BASE / "figures" / "scenario-set.png"],
}
CHAPTER_TITLE = ("2 Создание информационного обеспечения, необходимого и "
                 "достаточного для проактивного риск-анализа инфраструктуры "
                 "контейнеризации Kubernetes")
GRAY = RGBColor(0x80, 0x80, 0x80)
SRC_RE = re.compile(r"(\[ИСТОЧНИК:.*?\])")

stats = {"par": 0, "tbl": 0, "img": 0}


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
        for j, cell in enumerate(row):
            c = t.cell(i, j)
            c.text = ""
            run = c.paragraphs[0].add_run(cell)
            run.font.size = Pt(12)
            if i == 0:
                run.bold = True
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


def build_subsection(doc, anchor, path):
    lines = path.read_text(encoding="utf-8").splitlines()
    key = path.name[:3]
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
        m = re.match(r"\[ТАБЛИЦА:\s*(.+?)\]", line)
        if m:
            cap = add_par(doc, anchor)
            cap.paragraph_format.first_line_indent = Cm(0)
            add_text_with_markers(cap, f"Таблица – {m.group(1)}")
            while i < len(lines) and not lines[i].strip():
                i += 1
            rows, i = parse_table(lines, i)
            if rows:
                add_table(doc, anchor, rows)
            continue
        m = re.match(r"\[РИСУНОК:\s*(.+?)\]", line)
        if m:
            body = m.group(1)
            name = re.split(r"\s+[–-]\s+", body, maxsplit=1)[0]
            imgs = FIGURES.get(key) or []
            img = imgs.pop(0) if imgs else None
            if img and img.exists():
                p = add_par(doc, anchor)
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                p.paragraph_format.first_line_indent = Cm(0)
                p.add_run().add_picture(str(img), width=Cm(16))
                stats["img"] += 1
                cap = add_par(doc, anchor)
                cap.alignment = WD_ALIGN_PARAGRAPH.CENTER
                cap.paragraph_format.first_line_indent = Cm(0)
                add_text_with_markers(cap, f"Рисунок – {name}")
            else:
                p = add_par(doc, anchor)
                p.alignment = WD_ALIGN_PARAGRAPH.CENTER
                run = p.add_run(f"Рисунок – {body} (черновик)")
                run.italic = True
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


def main():
    shutil.copy(SRC, DST)
    doc = docx.Document(DST)
    anchor = next((p for p in doc.paragraphs
                   if p.text.strip().upper().startswith("СПИСОК ЛИТЕРАТУРЫ")), None)
    if anchor is None:
        sys.exit("якорь «СПИСОК ЛИТЕРАТУРЫ» не найден")

    head = add_par(doc, anchor, "Heading 1")
    head.paragraph_format.page_break_before = True
    head.add_run(CHAPTER_TITLE)

    for md in sorted(DRAFT.glob("2.*.md")):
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

    doc.save(DST)

    check = docx.Document(DST)
    added_text = "\n".join(p.text for p in check.paragraphs)
    print(f"файл: {DST}")
    print(f"абзацев добавлено: {stats['par']}, таблиц: {stats['tbl']}, рисунков: {stats['img']}")
    print(f"всего абзацев в документе: {len(check.paragraphs)}, таблиц: {len(check.tables)}")
    print(f"счётчик U+2014 по документу: {added_text.count(chr(0x2014))}")


if __name__ == "__main__":
    main()
