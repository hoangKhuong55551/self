"""Âm thanh phần nghe: chia lời thoại thành từng câu, gán giọng đọc theo nhiều accent, và tên file MP3.

Mỗi câu là một file MP3 trong static/toeic/audio, tên file là mã băm của (giọng, câu) nên sửa nội dung thì
file cũ tự hết hiệu lực. Sinh file bằng `python manage.py toeic_audio`. Câu nào chưa có file thì trình duyệt
đọc bằng giọng máy có sẵn. Module này không phụ thuộc Django.
"""
import hashlib
import random
import re
import zlib
from functools import lru_cache
from pathlib import Path

AUDIO_DIR = Path(__file__).resolve().parent.parent / 'static' / 'toeic' / 'audio'

# Bốn accent của bài thi TOEIC: Mỹ, Anh, Úc, Canada
VOICES = {
    'us': {'M': ['en-US-GuyNeural', 'en-US-ChristopherNeural'], 'W': ['en-US-JennyNeural', 'en-US-AriaNeural']},
    'gb': {'M': ['en-GB-RyanNeural', 'en-GB-ThomasNeural'], 'W': ['en-GB-SoniaNeural', 'en-GB-LibbyNeural']},
    'au': {'M': ['en-AU-WilliamMultilingualNeural'], 'W': ['en-AU-NatashaNeural']},
    'ca': {'M': ['en-CA-LiamNeural'], 'W': ['en-CA-ClaraNeural']},
}
ACCENT_LABELS = {'us': 'Mỹ', 'gb': 'Anh', 'au': 'Úc', 'ca': 'Canada'}
_ACCENTS = ('us', 'us', 'us', 'gb', 'gb', 'gb', 'au', 'au', 'ca', 'ca')
LETTERS = 'ABCD'

_ABBREVIATIONS = {'mr', 'mrs', 'ms', 'dr', 'st', 'no', 'inc', 'ltd', 'co', 'corp', 'vs', 'etc', 'jr', 'sr', 'prof',
                  'dept', 'ave', 'blvd', 'rd', 'ext', 'approx', 'a.m', 'p.m', 'e.g', 'i.e'}
_BREAK = re.compile(r'([.!?]+["\')\]]*)\s+(?=["\'(\[]?[A-Z0-9])')


def split_sentences(text):
    """Tách một lượt lời thành từng câu, không cắt sau các từ viết tắt (Mr., p.m., Inc.)."""
    text = re.sub(r'\s+', ' ', str(text or '')).strip()
    if not text:
        return []
    sentences, start = [], 0
    for match in _BREAK.finditer(text):
        head = text[start:match.end(1)]
        last = re.sub(r'[.!?"\')\]]+$', '', head.split(' ')[-1]).lower()
        if last in _ABBREVIATIONS or (len(last) == 1 and last.isalpha() and match.group(1).startswith('.')):
            continue
        sentences.append(head.strip())
        start = match.end()
    tail = text[start:].strip()
    if tail:
        sentences.append(tail)
    return sentences


def cast(key):
    """Bộ giọng cho một nhóm câu hỏi: {'M', 'W', 'M2', 'W2'} → tên giọng. Cố định theo mã nhóm."""
    rng = random.Random(zlib.crc32(str(key).encode()))
    voices = {}
    for gender in ('M', 'W'):
        first = rng.choice(_ACCENTS)
        second = rng.choice([a for a in _ACCENTS if a != first])
        voices[gender] = rng.choice(VOICES[first][gender])
        voices[gender + '2'] = rng.choice(VOICES[second][gender])
    voices['lead'] = rng.choice(('M', 'W'))
    return voices


def accent_of(voice):
    return ACCENT_LABELS.get(voice[3:5].lower(), '')


def clip_name(voice, text):
    return hashlib.sha1(f'{voice}|{text}'.encode('utf-8')).hexdigest()[:16] + '.mp3'


@lru_cache(maxsize=None)
def available():
    """Tên các file MP3 đang có."""
    return frozenset(p.name for p in AUDIO_DIR.glob('*.mp3')) if AUDIO_DIR.is_dir() else frozenset()


def _clip(speaker, voice, text, gap):
    name = clip_name(voice, text)
    return {'s': speaker, 'text': text, 'gap': gap, 'voice': voice, 'file': name,
            'src': name if name in available() else ''}


def _spoken(speaker, voice, text, gap):
    """Một lượt lời → các câu; câu cuối nghỉ `gap` mili giây, các câu giữa nghỉ ngắn."""
    sentences = split_sentences(text)
    return [_clip(speaker, voice, s, gap if i == len(sentences) - 1 else 120) for i, s in enumerate(sentences)]


def group_lines(group):
    """Mọi câu được đọc lên của một group phần nghe, theo thứ tự phát."""
    part, voices = group.get('part'), cast(group.get('ref') or group.get('first'))
    lead = voices['lead']
    other = 'W' if lead == 'M' else 'M'
    lines = []
    if part == 1:
        for i, option in enumerate(group['questions'][0]['options']):
            lines.append(_clip(lead, voices[lead], f'{LETTERS[i]}.', 250))
            lines += _spoken(lead, voices[lead], option, 900)
    elif part == 2:
        question = group['questions'][0]
        lines += _spoken(lead, voices[lead], question.get('q', ''), 900)
        for i, option in enumerate(question['options']):
            lines.append(_clip(other, voices[other], f'{LETTERS[i]}.', 250))
            lines += _spoken(other, voices[other], option, 800)
    else:
        for line in group.get('audio') or []:
            speaker = line.get('s', 'M')
            lines += _spoken(speaker, voices.get(speaker, voices['M']), line['text'], line.get('gap') or 450)
    return lines


def client_lines(group):
    """Bản gửi xuống trình duyệt: không kèm tên giọng."""
    return [{'s': c['s'], 'text': c['text'], 'gap': c['gap'], 'src': c['src']} for c in group_lines(group)]


def dictation_clip(text, index=0):
    """Câu chép chính tả của các cấp có sẵn: đọc nguyên câu bằng một giọng, luân phiên nam/nữ."""
    voices = cast('dictation:' + text)
    speaker = 'M' if index % 2 else 'W'
    return _clip(speaker, voices[speaker], re.sub(r'\s+', ' ', text).strip(), 0)


# ── Tiếng Anh chuyên ngành (english/content): thuật ngữ, câu ví dụ, bài đọc ──
# Thuật ngữ đọc bằng giọng nữ, câu ví dụ bằng giọng nam (khớp với nút "Nghe" và "Nghe câu ví dụ" ở thẻ từ).
TERM_VOICE = 'en-US-JennyNeural'
EXAMPLE_VOICE = 'en-US-GuyNeural'


def term_clips(word):
    """File của một thuật ngữ và câu ví dụ của nó: (clip từ, clip câu ví dụ hoặc None)."""
    term = _clip('W', TERM_VOICE, re.sub(r'\s+', ' ', word['w']).strip(), 0)
    example = word.get('ex', '').strip()
    return term, (_clip('M', EXAMPLE_VOICE, re.sub(r'\s+', ' ', example), 0) if example else None)


def passage_lines(key, paragraphs):
    """Bài đọc: từng câu, một giọng đọc cố định theo `key`; nghỉ dài hơn giữa các đoạn."""
    voice = cast('passage:' + key)['W']
    lines = []
    for paragraph in paragraphs:
        lines += _spoken('W', voice, paragraph, 700)
    return lines
