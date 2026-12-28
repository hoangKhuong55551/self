"""
Sáu bộ màu của app. Màu nằm trong main.css ([data-accent="<mã>"]); ở đây chỉ có tên, màu xem trước và
nhãn dán đi kèm. Mã đã phát hành thì không đổi vì được lưu ở UserProfile.theme.
"""

THEMES = [
    {'code': 'sky', 'name': 'Chiikawa Sky', 'color': '#b9e3f8', 'color2': '#fff0c9', 'friend': 'stickers/ban/chao.webp'},
    {'code': 'hachiware', 'name': 'Hachiware Blue', 'color': '#b3cdf0', 'color2': '#ddf2d5', 'friend': 'stickers/ban/gioi.webp'},
    {'code': 'usagi', 'name': 'Usagi Energy', 'color': '#ffe39c', 'color2': '#f9dde5', 'friend': 'stickers/ban/co-vu.webp'},
    {'code': 'momonga', 'name': 'Momonga Pink', 'color': '#fcc9d8', 'color2': '#cfe9f9', 'friend': 'stickers/ban/khoc.webp'},
    {'code': 'night', 'name': 'Cozy Night', 'color': '#2a3568', 'color2': '#f6e7ae', 'friend': 'stickers/chiikawa/12.webp'},
    {'code': 'sakura', 'name': 'Sakura Dream', 'color': '#f3cbe6', 'color2': '#ddf2d5', 'friend': 'stickers/chiikawa/09.webp'},
]
BY_CODE = {t['code']: t for t in THEMES}


def theme_of(profile):
    return BY_CODE.get(getattr(profile, 'theme', ''), THEMES[0])
