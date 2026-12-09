"""Draw the DS-2 scenario overview as an orthogonal SVG and render its PNG."""

from collections import defaultdict
import csv
from html import escape
from itertools import pairwise
from pathlib import Path
import sqlite3
import struct
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parents[1]
DS2 = ROOT / 'datasets/DS2'
DATABASE = Path('C:/risk-library-full/vuln_analytics.db')
TACTICS = {
    'TA0043': ('Разведка',),
    'TA0001': ('Первоначальный', 'доступ'),
    'TA0002': ('Выполнение',),
    'TA0003': ('Закрепление',),
    'TA0004': ('Повышение', 'привилегий'),
    'TA0005': ('Защита от', 'обнаружения'),
    'TA0006': ('Доступ к учётным', 'данным'),
    'TA0007': ('Исследование',),
    'TA0008': ('Перемещение', 'внутри сети'),
    'TA0009': ('Сбор данных',),
    'TA0011': ('Командование', 'и контроль'),
    'TA0040': ('Воздействие',),
}
FIXED = {
    'T1210': 'TA0008', 'T1611': 'TA0004', 'T1068': 'TA0004',
    'T1552': 'TA0006', 'T1499': 'TA0040',
}
WIDTH, HEIGHT = 1920, 1000
PITCH = 156
ROW_PITCH = 75
RX, RY = 52, 18


def read_csv(name):
    with (DS2 / name).open(encoding='utf-8-sig', newline='') as source:
        return list(csv.DictReader(source))


def load_graph():
    cves = {row['cve_id']: row['component'] for row in read_csv('ds2-cves-enriched.csv')}
    techniques = defaultdict(set)
    for row in read_csv('cve-techniques.csv'):
        if row['cve_id'] in cves:
            techniques[row['technique_id']].add(row['cve_id'])

    groups = read_csv('scenarii-gruppy.csv')
    chains = [row['цепочка_техник'].split(' → ') for row in groups]
    highlighted = {item for chain in chains for item in chain}
    assert highlighted == FIXED.keys(), highlighted
    chain_edges = sorted({edge for chain in chains for edge in pairwise(chain)})

    with sqlite3.connect(DATABASE.as_uri() + '?mode=ro', uri=True) as db:
        assignments = defaultdict(set)
        for technique, tactic in db.execute('SELECT technique_id, tactic_id FROM technique_tactics'):
            assignments[technique].add(tactic)
    buckets = defaultdict(list)
    for technique in sorted(techniques.keys() | highlighted):
        tactic = FIXED.get(technique) or next((t for t in TACTICS if t in assignments[technique]), None)
        if tactic:
            buckets[tactic].append(technique)
    columns = {
        tactic: sorted(buckets[tactic], key=lambda t: (t not in highlighted, -len(techniques[t]), t))[:9]
        for tactic in TACTICS if buckets[tactic] or tactic == 'TA0001'
    }
    positions = {
        technique: (col, row)
        for col, bucket in enumerate(columns.values())
        for row, technique in enumerate(bucket)
    }
    components = {t: {cves[cve] for cve in techniques[t]} for t in positions}
    model_edges = []
    for src, (column, row) in positions.items():
        candidates = [
            dst for dst, (next_col, _) in positions.items()
            if next_col > column and components[src] & components[dst] and (src, dst) not in chain_edges
        ]
        candidates.sort(key=lambda t: (positions[t][0] - column, abs(positions[t][1] - row),
                                       -len(components[src] & components[t]), t))
        model_edges.extend((src, dst) for dst in candidates[:3])
    return columns, positions, model_edges, chain_edges, len(groups), len(cves)


def center(position):
    col, row = position
    return 102 + PITCH * col, 233 + ROW_PITCH * row


def route(src, dst, lane, chain):
    x, y = center(src)
    tx, ty = center(dst)
    channel = RX + 5 + lane % 13
    right = x + channel
    left = tx - channel
    if src == dst:
        port = x + 47
        return [(port, y - 8), (right + 5, y - 8), (right + 5, y + 8), (port, y + 8)]
    if src[0] + 1 == dst[0] and not chain:
        bend = (x + tx) // 2 + lane % 7 - 3
        return [(x + RX, y), (bend, y), (bend, ty), (tx - RX, ty)]
    level = 115 + lane * 11 if chain else y + 22 + lane % 25
    return [(x + RX, y), (right, y), (right, level), (left, level), (left, ty), (tx - RX, ty)]


def check_route(points, positions, src, dst):
    for (x1, y1), (x2, y2) in pairwise(points):
        assert x1 == x2 or y1 == y2
        for technique, pos in positions.items():
            if technique in (src, dst):
                continue
            x, y = center(pos)
            if x1 == x2:
                distance = min(abs(y - yy) for yy in (y1, y2)) if not min(y1,y2) <= y <= max(y1,y2) else 0
                hit = ((x1-x)/RX)**2 + (distance/RY)**2 < 1
            else:
                distance = min(abs(x - xx) for xx in (x1, x2)) if not min(x1,x2) <= x <= max(x1,x2) else 0
                hit = (distance/RX)**2 + ((y1-y)/RY)**2 < 1
            assert not hit, (src, dst, technique, points)


def polyline(points, style):
    coordinates = ' '.join(f'{x},{y}' for x, y in points)
    return f'<polyline class="{style}" points="{coordinates}"/>'


def text(x, y, value, style=''):
    return f'<text x="{x}" y="{y}" class="{style}">{escape(value)}</text>'


def draw():
    columns, positions, model_edges, chain_edges, groups, cves = load_graph()
    svg = [
        f'<svg xmlns="http://www.w3.org/2000/svg" width="{WIDTH}" height="{HEIGHT}" viewBox="0 0 {WIDTH} {HEIGHT}">',
        '<title>Граф множества сценариев атак</title>',
        '<defs>',
        '<marker id="gray" markerWidth="8" markerHeight="7" refX="8" refY="3.5" orient="auto" markerUnits="userSpaceOnUse"><polygon points="0,0 8,3.5 0,7" fill="#888"/></marker>',
        '<marker id="black" markerWidth="10" markerHeight="8" refX="10" refY="4" orient="auto" markerUnits="userSpaceOnUse"><polygon points="0,0 10,4 0,8" fill="#111"/></marker>',
        '</defs>',
        '<style>text{font-family:"Times New Roman",serif;font-size:19px;text-anchor:middle;fill:#111}'
        '.code{font-weight:bold;font-size:17px}.header{font-size:17px}.label{text-anchor:start;font-size:19px}'
        '.model{fill:none;stroke:#888;stroke-width:.7;marker-end:url(#gray)}'
        '.chain{fill:none;stroke:#111;stroke-width:1.6;marker-end:url(#black)}'
        '.nodes{fill:#fff;stroke:#333;stroke-width:1.1}.primary{fill:#e8e8e8;stroke:#111;stroke-width:2}</style>',
        '<rect width="100%" height="100%" fill="white"/>',
    ]
    for col, tactic in enumerate(columns):
        x, _ = center((col, 0))
        svg.append(f'<rect x="{x-74}" y="22" width="148" height="73" fill="white" stroke="#333"/>')
        if col:
            svg.append(f'<line x1="{x-78}" y1="100" x2="{x-78}" y2="886" stroke="#aaa" stroke-dasharray="4 6"/>')
        svg.append(text(x, 44, tactic, 'code'))
        for i, label in enumerate(TACTICS[tactic]):
            svg.append(text(x, 65 + i * 18, label, 'header'))

    for edges, style in ((model_edges, 'model'), (chain_edges, 'chain')):
        for lane, (src, dst) in enumerate(edges):
            points = route(positions[src], positions[dst], lane, style == 'chain')
            check_route(points, positions, src, dst)
            svg.append(polyline(points, style))
    for node, position in positions.items():
        x, y = center(position)
        style = 'primary' if node in FIXED else 'nodes'
        svg.extend([f'<ellipse class="{style}" cx="{x}" cy="{y}" rx="{RX}" ry="{RY}"/>',
                    text(x, y + 6, node)])

    svg.extend([
        '<line x1="28" y1="900" x2="1892" y2="900" stroke="#999"/>',
        polyline([(77, 930), (149, 930)], 'chain'),
        text(165, 936, 'Переход цепочки сценария', 'label'),
        polyline([(638, 930), (710, 930)], 'model'),
        text(726, 936, 'Переход по общему компоненту (модельный)', 'label'),
        '<ellipse class="primary" cx="1330" cy="930" rx="38" ry="15"/>',
        text(1383, 936, 'Техника расчётных цепочек S1–S4', 'label'),
        text(960, 977, f'Групп сценариев: {groups}. Состав техник по связкам базы знаний для {cves} CVE ДС-2.'),
        '</svg>',
    ])
    return '\n'.join(svg), len(positions), len(model_edges), len(chain_edges), len(columns)


def main():
    svg, nodes, gray, black, columns = draw()
    browser = next(path for path in (
        Path('C:/Program Files/Google/Chrome/Application/chrome.exe'),
        Path('C:/Program Files (x86)/Google/Chrome/Application/chrome.exe'),
    ) if path.is_file())
    with tempfile.TemporaryDirectory(prefix='polyga-scenario-') as name:
        work = Path(name)
        vector = work / 'scenario-set.svg'
        raster = work / 'scenario-set.png'
        vector.write_text(svg, encoding='utf-8')
        subprocess.run([
            str(browser), '--headless', '--disable-gpu', '--no-first-run',
            f'--user-data-dir={work / "chrome"}', '--hide-scrollbars',
            '--force-device-scale-factor=2', f'--window-size={WIDTH},{HEIGHT}',
            f'--screenshot={raster}', vector.as_uri(),
        ], check=True, capture_output=True, timeout=60)
        png = raster.read_bytes()
        assert png[:8] == b'\x89PNG\r\n\x1a\n'
        assert struct.unpack('>II', png[16:24]) == (WIDTH * 2, HEIGHT * 2)
        (ROOT / 'figures/scenario-set.svg').write_bytes(vector.read_bytes())
        (ROOT / 'figures/scenario-set.png').write_bytes(png)
    print(f'{nodes} nodes; {gray} model edges; {black} chain edges; {columns} columns')


if __name__ == '__main__':
    main()
