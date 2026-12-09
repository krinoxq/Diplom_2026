"""Verify captions, references, rendered images and chapter 3 numbering."""

import re
from collections import Counter
from pathlib import Path
from runpy import run_path
import sys

import docx
from docx.enum.text import WD_ALIGN_PARAGRAPH
from docx.oxml.ns import qn
from docx.shared import Cm
from docx.text.paragraph import Paragraph

BUILD = run_path(str(Path(__file__).with_name("build-vkr-docx.py")))
FIGURE_FILES = {
    "2.1": "stand-scheme.png",
    "2.2": "threat-tree.png",
    "2.3": "scenario-set.png",
    "2.4": "attack-graph.png",
}
CAPTION = re.compile(r"(Таблица|Рисунок) (2\.\d+) – (\S.*)")


def expected_markers(paths):
    for path in paths:
        for line in path.read_text(encoding="utf-8").splitlines():
            if marker := BUILD["MARKER"].fullmatch(line.strip()):
                kind, title = marker.groups()
                yield kind.capitalize(), BUILD["marker_title"](kind, title)


def main():
    document = docx.Document(BUILD["DST"])
    expected = {"Таблица": [], "Рисунок": []}
    for kind, title in expected_markers(BUILD["chapter2_sources"]()):
        expected[kind].append(title)

    failures = []

    def report(label, faults):
        faults = list(faults)
        print(f"{'FAIL' if faults else 'PASS'}: {label}")
        failures.extend(faults)
        for fault in faults:
            print(f"  {fault}")

    chapter = 0
    preceding = []
    captions = {"Таблица": [], "Рисунок": []}
    absent_references, formatting, images, chapter3_images, malformed = [], [], [], [], []
    counters = Counter()
    seen_chapter3 = []
    for element in document._element.body:
        if element.tag != qn("w:p"):
            continue
        para = Paragraph(element, document._body)
        text = para.text
        if text == BUILD["CHAPTER_TITLE"]:
            chapter = 2
        elif text == BUILD["CHAPTER3_TITLE"]:
            chapter = 3
        elif text.strip().upper().startswith("СПИСОК ЛИТЕРАТУРЫ"):
            chapter = 0
        if chapter == 3 and re.match(r"(Таблица|Рисунок) 3\.\d+ – ", text):
            seen_chapter3.append(text)
            if text.startswith("Рисунок "):
                picture = Paragraph(element.getprevious(), document._body)
                shapes = picture._p.xpath("./w:r/w:drawing/wp:inline")
                if len(shapes) != 1 or shapes[0].extent.cx != Cm(18) or picture.alignment != WD_ALIGN_PARAGRAPH.CENTER:
                    chapter3_images.append(text)
        if chapter != 2:
            continue
        if not (match := CAPTION.fullmatch(text)):
            if re.match(r"^(Таблица|Рисунок) (?:–|2\.)", text):
                malformed.append(text)
            preceding.append(text)
            continue

        kind, number, title = match.groups()
        counters[kind] += 1
        captions[kind].append((number, title))
        stem = "таблиц" if kind == "Таблица" else "рисунк"
        ref = re.compile(rf"\b{stem}[аеуыиейо]\s+{re.escape(number)}(?!\d|\.\d)", re.I)
        if not any(ref.search(line) for line in preceding):
            absent_references.append(text)
        zero_indent = para.paragraph_format.first_line_indent == Cm(0)
        if kind == "Таблица":
            if (not zero_indent or para.alignment != WD_ALIGN_PARAGRAPH.LEFT
                    or element.getnext() is None or element.getnext().tag != qn("w:tbl")):
                formatting.append(text)
        else:
            picture = Paragraph(element.getprevious(), document._body)
            if (not zero_indent or para.alignment != WD_ALIGN_PARAGRAPH.CENTER or title.endswith(".")
                    or picture.alignment != WD_ALIGN_PARAGRAPH.CENTER
                    or picture.paragraph_format.first_line_indent != Cm(0)):
                formatting.append(text)
            inlines = picture._p.xpath("./w:r/w:drawing/wp:inline")
            if len(inlines) != 1 or inlines[0].extent.cx != Cm(18):
                images.append(f"{number}: ожидается один inline PNG шириной 18 см")
                continue
            rid, = inlines[0].xpath(".//a:blip/@r:embed")
            expected_file = FIGURE_FILES.get(number)
            if not expected_file or document.part.related_parts[rid].blob != (
                BUILD["BASE"] / "figures" / expected_file
            ).read_bytes():
                images.append(f"{number}: содержимое DOCX media не совпадает с {expected_file}")

    numbering = malformed[:]
    for kind, titles in expected.items():
        actual = captions[kind]
        if actual != [(f"2.{i}", title) for i, title in enumerate(titles, 1)]:
            numbering.append(f"{kind}: ожидалось {len(titles)}, найдено {len(actual)}; проверьте порядок")
    chapter3_expected = [f"{kind} {title}" for kind, title in
                         expected_markers(sorted(BUILD["DRAFT"].glob("3.*.md")))]
    text = BUILD["document_text"](document)
    report(f"Подписи и сквозные номера главы 2 ({counters['Таблица']} таблиц, {counters['Рисунок']} рисунка)", numbering)
    report("Ссылка до каждого объекта главы 2", absent_references)
    report("Расположение, выравнивание и отступы подписей", formatting)
    report("Рисунки главы 2: PNG, 18 см; 2.3 = scenario-set, 2.4 = attack-graph по байтам media", images)
    report("Номера главы 3 по черновикам и ширина её рисунков 18 см",
           chapter3_images + (["Подписи главы 3 отличаются от исходных маркеров"]
                              if seen_chapter3 != chapter3_expected else []))
    report(f"U+2014 = {text.count(chr(0x2014))}, U+2015 = {text.count(chr(0x2015))}",
           ["Обнаружены длинные тире"] if "\u2014" in text or "\u2015" in text else [])
    return bool(failures)


if __name__ == "__main__":
    sys.exit(main())
