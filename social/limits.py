"""
Giới hạn tốc độ cho những thao tác không để lại dòng nào đếm được trong database (cảm xúc, theo dõi, tìm
kiếm, gợi ý nhắc tên...). Bộ đếm nằm trong cache: bản chạy online dùng một tiến trình nên đếm đúng; nếu
sau này chạy nhiều tiến trình thì cần đổi CACHES sang Redis để các tiến trình đếm chung.
Đăng bài, bình luận, tin nhắn đã có giới hạn riêng đếm bằng database (social/posts.py, social/services.py).
"""
from django.core.cache import cache

from .services import SocialError

# thao tác -> (số lần tối đa, trong bao nhiêu giây)
RULES = {
    'react': (60, 60),        # cảm xúc về bài viết, bình luận, tin nhắn
    'link': (30, 60),         # thích trang cá nhân, theo dõi
    'friend': (30, 3600),     # gửi lời mời kết bạn
    'search': (30, 60),       # tìm người, tìm bài viết
    'mention': (120, 60),     # gợi ý nhắc tên (gọi sau mỗi lần gõ)
    'group': (10, 3600),      # tạo nhóm chat
    'call': (10, 300),        # bắt đầu cuộc gọi
    'join': (20, 3600),       # xin vào / vào cộng đồng
}
SLOW_DOWN = 'Bạn thao tác nhanh quá, chờ một chút rồi thử lại.'


def allow(key, limit, period):
    """True nếu lần này vẫn trong giới hạn `limit` lần mỗi `period` giây của khoá `key`."""
    key = f'limit:{key}'
    if cache.add(key, 1, period):
        return True
    try:
        return cache.incr(key) <= limit
    except ValueError:      # khoá vừa hết hạn giữa hai lệnh: coi như lần đầu của kỳ mới
        cache.add(key, 1, period)
        return True


def check(user, action, message=SLOW_DOWN):
    """Ném SocialError khi `user` làm `action` quá nhanh."""
    limit, period = RULES[action]
    if not allow(f'{action}:{user.pk}', limit, period):
        raise SocialError(message)
