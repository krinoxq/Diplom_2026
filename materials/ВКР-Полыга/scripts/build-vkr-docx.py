"""Сборка главы 2 ВКР из черновиков. Требуется python-docx."""

import re
from io import BytesIO
from pathlib import Path
from zipfile import ZipFile

from docx import Document
from docx.enum.table import WD_TABLE_ALIGNMENT
from docx.enum.text import WD_ALIGN_PARAGRAPH, WD_BREAK
from docx.oxml import OxmlElement
from docx.oxml.ns import qn
from docx.shared import Emu, Pt, RGBColor


ROOT = Path(__file__).resolve().parents[1]
ORIGINAL = ROOT / "Полыга К.Ю. ВКР 12.10.26.docx"
OUTPUT = ROOT / "Полыга К.Ю. ВКР 08.12.26.docx"
DRAFTS = (
    "2.1-stend-obekt.md",
    "2.2-derevo-ugroz.md",
    "2.3-baza-sootvetstviy.md",
    "2.4-massiv-dannyh.md",
    "2.5-graf-scenariev.md",
)
CHAPTER = (
    "2 Создание информационного обеспечения, необходимого и достаточного "
    "для проактивного риск-анализа инфраструктуры контейнеризации Kubernetes"
)
BIBLIOGRAPHY = "СПИСОК ЛИТЕРАТУРЫ"
SOURCE_MARKER = re.compile(r"(\[ИСТОЧНИК:[^\]]*\])")
MD_HEADING = re.compile(r"^#{1,6}\s+")
TABLE_PLACEHOLDER = re.compile(r"\[ТАБЛИЦА:\s*(.+)\]")
FIGURE_PLACEHOLDER = re.compile(r"\[РИСУНОК:\s*(.+?)\s+–\s+(.+)\]")
SHORT_DASH = str.maketrans({"\u2014": "–", "\u2015": "–"})


def clean_text(text):
    return MD_HEADING.sub("", text).replace("`", "").translate(SHORT_DASH)


def write_text(paragraph, text, size=None):
    for index, part in enumerate(SOURCE_MARKER.split(text)):
        if part:
            run = paragraph.add_run(part)
            if size is not None:
                run.font.size = Pt(size)
            if index % 2:
                run.italic = True
                run.font.color.rgb = RGBColor.from_string("666666")


def read_table(lines, start):
    while start < len(lines) and not lines[start]:
        start += 1

    end = start
    rows = []
    while end < len(lines) and lines[end].startswith("|"):
        cells = re.split(r"(?<!\\)\|", lines[end].removeprefix("|").removesuffix("|"))
        rows.append([cell.strip().replace(r"\|", "|") for cell in cells])
        end += 1

    if (
        len(rows) < 2
        or any(len(row) != len(rows[0]) for row in rows)
        or not all(re.fullmatch(r":?-{3,}:?", cell) for cell in rows[1])
    ):
        raise ValueError(f"Ожидалась корректная Markdown-таблица у строки {start + 1}")
    alignments = []
    for cell in rows[1]:
        if cell.startswith(":") and cell.endswith(":"):
            alignments.append(WD_ALIGN_PARAGRAPH.CENTER)
        elif cell.endswith(":"):
            alignments.append(WD_ALIGN_PARAGRAPH.RIGHT)
        else:
            alignments.append(WD_ALIGN_PARAGRAPH.LEFT)
    return [rows[0], *rows[2:]], alignments, end


def insert_table(document, anchor, title, rows, alignments, style, width):
    anchor.insert_paragraph_before()
    caption = anchor.insert_paragraph_before(f"Таблица – {title}")
    caption.alignment = WD_ALIGN_PARAGRAPH.LEFT
    caption.paragraph_format.first_line_indent = Pt(0)
    caption.paragraph_format.keep_with_next = True

    table = document.add_table(rows=len(rows), cols=len(rows[0]), style=style)
    anchor._p.addprevious(table._tbl)
    table.alignment = WD_TABLE_ALIGNMENT.CENTER
    table.autofit = False
    table_width = table._tbl.tblPr.find(qn("w:tblW"))
    table_width.set(qn("w:type"), "dxa")
    table_width.set(qn("w:w"), str(Emu(width).twips))

    # Длинным текстовым графам нужно больше места, чем числам и обозначениям.
    weights = [max(9, max(map(len, column))) ** 0.5 for column in zip(*rows)]
    total_weight = sum(weights)
    widths = [Emu(round(width * weight / total_weight)) for weight in weights]
    for column, column_width in zip(table.columns, widths):
        column.width = column_width

    for row_index, (row, values) in enumerate(zip(table.rows, rows)):
        header = row_index == 0
        for cell, value, column_width, alignment in zip(row.cells, values, widths, alignments):
            cell.width = column_width
            paragraph = cell.paragraphs[0]
            paragraph.paragraph_format.first_line_indent = Pt(0)
            paragraph.paragraph_format.line_spacing = 1.0
            if header:
                paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
                paragraph.paragraph_format.keep_with_next = True
            else:
                paragraph.alignment = alignment
            write_text(paragraph, value, size=12)

    table.rows[0]._tr.get_or_add_trPr().append(OxmlElement("w:tblHeader"))
    anchor.insert_paragraph_before()


def insert_subsection(document, anchor, path, table_style, table_width):
    lines = [clean_text(line.strip()) for line in path.read_text(encoding="utf-8-sig").splitlines()]
    anchor.insert_paragraph_before(lines[0], style="Heading 2")
    source_size = None
    index = 1
    while index < len(lines):
        line = lines[index]
        index += 1
        if not line:
            continue

        table = TABLE_PLACEHOLDER.fullmatch(line)
        figure = FIGURE_PLACEHOLDER.fullmatch(line)
        if table:
            rows, alignments, index = read_table(lines, index)
            insert_table(document, anchor, table[1], rows, alignments, table_style, table_width)
        elif figure:
            paragraph = anchor.insert_paragraph_before()
            paragraph.alignment = WD_ALIGN_PARAGRAPH.CENTER
            paragraph.paragraph_format.first_line_indent = Pt(0)
            paragraph.add_run(f"Рисунок – {figure[1]} (черновик: {figure[2]})").italic = True
        elif line == "Предлагаемые источники":
            source_size = 12
            paragraph = anchor.insert_paragraph_before()
            paragraph.paragraph_format.keep_with_next = True
            write_text(paragraph, "Предлагаемые источники (к проверке)", size=source_size)
        else:
            write_text(anchor.insert_paragraph_before(), line, size=source_size)


def save_copy(document):
    # Переносим остальные части пакета без пересериализации, включая стили и настройки.
    main_part = str(document.part.partname).lstrip("/")
    package = BytesIO()
    with ZipFile(ORIGINAL) as original, ZipFile(package, "w") as copy:
        copy.comment = original.comment
        for entry in original.infolist():
            data = document.part.blob if entry.filename == main_part else original.read(entry)
            copy.writestr(entry, data)
    OUTPUT.write_bytes(package.getbuffer())


def build():
    document = Document(ORIGINAL)
    paragraphs = document.paragraphs
    original_paragraphs = len(paragraphs)
    original_tables = len(document.tables)
    original_blocks = len(document._body._element)
    bibliography, = (
        paragraph for paragraph in paragraphs
        if paragraph.style.name == "Heading 1" and paragraph.text.strip() == BIBLIOGRAPHY
    )
    preceding = bibliography._p.getprevious()
    if preceding is None or preceding.tag != qn("w:p") or not preceding.xpath('.//w:br[@w:type="page"]'):
        raise ValueError("Перед списком литературы не найден отдельный разрыв страницы")

    body = document._body._element
    first_added_block = body.index(preceding)
    anchor = paragraphs[paragraphs.index(bibliography) - 1]
    table_style = document.tables[0].style
    section = document.sections[-1]
    table_width = section.page_width - section.left_margin - section.right_margin

    page_break = anchor.insert_paragraph_before()
    page_break.paragraph_format.first_line_indent = Pt(0)
    page_break.add_run().add_break(WD_BREAK.PAGE)
    anchor.insert_paragraph_before(CHAPTER, style="Heading 1")
    for name in DRAFTS:
        insert_subsection(document, anchor, ROOT / "draft" / name, table_style, table_width)

    save_copy(document)
    reopened = Document(OUTPUT)
    added_paragraphs = len(reopened.paragraphs) - original_paragraphs
    added_tables = len(reopened.tables) - original_tables
    reopened_body = reopened._body._element
    last_added_block = first_added_block + len(reopened_body) - original_blocks
    added_blocks = reopened_body[first_added_block:last_added_block]
    counted_paragraphs = sum(block.tag == qn("w:p") for block in added_blocks)
    counted_tables = sum(block.tag == qn("w:tbl") for block in added_blocks)
    long_dashes = sum(
        (node.text or "").count("\u2014")
        for block in added_blocks
        for node in block.iter(qn("w:t"))
    )
    if (added_paragraphs, added_tables) != (counted_paragraphs, counted_tables) or long_dashes:
        raise ValueError("Собранный документ не прошёл контроль абзацев, таблиц и тире")

    print(OUTPUT)
    print(f"Добавлено абзацев: {added_paragraphs}; таблиц: {added_tables}")
    print(f"Счётчик U+2014 в добавленном тексте: {long_dashes}")


if __name__ == "__main__":
    build()
