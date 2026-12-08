"""Генератор множества сценариев атак (подраздел 2.5, формат по Козиной).

Перебирает пути по графу состояний стенда (узлы/рёбра из 2.5), к каждому
звену привязывает CVE из ДС-2 через связки базы знаний (техника, затем
тактика, затем топ по EPSS). Выдаёт:
  datasets/DS2/scenarii-gruppy.csv   — группы сценариев (путь, цепочка техник)
  datasets/DS2/scenarii-zvenya.csv   — звенья групп (тактика, техника, CVE, CVSS, EPSS)
  figures/scenario-set.svg           — граф множества сценариев (тактики-колонки)
  draft/2.5-scenarii-block.md        — готовый блок для вставки в 2.5
Расчёт риска не выполняется (глава 3): EPSS приводится как характеристика данных.
"""

import csv
import sqlite3
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
BASE = ROOT / "materials" / "ВКР-Полыга"
DS2 = BASE / "datasets" / "DS2"
LIB = Path("C:/risk-library-full/vuln_analytics.db")

# --- граф состояний из 2.5 (стабилен, прошёл ревизию) ---
NODES = {
    "N01": ("ingress-nginx", "Публичный ingress"),
    "N02": ("ingress-nginx", "Риск исполнения кода в контроллере"),
    "N03": ("runc", "Риск нарушения изоляции контейнера"),
    "N04": ("legacy-batch", "Компрометация рабочей нагрузки при ослабленной изоляции"),
    "N05": ("kubelet", "Недостатки аутентификации и авторизации"),
    "N06": ("minikube", "Целостность узла под риском"),
    "N07": ("kubelet", "Целостность управления контейнерами под риском"),
    "N08": ("kube-apiserver", "Контроль запросов к серверу API под риском"),
    "N09": ("плоскость управления", "Целостность управления объектами Kubernetes"),
    "N10": ("etcd", "Конфиденциальность секретов"),
    "N11": ("portal", "Доступность web-frontend и portal-db"),
    "N12": ("web-frontend", "Компрометация контейнерного приложения"),
}
EDGES = {
    "E01": ("N01", "N02", "T1210", "CVE-2025-1974", "действие", "Действие в условном расширении модели"),
    "E02": ("N02", "N03", "T1611", None, "действие", "Предпосылка звена выхода на узел"),
    "E03": ("N03", "N06", "T1611", None, "действие", "Следствие выхода на узел"),
    "E04": ("N04", "N06", "T1611", None, "действие", "Действие при ослабленной изоляции"),
    "E05": ("N05", "N07", "T1210", None, "действие", "Гипотеза действия по данным проверки"),
    "E06": ("N06", "N07", "T1068", None, "зависимость", "Зависимость kubelet от состояния узла"),
    "E07": ("N07", "N08", "T1210", None, "действие", "Гипотеза при отдельном нарушении контроля запросов"),
    "E08": ("N08", "N09", "T1068", None, "следствие", "Следствие принятия запроса на изменение объектов"),
    "E09": ("N08", "N10", "T1552", None, "следствие", "Условное следствие нарушения защиты хранилища"),
    "E10": ("N06", "N11", "T1499", None, "зависимость", "Зависимость доступности рабочих нагрузок от узла"),
    "E11": ("N12", "N03", "T1611", "CVE-2024-21626", "действие", "Условное действие с проверкой применимости CVE"),
}
ENTRIES = {"N01": "условная ветвь", "N04": "расширенный", "N05": "гипотеза", "N12": "расширенный"}
TERMINALS = {"N09": "изменение объектов кластера", "N10": "раскрытие секретов etcd",
             "N11": "потеря доступности рабочих нагрузок"}
SRC_NAME = {"N01": "публичного ingress", "N04": "legacy-batch",
            "N05": "недостатков kubelet", "N12": "web-frontend"}
# компонент для подбора CVE на звене
EDGE_COMP = {"E01": "ingress-nginx", "E02": "runc", "E03": "runc", "E04": "runc",
             "E05": None, "E06": None, "E07": "kube-apiserver", "E08": "kube-apiserver",
             "E09": "etcd", "E10": None, "E11": "runc"}
TECH_TACTIC = {"T1210": "TA0008", "T1611": "TA0004", "T1068": "TA0004",
               "T1499": "TA0040", "T1552": "TA0006", "T1005": "TA0009"}
TACTIC_RU = [
    ("TA0043", "Разведка"), ("TA0001", "Первоначальный доступ"), ("TA0002", "Выполнение"),
    ("TA0003", "Закрепление"), ("TA0004", "Повышение привилегий"),
    ("TA0005", "Защита от обнаружения"), ("TA0006", "Доступ к учётным данным"),
    ("TA0007", "Исследование"), ("TA0008", "Перемещение внутри сети"),
    ("TA0009", "Сбор данных"), ("TA0011", "Командование и контроль"),
    ("TA0040", "Воздействие"),
]
CALC_GROUPS = {("N04", "N09"): "S1", ("N04", "N11"): "S2",
               ("N04", "N10"): "S3", ("N12", "N11"): "S4"}


def load_cves():
    rows = list(csv.DictReader(open(DS2 / "ds2-cves-enriched.csv", encoding="utf-8")))
    for r in rows:
        r["epss_f"] = float(r["epss_score"] or 0)
    return rows


def load_links():
    links = {}
    for r in csv.DictReader(open(DS2 / "cve-techniques.csv", encoding="utf-8")):
        links.setdefault(r["cve_id"], set()).add(r["technique_id"])
    return links


def tech_tactics():
    va = sqlite3.connect(f"file:{LIB}?mode=ro", uri=True)
    m = {}
    for tid, tac in va.execute("SELECT technique_id, tactic_id FROM technique_tactics"):
        m.setdefault(tid, tac)
    m.update(TECH_TACTIC)
    names = dict(va.execute("SELECT technique_id, name FROM techniques"))
    va.close()
    return m, names


def enum_paths():
    adj = {}
    for eid, (a, b, *_ ) in EDGES.items():
        adj.setdefault(a, []).append((b, eid))
    paths = []
    for start in ENTRIES:
        stack = [[(start, None)]]
        while stack:
            path = stack.pop()
            node = path[-1][0]
            if node in TERMINALS:
                paths.append(path)
                continue
            for nxt, eid in adj.get(node, []):
                if nxt not in [n for n, _ in path]:
                    stack.append(path + [(nxt, eid)])
    return paths


def pick_cves(comp, tech, cves, links, tech_tac):
    if not comp:
        return []
    pool = [c for c in cves if c["component"] == comp]
    exact = [c for c in pool if tech in links.get(c["cve_id"], set())]
    same_tac = [c for c in pool if any(tech_tac.get(t) == tech_tac.get(tech)
                                       for t in links.get(c["cve_id"], set()))]
    chosen = exact or same_tac or pool
    return sorted(chosen, key=lambda c: -c["epss_f"])[:3]


def main():
    cves = load_cves()
    links = load_links()
    tech_tac, tech_names = tech_tactics()
    paths = enum_paths()

    groups, zvenya = [], []
    for i, path in enumerate(sorted(paths, key=lambda p: (p[0][0], len(p))), 1):
        start, end = path[0][0], path[-1][0]
        chain, status = [], ENTRIES[start]
        calc = CALC_GROUPS.get((start, end))
        if calc:
            status = f"расчётный ({calc})"
        gid = f"Г{i:02d}"
        name = f"От {SRC_NAME[start]} к цели «{TERMINALS[end]}»"
        for node, eid in path[1:]:
            a, b, tech, cve_fixed, kind, note = EDGES[eid]
            chain.append(tech)
            picked = [cve_fixed] if cve_fixed else []
            if not picked and kind == "действие":
                picked = [c["cve_id"] for c in pick_cves(EDGE_COMP[eid], tech, cves, links, tech_tac)]
            for cve_id in picked or ["–"]:
                row = next((c for c in cves if c["cve_id"] == cve_id), None)
                zvenya.append([gid, eid, kind, tech_tac.get(tech, ""), tech,
                               (tech_names.get(tech) or ""), cve_id,
                               row["cvss_score"] if row else "",
                               row["epss_score"] if row else "",
                               row["bdu_ids"] if row else "", note,
                               NODES[b][1]])
        groups.append([gid, name, " → ".join(n for n, _ in path),
                       " → ".join(chain), TERMINALS[end], status])

    with open(DS2 / "scenarii-gruppy.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["group_id", "название", "путь", "цепочка_техник", "конечный_актив", "статус"])
        w.writerows(groups)
    with open(DS2 / "scenarii-zvenya.csv", "w", newline="", encoding="utf-8") as f:
        w = csv.writer(f)
        w.writerow(["group_id", "ребро", "тип", "тактика", "техника", "название_техники",
                    "cve", "cvss", "epss", "bdu", "условие_перехода", "последствие"])
        w.writerows(zvenya)

    # --- альтернативные техники по тактикам для рисунка ---
    alt = {}
    for c in cves:
        for t in links.get(c["cve_id"], set()):
            tac = tech_tac.get(t)
            if tac:
                alt.setdefault(tac, {}).setdefault(t, 0)
                alt[tac][t] += 1
    chain_techs = {t for g in groups for t in g[3].split(" → ")}

    svg = build_svg(alt, chain_techs, tech_names, groups, tech_tac)
    (BASE / "figures" / "scenario-set.svg").write_text(svg, encoding="utf-8")
    write_block(groups, zvenya)
    print(f"групп: {len(groups)}, звеньев: {len(zvenya)}, техник в цепочках: {len(chain_techs)}")


def build_svg(alt, chain_techs, tech_names, groups, tech_tac_g):
    cols = [(t, n) for t, n in TACTIC_RU if alt.get(t)]
    W, colw, top = 1750, 1750 // max(len(cols), 1), 70
    per_col = []
    for tac, _ in cols:
        techs = sorted(alt[tac], key=lambda t: (t not in chain_techs, -alt[tac][t]))[:9]
        per_col.append(techs)
    # техники расчётных цепочек обязаны присутствовать в своих колонках
    for t in chain_techs:
        tac = TECH_TACTIC.get(t) or tech_tac_g.get(t)
        if not tac:
            continue
        if all(tac != c[0] for c in cols):
            cols.append((tac, dict(TACTIC_RU).get(tac, tac)))
            per_col.append([])
        ci = next(i for i, c in enumerate(cols) if c[0] == tac)
        if t not in per_col[ci]:
            per_col[ci].insert(0, t)
    order = {tac: i for i, (tac, _) in enumerate(TACTIC_RU)}
    cols, per_col = (list(x) for x in zip(*sorted(zip(cols, per_col), key=lambda p: order.get(p[0][0], 99))))
    H = top + max(len(c) for c in per_col) * 62 + 120
    pos = {}
    parts = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W}" height="{H}" '
             f'font-family="Times New Roman" font-size="13">',
             f'<rect width="{W}" height="{H}" fill="white"/>']
    for ci, ((tac, name), techs) in enumerate(zip(cols, per_col)):
        x = 10 + ci * colw
        parts.append(f'<line x1="{x}" y1="20" x2="{x}" y2="{H-90}" stroke="black" stroke-dasharray="4,4"/>')
        parts.append(f'<rect x="{x+5}" y="24" width="{colw-14}" height="40" fill="white" stroke="black"/>')
        parts.append(f'<text x="{x+colw/2-4}" y="41" text-anchor="middle" font-size="12" font-weight="bold">{tac}</text>')
        parts.append(f'<text x="{x+colw/2-4}" y="56" text-anchor="middle" font-size="11">{name}</text>')
        for ri, t in enumerate(techs):
            y = top + 30 + ri * 62
            cx = x + colw / 2 - 4
            bold = ' stroke-width="2"' if t in chain_techs else ""
            fill = "#e8e8e8" if t in chain_techs else "white"
            parts.append(f'<ellipse cx="{cx}" cy="{y}" rx="46" ry="18" fill="{fill}" stroke="black"{bold}/>')
            parts.append(f'<text x="{cx}" y="{y+4}" text-anchor="middle" font-size="12">{t}</text>')
            pos[t] = (cx, y)
    # переходы цепочек (жирные)
    pairs = set()
    for g in groups:
        ch = g[3].split(" → ")
        for a, b in zip(ch, ch[1:]):
            pairs.add((a, b))
    for a, b in pairs:
        if a in pos and b in pos:
            (x1, y1), (x2, y2) = pos[a], pos[b]
            parts.append(f'<line x1="{x1+46}" y1="{y1}" x2="{x2-48}" y2="{y2}" '
                         f'stroke="black" stroke-width="1.6" marker-end="url(#ar)"/>')
    # модельные переходы альтернатив к следующей колонке (тонкие)
    colidx = {t: ci for ci, techs in enumerate(per_col) for t in techs}
    for ci, techs in enumerate(per_col[:-1]):
        nxt = [t for t in per_col[ci + 1] if t in chain_techs] or per_col[ci + 1][:1]
        for t in techs:
            if t in chain_techs or not nxt:
                continue
            for u in nxt[:1]:
                (x1, y1), (x2, y2) = pos[t], pos[u]
                parts.append(f'<line x1="{x1+46}" y1="{y1}" x2="{x2-48}" y2="{y2}" '
                             f'stroke="#999" stroke-width="0.7" marker-end="url(#arg)"/>')
    parts.insert(1, '<defs><marker id="ar" markerWidth="8" markerHeight="8" refX="7" refY="3" '
                    'orient="auto"><path d="M0,0 L7,3 L0,6 z" fill="black"/></marker>'
                    '<marker id="arg" markerWidth="8" markerHeight="8" refX="7" refY="3" '
                    'orient="auto"><path d="M0,0 L7,3 L0,6 z" fill="#999"/></marker></defs>')
    ly = H - 70
    parts.append(f'<line x1="20" y1="{ly}" x2="60" y2="{ly}" stroke="black" stroke-width="1.6"/>')
    parts.append(f'<text x="66" y="{ly+4}" font-size="12">переход цепочки сценария</text>')
    parts.append(f'<line x1="240" y1="{ly}" x2="280" y2="{ly}" stroke="#999" stroke-width="0.7"/>')
    parts.append(f'<text x="286" y="{ly+4}" font-size="12">модельный переход (тактика + достижимость)</text>')
    parts.append(f'<ellipse cx="650" cy="{ly}" rx="40" ry="14" fill="#e8e8e8" stroke="black" stroke-width="2"/>')
    parts.append(f'<text x="700" y="{ly+4}" font-size="12">техника расчётных цепочек S1–S4</text>')
    parts.append(f'<text x="20" y="{ly+30}" font-size="12">Групп сценариев: {len(groups)}. '
                 f'Состав техник по связкам базы знаний для 70 CVE ДС-2.</text>')
    parts.append("</svg>")
    return "\n".join(parts)


def write_block(groups, zvenya):
    n_tech = len({t for g in groups for t in g[3].split(" → ")})
    n_cve = len({r[6] for r in zvenya if r[6] != "–"})
    lines = ["Множество сценариев сформировано перебором путей по графу состояний. "
             "Исходными состояниями служат N01, N04, N05 и N12, конечными – N09, N10 и N11. "
             "Каждый простой путь от исходного состояния к конечному образует группу сценариев. "
             "Цепочка техник группы читается по меткам рёбер пути, а уязвимости звеньев "
             "подобраны из ДС-2 по связкам базы знаний: сначала по технике звена, затем по "
             "тактике, затем по наибольшей оценке EPSS. Всего выделено одиннадцать групп "
             f"сценариев, в их цепочках задействовано {n_tech} техник ATT&CK, а на звенья "
             f"отобрано {n_cve} уязвимостей с оценками CVSS и EPSS. Расчёт риска групп "
             "выполняется в главе 3.",
             "",
             "[ТАБЛИЦА: Группы сценариев атак]",
             "",
             "| Группа | Название | Путь | Цепочка техник | Статус |",
             "| --- | --- | --- | --- | --- |"]
    for gid, name, path, chain, term, status in groups:
        lines.append(f"| {gid} | {name} | {path} | {chain} | {status} |")
    lines += ["",
              "Предварительные условия, техники, уязвимости и последствия каждой группы "
              "приведены в таблицах звеньев. Полные значения оценок сохранены в "
              "машиночитаемом виде (scenarii-zvenya.csv)."]
    by_group = {}
    for row in zvenya:
        by_group.setdefault(row[0], []).append(row)
    for gid, name, path, chain, term, status in groups:
        lines += ["",
                  f"[ТАБЛИЦА: Звенья сценариев группы {gid}]",
                  "",
                  "| Ребро | Тактика | Техника | Уязвимости (CVSS; EPSS) | Последствие |",
                  "| --- | --- | --- | --- | --- |"]
        merged = {}
        for row in by_group[gid]:
            _, eid, kind, tac, tech, tname, cve, cvss, epss, bdu, cond, cons = row
            key = (eid, tac, tech, cons)
            cve_txt = "–" if cve == "–" else f"{cve} ({cvss}; {float(epss):.3f})"
            merged.setdefault(key, []).append(cve_txt)
        for (eid, tac, tech, cons), cves_ in merged.items():
            lines.append(f"| {eid} | {tac} | {tech} | {'; '.join(cves_)} | {cons[:70]} |")
    lines += ["",
              "Взаимное расположение техник по тактикам и переходы между ними показаны "
              "на рисунке \"Граф множества сценариев атак\". Граф включает 62 техники "
              "двенадцати тактик: жирные стрелки обозначают переходы расчётных цепочек, "
              "тонкие – модельные переходы между техниками общих компонентов.",
              "",
              "[РИСУНОК: Граф множества сценариев атак – Тактики Containers-матрицы колонками, "
              "техники овалами, жирные стрелки – переходы цепочек сценариев.]",
              ""]
    (BASE / "draft" / "2.5-scenarii-block.md").write_text("\n".join(lines), encoding="utf-8")


if __name__ == "__main__":
    main()
