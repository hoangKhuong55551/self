"""
Hộp quà mỗi ngày: mở được sau khi hôm nay đã làm ít nhất một việc thật (có XP), nên bản thân hộp quà
không tạo ra chuỗi ngày. Mỗi ngày một hộp (DailyGift duy nhất theo user + ngày).

Quà là XP ngẫu nhiên; cứ mỗi 3 ngày liên tiếp có thêm một nhãn dán mới để bày trong Căn phòng.
"""
import random

from django.db import transaction
from django.utils import timezone

from .models import DailyGift
from .profile import streak_summary
from .room import GIFT_STICKERS

XP_RANGE = (5, 15)
STICKER_EVERY = 3


def gift_state(user, streak):
    """Trạng thái hộp quà hôm nay để vẽ thẻ ở trang Hôm nay."""
    opened = DailyGift.objects.filter(user=user, day=timezone.localdate()).first()
    # Hôm nay chưa làm gì thì tính như thể sẽ làm, để số ngày còn lại khớp lúc mở được quà
    day = streak['current'] + (not streak['active_today'])
    return {
        'opened': opened, 'ready': streak['active_today'] and not opened,
        'sticker': GIFT_STICKERS.get(opened.sticker) if opened else None,
        'sticker_in': -day % STICKER_EVERY,
    }


def open_gift(user):
    """Mở hộp quà hôm nay; trả về DailyGift vừa mở, hoặc None nếu chưa đủ điều kiện hay đã mở rồi."""
    today = timezone.localdate()
    streak = streak_summary(user, today)
    if not streak['active_today']:
        return None
    sticker = ''
    if streak['current'] % STICKER_EVERY == 0:
        owned = set(DailyGift.objects.filter(user=user).values_list('sticker', flat=True))
        left = [code for code in GIFT_STICKERS if code not in owned]
        sticker = random.choice(left) if left else ''
    with transaction.atomic():
        gift, created = DailyGift.objects.get_or_create(
            user=user, day=today, defaults={'xp': random.randint(*XP_RANGE), 'sticker': sticker})
        if not created:
            return None
        user.profile.award_xp_once(f'gift:{today}', gift.xp, 'Hộp quà mỗi ngày')
    return gift
