"""
Hoàn tác sau khi xoá giao dịch hoặc task.

Bản ghi vừa xoá được cất vào session (chỉ lần xoá gần nhất, trong MINUTES phút); thông báo "Đã xoá" mang nhãn
`undo` nên hiện kèm nút Hoàn tác. Khôi phục giữ nguyên khoá chính, vì vậy XP đã nhận (khoá `task:12`) không cộng lại,
và dùng bulk_create để không kích hoạt signal (luật tự động, trừ HP), giống core/restore.py.
Ảnh hoá đơn đã bị xoá khỏi nơi lưu nên không khôi phục được.
"""
import time

from django.contrib import messages
from django.core import serializers
from django.db import IntegrityError, transaction

from .notifications import invalidate_notifications

KEY = 'undo'
MINUTES = 10


def _refresh_parent(obj):
    """Số dư ví / tiến độ mục tiêu phải tính lại sau khi xoá và sau khi khôi phục."""
    if obj._meta.label == 'finance.Transaction':
        obj.wallet.recalculate_balance()
    else:
        obj.goal.recalculate_progress()


def delete_with_undo(request, obj, message):
    """Xoá một Transaction hoặc Task, kèm thông báo có nút Hoàn tác."""
    children = list(obj.pomodoro_sessions.all()) if obj._meta.label == 'productivity.Task' else []
    data = serializers.serialize('json', [obj, *children])
    with transaction.atomic():
        obj.delete()
        _refresh_parent(obj)
    request.session[KEY] = {'data': data, 'at': time.time()}
    messages.success(request, message, extra_tags='undo')


def restore_last(request):
    """Khôi phục lần xoá gần nhất. Trả về bản ghi, hoặc None nếu hết hạn hay không còn chỗ để đặt lại."""
    saved = request.session.pop(KEY, None)
    if not saved or time.time() - saved['at'] > MINUTES * 60:
        return None
    objects = [item.object for item in serializers.deserialize('json', saved['data'])]
    try:
        with transaction.atomic():
            for obj in objects:
                if not _recreate(obj):
                    return None  # chỉ xảy ra ở bản ghi đầu tiên: chưa ghi gì
            _refresh_parent(objects[0])
    except IntegrityError:  # đã được khôi phục ở lần bấm khác
        return None
    invalidate_notifications(request.user.pk)
    return objects[0]


def _recreate(obj):
    fields = obj._meta.concrete_fields
    for field in fields:
        value = getattr(obj, field.attname)
        if not field.is_relation or value is None or field.related_model._base_manager.filter(pk=value).exists():
            continue
        if not field.null:
            return False  # ví hoặc mục tiêu chứa nó đã bị xoá
        setattr(obj, field.attname, None)
    if getattr(obj, 'receipt', None):
        obj.receipt = ''
    # bulk_create ghi đè cột auto_now_add bằng giờ hiện tại: đặt lại sau khi tạo
    dates = {f.attname: getattr(obj, f.attname) for f in fields if getattr(f, 'auto_now_add', False)}
    type(obj)._base_manager.bulk_create([obj])
    if dates:
        type(obj)._base_manager.filter(pk=obj.pk).update(**dates)
    return True
