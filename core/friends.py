"""
Chọn nhãn dán cho từng chỗ trong app, để mỗi trang gặp một bạn khác nhau thay vì lặp lại một ảnh.
Ảnh nằm trong static/stickers/ và được hiện nguyên bản.
"""

# Trạng thái trống: theo icon mà template khai báo (partials/empty_state.html)
EMPTY = {
    'bi-search': 'ban/khoc-usagi', 'bi-funnel': 'ban/khoc-usagi', 'bi-journal-x': 'ban/khoc-chiikawa',
    # tiền
    'bi-wallet2': 'ban/khoc-chiikawa', 'bi-receipt': 'chiikawa/10', 'bi-arrow-left-right': 'chiikawa/16',
    'bi-arrow-repeat': 'chiikawa/14', 'bi-pie-chart': 'chiikawa/13', 'bi-piggy-bank': 'chiikawa/08',
    'bi-bar-chart-steps': 'chiikawa/03', 'bi-bag-heart': 'chiikawa/07', 'bi-box-seam': 'chiikawa/13',
    'bi-tags': 'chiikawa/01',
    # học
    'bi-graph-up': 'chiikawa/13', 'bi-stopwatch': 'chiikawa/10', 'bi-mortarboard': 'ban/tot-nghiep',
    'bi-journal-text': 'chiikawa/03', 'bi-journal-plus': 'chiikawa/03', 'bi-code-slash': 'ban/gioi',
    'bi-calendar-check': 'ban/co-vu', 'bi-clipboard-plus': 'chiikawa/02', 'bi-clipboard-check': 'chiikawa/02',
    'bi-file-earmark-text': 'chiikawa/14',
    # việc, thói quen, thành tích
    'bi-bullseye': 'chiikawa/11', 'bi-check2-all': 'chiikawa/06', 'bi-calendar2-check': 'chiikawa/15',
    'bi-calendar3': 'chiikawa/14', 'bi-activity': 'ban/co-vu', 'bi-award': 'chiikawa/11',
    'bi-lightning-charge': 'chiikawa/02', 'bi-clock-history': 'chiikawa/14', 'bi-collection-play': 'ban/an',
    # bạn bè
    'bi-people': 'chiikawa/16', 'bi-person-check': 'chiikawa/01', 'bi-chat-dots': 'chiikawa/04',
    'bi-collection': 'chiikawa/01', 'bi-trophy': 'ban/co-vu', 'bi-newspaper': 'chiikawa/15',
    'bi-lock-fill': 'ban/khoc-momonga', 'bi-emoji-smile': 'chiikawa/04',
}

# Khối lời chào trang Hôm nay: mỗi ngày một bạn, theo buổi
HERO = {
    'Chào buổi sáng': ('chiikawa/15', 'ban/chao', 'chiikawa/03'),
    'Chào buổi trưa': ('ban/an', 'chiikawa/14', 'chiikawa/13'),
    'Chào buổi chiều': ('chiikawa/06', 'chiikawa/04', 'chiikawa/02'),
    'Chào buổi tối': ('chiikawa/12', 'chiikawa/09', 'chiikawa/07'),
}


def path(name):
    return f'stickers/{name}.webp'


def empty_friend(icon):
    return path(EMPTY.get(icon, 'chiikawa/08'))


def hero_friend(greeting, day):
    pool = HERO.get(greeting, HERO['Chào buổi sáng'])
    return path(pool[day.toordinal() % len(pool)])
