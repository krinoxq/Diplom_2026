"""Воспроизводимый модельный расчёт главы 3. Реальный риск не установлен.

Не изменяет исходные ДС1–ДС5 и прежнюю заготовку calc-risk-gl3.py.
Все допущения сохраняются в model-parameters.json; происхождение в manifest.json.
"""
import csv
import hashlib
import json
import math
from collections import defaultdict
from pathlib import Path

BASE = Path(__file__).resolve().parent.parent
OUT = BASE / 'datasets/DS6'
INPUTS = ['DS2/scenarii-gruppy.csv', 'DS2/scenarii-zvenya.csv',
          'DS2/ds2-cves-enriched.csv', 'DS3/frequencies-f.csv']
PARAMS = {
    'data_status': 'модельное',
    'resource_shares': {'kube-apiserver': .2, 'etcd': .2, 'kubelet': .1,
                        'containerd': .1, 'runc': .1, 'web-frontend': .1,
                        'portal-db': .1, 'legacy-batch': .1},
    'extended_ingress_share': .1,
    'exploit_proxy_with_refs': .97, 'exploit_proxy_without_refs': .91,
    'p_E05': .3, 'p_E09': .5, 'p_E10': .5,
    'alternative_cves': 'модельное: независимость альтернатив внутри звена',
    'probability_scope': 'условно на исходную компрометацию и применимость всех выбранных CVE',
    'maturity_scope': 'модельное: число ссылок не подтверждает категорию зрелости CVSS',
    'damage_scope': 'аддитивный индекс по (8),(20),(21), не денежный ущерб',
    'alpha_scope': 'различные CVE самостоятельных действий одного сценария; E03 исключается как следствие',
    'E08_damage': 'дополнение начисленного на E07 ущерба API до полной доли компонента',
    'cia_allocation': 'CVE: средние ДС3 по компоненту; E05: равные доли; E08: Ц; E09: К; E10: Д',
    'workload_allocation': 'N09: три нагрузки поровну; N10: portal-db; N11: web-frontend и portal-db поровну',
}

def read(name):
    with (BASE / 'datasets' / name).open(encoding='utf-8-sig', newline='') as f:
        return list(csv.DictReader(f))

def dump(name, rows):
    with (OUT / name).open('w', encoding='utf-8', newline='') as f:
        w = csv.DictWriter(f, fieldnames=list(rows[0]))
        w.writeheader()
        w.writerows(rows)

def calculate():
    groups, raw, enriched_rows, freq_rows = map(read, INPUTS)
    enriched = {r['cve_id']: r for r in enriched_rows}
    frequencies = defaultdict(list)
    for r in freq_rows:
        frequencies[r['component']].append(tuple(float(r[k]) for k in ('f_k','f_c','f_d')))
    freq = {k: tuple(sum(v[i] for v in rows)/len(rows) for i in range(3))
            for k, rows in frequencies.items()}
    by_group = defaultdict(list)
    for r in raw:
        by_group[r['group_id']].append(r)
    results, links, landscape, cve_inputs = [], [], [], []
    for g in groups:
        gid = g['group_id']
        edges = defaultdict(list)
        for r in by_group[gid]:
            edges[r['ребро']].append(r)
        shares = PARAMS['resource_shares'].copy()
        extended = 'E01' in edges
        if extended:
            shares = {k: v*.9 for k,v in shares.items()}
            shares['ingress-nginx'] = .1
        assert math.isclose(sum(shares.values()), 1)
        repeated = {'E03'} if 'E02' in edges or 'E11' in edges else set()
        cves = {r['cve']: float(r['cvss']) for e,rs in edges.items() if e not in repeated
                for r in rs if r['cve'] not in ('', '–')}
        total_k = sum(cves.values())
        p_s, damage = 1., [0.,0.,0.]
        used_resource = defaultdict(float)
        for edge, rs in edges.items():
            z = rs[0]
            us = [0.,0.,0.]
            ps = []
            if edge in repeated:
                p = 1.
                reason = 'следствие E02 или E11; повторное начисление исключено'
            elif z['cve'] not in ('', '–'):
                for r in rs:
                    cv = r['cve']; data = enriched[cv]
                    eps = float(data['epss_score'])
                    assert math.isclose(eps, float(r['epss']))
                    a = PARAMS['exploit_proxy_with_refs'] if int(data['exploit_refs'] or 0) else PARAMS['exploit_proxy_without_refs']
                    pk = eps*a
                    ps.append(pk)
                    comp = data['component']
                    uk = cves[cv]/total_k*shares[comp]
                    used_resource[comp] += uk
                    for i,f in enumerate(freq[comp]):
                        us[i] += uk*f
                    cve_inputs.append(dict(group_id=gid, edge=edge, cve=cv,
                        epss=eps, epss_date=data['epss_date'], exploit_refs=data['exploit_refs'],
                        maturity_proxy=a, p_cve=pk, cvss=cves[cv], alpha=cves[cv]/total_k,
                        component=comp, delta=shares[comp], u_cve=uk, data_status='модельное'))
                p = 1-math.prod(1-v for v in ps)
                reason = 'EPSS × модельная поправка; альтернативы OR при модельной независимости'
            elif edge == 'E05':
                p = PARAMS['p_E05']; us = [shares['kubelet']/3]*3
                reason = 'модельное: вероятность без CVE и равные доли К/Ц/Д'
            elif edge == 'E08':
                p = 1.
                us[1] = shares['kube-apiserver']-used_resource['kube-apiserver']
                assert us[1] >= -1e-12
                us[1] = max(0.,us[1])
                reason = 'модельное: дополнительный ущерб целостности до полной доли API без повторного начисления E07'
            elif edge == 'E09':
                p = PARAMS['p_E09']; us[0] = shares['etcd']
                reason = 'модельное: нарушение защиты etcd, ущерб конфиденциальности'
            elif edge == 'E10':
                p = PARAMS['p_E10']; us[2] = shares['web-frontend']+shares['portal-db']
                reason = 'модельное: условие отказа узла и ущерб доступности двух нагрузок'
            elif z['тип'] == 'зависимость':
                p = 1.
                reason = 'структурная зависимость, отдельное случайное событие не введено'
            else:
                raise ValueError(f'Нет правила: {gid}/{edge}')
            assert 0 <= p <= 1
            p_s *= p
            damage = [a+b for a,b in zip(damage,us)]
            links.append(dict(group_id=gid, edge=edge, technique=z['техника'],
                cves=';'.join(r['cve'] for r in rs), p_link=p, u_c=us[0], u_i=us[1],
                u_a=us[2], u_link=sum(us), basis=reason, data_status='модельное'))
        u = sum(damage)
        assert 0 <= u <= 1
        results.append(dict(rank=0, group_id=gid, group_status=g['статус'],
            p_scenario=p_s, u_c=damage[0], u_i=damage[1], u_a=damage[2], damage_u=u,
            risk_primary=p_s*u, model_status='рассчитан', status='исход не установлен',
            data_status='модельное', resource_scope='условное расширение' if extended else 'базовая модель'))
        end = g['путь'].split(' → ')[-1]
        targets = {'N09':['web-frontend','portal-db','legacy-batch'],
                   'N10':['portal-db'], 'N11':['web-frontend','portal-db']}[end]
        for target in targets:
            share = 1/len(targets)
            landscape.append(dict(node_id=end, component=target, scenario_id=gid+'-'+target,
                group_id=gid, p_scenario=p_s, u_c=damage[0]*share,
                u_i=damage[1]*share, u_a=damage[2]*share, damage_u=u*share,
                mitig_p='', mitig_u='', risk_primary=p_s*u*share, measures='',risk_residual='',
                allocation_share=share, model_status='рассчитан',status='исход не установлен',
                data_status='модельное'))
    results.sort(key=lambda r: (-r['risk_primary'],r['group_id']))
    for n,r in enumerate(results,1): r['rank']=n
    assert len(results)==11
    for r in results:
        gid=r['group_id']
        assert math.isclose(r['risk_primary'],sum(x['risk_primary'] for x in landscape if x['group_id']==gid))
        es=[x for x in links if x['group_id']==gid]
        assert math.isclose(r['p_scenario'],math.prod(x['p_link'] for x in es))
        for e in es:
            cs=[x['p_cve'] for x in cve_inputs if x['group_id']==gid and x['edge']==e['edge']]
            if cs:
                assert max(cs)-1e-12 <= e['p_link'] <= min(1,sum(cs))+1e-12
    return results, links, landscape, cve_inputs

def main():
    OUT.mkdir(exist_ok=True)
    results,links,landscape,inputs=calculate()
    for name,rows in [('risk-groups.csv',results),('risk-links.csv',links),
                      ('risk-landscape.csv',landscape),('risk-cve-inputs.csv',inputs)]:
        dump(name,rows)
    (OUT/'model-parameters.json').write_text(json.dumps(PARAMS,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    manifest = {'inputs':{n:hashlib.sha256((BASE/'datasets'/n).read_bytes()).hexdigest() for n in INPUTS},
                'script_sha256':hashlib.sha256(Path(__file__).read_bytes()).hexdigest(),
                'group_count':len(results),'link_count':len(links),'landscape_count':len(landscape)}
    (OUT/'manifest.json').write_text(json.dumps(manifest,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
    for r in results:
        print(r['rank'],r['group_id'],f"p={r['p_scenario']:.9f} U={r['damage_u']:.9f} R={r['risk_primary']:.9f}")
    print(manifest)

if __name__ == '__main__':
    main()
