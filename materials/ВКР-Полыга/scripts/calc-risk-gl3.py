"""Расчёт первичного риска групп сценариев для главы 3.

Входы:
  datasets/DS2/scenarii-gruppy.csv   - 11 групп сценариев (пути, статусы)
  datasets/DS2/scenarii-zvenya.csv   - звенья групп с CVE, CVSS, EPSS
  datasets/DS2/ds2-cves-enriched.csv - EPSS и счётчик публичных эксплойтов
  datasets/DS3/frequencies-f.csv     - модельные частоты F_Ц, F_Д, F_К

Выходы:
  datasets/DS6/risk-landscape.csv    - заполненный риск-ландшафт (первичный риск)
  datasets/DS6/risk-groups.csv       - ранжирование 11 групп
  datasets/DS6/risk-links.csv        - поэтапный расчёт по звеньям

Правила расчёта (глава 3):
  Вероятность звена действия с CVE: p = EPSS x alpha(E), где alpha(E) -
  поправка по зрелости эксплойта (метрика Exploit Code Maturity CVSS 3.1):
  >= 1 публичного эксплойта в базе знаний -> Functional 0.97,
  эксплойтов нет -> Unproven 0.91, запись в KEV -> High 1.00 (в выборке нет).
  Звено с несколькими CVE реализуется при эксплуатации любой из них:
  p = 1 - произведение (1 - p_k).
  Пара рёбер E02/E03 одной техники T1611 считается одним вероятностным
  звеном (подраздел 2.5), второе ребро получает множитель 1.
  Ребро типа «зависимость» множителя не вводит (p = 1).
  Ребро-следствие E08 (изменение объектов после принятия запроса) детерминиро-
  вано: p = 1. Условия ущерба E09 и E10 задаются модельными значениями 0.5
  (пометка «модельное»). Действие E05 без CVE - модельное значение 0.3,
  обоснованное подтверждёнными проверками 4.2.1 и 4.2.2 (ДС-1).

  Ущерб: ресурс кластера нормирован, Res = 1. Компонентация ресурса
  (модельная, по инвентаризации ДС-1): kube-apiserver 0.20, etcd 0.20,
  kubelet 0.10, containerd/runc 0.20, каждая рабочая нагрузка 0.10.
  Для звена с CVE: U_i = alpha_k x delta_k, alpha_k = K_k / сумма K по
  различным CVE сценария, K - базовый балл CVSS. Для звена без CVE ущерб
  равен доле ресурса затрагиваемого компонента (модельное).
  Удельные ущербы К/Ц/Д: U_x = F_x x U_i, частоты F_x - средние по четырём
  строкам компонента в ДС-3 (модельная агрегация).
  Риск сценария: R(S) = p(S) x U(S) по формулам (5), (8), (13) подраздела 1.6.
"""

import csv
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
DS2 = BASE / "datasets" / "DS2"
DS3 = BASE / "datasets" / "DS3"
DS6 = BASE / "datasets" / "DS6"

ALPHA_FUNCTIONAL = 0.97   # >= 1 публичного эксплойта
ALPHA_UNPROVEN = 0.91     # эксплойтов нет
P_MODEL_NO_CVE = 0.30     # модельное: E05, недостатки kubelet подтверждены ДС-1
P_MODEL_CONDITION = 0.50  # модельное: условия ущерба E09, E10

# Модельная компонентация ресурса кластера (нормированная доля), по ДС-1
DELTA = {
    "kube-apiserver": 0.20,
    "etcd": 0.20,
    "kubelet": 0.10,
    "containerd": 0.10,
    "runc": 0.10,
    "web-frontend": 0.10,
    "portal-db": 0.10,
    "legacy-batch": 0.10,
}
# Компонент, чей ресурс затрагивает звено без CVE
TARGET_COMPONENT = {
    "E05": "kubelet",
    "E08": "kube-apiserver",   # изменение объектов кластера
    "E09": "etcd",             # раскрытие секретов хранилища
    "E10": "workloads",        # доступность web-frontend и portal-db
}
# Ребро E10 затрагивает обе рабочие нагрузки узла
WORKLOAD_DELTA = 0.20  # web-frontend + portal-db

FINAL_NODE = {"потеря доступности рабочих нагрузок": ("N11", "portal"),
              "раскрытие секретов etcd": ("N10", "etcd"),
              "изменение объектов кластера": ("N09", "kube-apiserver")}

# Пары рёбер одной техники T1611 с одной оценкой вероятности (подраздел 2.5)
SHARED_PROB = {"E03": "E02"}


def load_csv(path):
    with open(path, encoding="utf-8") as f:
        return list(csv.DictReader(f))


def main():
    gruppy = load_csv(DS2 / "scenarii-gruppy.csv")
    zvenya = load_csv(DS2 / "scenarii-zvenya.csv")
    enriched = {r["cve_id"]: r for r in load_csv(DS2 / "ds2-cves-enriched.csv")}

    # частоты F по компонентам ДС-3 (среднее по 4 строкам компонента)
    freq = defaultdict(lambda: [0.0, 0.0, 0.0, 0])
    for r in load_csv(DS3 / "frequencies-f.csv"):
        a = freq[r["component"]]
        a[0] += float(r["f_c"]); a[1] += float(r["f_d"]); a[2] += float(r["f_k"])
        a[3] += 1
    freq = {k: (v[0]/v[3], v[1]/v[3], v[2]/v[3]) for k, v in freq.items()}
    freq["workloads"] = tuple(sum(freq[w][i] for w in
                           ("web-frontend", "portal-db", "legacy-batch")) / 3
                           for i in range(3)) if "web-frontend" in freq else (0.34, 0.34, 0.32)

    def alpha_e(cve):
        refs = int(enriched[cve]["exploit_refs"] or 0)
        return ALPHA_FUNCTIONAL if refs >= 1 else ALPHA_UNPROVEN

    zv_by_group = defaultdict(list)
    for z in zvenya:
        zv_by_group[z["group_id"]].append(z)

    links_out, groups_out, landscape = [], [], []

    for g in gruppy:
        gid = g["group_id"]
        rows = zv_by_group[gid]
        # различные CVE сценария и их суммарная критичность
        cves = {}
        for z in rows:
            if z["cve"] and z["cve"] != "–":
                cves[z["cve"]] = float(z["cvss"])
        sum_k = sum(cves.values())

        p_scen, u_scen = 1.0, 0.0
        u_c = u_i = u_a = 0.0
        status = "рассчитан"
        seen_shared = set()
        for z in rows:
            edge, tip = z["ребро"], z["тип"]
            cve = z["cve"] if z["cve"] != "–" else ""
            note = ""
            if edge in SHARED_PROB and SHARED_PROB[edge] in [r["ребро"] for r in rows]:
                p, u = 1.0, 0.0
                note = "общая оценка с %s" % SHARED_PROB[edge]
            elif tip == "зависимость":
                if edge == "E10":
                    p = P_MODEL_CONDITION
                    note = "модельное: условие потери доступности узла"
                else:
                    p = 1.0
                    note = "зависимость, множитель не вводится"
                u = 0.0
            elif cve:
                eps = float(z["epss"])
                p = eps * alpha_e(cve)
                note = "EPSS x alpha(E)=%.2f" % alpha_e(cve)
                u = (float(z["cvss"]) / sum_k) * DELTA.get(
                    enriched[cve]["component"], 0.10)
            elif tip == "следствие" and edge == "E08":
                p, u = 1.0, DELTA["kube-apiserver"]
                note = "детерминированное следствие"
            elif edge == "E09":
                p = P_MODEL_CONDITION
                u = DELTA["etcd"]
                note = "модельное: условие нарушения защиты etcd"
            elif edge == "E05":
                p = P_MODEL_NO_CVE
                u = DELTA["kubelet"]
                note = "модельное: звено без CVE"
            else:
                p, u, status = None, None, "исход не установлен"
                note = "нет основания для оценки"
            if p is not None:
                p_scen *= p
            if u:
                comp = (enriched[cve]["component"] if cve
                        else TARGET_COMPONENT.get(edge, "kubelet"))
                fc, fd, fk = freq.get(comp, (1/3, 1/3, 1/3))
                u_c += fk * u; u_i += fc * u; u_a += fd * u
                u_scen += u
            links_out.append({
                "group_id": gid, "ребро": edge, "тип": tip,
                "техника": z["техника"], "cve": cve or "–",
                "p_link": "" if p is None else round(p, 6),
                "u_link": "" if u is None else round(u, 4),
                "основание": note})
        damage = u_scen
        risk = p_scen * damage if status == "рассчитан" else None
        groups_out.append({
            "group_id": gid, "название": g["название"], "статус_группы": g["статус"],
            "p_scenario": round(p_scen, 8),
            "u_c": round(u_c, 4), "u_i": round(u_i, 4), "u_a": round(u_a, 4),
            "damage_u": round(damage, 4),
            "risk_primary": "" if risk is None else round(risk, 8),
            "status": status})

        # строки риск-ландшафта по конечным активам
        node, comp = FINAL_NODE[g["конечный_актив"]]
        targets = [("web-frontend", 0.5), ("portal-db", 0.5)] if node == "N11" \
            else [(comp, 1.0)]
        for wl, share in targets:
            landscape.append({
                "node_id": node, "component": comp,
                "scenario_id": f"{gid}-{wl}" if node == "N11" else gid,
                "p_scenario": round(p_scen, 8),
                "u_c": round(u_c * share, 4), "u_i": round(u_i * share, 4),
                "u_a": round(u_a * share, 4),
                "damage_u": round(damage * share, 4),
                "mitig_p": "", "mitig_u": "",
                "risk_primary": "" if risk is None else round(risk * share, 8),
                "measures": "",
                "risk_residual": "", "status": status})

    # ранжирование по убыванию первичного риска
    ranked = sorted(groups_out,
                    key=lambda r: (r["risk_primary"] == "",
                                   -(r["risk_primary"] or 0)))
    for pos, r in enumerate(ranked, 1):
        r["ранг"] = pos if r["risk_primary"] != "" else ""

    DS6.mkdir(exist_ok=True)
    def dump(name, rows, fields):
        with open(DS6 / name, "w", encoding="utf-8", newline="") as f:
            w = csv.DictWriter(f, fieldnames=fields)
            w.writeheader(); w.writerows(rows)

    dump("risk-links.csv", links_out,
         ["group_id", "ребро", "тип", "техника", "cve", "p_link", "u_link",
          "основание"])
    dump("risk-groups.csv", ranked,
         ["ранг", "group_id", "название", "статус_группы", "p_scenario",
          "u_c", "u_i", "u_a", "damage_u", "risk_primary", "status"])
    dump("risk-landscape.csv", landscape,
         ["node_id", "component", "scenario_id", "p_scenario", "u_c", "u_i",
          "u_a", "damage_u", "mitig_p", "mitig_u", "risk_primary", "measures",
          "risk_residual", "status"])

    print(f"{'ранг':>4} {'группа':<6} {'p(S)':>12} {'U(S)':>7} {'R(S)':>12}  статус")
    for r in ranked:
        print(f"{str(r['ранг']):>4} {r['group_id']:<6} {r['p_scenario']:>12.8f} "
              f"{r['damage_u']:>7.4f} {str(r['risk_primary']):>12}  "
              f"{r['status']} ({r['статус_группы']})")
    print(f"\nзвеньев: {len(links_out)}, строк ландшафта: {len(landscape)}")


if __name__ == "__main__":
    main()
