"""Nạp nội dung TOEIC từ các file JSON trong toeic/content (đọc một lần rồi giữ trong bộ nhớ)."""
import json
import re
import unicodedata
from functools import lru_cache
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'content'

SECTIONS = {
    # Ba chặng theo mức điểm: bộ từ lấy từ NAVSEnglish (xem content/README.md)
    'lv1': {'title': 'TOEIC 0–300+', 'short': '0–300+', 'icon': 'bi-1-circle', 'level': 1, 'band': '0–300+',
            'name': 'Mất gốc → Nền tảng', 'tone': 'success',
            'intro': 'Từ nền tảng cho người mất gốc: từ loại cơ bản, đời sống, văn phòng và tranh Part 1.'},
    'lv2': {'title': 'TOEIC 300–600', 'short': '300–600', 'icon': 'bi-2-circle', 'level': 2, 'band': '300–600',
            'name': 'Trung cấp công sở', 'tone': 'primary',
            'intro': 'Từ vựng công sở trung cấp theo các tình huống hay gặp trong đề thi.'},
    'lv3': {'title': 'TOEIC 600–900+', 'short': '600–900+', 'icon': 'bi-3-circle', 'level': 3, 'band': '600–900+',
            'name': 'Cao cấp', 'tone': 'danger',
            'intro': 'Từ nâng cao: nhóm đồng nghĩa, phrasal verb, collocation và từ học thuật để bứt điểm.'},
    'lc': {'title': 'Từ vựng Listening', 'short': 'LC', 'icon': 'bi-headphones',
           'intro': 'Từ và cụm từ hay nghe thấy ở Part 1–4.'},
    'rc': {'title': 'Từ vựng Reading', 'short': 'RC', 'icon': 'bi-book',
           'intro': 'Từ và cụm từ hay gặp ở Part 5–7.'},
    'topics': {'title': 'Từ vựng theo chủ đề', 'short': 'Chủ đề', 'icon': 'bi-grid-3x3-gap',
               'intro': '600 từ thiết yếu chia thành 50 chủ đề, mỗi chủ đề 12 từ.'},
}
PARTS = {
    1: {'area': 'listening', 'title': 'Mô tả hình', 'en': 'Photographs', 'icon': 'bi-image',
        'intro': 'Nhìn hình, nghe 4 câu mô tả và chọn câu đúng nhất.'},
    2: {'area': 'listening', 'title': 'Hỏi – đáp', 'en': 'Question–Response', 'icon': 'bi-chat-left-dots',
        'intro': 'Nghe một câu hỏi và 3 câu đáp, chọn câu đáp phù hợp.'},
    3: {'area': 'listening', 'title': 'Hội thoại ngắn', 'en': 'Conversations', 'icon': 'bi-people',
        'intro': 'Nghe hội thoại 2–3 người và trả lời 3 câu hỏi.'},
    4: {'area': 'listening', 'title': 'Bài nói ngắn', 'en': 'Talks', 'icon': 'bi-megaphone',
        'intro': 'Nghe một người nói (thông báo, tin nhắn, quảng cáo…) và trả lời 3 câu hỏi.'},
    5: {'area': 'reading', 'title': 'Hoàn thành câu', 'en': 'Incomplete Sentences', 'icon': 'bi-input-cursor-text',
        'intro': 'Chọn từ hoặc cụm từ điền vào chỗ trống của câu.'},
    6: {'area': 'reading', 'title': 'Hoàn thành đoạn văn', 'en': 'Text Completion', 'icon': 'bi-text-paragraph',
        'intro': 'Điền 4 chỗ trống trong một văn bản, có một câu cần chèn cả câu.'},
    7: {'area': 'reading', 'title': 'Đọc hiểu văn bản', 'en': 'Reading Comprehension', 'icon': 'bi-file-earmark-text',
        'intro': 'Đọc 1–3 văn bản và trả lời các câu hỏi.'},
}
DOC_LABELS = {
    'email': 'E-mail', 'letter': 'Thư', 'memo': 'Bản ghi nhớ', 'notice': 'Thông báo', 'article': 'Bài báo',
    'ad': 'Quảng cáo', 'form': 'Biểu mẫu', 'chat': 'Tin nhắn', 'schedule': 'Lịch trình', 'review': 'Đánh giá',
    'webpage': 'Trang web', 'invoice': 'Hóa đơn',
}
# Số câu mỗi phần của đề thi thật
TEST_BLUEPRINT = {1: 6, 2: 25, 3: 39, 4: 30, 5: 30, 6: 16, 7: 54}


def slugify(text):
    text = unicodedata.normalize('NFKD', text).encode('ascii', 'ignore').decode()
    return re.sub(r'[^a-z0-9]+', '-', text.lower()).strip('-')


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


def _number(groups, start=1):
    """Đánh số câu hỏi liên tục (n) trong một bộ/đề. Trả về số tiếp theo."""
    n = start
    for g in groups:
        g['first'] = n
        for q in g['questions']:
            q['n'] = n
            n += 1
        g['last'] = n - 1
    return n


# ── Ngữ pháp ──────────────────────────────────────────────

@lru_cache(maxsize=None)
def grammar_lessons():
    lessons = [_read(p) for p in sorted((ROOT / 'grammar').glob('*.json'))]
    lessons.sort(key=lambda lesson: lesson['order'])
    for lesson in lessons:
        for section in lesson['sections']:      # trang bài học tự đánh số, bỏ số người soạn gõ sẵn
            section['heading'] = re.sub(r'^\d+[.)]\s*', '', section['heading'])
    return tuple(lessons)


def grammar_lesson(lesson_id):
    return next((lesson for lesson in grammar_lessons() if lesson['id'] == lesson_id), None)


@lru_cache(maxsize=None)
def grammar_mix_bank():
    """Ngân hàng câu trộn chủ đề (không gắn với bài lý thuyết nào), dùng cho chế độ luyện trộn."""
    return tuple(_read(p) for p in sorted((ROOT / 'grammar_mix').glob('*.json')))


def level_key(level):
    return f'lv{level}'


@lru_cache(maxsize=None)
def _exercise_index():
    """Mã câu "<id bài hoặc bộ>.<thứ tự>" → (chặng, nguồn 'lesson'|'bank', câu hỏi)."""
    index = {}
    for kind, sources in (('lesson', grammar_lessons()), ('bank', grammar_mix_bank())):
        for source in sources:
            for i, exercise in enumerate(source['exercises']):
                index[f"{source['id']}.{i}"] = (level_key(source['level']), kind, exercise)
    return index


def exercise_by_ref(ref):
    found = _exercise_index().get(ref)
    return found[2] if found else None


def level_exercise_refs(level, kind):
    return [ref for ref, (lv, k, _) in _exercise_index().items() if lv == level and k == kind]


# ── Từ vựng ───────────────────────────────────────────────

_BE = {'be', 'am', 'is', 'are', 'was', 'were', 'been', 'being'}
_IRREGULAR = {
    'chose': 'choose', 'chosen': 'choose', 'held': 'hold', 'bore': 'bear', 'borne': 'bear', 'drew': 'draw',
    'drawn': 'draw', 'forgot': 'forget', 'forgotten': 'forget', 'ran': 'run', 'gave': 'give', 'given': 'give',
    'took': 'take', 'taken': 'take', 'brought': 'bring', 'came': 'come', 'kept': 'keep', 'made': 'make',
    'sold': 'sell', 'fell': 'fall', 'fallen': 'fall', 'threw': 'throw', 'thrown': 'throw', 'withheld': 'withhold',
    'paid': 'pay', 'built': 'build', 'caught': 'catch', 'dealt': 'deal', 'got': 'get', 'went': 'go', 'gone': 'go',
    'rose': 'rise', 'risen': 'rise', 'lent': 'lend', 'left': 'leave', 'sent': 'send', 'spent': 'spend',
    'bought': 'buy', 'sought': 'seek', 'taught': 'teach', 'told': 'tell', 'found': 'find', 'led': 'lead',
    'met': 'meet', 'won': 'win', 'wrote': 'write', 'written': 'write', 'began': 'begin', 'begun': 'begin',
    'broke': 'break', 'broken': 'break', 'knew': 'know', 'known': 'know', 'grew': 'grow', 'grown': 'grow',
    'laid': 'lay', 'said': 'say', 'saw': 'see', 'seen': 'see', 'stood': 'stand', 'withdrew': 'withdraw',
    'withdrawn': 'withdraw', 'undertook': 'undertake', 'overcame': 'overcome', 'fed': 'feed', 'hung': 'hang',
    'worn': 'wear', 'wore': 'wear', 'driven': 'drive', 'drove': 'drive', 'shown': 'show', 'lost': 'lose',
    'meant': 'mean', 'felt': 'feel', 'heard': 'hear', 'ridden': 'ride', 'rode': 'ride', 'spoke': 'speak',
    'became': 'become', 'overrode': 'override', 'overridden': 'override', 'outshone': 'outshine',
    'shrank': 'shrink', 'shrunk': 'shrink', 'underwent': 'undergo', 'undergone': 'undergo',
    'spoken': 'speak', 'hidden': 'hide', 'swept': 'sweep', 'slept': 'sleep', 'shook': 'shake', 'bound': 'bind',
}
_TOKEN = re.compile(r"[A-Za-z]+(?:-[A-Za-z]+)*")


def _forms(part):
    """Các dạng biến đổi thường gặp của một từ: số nhiều, quá khứ, V-ing."""
    forms = {part, part + 's', part + 'es', part + 'd', part + 'ed', part + 'ing', part + 'r', part + 'er'}
    if part.endswith('e'):
        forms |= {part[:-1] + 'ing'}
    if part.endswith('y'):
        forms |= {part[:-1] + 'ies', part[:-1] + 'ied'}
    if part.endswith('f'):
        forms |= {part[:-1] + 'ves'}
    if part.endswith('fe'):
        forms |= {part[:-2] + 'ves'}
    if len(part) > 2:
        forms |= {part + part[-1] + 'ed', part + part[-1] + 'ing'}
    return forms


def make_cloze(word, sentence):
    """Tách câu ví dụ thành câu điền chỗ trống: tìm đúng dạng của từ trong câu. None nếu không tìm thấy."""
    exact = re.search(r'(?<![A-Za-z])' + re.escape(word) + r'(?![A-Za-z])', sentence, re.IGNORECASE)
    if exact:
        return {'before': sentence[:exact.start()], 'answer': exact.group(), 'after': sentence[exact.end():]}
    parts = word.lower().split()
    tokens = [(m.group().lower(), m.start(), m.end()) for m in _TOKEN.finditer(sentence)]

    def fits(token, part):
        return token in _forms(part) or _IRREGULAR.get(token) == part or (part == 'be' and token in _BE)

    for candidate in (parts, parts[1:] if parts[0] == 'be' and len(parts) > 1 else None):
        if not candidate:
            continue
        for i in range(len(tokens) - len(candidate) + 1):
            if all(fits(tokens[i + k][0], part) for k, part in enumerate(candidate)):
                start, end = tokens[i][1], tokens[i + len(candidate) - 1][2]
                return {'before': sentence[:start], 'answer': sentence[start:end], 'after': sentence[end:]}
    return None


@lru_cache(maxsize=None)
def vocab_topics():
    topics = []
    for section in SECTIONS:
        files = sorted((ROOT / 'vocab' / section).glob('*.json'))
        for topic in sorted((_read(p) for p in files), key=lambda t: t['order']):
            topic['section'] = section
            for word in topic['words']:
                word['id'] = f"{topic['id']}:{slugify(word['w'])}"[:120]
                word['topic_id'] = topic['id']
                word['cloze'] = make_cloze(word['w'], word['ex'])
            topics.append(topic)
    return tuple(topics)


LEVELS = tuple(key for key, meta in SECTIONS.items() if meta.get('level'))


@lru_cache(maxsize=None)
def _topic_index():
    return {t['id']: t for t in vocab_topics()}


def vocab_topic(topic_id):
    return _topic_index().get(topic_id)


def section_topics(section):
    return [t for t in vocab_topics() if t['section'] == section]


@lru_cache(maxsize=None)
def word_index():
    return {w['id']: w for t in vocab_topics() for w in t['words']}


# ── Bộ luyện Nghe / Đọc ───────────────────────────────────

@lru_cache(maxsize=None)
def practice_sets():
    sets = []
    for area in ('listening', 'reading'):
        for path in sorted((ROOT / area).glob('part*/*.json')):
            data = _read(path)
            data['area'] = area
            _number(data['groups'])
            data['count'] = sum(len(g['questions']) for g in data['groups'])
            sets.append(data)
    return tuple(sets)


def practice_set(set_id):
    return next((s for s in practice_sets() if s['id'] == set_id), None)


def part_sets(part):
    return [s for s in practice_sets() if s['part'] == part]


# ── Chép chính tả ─────────────────────────────────────────

@lru_cache(maxsize=None)
def dictations():
    return tuple(sorted((_read(p) for p in sorted((ROOT / 'dictation').glob('*.json'))), key=lambda d: d['level']))


def dictation(dictation_id):
    return next((d for d in dictations() if d['id'] == dictation_id), None)


# ── Đề thi thử ────────────────────────────────────────────

@lru_cache(maxsize=None)
def tests():
    result = []
    for folder in sorted(p for p in (ROOT / 'tests').glob('*') if p.is_dir()):
        parts, n = [], 1
        for part in range(1, 8):
            path = folder / f'part{part}.json'
            if not path.exists():
                continue
            groups = _read(path)['groups']
            for g in groups:
                g['part'] = part
            n = _number(groups, n)
            parts.append({'part': part, 'groups': groups, 'count': sum(len(g['questions']) for g in groups),
                          **PARTS[part]})
        if not parts:
            continue
        number = int(re.sub(r'\D', '', folder.name) or 0)
        result.append({
            'id': folder.name, 'title': f'Đề thi thử số {number}', 'parts': parts, 'count': n - 1,
            'listening': sum(p['count'] for p in parts if p['area'] == 'listening'),
            'reading': sum(p['count'] for p in parts if p['area'] == 'reading'),
            'full': all(next((p['count'] for p in parts if p['part'] == k), 0) == v
                        for k, v in TEST_BLUEPRINT.items()),
        })
    return tuple(result)


def test(test_id):
    return next((t for t in tests() if t['id'] == test_id), None)


def test_groups(exam):
    return [g for p in exam['parts'] for g in p['groups']]


# ── Dữ liệu gửi xuống trình duyệt ─────────────────────────

def client_groups(groups, part=None, with_keys=True):
    """Bản sao các group để nhúng vào trang. Đề thi (with_keys=False) không kèm đáp án."""
    out = []
    for g in groups:
        item = {'part': g.get('part', part), 'first': g['first'], 'title': g.get('title', ''),
                'image': g.get('image', ''), 'image_alt': g.get('image_alt', ''),
                'audio': g.get('audio', []),
                'docs': [{'kind': DOC_LABELS.get(d['kind'], d['kind']), 'title': d.get('title', ''), 'text': d['text']}
                         for d in g.get('docs', [])],
                'questions': []}
        for q in g['questions']:
            question = {'n': q['n'], 'q': q.get('q', ''), 'options': q['options']}
            if with_keys:
                question.update(answer=q['answer'], explain=q.get('explain', ''))
            item['questions'].append(question)
        out.append(item)
    return out


def clear_cache():
    for fn in (grammar_lessons, grammar_mix_bank, _exercise_index, vocab_topics, _topic_index, word_index, practice_sets, dictations, tests):
        fn.cache_clear()
