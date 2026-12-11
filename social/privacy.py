"""Ai xem được mục nào trên hồ sơ: chỉ mình tôi, bạn bè, hay công khai (mọi người đã đăng nhập)."""
from urllib.parse import urlsplit

ME, FRIENDS, PUBLIC = 'me', 'friends', 'public'
LEVELS = [(PUBLIC, 'Công khai'), (FRIENDS, 'Bạn bè'), (ME, 'Chỉ mình tôi')]
LEVEL_ICONS = {PUBLIC: 'bi-globe2', FRIENDS: 'bi-people-fill', ME: 'bi-lock-fill'}

# mục -> (nhãn, mức mặc định). Ngày sinh và bài đã lưu mặc định kín; hoạt động giữ như trước: bạn bè.
SECTIONS = {
    'about': ('Tiểu sử', PUBLIC),
    'location': ('Nơi sinh sống', FRIENDS),
    'birthday': ('Ngày sinh', ME),
    'school': ('Trường học', PUBLIC),
    'interests': ('Sở thích', PUBLIC),
    'links': ('Portfolio và liên kết mạng xã hội', PUBLIC),
    'activity': ('Hoạt động, cây kỹ năng, huy hiệu', FRIENDS),
    'saved': ('Bài viết đã lưu', ME),
    'online': ('Trạng thái đang hoạt động', FRIENDS),
}

# khoá -> (tên, icon, các tên miền hợp lệ; rỗng = trang bất kỳ). Kiểm tra tên miền để icon
# Facebook không dẫn sang một trang khác.
LINKS = {
    'facebook': ('Facebook', 'bi-facebook', ('facebook.com', 'fb.com')),
    'instagram': ('Instagram', 'bi-instagram', ('instagram.com',)),
    'tiktok': ('TikTok', 'bi-tiktok', ('tiktok.com',)),
    'youtube': ('YouTube', 'bi-youtube', ('youtube.com', 'youtu.be')),
    'github': ('GitHub', 'bi-github', ('github.com',)),
    'linkedin': ('LinkedIn', 'bi-linkedin', ('linkedin.com',)),
    'twitter': ('X (Twitter)', 'bi-twitter-x', ('x.com', 'twitter.com')),
    'website': ('Website', 'bi-globe2', ()),
}


def level(profile, section):
    value = (getattr(profile, 'privacy', None) or {}).get(section)
    return value if value in (ME, FRIENDS, PUBLIC) else SECTIONS[section][1]


def allows(lvl, relation):
    """relation: 'self' | 'friends' | bất kỳ giá trị nào khác (người lạ)."""
    return relation == 'self' or lvl == PUBLIC or (lvl == FRIENDS and relation == 'friends')


def can_see(profile, section, relation):
    return allows(level(profile, section), relation)


def clean_link(key, url):
    """Trả về URL https đã chuẩn hoá, hoặc ném ValueError kèm câu báo lỗi."""
    url = (url or '').strip()
    if not url:
        return ''
    if '://' not in url:
        url = 'https://' + url
    parts = urlsplit(url)
    host = (parts.hostname or '').lower()
    if parts.scheme not in ('http', 'https') or '.' not in host or len(url) > 300:
        raise ValueError('Liên kết không hợp lệ.')
    domains = LINKS[key][2] if key in LINKS else ()
    if domains and not any(host == d or host.endswith('.' + d) for d in domains):
        raise ValueError(f'Liên kết {LINKS[key][0]} phải thuộc {" hoặc ".join(domains)}.')
    return url


def split_interests(text):
    seen, out = set(), []
    for item in (text or '').replace(';', ',').replace('\n', ',').split(','):
        item = ' '.join(item.split())[:30]
        if item and item.lower() not in seen:
            seen.add(item.lower())
            out.append(item)
    return out[:12]


def visible_info(person, relation):
    """Các mục hồ sơ mà người xem (theo quan hệ) được thấy; mục bị ẩn hoặc trống thì không có trong kết quả."""
    profile = getattr(person, 'profile', None)
    if profile is None:
        return {}
    info = {}
    if profile.about and can_see(profile, 'about', relation):
        info['about'] = profile.about
    if profile.location and can_see(profile, 'location', relation):
        info['location'] = profile.location
    if profile.school and can_see(profile, 'school', relation):
        info['school'] = profile.school
    if profile.birth_date and can_see(profile, 'birthday', relation):
        info['birth_date'] = profile.birth_date
    if profile.interests and can_see(profile, 'interests', relation):
        info['interests'] = split_interests(profile.interests)
    if can_see(profile, 'links', relation):
        links = []
        if profile.portfolio_url:
            links.append({'label': 'Portfolio', 'icon': 'bi-briefcase-fill', 'url': profile.portfolio_url})
        for key, (label, icon, _) in LINKS.items():
            url = (profile.links or {}).get(key)
            if url:
                links.append({'label': label, 'icon': icon, 'url': url})
        if links:
            info['links'] = links
    return info
