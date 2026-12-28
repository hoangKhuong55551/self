"""
Căn phòng nhỏ: danh mục vật phẩm, điều kiện mở khoá và cách bày trí.

Vật phẩm chỉ khai báo ở đây; hình vẽ nằm trong templates/core/partials/room_art.html (symbol "ra-<art>",
tô bằng ba màu --c1/--c2/--c3 nên một hình dùng được cho nhiều vật phẩm). Riêng ô "friend"/"guest" là ảnh
nhãn dán trong static/, hiện nguyên bản.

Đã mở hay chưa luôn tính từ dữ liệu thật (cấp, số huy hiệu, chuỗi ngày dài nhất), không lưu riêng;
database chỉ lưu cách bày trí (RoomLayout.items = {ô: mã vật phẩm}). Mã đã phát hành thì không đổi.
"""
from dataclasses import dataclass

from django.db import transaction
from django.utils import timezone

from .models import DailyGift, RoomLayout, UserAchievement

NONE = 'none'  # ô để trống (chỉ các ô trong OPTIONAL)


@dataclass(frozen=True)
class Item:
    code: str
    slot: str
    name: str
    art: str            # tên symbol, hoặc đường dẫn ảnh trong static/ với ô nhân vật
    colors: tuple = ()
    need: str = ''      # '' (có sẵn) | level | badges | streak | gift (nhãn dán trong hộp quà mỗi ngày)
    amount: int = 0

    @property
    def style(self):
        return ''.join(f'--c{i}:{c};' for i, c in enumerate(self.colors, 1))

    @property
    def need_text(self):
        return {'level': f'Đạt cấp {self.amount}', 'badges': f'Mở {self.amount} huy hiệu',
                'streak': f'Giữ chuỗi {self.amount} ngày hoạt động',
                'gift': 'Có trong hộp quà mỗi ngày'}.get(self.need, 'Có sẵn')


# (mã ô, tên, icon, vị trí x y rộng cao trong khung 1000x600). Thứ tự này cũng là thứ tự vẽ: sau đè lên trước.
SLOTS = [
    ('wall', 'Tường', 'bi-paint-bucket', (0, 0, 1000, 400)),
    ('floor', 'Sàn', 'bi-grid-3x3', (0, 400, 1000, 200)),
    ('window', 'Cửa sổ', 'bi-window', (390, 60, 220, 220)),
    ('shelf', 'Giá sách', 'bi-bookshelf', (60, 90, 230, 160)),
    ('picture', 'Treo tường', 'bi-image', (690, 70, 200, 150)),
    ('bed', 'Giường', 'bi-lamp', (30, 280, 340, 230)),
    ('desk', 'Bàn học', 'bi-pc-display', (620, 270, 300, 230)),
    ('lamp', 'Đèn', 'bi-lightbulb', (366, 270, 80, 200)),
    ('rug', 'Thảm', 'bi-circle', (330, 470, 360, 110)),
    ('plant', 'Cây', 'bi-flower1', (890, 390, 100, 170)),
    ('friend', 'Nhân vật', 'bi-emoji-smile', (400, 385, 150, 150)),
    ('guest', 'Bạn ghé chơi', 'bi-people', (555, 415, 125, 125)),
]
OPTIONAL = {'picture', 'lamp', 'rug', 'plant', 'friend', 'guest'}

I = Item
FRIENDS = [
    ('hello', 'Xin chào', 'stickers/ban/chao.webp', '', 0),
    ('good', 'Giỏi lắm', 'stickers/ban/gioi.webp', '', 0),
    ('snack', 'Ăn vặt', 'stickers/ban/an.webp', '', 0),
    ('cheer', 'Cổ vũ', 'stickers/ban/co-vu.webp', 'level', 3),
    ('teary', 'Mít ướt', 'stickers/ban/khoc.webp', 'badges', 5),
    ('wail', 'Oà khóc', 'stickers/ban/khoc-chiikawa.webp', 'level', 4),
    ('stream', 'Nước mắt tuôn', 'stickers/ban/khoc-usagi.webp', 'streak', 5),
    ('puffy', 'Xù lông', 'stickers/ban/khoc-momonga.webp', 'badges', 8),
    ('strawberry', 'Mũ dâu', 'stickers/chiikawa/02.webp', 'streak', 3),
    ('flower', 'Hoa anh đào', 'stickers/chiikawa/09.webp', 'streak', 7),
    ('sleepy', 'Ngủ ngon', 'stickers/chiikawa/12.webp', 'badges', 15),
    ('heart', 'Trái tim', 'stickers/chiikawa/07.webp', 'streak', 14),
    ('graduate', 'Tốt nghiệp', 'stickers/ban/tot-nghiep.webp', 'level', 8),
]
# Nhãn dán chỉ có trong hộp quà mỗi ngày (core/gifts.py); mã được lưu ở DailyGift.sticker
GIFT_STICKERS = {code: {'name': name, 'art': f'stickers/chiikawa/{number}.webp'} for code, name, number in [
    ('bow', 'Cúi chào', '01'), ('ladybug', 'Bọ rùa', '03'), ('shy', 'Ngại ngùng', '04'), ('awe', 'Rưng rưng', '08'),
    ('sniffle', 'Sụt sịt', '10'), ('lion', 'Mê tít', '11'), ('bamboo', 'Búp măng', '13'), ('melt', 'Tan chảy', '14'),
    ('dandelion', 'Chào ngày mới', '15'), ('pair', 'Đôi bạn', '16'),
]}
FRIENDS += [(code, s['name'], s['art'], 'gift', 0) for code, s in GIFT_STICKERS.items()]
ITEMS = [
    I('wall-sky', 'wall', 'Xanh trời', 'wall-plain', ('#dff1fc', '#c9e6f7')),
    I('wall-cream', 'wall', 'Kem sữa', 'wall-plain', ('#fff6df', '#f7e6bd')),
    I('wall-stripe', 'wall', 'Sọc hồng phấn', 'wall-stripe', ('#fdeef2', '#f9dde5'), 'level', 2),
    I('wall-dot', 'wall', 'Chấm bạc hà', 'wall-dot', ('#eaf7e4', '#cbe8bf'), 'badges', 5),
    I('wall-cloud', 'wall', 'Mây trôi', 'wall-cloud', ('#cfe9f9', '#ffffff'), 'streak', 7),
    I('wall-night', 'wall', 'Đêm sao', 'wall-dot', ('#2d4a6b', '#f6e7ae'), 'level', 10),

    I('floor-oak', 'floor', 'Gỗ sồi', 'floor-plank', ('#ecd3ac', '#dcbd8e')),
    I('floor-white', 'floor', 'Gỗ trắng', 'floor-plank', ('#f3efe8', '#ddd5c8'), 'level', 2),
    I('floor-check', 'floor', 'Caro xanh', 'floor-check', ('#eaf6ff', '#b9e3f8'), 'badges', 10),
    I('floor-berry', 'floor', 'Caro hồng', 'floor-check', ('#fff3f6', '#f5c6d3'), 'level', 6),

    I('window-white', 'window', 'Khung trắng', 'window-square', ('#ffffff', '#b9e3f8')),
    I('window-pink', 'window', 'Rèm hồng', 'window-square', ('#fffaf0', '#f5b9c9'), 'level', 3),
    I('window-round', 'window', 'Cửa tròn', 'window-round', ('#c99a6b', '#e9e2f8'), 'streak', 14),

    I('shelf-oak', 'shelf', 'Kệ gỗ', 'shelf-two', ('#c99a6b', '#8ccbea', '#f5b9c9')),
    I('shelf-mint', 'shelf', 'Kệ bạc hà', 'shelf-two', ('#8fc7a3', '#ffc83d', '#e9e2f8'), 'badges', 3),
    I('shelf-house', 'shelf', 'Kệ ngôi nhà', 'shelf-house', ('#f0b487', '#8ccbea', '#ffe08a'), 'level', 5),

    I('picture-hill', 'picture', 'Tranh đồi xanh', 'picture-hill', ('#c99a6b', '#cfe9f9', '#a9d6a0')),
    I('picture-flags', 'picture', 'Dây cờ', 'picture-flags', ('#8ccbea', '#f5b9c9', '#ffc83d'), 'badges', 8),
    I('picture-clock', 'picture', 'Đồng hồ', 'picture-clock', ('#ffffff', '#f0a47c', '#344f69'), 'streak', 3),

    I('bed-sky', 'bed', 'Giường xanh', 'bed-classic', ('#c99a6b', '#8ccbea', '#ffffff')),
    I('bed-pink', 'bed', 'Giường hồng', 'bed-classic', ('#f3efe8', '#f5b9c9', '#ffffff'), 'level', 3),
    I('bed-cloud', 'bed', 'Giường mây', 'bed-cloud', ('#ffffff', '#b9e3f8', '#fff0c9'), 'level', 7),

    I('desk-oak', 'desk', 'Bàn gỗ', 'desk-study', ('#d9ae7c', '#ffffff', '#8ccbea')),
    I('desk-white', 'desk', 'Bàn trắng', 'desk-study', ('#f6f1e8', '#f9dde5', '#f28fa9'), 'badges', 6),
    I('desk-laptop', 'desk', 'Góc lập trình', 'desk-laptop', ('#9db4c8', '#344f69', '#8be0b4'), 'level', 6),

    I('lamp-floor', 'lamp', 'Đèn cây', 'lamp-floor', ('#ffe08a', '#a77b52')),
    I('lamp-moon', 'lamp', 'Đèn trăng', 'lamp-moon', ('#fff0c9', '#8aa2b8'), 'streak', 7),

    I('rug-cream', 'rug', 'Thảm kem', 'rug-oval', ('#fff0c9', '#f4d98f')),
    I('rug-lavender', 'rug', 'Thảm oải hương', 'rug-oval', ('#e9e2f8', '#c9bcef'), 'level', 4),
    I('rug-cloud', 'rug', 'Thảm mây', 'rug-cloud', ('#ffffff', '#b9e3f8'), 'badges', 12),

    I('plant-leaf', 'plant', 'Chậu lá', 'plant-leaf', ('#86c28b', '#f0a47c')),
    I('plant-cactus', 'plant', 'Xương rồng', 'plant-cactus', ('#7fbf9a', '#b9e3f8', '#f28fa9'), 'badges', 4),
    I('plant-tulip', 'plant', 'Tulip', 'plant-tulip', ('#86c28b', '#fff0c9', '#f28fa9'), 'streak', 30),
] + [I(f'{slot}-{code}', slot, name, art, (), need, amount)
     for slot in ('friend', 'guest') for code, name, art, need, amount in FRIENDS]
BY_CODE = {i.code: i for i in ITEMS}

# Phòng lúc mới vào: vật phẩm có sẵn đầu tiên của mỗi ô, trừ bạn ghé chơi để trống
DEFAULTS = {slot: next(i.code for i in ITEMS if i.slot == slot and not i.need) for slot, *_ in SLOTS}
DEFAULTS['guest'] = NONE


class RoomError(Exception):
    """Yêu cầu bày trí không hợp lệ (câu báo lỗi hiện thẳng cho người dùng)."""


def progress(user):
    """Các con số dùng để mở khoá."""
    from .profile import streak_summary

    profile = getattr(user, 'profile', None)
    return {
        'level': profile.level if profile else 1,
        'badges': UserAchievement.objects.filter(user=user).count(),
        'streak': streak_summary(user, timezone.localdate())['best'],
        'gift': set(DailyGift.objects.filter(user=user).exclude(sticker='').values_list('sticker', flat=True)),
    }


def is_unlocked(item, stats):
    if item.need == 'gift':
        return item.code.split('-', 1)[1] in stats['gift']
    return not item.need or stats[item.need] >= item.amount


def _equipped(saved, stats):
    """Vật phẩm đang bày ở mỗi ô; mã lạ hoặc chưa mở (vd từ file sao lưu sửa tay) thì về mặc định."""
    out = {}
    for slot, *_ in SLOTS:
        code = saved.get(slot) if isinstance(saved, dict) else None
        item = BY_CODE.get(code) if isinstance(code, str) else None
        if code == NONE and slot in OPTIONAL or item and item.slot == slot and is_unlocked(item, stats):
            out[slot] = code
        else:
            out[slot] = DEFAULTS[slot]
    return out


def build_room(user):
    stats = progress(user)
    layout = RoomLayout.objects.filter(user=user).first()
    equipped = _equipped(layout.items if layout else {}, stats)
    slots = []
    for code, name, icon, (x, y, w, h) in SLOTS:
        slots.append({
            'code': code, 'name': name, 'icon': icon, 'x': x, 'y': y, 'w': w, 'h': h,
            'is_image': code in ('friend', 'guest'), 'optional': code in OPTIONAL,
            'current': BY_CODE.get(equipped[code]),
            'items': [{'item': i, 'unlocked': is_unlocked(i, stats), 'equipped': equipped[code] == i.code,
                       'have': min(stats[i.need], i.amount) if i.amount else 0}
                      for i in ITEMS if i.slot == code],
        })
    return {'slots': slots, 'stats': stats, 'total': len(ITEMS),
            'unlocked': sum(1 for i in ITEMS if is_unlocked(i, stats))}


def equip(user, slot, code):
    """Đặt vật phẩm `code` vào ô `slot` (hoặc 'none' để bỏ trống)."""
    item = BY_CODE.get(code)
    if code == NONE:
        if slot not in OPTIONAL:
            raise RoomError('Ô này không để trống được.')
    elif not item or item.slot != slot:
        raise RoomError('Không có vật phẩm này.')
    elif not is_unlocked(item, progress(user)):
        raise RoomError(f'Chưa mở khoá: {item.need_text.lower()}.')
    with transaction.atomic():  # khoá dòng: đổi hai ô cùng lúc không ghi đè lẫn nhau
        RoomLayout.objects.get_or_create(user=user)
        layout = RoomLayout.objects.select_for_update().get(user=user)
        layout.items = {**(layout.items if isinstance(layout.items, dict) else {}), slot: code}
        layout.save(update_fields=['items', 'updated_at'])
