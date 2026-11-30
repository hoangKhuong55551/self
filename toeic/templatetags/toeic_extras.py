import re

from django import template
from django.utils.html import escape
from django.utils.safestring import mark_safe

register = template.Library()

BOLD = re.compile(r'\*\*(.+?)\*\*')
CODE = re.compile(r'`([^`]+)`')
ITALIC = re.compile(r'(?<![*\w])\*(?!\s)([^*\n]+?)(?<!\s)\*(?![*\w])')
BLANK = re.compile(r'_{3,}')
SLOT = re.compile(r'\[(\d)\]')


@register.filter
def rich(text):
    """Văn bản nội dung → HTML an toàn: **đậm**, `mã`, chỗ trống ___ và xuống dòng."""
    html = escape(text or '')
    html = BOLD.sub(r'<strong>\1</strong>', html)
    html = ITALIC.sub(r'<em>\1</em>', html)
    html = CODE.sub(r'<code>\1</code>', html)
    html = BLANK.sub('<span class="tq-blank"></span>', html)
    return mark_safe(html.replace('\n', '<br>'))


@register.filter
def doc_text(text, first=0):
    """Văn bản Part 6/7: giữ xuống dòng, đổi [1]..[4] thành ô đánh số theo số câu thật."""
    html = BOLD.sub(r'<strong>\1</strong>', escape(text or ''))
    if first:
        html = SLOT.sub(lambda m: f'<span class="tq-slot">{int(first) + int(m.group(1)) - 1}</span>', html)
    else:
        html = SLOT.sub(r'<span class="tq-slot">\1</span>', html)
    return mark_safe(html)


@register.filter
def speaker(code):
    return {'M': 'Nam', 'W': 'Nữ', 'M2': 'Nam 2', 'W2': 'Nữ 2'}.get(code, code)


@register.filter
def mmss(seconds):
    seconds = int(seconds or 0)
    if seconds >= 3600:
        return f'{seconds // 3600}:{seconds % 3600 // 60:02d}:{seconds % 60:02d}'
    return f'{seconds // 60}:{seconds % 60:02d}'


@register.filter
def signed(value):
    """Số có dấu: +15, −10, 0."""
    try:
        value = int(value)
    except (TypeError, ValueError):
        return ''
    return f'+{value}' if value > 0 else f'−{abs(value)}' if value < 0 else '0'
