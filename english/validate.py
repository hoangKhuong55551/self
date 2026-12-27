"""Kiểm tra định dạng nội dung tiếng Anh chuyên ngành. Chạy: python english/validate.py [mã ngành]

Không phụ thuộc Django để người soạn nội dung chạy được ngay.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from toeic.content import make_cloze  # noqa: E402  (module thuần Python, không cần Django)

ROOT = Path(__file__).resolve().parent / 'content'
POS = {'n', 'v', 'adj', 'adv', 'prep', 'conj', 'phr', 'idiom'}
BLOCKS = {'p': ['text'], 'formula': ['text'], 'list': ['items'], 'table': ['head', 'rows'],
          'example': ['en', 'vi'], 'tip': ['text'], 'warn': ['text']}
UNIT_KINDS = {'unit', 'interview'}
WORDS = (16, 20)                 # số từ mỗi bài
EXERCISES = 10                   # số bài tập tối thiểu của phần trọng tâm ngôn ngữ
READING_WORDS = (200, 360)       # độ dài bài đọc (số từ)
READING_QUESTIONS = 5
LETTER_REF = re.compile(r'(?:đáp án|phương án|câu|chọn)\s*\(?[A-D]\)?(?![\w])', re.IGNORECASE)

errors = []
warnings = []
stats = Counter()


def err(path, message):
    errors.append(f'{path.relative_to(ROOT).as_posix()}: {message}')


def text_ok(value):
    return isinstance(value, str) and value.strip() != ''


def check_mcq(path, where, q, answers):
    options = q.get('options')
    if not isinstance(options, list) or len(options) != 4 or not all(text_ok(o) for o in options):
        err(path, f'{where}: cần 4 phương án không rỗng')
        return
    if len({o.strip().lower() for o in options}) != 4:
        err(path, f'{where}: phương án trùng nhau')
    answer = q.get('answer')
    if not isinstance(answer, int) or isinstance(answer, bool) or not 0 <= answer < 4:
        err(path, f'{where}: answer phải là chỉ số 0..3')
    else:
        answers.append(answer)
    if not text_ok(q.get('q')):
        err(path, f'{where}: thiếu q')


def check_exercise(path, where, ex, answers):
    kind = ex.get('type')
    if not text_ok(ex.get('explain')):
        err(path, f'{where}: thiếu explain')
    elif LETTER_REF.search(ex['explain']):
        err(path, f'{where}: explain nhắc tới chữ cái phương án')
    if kind == 'mcq':
        check_mcq(path, where, ex, answers)
    elif kind == 'fill':
        if not text_ok(ex.get('q')) or '___' not in ex['q']:
            err(path, f'{where}: q phải có ___')
        given = ex.get('answers')
        if not isinstance(given, list) or not given or not all(text_ok(a) for a in given):
            err(path, f'{where}: thiếu answers')
    elif kind == 'error':
        parts = ex.get('parts')
        if not isinstance(parts, list) or len(parts) != 4 or not all(text_ok(p) for p in parts):
            err(path, f'{where}: cần 4 parts')
        if not isinstance(ex.get('answer'), int) or isinstance(ex.get('answer'), bool) or not 0 <= ex['answer'] < 4:
            err(path, f'{where}: answer 0..3')
        if not text_ok(ex.get('fix')):
            err(path, f'{where}: thiếu fix')
    elif kind == 'order':
        words, given = ex.get('words'), ex.get('answers')
        if not isinstance(words, list) or len(words) < 3:
            err(path, f'{where}: thiếu words')
        elif not isinstance(given, list) or not given:
            err(path, f'{where}: thiếu answers')
        else:
            bag = sorted(w.lower() for w in words)
            for a in given:
                if sorted(re.findall(r"[\w'’\-]+", a.lower())) != bag:
                    err(path, f'{where}: "{a}" không khớp bộ từ words')
    else:
        err(path, f'{where}: type không hợp lệ ({kind})')
    stats[f'exercise:{kind}'] += 1


def check_blocks(path, where, body):
    if not isinstance(body, list) or not body:
        err(path, f'{where}: thiếu body')
        return
    for b in body:
        required = BLOCKS.get(b.get('t')) if isinstance(b, dict) else None
        if required is None:
            err(path, f'{where}: khối không hợp lệ ({b.get("t") if isinstance(b, dict) else b})')
        elif any(not b.get(k) for k in required):
            err(path, f'{where}: khối {b["t"]} thiếu trường')
        elif b['t'] == 'table' and any(len(r) != len(b['head']) for r in b['rows']):
            err(path, f'{where}: bảng có hàng lệch số cột')


def check_unit(path, course, data):
    """Trả về danh sách từ (viết thường) của bài."""
    for key in ('id', 'title', 'title_vi', 'summary'):
        if not text_ok(data.get(key)):
            err(path, f'thiếu {key}')
    order = data.get('order')
    if not isinstance(order, int) or data.get('id') != f'{course}-{order:02d}':
        err(path, f'id phải có dạng {course}-NN khớp với order')
    elif not path.name.startswith(f'{order:02d}-'):
        err(path, f'tên file phải bắt đầu bằng {order:02d}-')
    if data.get('kind') not in UNIT_KINDS:
        err(path, f'kind phải thuộc {sorted(UNIT_KINDS)}')

    words = data.get('words') or []
    if not WORDS[0] <= len(words) <= WORDS[1]:
        err(path, f'cần {WORDS[0]}–{WORDS[1]} từ, đang có {len(words)}')
    keys = [(w.get('w') or '').strip().lower() for w in words]
    for word, count in Counter(keys).items():
        if count > 1:
            err(path, f'từ "{word}" lặp trong bài')
    for i, w in enumerate(words):
        where = f'từ {i + 1} ({w.get("w")})'
        for key in ('w', 'ipa', 'vi', 'ex', 'ex_vi'):
            if not text_ok(w.get(key)):
                err(path, f'{where}: thiếu {key}')
        if w.get('pos') not in POS:
            err(path, f'{where}: pos không hợp lệ ({w.get("pos")})')
        if text_ok(w.get('ipa')) and not re.fullmatch(r'/[^/]+/', w['ipa'].strip()):
            err(path, f'{where}: ipa phải nằm giữa hai dấu /')
        if text_ok(w.get('w')) and text_ok(w.get('ex')) and make_cloze(w['w'], w['ex']) is None:
            err(path, f'{where}: câu ví dụ không chứa từ này (cần để tạo bài điền chỗ trống)')
        stats['words'] += 1

    answers = []
    focus = data.get('focus') or {}
    for key in ('title', 'summary'):
        if not text_ok(focus.get(key)):
            err(path, f'focus: thiếu {key}')
    sections = focus.get('sections') or []
    if len(sections) < 2:
        err(path, 'focus: cần ít nhất 2 phần lý thuyết')
    for s in sections:
        if not text_ok(s.get('heading')):
            err(path, 'focus: phần lý thuyết thiếu heading')
        check_blocks(path, f'focus "{s.get("heading")}"', s.get('body'))
    exercises = focus.get('exercises') or []
    if len(exercises) < EXERCISES:
        err(path, f'focus: cần ít nhất {EXERCISES} bài tập, đang có {len(exercises)}')
    if len({e.get('type') for e in exercises}) < 3:
        err(path, 'focus: cần ít nhất 3 dạng bài tập khác nhau')
    for i, ex in enumerate(exercises):
        check_exercise(path, f'focus bài tập {i + 1}', ex, answers)

    reading = data.get('reading') or {}
    if not text_ok(reading.get('title')):
        err(path, 'reading: thiếu title')
    size = len((reading.get('text') or '').split())
    if not READING_WORDS[0] <= size <= READING_WORDS[1]:
        err(path, f'reading: bài đọc cần {READING_WORDS[0]}–{READING_WORDS[1]} từ, đang có {size}')
    questions = reading.get('questions') or []
    if len(questions) != READING_QUESTIONS:
        err(path, f'reading: cần {READING_QUESTIONS} câu hỏi, đang có {len(questions)}')
    for i, q in enumerate(questions):
        if q.get('type') != 'mcq':
            err(path, f'reading câu {i + 1}: type phải là mcq')
        else:
            check_exercise(path, f'reading câu {i + 1}', q, answers)
    if answers and max(Counter(answers).values()) > max(3, len(answers) // 2):
        err(path, 'đáp án trắc nghiệm dồn vào một vị trí: hãy xáo thứ tự phương án')
    stats['units'] += 1
    return keys


def check_course(folder):
    course = folder.name
    meta_path = folder / 'course.json'
    try:
        meta = json.loads(meta_path.read_text(encoding='utf-8'))
    except (OSError, ValueError, UnicodeDecodeError) as exc:
        err(meta_path, f'không đọc được course.json: {exc}')
        return
    if meta.get('id') != course:
        err(meta_path, f'id phải là {course}')
    for key in ('title', 'title_vi', 'short', 'icon', 'intro'):
        if not text_ok(meta.get(key)):
            err(meta_path, f'thiếu {key}')
    if not isinstance(meta.get('order'), int):
        err(meta_path, 'thiếu order (thứ tự ngành trong danh sách)')
    seen, orders = Counter(), []
    for path in sorted((folder / 'units').glob('*.json')):
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (ValueError, UnicodeDecodeError) as exc:
            err(path, f'không đọc được JSON: {exc}')
            continue
        orders.append(data.get('order'))
        seen.update(check_unit(path, course, data))
    if len(orders) != len(set(orders)):
        err(meta_path, 'có hai bài trùng order')
    for word in sorted(word for word, count in seen.items() if count > 1):
        err(meta_path, f'từ "{word}" xuất hiện ở nhiều bài: mỗi thuật ngữ chỉ thuộc một bài')
    stats['courses'] += 1


def main(only=''):
    for folder in sorted(p for p in ROOT.iterdir() if p.is_dir()):
        if not only or folder.name == only:
            check_course(folder)
    for key in sorted(stats):
        print(f'{key}: {stats[key]}')
    for w in warnings:
        print('Lưu ý:', w)
    if errors:
        print(f'\n{len(errors)} lỗi:')
        for e in errors:
            print(' -', e)
        return 1
    print('\nOK')
    return 0


if __name__ == '__main__':
    sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main(sys.argv[1] if len(sys.argv) > 1 else ''))
