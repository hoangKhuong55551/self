"""Kiểm tra định dạng nội dung TOEIC. Chạy: python toeic/validate.py [đường dẫn con]

Không phụ thuộc Django để người soạn nội dung chạy được ngay.
"""
import json
import re
import sys
from collections import Counter
from pathlib import Path

ROOT = Path(__file__).resolve().parent / 'content'
IMAGES = Path(__file__).resolve().parent.parent / 'static' / 'toeic' / 'p1'
POS = {'n', 'v', 'adj', 'adv', 'prep', 'conj', 'phr', 'idiom', 'pron', 'det', 'num', 'interj'}
LEVEL_SECTIONS = {'lv1', 'lv2', 'lv3'}      # bộ từ theo mức điểm: số từ mỗi chủ đề không cố định
BLOCKS = {'p': ['text'], 'formula': ['text'], 'list': ['items'], 'table': ['head', 'rows'],
          'example': ['en', 'vi'], 'tip': ['text'], 'warn': ['text']}
DOC_KINDS = {'email', 'letter', 'memo', 'notice', 'article', 'ad', 'form', 'chat', 'schedule', 'review',
             'webpage', 'invoice'}
OPTION_COUNT = {1: 4, 2: 3, 3: 4, 4: 4, 5: 4, 6: 4, 7: 4}
# Tỉ lệ câu có đáp án đúng dài hơn hẳn các phương án khác không được vượt mức này (%), nếu không người học
# chỉ cần chọn câu dài nhất. Ngẫu nhiên là khoảng 33% với 3 phương án và 25% với 4 phương án.
LONGEST_LIMIT = {2: 45, 3: 40, 4: 40, 7: 40}
LETTER_REF = re.compile(r'(?:đáp án|phương án|câu|chọn)\s*\(?[A-D]\)?(?![\w])', re.IGNORECASE)

errors = []
stats = Counter()
longest = Counter()      # Part → số câu có đáp án đúng dài nhất


def err(path, message):
    errors.append(f'{path.relative_to(ROOT)}: {message}')


def text_ok(value):
    return isinstance(value, str) and value.strip() != ''


def check_question(path, where, q, n_options, need_q):
    options = q.get('options')
    if not isinstance(options, list) or len(options) != n_options or not all(text_ok(o) for o in options):
        err(path, f'{where}: cần {n_options} phương án không rỗng')
        return
    if len(set(o.strip().lower() for o in options)) != len(options):
        err(path, f'{where}: phương án trùng nhau')
    answer = q.get('answer')
    if not isinstance(answer, int) or isinstance(answer, bool) or not 0 <= answer < n_options:
        err(path, f'{where}: answer phải là chỉ số 0..{n_options - 1}')
    if need_q and not text_ok(q.get('q')):
        err(path, f'{where}: thiếu q')
    if not text_ok(q.get('explain')):
        err(path, f'{where}: thiếu explain')
    elif LETTER_REF.search(q['explain']):
        err(path, f'{where}: explain nhắc tới chữ cái phương án')
    if isinstance(answer, int):
        stats[f'answer{answer}'] += 1


def check_vocab(path, data):
    section = path.parent.name
    if data.get('section') != section:
        err(path, f'section phải là {section}')
    for key in ('id', 'title', 'title_vi'):
        if not text_ok(data.get(key)):
            err(path, f'thiếu {key}')
    words = data.get('words') or []
    need = 12 if section == 'topics' else 20
    if section in LEVEL_SECTIONS:
        if len(words) < 5:
            err(path, f'cần ít nhất 5 từ, đang có {len(words)}')
        keys = [(w.get('w') or '').strip().lower() for w in words]
        if len(set(keys)) != len(keys):
            err(path, 'có từ lặp trong cùng chủ đề')
    elif len(words) != need:
        err(path, f'cần {need} từ, đang có {len(words)}')
    for i, w in enumerate(words):
        for key in ('w', 'ipa', 'vi', 'ex', 'ex_vi'):
            if not text_ok(w.get(key)):
                err(path, f'từ {i + 1}: thiếu {key}')
        if w.get('pos') not in POS:
            err(path, f'từ {i + 1}: pos không hợp lệ ({w.get("pos")})')
        stats[f'words:{section}'] += 1
    return [(section, (w.get('w') or '').strip().lower()) for w in words]


def check_exercise(path, i, ex):
    where = f'bài tập {i + 1}'
    kind = ex.get('type')
    if not text_ok(ex.get('explain')):
        err(path, f'{where}: thiếu explain')
    if kind == 'mcq':
        check_question(path, where, ex, 4, True)
    elif kind == 'fill':
        if not text_ok(ex.get('q')) or '___' not in ex['q']:
            err(path, f'{where}: q phải có ___')
        answers = ex.get('answers')
        if not isinstance(answers, list) or not answers or not all(text_ok(a) for a in answers):
            err(path, f'{where}: thiếu answers')
    elif kind == 'error':
        parts = ex.get('parts')
        if not isinstance(parts, list) or len(parts) != 4 or not all(text_ok(p) for p in parts):
            err(path, f'{where}: cần 4 parts')
        if not isinstance(ex.get('answer'), int) or not 0 <= ex['answer'] < 4:
            err(path, f'{where}: answer 0..3')
        if not text_ok(ex.get('fix')):
            err(path, f'{where}: thiếu fix')
    elif kind == 'order':
        words = ex.get('words')
        answers = ex.get('answers')
        if not isinstance(words, list) or len(words) < 3:
            err(path, f'{where}: thiếu words')
        elif not isinstance(answers, list) or not answers:
            err(path, f'{where}: thiếu answers')
        else:
            bag = sorted(w.lower() for w in words)
            for a in answers:
                if sorted(re.findall(r"[\w'’\-]+", a.lower())) != bag:
                    err(path, f'{where}: "{a}" không khớp bộ từ words')
    else:
        err(path, f'{where}: type không hợp lệ ({kind})')
    stats[f'exercise:{kind}'] += 1


def check_grammar(path, data):
    for key in ('id', 'group', 'title', 'summary'):
        if not text_ok(data.get(key)):
            err(path, f'thiếu {key}')
    if not isinstance(data.get('order'), int):
        err(path, 'thiếu order')
    if data.get('level') not in (1, 2, 3):
        err(path, 'level phải là 1, 2 hoặc 3')
    sections = data.get('sections') or []
    if len(sections) < 3:
        err(path, 'cần ít nhất 3 phần lý thuyết')
    for s in sections:
        if not text_ok(s.get('heading')):
            err(path, 'phần lý thuyết thiếu heading')
        for b in s.get('body') or []:
            required = BLOCKS.get(b.get('t'))
            if required is None:
                err(path, f'khối không hợp lệ: {b.get("t")}')
            elif any(not b.get(k) for k in required):
                err(path, f'khối {b["t"]} thiếu trường')
            elif b['t'] == 'table' and any(len(r) != len(b['head']) for r in b['rows']):
                err(path, f'bảng "{b["head"][0]}" có hàng lệch số cột')
    traps = data.get('traps') or []
    if len(traps) < 3:
        err(path, 'cần ít nhất 3 bẫy')
    for t in traps:
        if any(not text_ok(t.get(k)) for k in ('title', 'wrong', 'right', 'why')):
            err(path, 'bẫy thiếu trường')
    exercises = data.get('exercises') or []
    if len(exercises) < 12:
        err(path, f'cần ít nhất 12 bài tập, đang có {len(exercises)}')
    for i, ex in enumerate(exercises):
        check_exercise(path, i, ex)
    stats['lessons'] += 1


def check_mix(path, data):
    if not text_ok(data.get('id')) or not text_ok(data.get('title')):
        err(path, 'thiếu id/title')
    if data.get('level') not in (1, 2, 3):
        err(path, 'level phải là 1, 2 hoặc 3')
    exercises = data.get('exercises') or []
    if len(exercises) < 10:
        err(path, f'cần ít nhất 10 câu, đang có {len(exercises)}')
    for i, ex in enumerate(exercises):
        check_exercise(path, i, ex)
    stats['mix'] += len(exercises)


SKILL_KINDS = {'collocation', 'wordfamily', 'paraphrase'}


def check_skill(path, data):
    for key in ('id', 'title', 'summary'):
        if not text_ok(data.get(key)):
            err(path, f'thiếu {key}')
    if data.get('kind') not in SKILL_KINDS:
        err(path, f'kind phải thuộc {sorted(SKILL_KINDS)}')
    if data.get('level') not in (1, 2, 3):
        err(path, 'level phải là 1, 2 hoặc 3')
    if not isinstance(data.get('order'), int):
        err(path, 'thiếu order')
    notes = data.get('notes') or []
    if len(notes) < 8:
        err(path, f'cần ít nhất 8 ghi chú, đang có {len(notes)}')
    for i, note in enumerate(notes):
        if not text_ok(note.get('en')) or not text_ok(note.get('vi')):
            err(path, f'ghi chú {i + 1}: thiếu en/vi')
    exercises = data.get('exercises') or []
    if len(exercises) < 12:
        err(path, f'cần ít nhất 12 bài tập, đang có {len(exercises)}')
    for i, ex in enumerate(exercises):
        check_exercise(path, i, ex)
    stats[f'skill:{data.get("kind")}'] += len(exercises)


def check_set(path, data):
    part = data.get('part')
    if part not in OPTION_COUNT:
        err(path, 'part phải từ 1 đến 7')
        return
    groups = data.get('groups') or []
    if not groups:
        err(path, 'không có group')
    for gi, g in enumerate(groups):
        where = f'group {gi + 1}'
        questions = g.get('questions') or []
        for d in g.get('docs') or []:
            if d.get('kind') not in DOC_KINDS or not text_ok(d.get('text')):
                err(path, f'{where}: doc thiếu kind/text hợp lệ')
        if part == 1:
            if not text_ok(g.get('image')) or not text_ok(g.get('image_alt')):
                err(path, f'{where}: thiếu image/image_alt')
            elif not (IMAGES / g['image']).exists():
                err(path, f'{where}: không thấy ảnh {g["image"]}')
        if part in (3, 4):
            audio = g.get('audio') or []
            if not audio or any(a.get('s') not in ('M', 'W', 'M2', 'W2') or not text_ok(a.get('text')) for a in audio):
                err(path, f'{where}: audio không hợp lệ')
        if part in (6, 7) and not g.get('docs'):
            err(path, f'{where}: thiếu docs')
        expected = {1: (1, 1), 2: (1, 1), 3: (3, 3), 4: (3, 3), 5: (1, 1), 6: (4, 4), 7: (2, 5)}[part]
        if not expected[0] <= len(questions) <= expected[1]:
            err(path, f'{where}: số câu hỏi {len(questions)} không hợp lệ cho Part {part}')
        if part == 6:
            text = g['docs'][0].get('text', '') if g.get('docs') else ''
            for n in range(1, 5):
                if text.count(f'[{n}]') != 1:
                    err(path, f'{where}: văn bản cần đúng một chỗ trống [{n}]')
        if part == 5 and questions and '___' not in (questions[0].get('q') or ''):
            err(path, f'{where}: q phải có ___')
        for qi, q in enumerate(questions):
            check_question(path, f'{where} câu {qi + 1}', q, OPTION_COUNT[part], part not in (1, 6))
            stats[f'questions:part{part}'] += 1
            if part in LONGEST_LIMIT:
                sizes = [len(o) for o in q.get('options') or [] if isinstance(o, str)]
                answer = q.get('answer')
                if isinstance(answer, int) and 0 <= answer < len(sizes):
                    longest[part] += all(sizes[answer] > size for i, size in enumerate(sizes) if i != answer)


def check_dictation(path, data):
    items = data.get('items') or []
    if not items:
        err(path, 'không có câu nào')
    for i, item in enumerate(items):
        if not text_ok(item.get('text')) or not text_ok(item.get('vi')):
            err(path, f'câu {i + 1}: thiếu text/vi')
        stats['dictation'] += 1


def main(only=''):
    seen = Counter()
    longest.clear()
    for path in sorted(ROOT.rglob('*.json')):
        rel = path.relative_to(ROOT).as_posix()
        if only and not rel.startswith(only):
            continue
        try:
            data = json.loads(path.read_text(encoding='utf-8'))
        except (ValueError, UnicodeDecodeError) as exc:
            err(path, f'không đọc được JSON: {exc}')
            continue
        top = rel.split('/')[0]
        if top == 'vocab':
            for key in check_vocab(path, data):
                seen[key] += 1
        elif top == 'grammar':
            check_grammar(path, data)
        elif top == 'grammar_mix':
            check_mix(path, data)
        elif top in ('reading', 'listening'):
            check_set(path, data)
        elif top == 'tests' and path.name != 'meta.json':
            check_set(path, data)
        elif top == 'dictation':
            check_dictation(path, data)
        elif top == 'skills':
            check_skill(path, data)
    for (section, word), count in seen.items():
        if count > 1 and section != 'topics' and section not in LEVEL_SECTIONS:   # mục theo sách/mức điểm: một từ có thể thuộc hai bài
            errors.append(f'vocab/{section}: từ "{word}" lặp {count} lần')
    for part, limit in LONGEST_LIMIT.items():
        total = stats[f'questions:part{part}']
        if not only and total and longest[part] * 100 > limit * total:
            errors.append(f'Part {part}: {longest[part]}/{total} câu có đáp án đúng dài nhất (tối đa {limit}%). '
                          'Hãy viết dài thêm phương án sai ở một số câu')
    for key in sorted(stats):
        print(f'{key}: {stats[key]}')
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
