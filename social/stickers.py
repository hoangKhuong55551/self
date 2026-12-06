"""
Sticker trong tin nhắn, gửi thành một tin riêng, hiện thật to và không có khung tin nhắn. Có hai loại:
- sticker emoji: một emoji trong STICKERS (lấy từ bộ emoji ở static/js/emoji-data.js);
- nhãn dán hình: một ảnh trong static/stickers/<thư mục>/, mã lưu trong tin nhắn là '<khoá bộ>:<số>' (vd 'ck:07').
Máy chủ chỉ nhận đúng những mã trong STICKER_SET.
"""
from django.templatetags.static import static

STICKERS = [
    '👍', '👎', '👏', '🙏', '💪', '👌', '✌️', '🤝', '👋', '🤙',
    '😀', '😂', '🤣', '😊', '😍', '😘', '🥰', '😎', '🤩', '🥳',
    '😉', '😜', '🤔', '😴', '😭', '😢', '😡', '😱', '🤯', '🙄',
    '❤️', '💔', '💖', '💯', '🔥', '⭐', '🎉', '🎁', '🎂', '🌹',
    '🐶', '🐱', '🐼', '🦊', '🐷', '🐸', '🐵', '🦄', '🐧', '🐔',
    '☕', '🍺', '🍕', '🍔', '🍜', '⚽', '🎮', '🎧', '📚', '💻',
]

# Bộ nhãn dán hình: (khoá, tên hiển thị, thư mục trong static/, số ảnh). Ảnh đặt tên 01.webp, 02.webp...
# Thêm bộ mới: bỏ ảnh vào static/stickers/<thư mục>/ rồi thêm một dòng ở đây.
IMAGE_PACKS = [
    ('ck', 'Chiikawa', 'stickers/chiikawa', 16),
]
IMAGE_STICKERS = {f'{key}:{n:02d}': f'{folder}/{n:02d}.webp'
                  for key, _name, folder, count in IMAGE_PACKS for n in range(1, count + 1)}
STICKER_SET = frozenset(STICKERS) | frozenset(IMAGE_STICKERS)


def image_url(sticker):
    """URL ảnh của một nhãn dán hình; chuỗi rỗng nếu `sticker` là emoji (hoặc không phải sticker)."""
    path = IMAGE_STICKERS.get(sticker)
    return static(path) if path else ''


def image_packs():
    """Các bộ nhãn dán hình cho bảng chọn ở trang chat (static/js/emoji.js)."""
    return [{'name': name,
             'items': [{'id': f'{key}:{n:02d}', 'url': static(f'{folder}/{n:02d}.webp')}
                       for n in range(1, count + 1)]}
            for key, name, folder, count in IMAGE_PACKS]
