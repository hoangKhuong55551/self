from django import template

from .. import text

register = template.Library()


@register.filter
def rich(value):
    """Chữ của bài viết / bình luận: link, @nhắc tên và #hashtag bấm được."""
    return text.rich(value)


@register.simple_tag
def report_reasons():
    """Các lý do trong hộp thoại báo cáo vi phạm: [(giá trị, nhãn)]."""
    from ..models import Report

    return Report.Reason.choices
