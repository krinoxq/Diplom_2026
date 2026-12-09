"""Проверки независимых арифметических свойств расчёта главы 3."""
import copy
import importlib.util
import math
from pathlib import Path

p = Path(__file__).with_name('calculate-risk-ch3.py')
spec = importlib.util.spec_from_file_location('risk_ch3', p)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)

base,links,landscape,inputs = m.calculate()
groups = {r['group_id']:r for r in base}
assert len(landscape)==22
assert all(r['status']=='исход не установлен' for r in base)
# E07: три альтернативы должны образовать OR, а не последовательность.
for gid in groups:
    cs=[r['p_cve'] for r in inputs if r['group_id']==gid and r['edge']=='E07']
    if cs:
        assert len(cs)==3
        x=next(r for r in links if r['group_id']==gid and r['edge']=='E07')
        a,b,c=cs
        expected=a+b+c-a*b-a*c-b*c+a*b*c
        assert math.isclose(x['p_link'],expected)
# E03 отражает следствие предшествующего выхода, не вторую эксплуатацию.
for x in links:
    if x['edge']=='E03':
        assert x['p_link']==1 and x['u_link']==0
assert not any(r['edge']=='E03' for r in inputs)
# S4: одна эксплуатация runc и условие отказа узла.
runc=next(r for r in inputs if r['group_id']=='Г09')
assert math.isclose(groups['Г09']['p_scenario'],runc['p_cve']*.5)
assert math.isclose(groups['Г09']['damage_u'],.3)
# Ущерб E08 дополняет E07 до доли API, не начисляет её повторно.
for gid in ['Г03','Г06','Г08','Г11']:
    api=sum(r['u_cve'] for r in inputs if r['group_id']==gid and r['component']=='kube-apiserver')
    consequence=next(r['u_link'] for r in links if r['group_id']==gid and r['edge']=='E08')
    assert math.isclose(api+consequence,.18 if gid=='Г03' else .2)
# Нулевая вероятность конечного условия даёт нулевой риск только его ветви.
original=copy.deepcopy(m.PARAMS)
m.PARAMS['p_E10']=0
zero={r['group_id']:r for r in m.calculate()[0]}
for gid in ['Г01','Г04','Г09']: assert zero[gid]['risk_primary']==0
for gid in ['Г02','Г03','Г05','Г06','Г07','Г08','Г10','Г11']:
    assert zero[gid]['risk_primary']==groups[gid]['risk_primary']
m.PARAMS.update(original)
# Линейность риска относительно модельного условия раскрытия секретов.
m.PARAMS['p_E09']=.25
half={r['group_id']:r for r in m.calculate()[0]}
for gid in ['Г02','Г05','Г07','Г10']:
    assert math.isclose(half[gid]['risk_primary'],groups[gid]['risk_primary']/2)
m.PARAMS.update(original)
assert m.calculate()==(base,links,landscape,inputs)
print('OK: OR, отсутствие повторов, S4, границы, распределение, линейность, воспроизводимость')
