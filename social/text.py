"""Nhắc tên (@tên_đăng_nhập) và hashtag (#chủ_đề) trong bài viết, bình luận: tách ra và dựng thành liên kết."""
import re
from urllib.parse import quote

from django.urls import reverse
from django.utils.html import urlize
from django.utils.safestring import mark_safe

MAX_MENTIONS = 10
MAX_TAGS = 10
# Không bắt "a@b.com" (email) hay "x/@y" (đường dẫn): phía trước @ không được là chữ, số, @ . /
MENTION = re.compile(r'(?<![\w@./])@([A-Za-z0-9_][A-Za-z0-9_.+-]{0,149})')
# \w nhận cả chữ có dấu: #họctập. Phía trước # không được là chữ / & (thực thể HTML như &#x27;) / #
TAG = re.compile(r'(?<![\w&#])#(\w{2,50})')
_HTML_TAG = re.compile(r'(<[^>]+>)')


def _unique(values, limit):
    out = []
    for value in values:
        if value not in out:
            out.append(value)
    return out[:limit]


def mentions(text):
    """Các tên đăng nhập được nhắc trong `text` (chưa kiểm tra có tồn tại không), theo thứ tự xuất hiện."""
    return _unique((name.rstrip('.+-') for name in MENTION.findall(text or '')), MAX_MENTIONS)


def tags(text):
    """Các hashtag trong `text`: chữ thường, không có dấu #. Bỏ qua thứ chỉ toàn số (#1, #2025)."""
    found = (tag.casefold() for tag in TAG.findall(text or ''))
    return _unique((tag for tag in found if not tag.isdigit()), MAX_TAGS)


def clean_tag(value):
    """'#HọcTập ' -> 'họctập'; chuỗi không phải một hashtag hợp lệ -> ''."""
    found = TAG.fullmatch('#' + (value or '').strip().lstrip('#'))
    return found.group(1).casefold() if found else ''


def _mention_link(match):
    name = match.group(1).rstrip('.+-')
    tail = match.group(1)[len(name):]
    try:
        url = reverse('social:profile', args=[name])
    except Exception:   # tên có ký tự URL không nhận: để nguyên chữ
        return match.group(0)
    return f'<a href="{url}" class="mention">@{name}</a>{tail}'


def _tag_link(match):
    tag = match.group(1)
    url = f'{reverse("social:search")}?q={quote("#" + tag.casefold())}'
    return f'<a href="{url}" class="hashtag">#{tag}</a>'


def rich(text):
    """
    HTML an toàn của một đoạn chữ do người dùng viết: escape, đường link bấm được (urlize), rồi @tên và
    #chủ_đề thành liên kết. Chỉ thay trong phần chữ nằm ngoài thẻ <a> mà urlize đã dựng.
    """
    html = urlize(text or '', autoescape=True)
    out, inside_link = [], 0
    for part in _HTML_TAG.split(html):
        if part.startswith('<'):
            if part.startswith('<a'):
                inside_link += 1
            elif part.startswith('</a'):
                inside_link = max(inside_link - 1, 0)
            out.append(part)
        elif inside_link:
            out.append(part)
        else:
            out.append(TAG.sub(_tag_link, MENTION.sub(_mention_link, part)))
    return mark_safe(''.join(out))
