"""
Trạng thái "Đang hoạt động" và "đang nhập...". Không có WebSocket: cả hai đi nhờ các lần hỏi định kỳ sẵn có
(huy hiệu trên menu 20 giây một lần, trang chat 3 giây một lần).
- Đang hoạt động: mỗi người một dòng Presence, ghi thưa (TOUCH_EVERY giây một lần). Ai thấy được do mục
  "online" trong quyền riêng tư của người đó quyết định (mặc định: bạn bè).
- Đang nhập: chỉ sống vài giây nên nằm trong cache, không ghi database.
"""
import time
from datetime import timedelta

from django.core.cache import cache
from django.utils import timezone

from . import privacy, services
from .models import Presence

ONLINE_WINDOW = timedelta(minutes=2)   # tab ẩn thì ngừng hỏi, nên quá 2 phút im lặng là đã rời đi
TOUCH_EVERY = 45                       # giây: khoảng cách tối thiểu giữa hai lần ghi database của một người
TYPING_TTL = 6                         # giây: ngừng gõ quá lâu thì dòng "đang nhập" tự mất


def touch(user):
    """Ghi nhận `user` đang mở ứng dụng. Gọi ở các lần hỏi định kỳ; phần lớn lần gọi không chạm database."""
    if not cache.add(f'presence:{user.pk}', 1, TOUCH_EVERY):
        return
    Presence.objects.update_or_create(user=user, defaults={'last_seen': timezone.now()})


def _describe(last_seen, now):
    """(đang hoạt động?, câu hiển thị). Vắng quá một tuần thì không hiện gì."""
    away = now - last_seen
    if away <= ONLINE_WINDOW:
        return True, 'Đang hoạt động'
    minutes = int(away.total_seconds() // 60)
    if minutes < 60:
        return False, f'Hoạt động {minutes} phút trước'
    if minutes < 60 * 24:
        return False, f'Hoạt động {minutes // 60} giờ trước'
    if minutes < 60 * 24 * 7:
        return False, f'Hoạt động {minutes // (60 * 24)} ngày trước'
    return False, ''


def of(viewer, person, relation=None):
    """{'online', 'label'} của `person` nếu `viewer` được phép thấy, ngược lại None."""
    if relation is None:
        relation = services.relation(viewer, person)
    if relation == services.SELF or not privacy.can_see(getattr(person, 'profile', None), 'online', relation):
        return None
    last_seen = Presence.objects.filter(user=person).values_list('last_seen', flat=True).first()
    if last_seen is None:
        return None
    online, label = _describe(last_seen, timezone.now())
    return {'online': online, 'label': label} if label else None


def mark(viewer, people):
    """
    Gắn `is_online` cho cả danh sách người bằng hai truy vấn (bạn bè của người xem, dòng Presence).
    `people` cần có sẵn profile (select_related) để không truy vấn theo từng người.
    """
    people = [p for p in people if p is not None]
    if not people:
        return people
    friends = services.friend_ids(viewer)
    since = timezone.now() - ONLINE_WINDOW
    online = set(Presence.objects.filter(user__in=people, last_seen__gte=since).values_list('user_id', flat=True))
    for person in people:
        relation = services.FRIENDS if person.pk in friends else services.NONE
        person.is_online = (person.pk in online and person.pk != viewer.pk
                            and privacy.can_see(getattr(person, 'profile', None), 'online', relation))
    return people


# ─── Đang nhập ───

def _typing_key(conversation):
    return f'typing:{conversation.pk}'


def set_typing(conversation, user):
    now = time.time()
    rows = {uid: row for uid, row in (cache.get(_typing_key(conversation)) or {}).items() if row[1] > now}
    rows[user.pk] = (services.display_name(user), now + TYPING_TTL)
    cache.set(_typing_key(conversation), rows, TYPING_TTL)


def clear_typing(conversation, user):
    rows = cache.get(_typing_key(conversation))
    if rows and user.pk in rows:
        del rows[user.pk]
        cache.set(_typing_key(conversation), rows, TYPING_TTL)


def typing_in(conversation, viewer):
    """Tên những người khác đang gõ trong cuộc trò chuyện này."""
    now = time.time()
    return [name for uid, (name, until) in (cache.get(_typing_key(conversation)) or {}).items()
            if uid != viewer.pk and until > now]
