"""Replace named chapter 2 references using caption order in the drafts."""

from collections import Counter
import re
from runpy import run_path
from pathlib import Path

BUILD = run_path(str(Path(__file__).with_name("build-vkr-docx.py")))
MARKER = BUILD["MARKER"]
NAMED_REF = re.compile(r'\b(?P<noun>таблиц[аеуыией]|рисунк[аеуои]|рисунок)\s+["«](?P<title>[^"»]+)["»]', re.I)
ALIASES = {
    "таблице базы соответствий": "Реестр соответствий CAPEC – тактика – техника ATT&CK – CVE – компенсационная мера",
    "таблице сверки": "Сверка базы соответствий с базой знаний",
    "таблицы системообразующих угроз": "Системообразующие угрозы стенд-объекта",
    "таблице звеньев дерева подраздела 2.2": "Фрагмент дерева угроз – цепочки индуцированных рисков",
    "таблице звеньев группы Г04": "Звенья сценариев группы Г04",
}
INTRODUCTIONS = {
    "Карточка отбора CVE для реестра": "Этапы отбора CVE сведены в таблицу {number}.",
    "Группы сценариев атак": "Пути и статусы групп приведены в таблице {number}.",
    "Трассировка звеньев дерева к конечным активам": "Соответствия звеньев и активов приведены в таблице {number}.",
}


def main():
    sources = {}
    captions = {}
    counts = Counter()
    for path in BUILD["chapter2_sources"]():
        lines = path.read_text(encoding="utf-8").splitlines()
        sources[path] = lines
        for line in lines:
            if marker := MARKER.fullmatch(line.strip()):
                kind, body = marker.groups()
                title = BUILD["marker_title"](kind, body)
                if title in captions:
                    raise ValueError(f"Повтор подписи: {title}")
                counts[kind] += 1
                captions[title] = (kind, f"2.{counts[kind]}")

    missed = set()
    changed = Counter()
    seen = set()
    for path, lines in sources.items():
        result = []
        for line in lines:
            if marker := MARKER.fullmatch(line.strip()):
                kind, body = marker.groups()
                title = BUILD["marker_title"](kind, body)
                _, number = captions[title]
                if (kind, number) not in seen:
                    if title.startswith("Звенья сценариев группы "):
                        lead = f"Звенья группы {title.split()[-1]} приведены в таблице {number}."
                    else:
                        lead = INTRODUCTIONS.get(title, "Сведения приведены в таблице {number}." if kind == "ТАБЛИЦА"
                                                 else "Схема представлена на рисунке {number}.").format(number=number)
                    result.extend([lead, ""])
                    changed["added"] += 1
            elif not line.lstrip().startswith("|"):
                def replace_ref(match):
                    title = match["title"]
                    if title not in captions:
                        missed.add(title)
                        return match[0]
                    changed["replaced"] += 1
                    return f'{match["noun"]} {captions[title][1]}'

                line = NAMED_REF.sub(replace_ref, line)
                for phrase, title in ALIASES.items():
                    if phrase in line:
                        line = line.replace(phrase, f"{phrase.split()[0]} {captions[title][1]}")
                        changed["replaced"] += 1
                for title, (kind, number) in captions.items():
                    stem = "таблиц" if kind == "ТАБЛИЦА" else "рисунк"
                    if re.search(rf"\b{stem}[аеуыиейо]\s+{re.escape(number)}(?!\d|\.\d)", line, re.I):
                        seen.add((kind, number))
            result.append(line)
        if result != lines:
            path.write_text("\n".join(result) + "\n", encoding="utf-8")

    print(f"Заменено ссылок: {changed['replaced']}; добавлено ссылок до объекта: {changed['added']}")
    print("Названия без соответствия: " + (", ".join(sorted(missed)) if missed else "нет"))
    return bool(missed)


if __name__ == "__main__":
    raise SystemExit(main())
