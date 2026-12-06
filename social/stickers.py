"""
Sticker trong tin nhắn: một emoji gửi riêng, hiện thật to và không có khung tin nhắn.
Máy chủ chỉ nhận đúng những sticker trong danh sách này (lấy từ bộ emoji ở static/js/emoji-data.js).
"""

STICKERS = [
    '👍', '👎', '👏', '🙏', '💪', '👌', '✌️', '🤝', '👋', '🤙',
    '😀', '😂', '🤣', '😊', '😍', '😘', '🥰', '😎', '🤩', '🥳',
    '😉', '😜', '🤔', '😴', '😭', '😢', '😡', '😱', '🤯', '🙄',
    '❤️', '💔', '💖', '💯', '🔥', '⭐', '🎉', '🎁', '🎂', '🌹',
    '🐶', '🐱', '🐼', '🦊', '🐷', '🐸', '🐵', '🦄', '🐧', '🐔',
    '☕', '🍺', '🍕', '🍔', '🍜', '⚽', '🎮', '🎧', '📚', '💻',
]
STICKER_SET = frozenset(STICKERS)
