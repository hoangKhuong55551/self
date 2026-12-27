"""Nạp nội dung tiếng Anh chuyên ngành từ english/content (đọc một lần rồi giữ trong bộ nhớ)."""
import json
from functools import lru_cache
from pathlib import Path

from toeic import audio
from toeic.content import make_cloze, slugify

ROOT = Path(__file__).resolve().parent / 'content'


def _read(path):
    return json.loads(path.read_text(encoding='utf-8'))


@lru_cache(maxsize=None)
def courses():
    """Các chuyên ngành, mỗi ngành kèm danh sách bài đã xếp theo thứ tự."""
    result = []
    for folder in (p for p in ROOT.iterdir() if (p / 'course.json').exists()):
        course = _read(folder / 'course.json')
        units = sorted((_read(p) for p in (folder / 'units').glob('*.json')), key=lambda u: u['order'])
        for unit in units:
            unit['course'] = course['id']
            for word in unit['words']:
                word['id'] = f"{unit['id']}:{slugify(word['w'])}"[:120]
                word['unit_id'] = unit['id']
                word['cloze'] = make_cloze(word['w'], word['ex'])
                # Tên file MP3 thu sẵn (rỗng = chưa sinh, trình duyệt tự đọc bằng giọng máy)
                term, example = audio.term_clips(word)
                word['clip'], word['ex_clip'] = term['src'], example['src'] if example else ''
            unit['reading']['paragraphs'] = [p.strip() for p in unit['reading']['text'].split('\n\n') if p.strip()]
            unit['reading']['lines'] = [{'s': c['s'], 'text': c['text'], 'gap': c['gap'], 'src': c['src']}
                                        for c in audio.passage_lines(unit['id'], unit['reading']['paragraphs'])]
            unit['reading']['size'] = len(unit['reading']['text'].split())
        course['units'] = tuple(units)
        course['word_count'] = sum(len(u['words']) for u in units)
        result.append(course)
    return tuple(sorted(result, key=lambda c: c['order']))


def course(course_id):
    return next((c for c in courses() if c['id'] == course_id), None)


@lru_cache(maxsize=None)
def _unit_index():
    return {u['id']: u for c in courses() for u in c['units']}


def unit(unit_id):
    return _unit_index().get(unit_id)


@lru_cache(maxsize=None)
def word_index():
    return {w['id']: w for u in _unit_index().values() for w in u['words']}


def clear_cache():
    for fn in (courses, _unit_index, word_index):
        fn.cache_clear()
