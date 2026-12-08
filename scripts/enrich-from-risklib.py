"""Обогащение ДС-2 данными из базы знаний (risk-library-full).

Читает datasets/DS2/ds2-cves.csv (70 CVE), тянет из C:/risk-library-full:
EPSS-дату, метрики эксплуатации, техники ATT&CK, CAPEC (с русскими
названиями), контрмеры, идентификаторы БДУ, факты эксплуатации.
Ничего не генерирует моделью — только SQL.

Выход:
  datasets/DS2/ds2-cves-enriched.csv   — ДС-2 + новые колонки
  datasets/DS2/cve-techniques.csv      — связки CVE -> техника ATT&CK
  datasets/DS2/cve-capec.csv           — связки CVE -> CAPEC (name_ru)
  datasets/DS2/cve-countermeasures.csv — связки CVE -> мера (топ-5)
  datasets/DS3/cve-real-frequencies.csv — реальные частоты для замены ДС-3
"""

import csv
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DS2 = ROOT / "materials" / "ВКР-Полыга" / "datasets" / "DS2"
DS3 = ROOT / "materials" / "ВКР-Полыга" / "datasets" / "DS3"
LIB = Path("C:/risk-library-full")


def ro(name):
    return sqlite3.connect(f"file:{LIB / name}?mode=ro", uri=True)


def main():
    with open(DS2 / "ds2-cves.csv", encoding="utf-8") as f:
        rows = list(csv.DictReader(f))
    cves = [r["cve_id"] for r in rows]
    ph = ",".join("?" * len(cves))

    va = ro("vuln_analytics.db")
    dm = ro("daily_mentions.db")

    enriched = {}
    for r in va.execute(
        f"""SELECT cve_id, epss_date, incident_count, incident_frequency,
                   usage_popularity, criticality_index
            FROM vw_vulnerabilities_enriched WHERE cve_id IN ({ph})""",
        cves,
    ):
        enriched[r[0]] = r[1:]

    techniques = list(
        va.execute(
            f"""SELECT vt.cve_id, vt.technique_id, t.name, vt.confidence
                FROM vulnerability_techniques vt
                LEFT JOIN techniques t ON t.technique_id = vt.technique_id
                WHERE vt.cve_id IN ({ph}) ORDER BY vt.cve_id, vt.technique_id""",
            cves,
        )
    )

    capec = list(
        va.execute(
            f"""SELECT vc.cve_id, vc.capec_id, c.name_ru, c.name_en, vc.confidence
                FROM vulnerability_capec vc
                LEFT JOIN capec_catalog c ON c.capec_id = vc.capec_id
                WHERE vc.cve_id IN ({ph}) ORDER BY vc.cve_id, vc.capec_id""",
            cves,
        )
    )

    cm_all = list(
        va.execute(
            f"""SELECT vc.cve_id, c.name, c.measure_type, c.source
                FROM vulnerability_countermeasures vc
                JOIN countermeasures c ON c.countermeasure_id = vc.countermeasure_id
                WHERE vc.cve_id IN ({ph}) ORDER BY vc.cve_id, c.measure_type""",
            cves,
        )
    )
    cm_top, seen = [], {}
    for row in cm_all:
        seen[row[0]] = seen.get(row[0], 0) + 1
        if seen[row[0]] <= 5:
            cm_top.append(row)

    bdu = {}
    for bdu_id, cve_id in va.execute(
        f"SELECT bdu_id, cve_id FROM bdu_to_cve WHERE cve_id IN ({ph})", cves
    ):
        bdu.setdefault(cve_id, []).append(bdu_id)

    expl = {}
    for cve_id, n in va.execute(
        f"""SELECT cve_id, COUNT(DISTINCT exploit_id) FROM exploit_cve_links
            WHERE cve_id IN ({ph}) GROUP BY cve_id""",
        cves,
    ):
        expl[cve_id] = n

    tech_freq = {}
    for tid, mf, ef in va.execute(
        """SELECT technique_id, mention_frequency, exploitation_frequency
           FROM technique_metrics"""
    ):
        tech_freq[tid] = (mf, ef)

    facts = {}
    for entity_id, n, first, last in dm.execute(
        """SELECT entity_id, COUNT(*), MIN(asserted_on), MAX(asserted_on)
           FROM history_exploitation_facts GROUP BY entity_id"""
    ):
        if entity_id in enriched or entity_id in cves:
            facts[entity_id] = (n, first, last)

    # --- ds2-cves-enriched.csv ---
    out_fields = list(rows[0].keys()) + [
        "epss_date", "incident_count", "incident_frequency",
        "criticality_index", "exploit_refs", "bdu_ids",
    ]
    with open(DS2 / "ds2-cves-enriched.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.DictWriter(f, fieldnames=out_fields)
        w.writeheader()
        for r in rows:
            e = enriched.get(r["cve_id"], (None,) * 5)
            w.writerow({
                **r,
                "epss_date": e[0] or "",
                "incident_count": e[1] if e[1] is not None else "",
                "incident_frequency": e[2] if e[2] is not None else "",
                "criticality_index": e[4] if e[4] is not None else "",
                "exploit_refs": expl.get(r["cve_id"], 0),
                "bdu_ids": ";".join(sorted(bdu.get(r["cve_id"], []))),
            })

    def dump(path, header, data):
        with open(path, "w", newline="", encoding="utf-8") as f:
            w = csv.writer(f)
            w.writerow(header)
            w.writerows(data)

    dump(DS2 / "cve-techniques.csv",
         ["cve_id", "technique_id", "technique_name", "confidence"], techniques)
    dump(DS2 / "cve-capec.csv",
         ["cve_id", "capec_id", "capec_name_ru", "capec_name_en", "confidence"], capec)
    dump(DS2 / "cve-countermeasures.csv",
         ["cve_id", "measure", "measure_type", "source"], cm_top)

    # --- DS3/cve-real-frequencies.csv ---
    freq_rows = []
    for cve_id, tid, tname, _ in techniques:
        mf, ef = tech_freq.get(tid, ("", ""))
        n, first, last = facts.get(cve_id, (0, "", ""))
        freq_rows.append([cve_id, tid, tname, mf, ef, n, first, last])
    dump(DS3 / "cve-real-frequencies.csv",
         ["cve_id", "technique_id", "technique_name", "tech_mention_frequency",
          "tech_exploitation_frequency", "cve_exploit_facts", "first_fact", "last_fact"],
         freq_rows)

    print(f"обогащено CVE: {len(enriched)}/{len(cves)}")
    print(f"связок техник: {len(techniques)}, CAPEC: {len(capec)}, мер (топ-5): {len(cm_top)}")
    print(f"с БДУ: {len(bdu)}, с фактами эксплуатации: {len(facts)}")
    print(f"строк частот (ДС-3): {len(freq_rows)}")


if __name__ == "__main__":
    main()
