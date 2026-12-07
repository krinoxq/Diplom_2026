#!/usr/bin/env python3
"""Сбор ДС-2 из NVD API 2.0 и FIRST EPSS API."""

import argparse
import csv
import json
import re
import sys
from datetime import date
from http.client import HTTPException
from pathlib import Path
from time import sleep
from urllib.error import HTTPError
from urllib.parse import unquote, urlencode, urlsplit
from urllib.request import Request, urlopen


COMPONENTS = ("kube-apiserver", "etcd", "containerd", "runc", "ingress-nginx")
RUNC_CPE = "cpe:2.3:a:linuxfoundation:runc"
NVD_API = "https://services.nvd.nist.gov/rest/json/cves/2.0"
EPSS_API = "https://api.first.org/data/v1/epss"
PAGE_SIZE = 40
COMPONENT_LIMIT = 15
COMPONENT_DELAY = 8
RETRY_DELAY = 40
MAX_ATTEMPTS = 3
OUTPUT_DIR = Path(__file__).resolve().parents[1] / "datasets" / "DS2"
CSV_FIELDS = (
    "component", "cve_id", "published", "cwe", "cvss_version", "cvss_score",
    "cvss_vector", "epss_score", "epss_percentile", "description",
)


class NvdUnavailable(Exception):
    """Исчерпан лимит повторных запросов к NVD."""


def get_json(url, params):
    request = Request(
        f"{url}?{urlencode(params)}",
        headers={"User-Agent": "vkr-polyga-research", "Accept": "application/json"},
    )
    with urlopen(request, timeout=30) as response:
        body = response.read()
    return body, json.loads(body)


def fetch_nvd(component):
    # cpeName в NVD API 2.0 требует конкретную версию продукта.
    params = {"resultsPerPage": PAGE_SIZE}
    if component == "runc":
        params["virtualMatchString"] = RUNC_CPE
    else:
        params["keywordSearch"] = component
    for attempt in range(1, MAX_ATTEMPTS + 1):
        try:
            body, data = get_json(NVD_API, params)
            if not isinstance(data, dict) or not isinstance(data.get("vulnerabilities"), list):
                raise ValueError("В ответе NVD отсутствует массив vulnerabilities")
            return body, data
        except HTTPError as error:
            if error.code not in (403, 429) and not 500 <= error.code < 600:
                raise
            failure = str(error)
        except (OSError, HTTPException) as error:
            failure = str(error)

        if attempt == MAX_ATTEMPTS:
            raise NvdUnavailable(f"{failure} (попыток: {attempt})")
        print(f"{component}: {failure}. Повтор через {RETRY_DELAY} с.", flush=True)
        sleep(RETRY_DELAY)


def advisory_mentions(reference, component_pattern):
    url = unquote(reference["url"])
    path = urlsplit(url).path.lower()
    is_advisory = any("advisory" in tag.lower() for tag in reference.get("tags", []))
    return (is_advisory or re.search(r"/(?:security-)?advisor(?:y|ies)(?:/|$)", path)) and (
        component_pattern.search(url) is not None
    )


def select_cvss(metrics):
    for key in ("cvssMetricV40", "cvssMetricV31", "cvssMetricV30"):
        if entries := metrics.get(key):
            metric = min(entries, key=lambda entry: entry.get("type") != "Primary")
            data = metric["cvssData"]
            return data["version"], data["baseScore"], data["vectorString"]
    return "", None, ""


def select_cves(component, vulnerabilities):
    component_pattern = None
    if component != "runc":
        component_pattern = re.compile(
            rf"(?<![a-z0-9]){re.escape(component)}(?![a-z0-9])", re.IGNORECASE
        )
    records = []
    for item in vulnerabilities:
        cve = item["cve"]
        description = next(
            (entry["value"] for entry in cve["descriptions"] if entry["lang"] == "en"), ""
        )
        if component_pattern and not (component_pattern.search(description) or any(
            advisory_mentions(reference, component_pattern) for reference in cve.get("references", [])
        )):
            continue

        weaknesses = dict.fromkeys(
            entry["value"]
            for weakness in cve.get("weaknesses", [])
            for entry in weakness["description"]
            if re.fullmatch(r"CWE-[0-9]+", entry["value"])
        )
        version, score, vector = select_cvss(cve.get("metrics", {}))
        records.append({
            "id": cve["id"],
            "component": component,
            "published": cve["published"],
            "lastModified": cve["lastModified"],
            "status": cve.get("vulnStatus", ""),
            "weaknesses": list(weaknesses),
            "description": description[:300],
            "cvss_version": version,
            "cvss_score": score,
            "cvss_vector": vector,
            "sourceIdentifier": cve.get("sourceIdentifier", ""),
        })

    def rank(record):
        score = record["cvss_score"]
        return (-1 if score is None else score, record["published"])

    records.sort(key=rank, reverse=True)
    return records[:COMPONENT_LIMIT]


def fetch_epss(cve_ids):
    if not cve_ids:
        return {}, "Запрос не выполнялся. В итоговой выборке нет CVE."

    try:
        _, response = get_json(EPSS_API, {"cve": ",".join(cve_ids), "limit": len(cve_ids)})
        if response["status"] != "OK" or not isinstance(response["data"], list):
            raise ValueError("Некорректный ответ EPSS API")
        scores = {
            entry["cve"]: (entry["epss"], entry["percentile"])
            for entry in response["data"]
            if entry["cve"] in cve_ids
        }
    except (OSError, HTTPException, ValueError, KeyError, TypeError) as error:
        return {}, f"Ошибка запроса EPSS. {error}. Поля EPSS оставлены пустыми."

    return scores, f"Получены оценки для {len(scores)} из {len(cve_ids)} уникальных CVE."


def csv_row(record, epss):
    epss_score, epss_percentile = epss.get(record["id"], ("", ""))
    row = {field: record[field] for field in CSV_FIELDS if field in record}
    row.update(
        cve_id=record["id"],
        cwe=";".join(record["weaknesses"]),
        epss_score=epss_score,
        epss_percentile=epss_percentile,
    )
    return row


def read_existing_rows(path):
    with path.open(encoding="utf-8", newline="") as source:
        reader = csv.DictReader(source)
        if tuple(reader.fieldnames or ()) != CSV_FIELDS:
            raise ValueError(f"Неожиданные столбцы CSV: {path}")
        return [row for row in reader if row["component"] != "runc"]


def write_csv(path, rows):
    with path.open("w", encoding="utf-8", newline="") as output:
        writer = csv.DictWriter(output, fieldnames=CSV_FIELDS)
        writer.writeheader()
        for row in rows:
            writer.writerow({**row, "description": re.sub(r"[\r\n]+", " ", row["description"])})


def cvss_range(records):
    scores = [float(record["cvss_score"]) for record in records if record["cvss_score"] not in (None, "")]
    return f"{min(scores):.1f}–{max(scores):.1f}" if scores else "—"


def summarize_existing(component, rows, raw_dir):
    selected = [row for row in rows if row["component"] == component]
    raw_path = raw_dir / f"{component}.json"
    total, received = "—", "—"
    if raw_path.is_file():
        data = json.loads(raw_path.read_bytes())
        total, received = data.get("totalResults", "—"), len(data["vulnerabilities"])
    return component, total, received, len(selected), cvss_range(selected), "Предыдущий сбор"


def write_passport(collection_date, summary, count, epss_status):
    lines = [
        "# Паспорт ДС-2 «Уязвимости компонентов»",
        "",
        "Объект исследования — публичные записи CVE для kube-apiserver (Kubernetes), etcd,",
        "containerd, runc и ingress-nginx (контроллер NGINX Ingress для Kubernetes).",
        f"Дата последнего сбора — {collection_date.isoformat()}.",
        "",
        "## Источники и отбор",
        "",
        f"- Первая страница NVD запрашивается с `resultsPerPage={PAGE_SIZE}`. Ответы",
        f"  сохраняются в `raw/<component>.json`. [NVD API 2.0]({NVD_API})",
        f"- Для runc используется CPE `{RUNC_CPE}` через параметр",
        "  `virtualMatchString`. Все CVE из ответа CPE-запроса участвуют в отборе по CVSS.",
        "- Для остальных компонентов используется `keywordSearch`. Кандидат проходит",
        "  фильтр, если название компонента как отдельное имя встречается",
        "  в полном английском описании или в URL advisory. Регистр игнорируется. Ссылки",
        "  advisory определяются по тегу NVD или по сегменту пути `advisory`/`advisories`",
        "  с необязательным префиксом `security-`.",
        "- Для каждой CVE выбирается метрика CVSS 4.0, затем 3.1, затем 3.0 по наличию.",
        "  В пределах версии приоритет у метрики `Primary`.",
        f"- На компонент отбирается до {COMPONENT_LIMIT} CVE по убыванию базовой оценки CVSS,",
        "  при равных оценках — по убыванию даты публикации. Записи без оценки идут последними.",
        "- Один пакетный запрос по уникальным CVE текущего сбора возвращает `epss` и",
        f"  `percentile` в шкале от 0 до 1. [FIRST EPSS API]({EPSS_API})",
        "",
        "## Результаты сбора",
        "",
        "| Компонент | Всего по запросу NVD | На первой странице | В CSV | CVSS | Статус |",
        "| --- | ---: | ---: | ---: | --- | --- |",
    ]
    for component, total, received, kept, score_range, status in summary:
        status = " ".join(status.split()).replace("|", "\\|")
        lines.append(f"| {component} | {total} | {received} | {kept} | {score_range} | {status} |")
    lines.extend([
        "",
        f"В `ds2-cves.csv` записано строк данных — {count}. {epss_status}",
        "",
        "## Ограничения",
        "",
        "- NVD ограничивает доступ без ключа пятью запросами за 30 секунд. Между",
        f"  компонентами выдерживается пауза {COMPONENT_DELAY} секунд. При HTTP 403, 429, 5xx",
        f"  и сетевых ошибках выполняются до двух повторов с паузами по {RETRY_DELAY} секунд.",
        "  Если повторы исчерпаны, оставшиеся запросы к NVD пропускаются.",
        "- Отбор по ключевым словам на первой странице даёт неполный перечень CVE. Правило",
        "  по названию компонента может пропустить записи, где указано другое написание,",
        "  и сохранить записи, где компонент упомянут косвенно.",
        "- В таблице приведены первые 300 символов английского описания с пробелами",
        "  вместо переносов строк. Если NVD не даёт оценки CVSS подходящей версии,",
        "  поля CVSS остаются пустыми. Несколько CWE",
        "  в одной ячейке разделены точкой с запятой.",
        "- Если EPSS недоступен или для CVE отсутствует оценка, поля EPSS остаются пустыми.",
    ])
    (OUTPUT_DIR / "PASSPORT.md").write_text("\n".join(lines) + "\n", encoding="utf-8")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--runc-only", action="store_true", help="Обновить только выборку runc")
    args = parser.parse_args()
    collection_date = date.today()
    csv_path = OUTPUT_DIR / "ds2-cves.csv"
    raw_dir = OUTPUT_DIR / "raw"
    raw_dir.mkdir(parents=True, exist_ok=True)
    existing_rows = read_existing_rows(csv_path) if args.runc_only else []
    components = ("runc",) if args.runc_only else COMPONENTS
    records = []
    summary = []
    nvd_unavailable = False
    for component in components:
        if nvd_unavailable:
            summary.append((component, "—", "—", 0, "—", "Запрос пропущен после сбоя NVD"))
            continue

        if summary:
            sleep(COMPONENT_DELAY)
        print(f"{component}: запрос NVD", flush=True)
        try:
            body, data = fetch_nvd(component)
        except (NvdUnavailable, OSError, ValueError) as error:
            if args.runc_only:
                print(f"{component}: сбой NVD. {error}", file=sys.stderr)
                return 1
            nvd_unavailable = isinstance(error, NvdUnavailable)
            summary.append((component, "—", "—", 0, "—", f"Сбой NVD. {error}"))
            continue

        vulnerabilities = data["vulnerabilities"]
        selected = select_cves(component, vulnerabilities)
        if args.runc_only and len(selected) < COMPONENT_LIMIT:
            print(f"{component}: NVD вернул только {len(selected)} CVE", file=sys.stderr)
            return 1
        (raw_dir / f"{component}.json").write_bytes(body)
        records.extend(selected)
        summary.append((
            component, data.get("totalResults", "—"), len(vulnerabilities), len(selected),
            cvss_range(selected), "Ответ получен",
        ))

    cve_ids = sorted({record["id"] for record in records})
    epss, epss_status = fetch_epss(cve_ids)
    rows = existing_rows + [csv_row(record, epss) for record in records]
    if args.runc_only:
        summary = [
            summary[0] if component == "runc" else summarize_existing(component, existing_rows, raw_dir)
            for component in COMPONENTS
        ]
        epss_status = f"EPSS для runc. {epss_status}"
    write_csv(csv_path, rows)
    write_passport(collection_date, summary, len(rows), epss_status)

    for component, _, received, kept, score_range, status in summary:
        print(f"{component}: CVE в ответе {received}, в CSV {kept}, CVSS {score_range}. {status}")
    print(f"Общий диапазон CVSS: {cvss_range(rows)}")
    print(f"EPSS: {epss_status}")
    print(f"CSV: {csv_path}")
    return int(not args.runc_only and any(received == "—" for _, _, received, _, _, _ in summary))


if __name__ == "__main__":
    sys.exit(main())
