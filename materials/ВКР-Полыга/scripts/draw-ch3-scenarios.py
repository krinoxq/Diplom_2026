"""Deterministic SVG/PNG scenario diagrams for chapter 3 (Chrome headless)."""
from pathlib import Path
import csv
import html
import subprocess
import tempfile
import textwrap

BASE = Path(__file__).resolve().parent.parent
FIG = BASE / 'figures'
CHROME = Path(r'C:\Program Files\Google\Chrome\Application\chrome.exe')

def label(x, y, lines, size=36, anchor='middle'):
    return ''.join(f'<text x="{x}" y="{y+i*44}" text-anchor="{anchor}" font-size="{size}">{html.escape(t)}</text>' for i,t in enumerate(lines))

def export(name, body, height, width=1400):
    svg = f'''<svg xmlns="http://www.w3.org/2000/svg" width="{width}" height="{height}" viewBox="0 0 {width} {height}">
    <defs><marker id="arrow" markerWidth="10" markerHeight="8" refX="9" refY="4" orient="auto"><path d="M0,0 L10,4 L0,8 Z" fill="#263744"/></marker></defs>
    <rect width="100%" height="100%" fill="white"/><g font-family="Arial" fill="#182733">{body}</g></svg>'''
    path = FIG / (name+'.svg')
    path.write_text(svg, encoding='utf-8')
    wrapper = FIG / (name+'.html')
    wrapper.write_text('<meta charset="utf-8"><style>html,body{margin:0;padding:0;overflow:hidden}</style>'+svg, encoding='utf-8')
    with tempfile.TemporaryDirectory(prefix='vkr-ch3-') as profile:
        subprocess.run([str(CHROME),'--headless','--disable-gpu','--hide-scrollbars','--no-first-run',
            '--user-data-dir='+profile, f'--window-size={width},{height}',
            '--screenshot='+str(FIG/(name+'.png')),wrapper.as_uri()],check=True,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL,creationflags=0x08000000)

def scenario(name, title, steps, result):
    body = label(700,45,[title],36)
    y = 90
    for i, lines in enumerate(steps):
        lines = [part for line in lines for part in textwrap.wrap(line, width=54)]
        h = len(lines)*44+30
        fill = '#e9eff3' if i in (0,len(steps)-1) else '#ffffff'
        body += f'<rect x="160" y="{y}" width="1080" height="{h}" rx="12" fill="{fill}" stroke="#263744" stroke-width="2"/>'
        body += label(700,y+40,lines)
        if i<len(steps)-1:
            body += f'<line x1="700" y1="{y+h}" x2="700" y2="{y+h+38}" stroke="#263744" stroke-width="2" marker-end="url(#arrow)"/>'
        y += h+46
    summary=textwrap.wrap(result, width=65)+['Условная модельная оценка.']
    body += label(700,y+10,summary,34)
    export(name,body,y+len(summary)*44+45)

def main():
    risk={r['group_id']:r for r in csv.DictReader((BASE/'datasets/DS6/risk-groups.csv').open(encoding='utf-8'))}
    links={(r['group_id'],r['edge']):r for r in csv.DictReader((BASE/'datasets/DS6/risk-links.csv').open(encoding='utf-8'))}
    def value(gid, edge, field='p_link', digits=8):
        return f'{float(links[(gid,edge)][field]):.{digits}f}'.replace('.',',')
    def result(sid,gid):
        r=risk[gid]
        return '; '.join(f'{symbol}({sid}) = {float(r[field]):.8f}'.replace('.',',') for symbol,field in [('p','p_scenario'),('U','damage_u'),('R','risk_primary')])
    scenario('ch3-s1','S1 (Г06). Изменение объектов Kubernetes',[
        ['СТАРТ: N04, компрометация legacy-batch','Привилегированный контейнер и hostPath приняты как условия'],
        ['E04 / T1611 / CVE-2022-24769 → N06',f'p = {value("Г06","E04")}; применимость CVE требует проверки'],
        ['E06: зависимость управления контейнерами → N07','p = 1; отдельный ущерб не начисляется'],
        ['E07 / T1210 → N08: альтернативные CVE API-сервера',f'2018-1002105; 2020-8559; 2021-25735; p = {value("Г06","E07")}'],
        ['E08: принятие запроса → N09; p = 1','СТОП: нарушение целостности объектов рабочих нагрузок']],
        result('S1','Г06'))
    scenario('ch3-s2','S2 (Г04). Потеря доступности рабочих нагрузок',[
        ['СТАРТ: N04, компрометация legacy-batch','Ослабленная изоляция принята как исходное условие'],
        ['E04 / T1611 / CVE-2022-24769 → N06',f'p = {value("Г04","E04")}; U = {value("Г04","E04","u_link")}'],
        ['E10 / T1499: модельное условие отказа узла → N11',f'p = {value("Г04","E10")}; U = {value("Г04","E10","u_link")}'],
        ['СТОП: недоступность web-frontend и portal-db','Общее событие; ущерб распределяется между нагрузками']],
        result('S2','Г04'))
    scenario('ch3-s3','S3 (Г05). Раскрытие секретов etcd',[
        ['СТАРТ: N04, компрометация legacy-batch','Исходные условия совпадают с S1'],
        ['E04 / T1611 → N06; E06 → N07',f'p(E04) = {value("Г05","E04")}; p(E06) = 1'],
        ['E07 / T1210: альтернативные CVE API-сервера → N08',f'p = {value("Г05","E07")}; независимость альтернатив модельная'],
        ['E09 / T1552: дополнительное нарушение защиты etcd',f'p = {value("Г05","E09")}; U = {value("Г05","E09","u_link")}, конфиденциальность'],
        ['СТОП: N10, раскрытие portal-db-credentials','Конечная рабочая нагрузка: portal-db']],
        result('S3','Г05'))
    scenario('ch3-s4','S4 (Г09). Выход из web-frontend и отказ узла',[
        ['СТАРТ: N12, компрометация web-frontend','Версия runc и применимость CVE требуют проверки'],
        ['E11 / T1611 / CVE-2024-21626 → N03',f'p = {value("Г09","E11")}; U = {value("Г09","E11","u_link")}'],
        ['E03: следствие выхода на узел → N06','p = 1; повторная CVE и ущерб не начисляются'],
        ['E10 / T1499: модельное условие отказа узла → N11',f'p = {value("Г09","E10")}; U = {value("Г09","E10","u_link")}'],
        ['СТОП: недоступность web-frontend и portal-db','Один сценарий отражается двумя строками нагрузок']],
        result('S4','Г09'))
    groups=list(csv.DictReader((BASE/'datasets/DS2/scenarii-gruppy.csv').open(encoding='utf-8')))
    body=label(700,45,['Множество моделей СТАРТ → СТОП'],32)
    body+=label(700,95,['Каждая строка задаёт путь до конечного состояния.'],34)
    for i,g in enumerate(groups):
        y=125+i*115
        body+=f'<rect x="30" y="{y}" width="1340" height="103" rx="8" fill="{ "#edf1f4" if i%2==0 else "white"}" stroke="#8a969e"/>'
        body+=label(50,y+38,[g['group_id']+'  СТАРТ → '+g['путь']+' → СТОП'],34,'start')
        body+=label(50,y+81,[g['статус']+'; '+g['конечный_актив']],34,'start')
    body+=label(700,1435,['N09: целостность объектов; N10: секреты etcd;', 'N11: доступность нагрузок. Общие участки зависимы.'],34)
    export('ch3-all-groups',body,1540)
    print('Generated 5 SVG/PNG diagrams')

if __name__=='__main__':
    main()
