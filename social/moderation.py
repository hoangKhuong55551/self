"""
Công cụ để người dùng tự lọc thứ mình thấy (tắt tiếng một người, ẩn một bài) và để quản trị viên khoá tạm
một tài khoản trên mạng xã hội. Chặn hẳn một người nằm ở social/services.py.
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.utils import timezone

from .models import HiddenPost, Mute, Suspension
from .services import SocialError

MAX_SUSPENSION_REASON = 300


# ─── Tắt tiếng ───

def mute(user, target):
    """Tắt tiếng: bài của `target` không lên bảng tin của `user`, và họ không tạo được thông báo cho `user`."""
    if user.pk == target.pk:
        raise SocialError('Bạn không thể tự tắt tiếng mình.')
    try:
        with transaction.atomic():
            Mute.objects.get_or_create(user=user, target=target)
    except IntegrityError:   # bấm đúp
        pass


def unmute(user, target):
    Mute.objects.filter(user=user, target=target).delete()


def is_muted(user, target):
    return Mute.objects.filter(user=user, target=target).exists()


def muted_people(user):
    return Mute.objects.filter(user=user, target__is_active=True).select_related('target__profile')


def muted_targets(user):
    """Truy vấn con: id những người `user` đã tắt tiếng."""
    return Mute.objects.filter(user=user).values('target_id')


# ─── Ẩn bài viết ───

def hide_post(user, post):
    if post.author_id == user.pk:
        raise SocialError('Đây là bài của bạn: bạn có thể đổi người xem hoặc xoá nó.')
    try:
        with transaction.atomic():
            HiddenPost.objects.get_or_create(user=user, post=post)
    except IntegrityError:
        pass


def unhide_all(user):
    return HiddenPost.objects.filter(user=user).delete()[0]


def hidden_count(user):
    return HiddenPost.objects.filter(user=user).count()


def hidden_posts(user):
    """Truy vấn con: id những bài `user` đã ẩn."""
    return HiddenPost.objects.filter(user=user).values('post_id')


# ─── Khoá tạm tài khoản ───

def suspension_of(user):
    """Lệnh khoá còn hiệu lực của `user`, hoặc None."""
    return Suspension.objects.filter(user=user, until__gt=timezone.now()).first()


def suspend(user, days, staff=None, reason=''):
    """Khoá `user` trong `days` ngày kể từ bây giờ (ghi đè lệnh khoá cũ nếu có)."""
    until = timezone.now() + timedelta(days=days)
    row, _ = Suspension.objects.update_or_create(
        user=user, defaults={'until': until, 'created_by': staff, 'reason': reason[:MAX_SUSPENSION_REASON]})
    return row


def lift(user):
    return Suspension.objects.filter(user=user).delete()[0]
