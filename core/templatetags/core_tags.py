import markdown as md
import nh3
from django import template
from django.utils.safestring import mark_safe

from core.friends import empty_friend

register = template.Library()
register.simple_tag(empty_friend)

# Thẻ/thuộc tính HTML được phép sau khi render Markdown; mọi thứ khác (script, onclick, style...) bị loại
MARKDOWN_TAGS = {
    'p', 'br', 'hr', 'h1', 'h2', 'h3', 'h4', 'h5', 'h6', 'strong', 'em', 'del', 'code', 'pre',
    'blockquote', 'ul', 'ol', 'li', 'a', 'img', 'table', 'thead', 'tbody', 'tr', 'th', 'td',
}
MARKDOWN_ATTRIBUTES = {'a': {'href', 'title'}, 'img': {'src', 'alt', 'title'}, 'code': {'class'}, 'th': {'align'}, 'td': {'align'}}

@register.filter(name='currency_vn')
def currency_vn(value):
    """
    Format số tiền theo định dạng Việt Nam với dấu chấm phân cách hàng nghìn.
    Ví dụ: 14850000 -> 14.850.000
    -265000 -> -265.000
    """
    if value is None or value == '':
        return '0'
    try:
        val = int(round(float(value)))
        is_neg = val < 0
        abs_str = f"{abs(val):,}".replace(',', '.')
        return f"-{abs_str}" if is_neg else abs_str
    except (ValueError, TypeError):
        return str(value)

@register.filter(name='currency_signed_vn')
def currency_signed_vn(value):
    """
    Hiển thị số tiền kèm dấu + hoặc - chuẩn xác, không bị lỗi +-
    Ví dụ: 265000 -> +265.000
    -265000 -> -265.000
    0 -> 0
    """
    if value is None or value == '':
        return '0'
    try:
        val = int(round(float(value)))
        if val > 0:
            return f"+{val:,}".replace(',', '.')
        elif val < 0:
            return f"-{abs(val):,}".replace(',', '.')
        else:
            return '0'
    except (ValueError, TypeError):
        return str(value)

@register.filter(name='float_vn')
def float_vn(value, decimal_places=2):
    """
    Format số thực theo chuẩn Việt Nam (dấu phẩy thập phân): 3.73 -> 3,73
    """
    if value is None or value == '':
        return '0'
    try:
        val = float(value)
        formatted = f"{val:.{decimal_places}f}".replace('.', ',')
        # Bỏ ,00 nếu là số nguyên
        if formatted.endswith(',00'):
            formatted = formatted[:-3]
        return formatted
    except (ValueError, TypeError):
        return str(value)


@register.filter(name='minutes_hm')
def minutes_hm(value):
    """125 -> '2h 05m', 40 -> '40m'."""
    try:
        total = int(value or 0)
    except (TypeError, ValueError):
        return value
    hours, minutes = divmod(total, 60)
    return f"{hours}h {minutes:02d}m" if hours else f"{minutes}m"


@register.filter(name='markdownify')
def markdownify(text):
    """Render Markdown (bảng, code block, xuống dòng) rồi lọc HTML để chống XSS."""
    html = md.markdown(text or '', extensions=['fenced_code', 'tables', 'sane_lists', 'nl2br'])
    clean = nh3.clean(
        html, tags=MARKDOWN_TAGS, attributes=MARKDOWN_ATTRIBUTES,
        url_schemes={'http', 'https', 'mailto'}, link_rel='noopener noreferrer nofollow',
    )
    return mark_safe(clean)


@register.filter
def ago(value):
    """Thời gian tương đối bằng tiếng Việt: 'Vừa xong', '5 phút trước', '3 giờ trước', quá một tuần thì in ngày."""
    from django.utils import timezone

    if not value:
        return ''
    seconds = (timezone.now() - value).total_seconds()
    if seconds < 60:
        return 'Vừa xong'
    if seconds < 3600:
        return f'{int(seconds // 60)} phút trước'
    if seconds < 86400:
        return f'{int(seconds // 3600)} giờ trước'
    if seconds < 7 * 86400:
        return f'{int(seconds // 86400)} ngày trước'
    return timezone.localtime(value).strftime('%d/%m/%Y')


@register.filter
def css_pct(value):
    """
    Phần trăm dùng trong CSS (style="width: ...%"), luôn dùng dấu chấm và nằm trong 0..100.
    Không dùng {{ x }} trực tiếp: với LANGUAGE_CODE='vi', 33.3 bị in thành "33,3" -> CSS không hợp lệ, thanh trống.
    """
    try:
        number = float(value)
    except (TypeError, ValueError):
        return '0'
    number = max(0.0, min(number, 100.0))
    return f'{number:.2f}'.rstrip('0').rstrip('.')
