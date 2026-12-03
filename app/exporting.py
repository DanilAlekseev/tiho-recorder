"""Private on-demand exports. Never writes recording contents to an export directory."""
import html
import re
from app.store import safe_name

LABELS = {'summary':'Итог','transcript':'Текст','ideas':'Идеи','tasks':'Задачи','all':'Полный разбор'}


def export_recording(row, section='summary', fmt='md'):
    if section not in LABELS or fmt not in {'md','txt'}:
        raise ValueError('Неизвестный формат экспорта.')
    analysis = row.get('analysis')
    if section != 'transcript' and not analysis:
        raise ValueError('Разбор ещё не готов.')
    if section == 'transcript' and not row.get('transcript'):
        raise ValueError('Текст ещё не готов.')
    md = fmt == 'md'
    def clean(value):
        value = str(value or '')
        if md:
            value = html.escape(value, quote=False)
            value = re.sub(r'([\\`*_{}\[\]#!|])', r'\\\1', value)
        return value
    def heading(value, level=2):
        return ('#'*level+' ' if md else '') + clean(value)
    blocks = [heading(row['title'],1), clean(LABELS[section])]
    def add_summary():
        blocks.extend([heading('Итог'),clean(analysis['summary'])])
        for label,key in [('Ключевые моменты','key_points'),('Требует уточнения','uncertainties')]:
            if analysis[key]:blocks.extend([heading(label),'\n'.join('- '+clean(t) for t in analysis[key])])
    def add_ideas():
        blocks.extend([heading('Идеи'),'\n'.join('- '+clean(t) for t in analysis['ideas']) or 'Отдельных идей не выделено.'])
    def add_tasks():
        blocks.extend([heading('Задачи'),'Предложения из записи. Принятие задачи не означает её выполнение.'])
        for task in analysis['tasks']:
            lines=['- '+('Принято: ' if task['confirmed'] else 'Предложено: ')+clean(task['text'])]
            if task['due_hint']:lines.append('  Срок из записи: '+clean(task['due_hint']))
            if task['evidence']:lines.append('  Основание: '+clean(task['evidence']))
            blocks.append('\n'.join(lines))
        if not analysis['tasks']:blocks.append('Предложений задач нет.')
    def add_transcript():blocks.extend([heading('Текст записи'),clean(row.get('transcript') or 'Текст пока не готов.')])
    for key,fn in [('summary',add_summary),('ideas',add_ideas),('tasks',add_tasks),('transcript',add_transcript)]:
        if section in {key,'all'}:fn()
    name = safe_name(row['title'])+' — '+LABELS[section]+'.'+fmt
    return '\n\n'.join(blocks)+'\n', name
