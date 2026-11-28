"""
Đoán danh mục cho một giao dịch từ ghi chú. Thứ tự ưu tiên:

  1. Tên danh mục nằm ngay trong ghi chú ("tiền ăn uống tuần này").
  2. Từ khoá app đã học từ cách bạn phân loại (CategoryRule): "highland" -> Cafe.
  3. Từ khoá thường gặp cho các danh mục mặc định ("grab" -> Di chuyển).

Học (learn): mỗi lần bạn TỰ chọn hoặc sửa danh mục cho giao dịch có ghi chú, mỗi từ trong ghi chú
được cộng điểm cho danh mục đó. Sửa từ danh mục A sang B thì điểm của A cho các từ đó bị xoá.
"""
import re
import unicodedata

from django.db.models import F

# Từ khoá thường gặp -> tên (đã bỏ dấu) của các danh mục mặc định
CATEGORY_KEYWORDS = {
    'an uong': ['cafe', 'ca phe', 'cf', 'tra sua', 'com', 'pho', 'bun', 'banh', 'an sang', 'an trua', 'an toi',
                'an vat', 'lau', 'nhau', 'do an', 'tra da', 'sinh to', 'kem'],
    'di chuyen': ['grab', 'be', 'xanh sm', 'xang', 'taxi', 'gui xe', 'bus', 've xe', 'gojek', 'sua xe'],
    'mua sam': ['shopee', 'lazada', 'tiki', 'tiktok shop', 'quan ao', 'giay', 'ao', 'quan', 'my pham'],
    'nha o & hoa don': ['tien dien', 'tien nuoc', 'internet', 'wifi', 'tien nha', 'thue nha', 'gas', 'dien thoai'],
    'giai tri': ['phim', 'xem phim', 'netflix', 'game', 'spotify', 'karaoke', 'du lich', 'concert'],
    'suc khoe': ['thuoc', 'kham', 'gym', 'bac si', 'benh vien', 'nha khoa', 'yoga'],
    'hoc tap': ['sach', 'hoc phi', 'khoa hoc', 'tai lieu', 'photo'],
    'luong': ['luong', 'salary'],
    'freelance': ['freelance', 'du an', 'job'],
    'thu nhap khac': ['thuong', 'bonus', 'li xi', 'qua', 'hoan tien'],
}

# Từ quá chung, xuất hiện ở mọi loại giao dịch: không học
STOPWORDS = {
    'thanh', 'toan', 'chuyen', 'khoan', 'tien', 'cho', 'cua', 'mua', 'tra', 'ngay', 'thang', 'nam', 'tuan',
    'hom', 'nay', 'qua', 'mai', 'sang', 'trua', 'toi', 'chieu', 'voi', 'cung', 'cac', 'nhung', 'mot', 'hai',
    'giao', 'dich', 'ma', 'so', 'tai', 'den', 'tu', 'va', 'the', 'ban', 'nguoi', 'nhan', 'gui', 'noi', 'dung',
    'lan', 'them', 'the', 'atm', 'vnd', 'dong', 'tk', 'stk', 'ref', 'gd', 'ck', 'from', 'to', 'for', 'and',
}
MAX_KEYWORDS_PER_NOTE = 6
MIN_SHARE = 0.6   # danh mục thắng phải chiếm ít nhất 60% số điểm của các từ trong ghi chú
CORRECTION_WEIGHT = 3  # sửa tay nặng ký hơn chọn lần đầu


def fold(text):
    """Bỏ dấu, viết thường: 'Ăn uống' -> 'an uong'."""
    text = unicodedata.normalize('NFD', text or '')
    text = ''.join(c for c in text if unicodedata.category(c) != 'Mn')
    return text.replace('đ', 'd').replace('Đ', 'D').lower().strip()


def keywords(note):
    """Các từ đáng học trong ghi chú: bỏ số, mã giao dịch, từ quá ngắn hoặc quá chung."""
    words = []
    for word in re.findall(r'[a-z]+', fold(note)):
        if len(word) >= 3 and word not in STOPWORDS and word not in words:
            words.append(word[:60])
    return words[:MAX_KEYWORDS_PER_NOTE]


def learn(user, note, category, previous=None):
    """Ghi nhớ: ghi chú này thuộc `category`. `previous`: danh mục cũ vừa bị sửa (nếu có)."""
    from .models import CategoryRule

    words = keywords(note)
    if not category or not words:
        return 0
    corrected = previous is not None and previous.pk != category.pk
    if corrected:
        CategoryRule.objects.filter(user=user, keyword__in=words, category=previous).delete()
    weight = CORRECTION_WEIGHT if corrected else 1
    for word in words:
        rule, created = CategoryRule.objects.get_or_create(
            user=user, keyword=word, category=category, defaults={'hits': weight})
        if not created:
            CategoryRule.objects.filter(pk=rule.pk).update(hits=F('hits') + weight)
    return len(words)


def _learned(user, note, categories):
    from .models import CategoryRule

    words = keywords(note)
    if not words:
        return None
    by_pk = {c.pk: c for c in categories}
    scores = {}
    for category_id, hits in CategoryRule.objects.filter(
        user=user, keyword__in=words, category_id__in=by_pk,
    ).values_list('category_id', 'hits'):
        scores[category_id] = scores.get(category_id, 0) + hits
    if not scores:
        return None
    best = max(scores, key=lambda pk: (scores[pk], -pk))
    return by_pk[best] if scores[best] / sum(scores.values()) >= MIN_SHARE else None


def guess_category(user, note, categories):
    """`categories`: các danh mục cùng loại thu/chi với giao dịch. Trả về Category hoặc None."""
    if not (note or '').strip():
        return None
    categories = list(categories)
    text = ' ' + fold(note) + ' '
    best = None
    for c in categories:
        name = fold(c.name)
        if (' ' + name + ' ') in text and (not best or len(name) > len(fold(best.name))):
            best = c
    if best:
        return best
    learned = _learned(user, note, categories) if user is not None else None
    if learned:
        return learned
    by_name = {fold(c.name): c for c in categories}
    for cat_name, words in CATEGORY_KEYWORDS.items():
        if cat_name in by_name and any((' ' + k + ' ') in text for k in words):
            return by_name[cat_name]
    return None
