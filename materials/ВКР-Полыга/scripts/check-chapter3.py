"""Проверка стиля черновиков и состава собранной главы 3."""
import json
import re
from pathlib import Path
import docx

BASE=Path(__file__).resolve().parent.parent
files=sorted((BASE/'draft').glob('3.*.md'))
assert len(files)==5, 'Требуются пять подразделов главы 3'
report={'files':{},'errors':[]}
for path in files:
    text=path.read_text(encoding='utf-8')
    errors=report['errors']
    if '\u2014' in text or '\u2015' in text: errors.append(path.name+': запрещённое тире')
    if re.search(r'\b(мы|наш|наша|наше|наши|нашего|нашей|наших|нами)\b',text,re.I):
        errors.append(path.name+': первое лицо')
    if re.search(r'^\s*(?:[-*+] |\d+\) )',text,re.M): errors.append(path.name+': маркированное перечисление')
    for line in text.splitlines()[1:]:
        if not line or line.startswith(('|','[')): continue
        for sentence in re.split(r'(?<=[.!?])\s+',line):
            if len(sentence.split())>25: errors.append(path.name+': длинное предложение: '+sentence)
    refs=[int(n) for n in re.findall(r'\[(\d+)\]',text)]
    if any(n<1 or n>61 for n in refs): errors.append(path.name+': отсутствующий источник')
    report['files'][path.name]={'words':len(text.split()),'tables':text.count('[ТАБЛИЦА:'),
                              'figures':text.count('[РИСУНОК:'),'references':sorted(set(refs))}
target=BASE/'Полыга К.Ю. ВКР 08.12.26.docx'
document=docx.Document(target)
paras=[p.text for p in document.paragraphs]
for f in files:
    heading=f.read_text(encoding='utf-8').splitlines()[0]
    if paras.count(heading)!=1: report['errors'].append('Неверное число заголовков: '+heading)
chapter='\n'.join(paras[paras.index(files[0].read_text(encoding='utf-8').splitlines()[0]):])
if '[РИСУНОК:' in chapter or '[ТАБЛИЦА:' in chapter: report['errors'].append('Необработанный маркер')
if '(черновик)' in chapter: report['errors'].append('Отсутствует рисунок')
if len(document.inline_shapes)!=9: report['errors'].append('Ожидалось девять рисунков глав 2 и 3')
report['document']={'paragraphs':len(paras),'tables':len(document.tables),'figures':len(document.inline_shapes)}
(BASE/'reference/chapter3-check.json').write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
print(json.dumps(report,ensure_ascii=False,indent=2))
assert not report['errors']
