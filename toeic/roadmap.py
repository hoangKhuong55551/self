"""Lộ trình học tới ngày thi: xếp từ vựng, ngữ pháp, nghe, đọc, bài chuyên sâu và đề thi vào từng tuần.

Cách xếp theo kinh nghiệm luyện TOEIC Listening & Reading:

1. Nền tảng trước, đề sau. Ngữ pháp cơ bản, từ vựng công sở và hai phần nghe ngắn (Part 1, 2) đi trước; Part 5 học
   song song với ngữ pháp vì nó kiểm tra đúng những gì vừa học.
2. Part 3, 4 và 7 chỉ luyện nặng khi đã có vốn từ, vì ba phần này mất điểm chủ yếu do không kịp hiểu chứ không phải do mẹo.
3. Đề đủ giờ là để đo và tập sức bền, không phải để học: một đề mốc ngay tuần đầu, thưa ở giữa, dày dần về cuối.
4. Hai tuần cuối không học thêm kiến thức mới: chỉ làm đề, sửa câu sai, ôn từ đã học.
5. Ngày nào cũng có từ vựng, một bài nghe và một bài đọc; học đều mỗi ngày hiệu quả hơn dồn vào cuối tuần.

Lộ trình luôn tính lại từ những gì chưa làm, nên nghỉ vài ngày thì phần còn lại tự dồn sang các tuần sau.
"""
import math
from datetime import timedelta

from django.urls import reverse
from django.utils import timezone

from . import content
from .models import LessonProgress, PracticeAttempt, WordProgress

DEFAULT_WEEKS = 12          # chưa đặt ngày thi: lập lộ trình mẫu 12 tuần
MAX_WEEKS = 60
MAX_NEW_WORDS = 60          # từ mới tối đa mỗi ngày
HOURS_PER_100_POINTS = 175  # ước lượng thường dùng: tăng 100 điểm cần khoảng 150–200 giờ học nghiêm túc
CAPS = {'grammar': 5, 'listening': 7, 'reading': 7, 'skill': 3}
MINUTES = {'grammar': 25, 'listening': 20, 'reading': 20, 'dictation': 10, 'skill': 15, 'test': 120, 'reading-test': 75}

STAGES = {
    'foundation': {
        'name': 'Chặng 1 · Nền tảng', 'tone': 'success',
        'goal': 'Lấp lỗ hổng ngữ pháp, dựng vốn từ công sở, làm quen tai với Part 1–2 và lấy điểm chắc ở Part 5.',
        'advice': [
            'Ngữ pháp: mỗi bài học lý thuyết xong làm bài tập ngay, sai câu nào đọc lại đúng mục đó.',
            'Part 2: chỉ cần bắt được từ để hỏi ở đầu câu (who, when, where, why, how) là loại được hai đáp án.',
            'Part 5: giữ nhịp 20 giây mỗi câu. Nhìn bốn đáp án trước: nếu cùng gốc từ thì đây là câu từ loại, chỉ cần đọc quanh chỗ trống.',
            'Chép chính tả 10 phút mỗi ngày là cách nhanh nhất để tai bắt được nối âm.',
        ]},
    'skills': {
        'name': 'Chặng 2 · Kỹ năng từng Part', 'tone': 'primary',
        'goal': 'Luyện Part 3, 4 và 7, là ba phần chiếm 123 trên 200 câu, đồng thời học collocation và họ từ.',
        'advice': [
            'Part 3–4: đọc trước ba câu hỏi trong lúc băng đọc hướng dẫn; đáp án đi theo đúng thứ tự thông tin trong bài nghe.',
            'Nghe sai đoạn nào thì bấm "Nói đuổi từng câu" hoặc "Chép chính tả đoạn này" ngay sau khi xem đáp án.',
            'Part 7: đọc câu hỏi trước rồi mới đọc bài. Đáp án đúng gần như luôn diễn đạt lại ý của bài chứ không lặp nguyên văn.',
            'Hai tuần một lần làm một đề đủ giờ để xem phần nào đang kéo điểm xuống.',
        ]},
    'tests': {
        'name': 'Chặng 3 · Luyện đề', 'tone': 'warning',
        'goal': 'Tập sức bền 2 giờ và nhịp làm bài; các bộ còn lại là câu suy luận, bài đôi và bài ba.',
        'advice': [
            'Mỗi tuần một đề đủ 200 câu ở chế độ thi thật, làm một mạch, không dừng giữa chừng.',
            'Reading: Part 5 trong 10 phút, Part 6 trong 8 phút, để lại 55 phút cho Part 7. Câu nào quá 90 giây thì chọn tạm rồi đi tiếp.',
            'Sau mỗi đề dành thời gian xem lại ít nhất bằng một nửa thời gian làm: mỗi câu sai phải nói được vì sao sai.',
            'Làm thêm đề ETS chính thức nếu có, rồi nhập điểm ở trang Điểm yếu để hiệu chỉnh điểm ước tính.',
        ]},
    'sprint': {
        'name': 'Chặng 4 · Nước rút', 'tone': 'danger',
        'goal': 'Không học kiến thức mới. Làm đề, dọn sổ câu sai, ôn từ đã học.',
        'advice': [
            'Mỗi tuần hai đề đủ giờ, làm vào đúng khung giờ bạn sẽ thi.',
            'Mỗi ngày làm lại hết câu sai đến hạn trong sổ câu sai.',
            'Ngừng học từ mới: chỉ ôn từ đến hạn và từ dễ quên.',
        ]},
    'final': {
        'name': 'Tuần thi', 'tone': 'info',
        'goal': 'Giữ phong độ và giữ sức.',
        'advice': [
            'Đề cuối cùng làm chậm nhất ba ngày trước ngày thi; sau đó chỉ xem lại sổ câu sai và ôn từ.',
            'Hai ngày cuối học nhẹ, ngủ đủ. Chuẩn bị giấy tờ, bút chì 2B, tẩy và xem trước đường tới điểm thi.',
        ]},
}


def vocab_levels(target):
    """Các chặng từ vựng cần học theo thứ tự. Mục tiêu trên 600 vẫn phải nắm chặng 300–600 trước."""
    if target <= 300:
        return ['lv1']
    if target <= 600:
        return ['lv1', 'lv2']
    return ['lv2', 'lv3']


def _set_number(set_id):
    return int(set_id.rsplit('-', 1)[-1])


def _stage_of_set(practice):
    """Bộ luyện thuộc chặng nào. Bộ số 6 trở lên của Part 2–4 và số 7 trở lên của Part 7 là bộ khó."""
    part, number = practice['part'], _set_number(practice['id'])
    if part == 1:
        return 'foundation'
    if part == 2:
        return 'foundation' if number <= 5 else 'tests'
    if part in (3, 4):
        return 'skills' if number <= 5 else 'tests'
    if part == 5:
        return 'foundation'
    if part == 6:
        return 'foundation' if number <= 3 else 'skills'
    return 'skills' if number <= 6 else 'tests'


def _spread(items, slots, cap):
    """Chia đều items vào các tuần, mỗi tuần tối đa cap. Trả về (danh sách theo tuần, phần không xếp kịp)."""
    out = [[] for _ in range(slots)]
    if not slots:
        return out, list(items)
    count = len(items)
    if count <= slots:
        for k, item in enumerate(items):
            out[k * slots // count].append(item)
        return out, []
    base, extra, at = count // slots, count % slots, 0
    for slot in range(slots):
        size = min(cap, base + (1 if slot < extra else 0))
        out[slot] = list(items[at:at + size])
        at += size
    return out, list(items[at:])


def _split_weeks(count, target):
    """Số tuần của ba chặng đầu (nền tảng, kỹ năng, luyện đề) trong `count` tuần trước nước rút."""
    if count <= 0:
        return 0, 0, 0
    if count == 1:
        return 0, 0, 1
    if count == 2:
        return 0, 1, 1
    share = (0.5, 0.33) if target <= 450 else (0.4, 0.35)
    foundation = max(1, round(count * share[0]))
    skills = max(1, round(count * share[1]))
    while foundation + skills > count - 1:
        if foundation >= skills and foundation > 1:
            foundation -= 1
        else:
            skills -= 1
    return foundation, skills, count - foundation - skills


def build(user, profile, today=None):
    today = today or timezone.localdate()
    exam = profile.exam_date
    assumed = exam is None or exam < today
    monday = today - timedelta(days=today.weekday())
    end = monday + timedelta(days=DEFAULT_WEEKS * 7 - 1) if assumed else exam

    weeks, start = [], monday
    while start <= end and len(weeks) < MAX_WEEKS:
        weeks.append({'index': len(weeks), 'number': len(weeks) + 1, 'start': start, 'end': min(start + timedelta(days=6), end),
                      'is_current': not weeks, 'items': {k: [] for k in ('grammar', 'listening', 'reading', 'skill', 'test')}})
        start += timedelta(days=7)
    total = len(weeks)
    final = 0 if assumed else 1
    sprint = 0 if assumed else min(2, max(0, total - final - 1))
    before = total - final - sprint
    foundation, skills, tests = _split_weeks(before, profile.target_score)
    keys = ['foundation'] * foundation + ['skills'] * skills + ['tests'] * tests + ['sprint'] * sprint + ['final'] * final
    for week, key in zip(weeks, keys):
        week['stage'] = key
        week['stage_meta'] = STAGES[key]
    stage_weeks = {key: [w for w in weeks if w['stage'] == key] for key in STAGES}

    # ── những gì đã làm ──
    first_done = {}
    for ref, kind, created in PracticeAttempt.objects.filter(user=user).exclude(kind__in=['vocab', 'grammar', 'drill']) \
            .order_by('created_at').values_list('ref', 'kind', 'created_at'):
        first_done.setdefault((kind if kind in ('test', 'skill', 'dictation') else 'set', ref), timezone.localtime(created).date())
    lessons_done = {p.lesson_id: timezone.localtime(p.completed_at).date()
                    for p in LessonProgress.objects.filter(user=user, completed_at__isnull=False)}

    def item(track, key, title, sub, url, done_on, minutes):
        return {'track': track, 'key': key, 'title': title, 'sub': sub, 'url': url, 'minutes': minutes,
                'done': done_on is not None, 'this_week': done_on is not None and done_on >= monday}

    pools = {key: {'grammar': [], 'listening': [], 'reading': [], 'skill': []} for key in ('foundation', 'skills', 'tests')}
    for lesson in content.grammar_lessons():
        pools['foundation' if lesson['level'] <= 2 else 'skills']['grammar'].append(item(
            'grammar', lesson['id'], f'Ngữ pháp · {lesson["title"]}', lesson['group'],
            reverse('toeic:grammar_lesson', args=[lesson['id']]), lessons_done.get(lesson['id']), MINUTES['grammar']))
    for practice in sorted(content.practice_sets(), key=lambda s: (_set_number(s['id']), s['part'])):
        track = practice['area']
        pools[_stage_of_set(practice)][track].append(item(
            track, practice['id'], f'Part {practice["part"]} · {practice["title"]}', f'{practice["count"]} câu',
            reverse('toeic:practice', args=[practice['id']]), first_done.get(('set', practice['id'])), MINUTES[track]))
    for lesson in content.dictations():
        pools['foundation' if lesson['level'] <= 3 else 'skills']['listening'].append(item(
            'listening', lesson['id'], f'Chép chính tả · cấp {lesson["level"]} · {lesson["title"]}', f'{len(lesson["items"])} câu',
            reverse('toeic:dictation', args=[lesson['id']]), first_done.get(('dictation', lesson['id'])), MINUTES['dictation']))
    for skill in content.skills():
        pools['tests' if skill['kind'] == 'paraphrase' else 'skills']['skill'].append(item(
            'skill', skill['id'], f'{content.SKILL_KINDS[skill["kind"]]["vi"]} · {skill["title"]}', f'{len(skill["exercises"])} câu',
            reverse('toeic:skill', args=[skill['id']]), first_done.get(('skill', skill['id'])), MINUTES['skill']))

    # ── xếp vào tuần: việc đã xong trong tuần này nằm ở tuần hiện tại, việc chưa làm chia đều cho các tuần của chặng ──
    unscheduled = []
    for track in ('grammar', 'listening', 'reading', 'skill'):
        carry = []
        for key in ('foundation', 'skills', 'tests'):
            entries = pools[key][track]
            weeks[0]['items'][track] += [e for e in entries if e['this_week']]
            todo = carry + [e for e in entries if not e['done']]
            slots = stage_weeks[key]
            placed, carry = _spread(todo, len(slots), CAPS[track])
            for week, chunk in zip(slots, placed):
                week['items'][track] += chunk
        unscheduled += carry

    # ── đề thi ──
    attempts = list(PracticeAttempt.objects.filter(user=user, kind='test', created_at__date__gte=monday).values_list('ref', flat=True))
    taken = {'fixed': [r for r in attempts if not content.MIXED_TEST.match(r)],
             'mix': sum(1 for r in attempts if r.startswith('mix-')), 'mixr': sum(1 for r in attempts if r.startswith('mixr-'))}
    fixed_todo = [t for t in content.tests() if ('test', t['id']) not in first_done]
    ever_tested = any(kind == 'test' for kind, _ in first_done)

    def test_item(kind, exam_=None, note=''):
        if kind == 'fixed':
            return {'track': 'test', 'key': exam_['id'], 'title': exam_['title'], 'sub': note or 'Đủ 200 câu, chế độ thi thật',
                    'url': reverse('toeic:test_take', args=[exam_['id']]), 'minutes': MINUTES['test'], 'done': False, 'this_week': False}
        if kind == 'reading':
            return {'track': 'test', 'key': 'mixr', 'title': 'Reading 75 phút', 'sub': note or '100 câu Part 5–7, tự nộp khi hết giờ',
                    'url': reverse('toeic:test_mix') + '?section=reading', 'minutes': MINUTES['reading-test'], 'done': False, 'this_week': False}
        return {'track': 'test', 'key': 'mix', 'title': 'Đề ghép ngẫu nhiên', 'sub': note or 'Đủ 200 câu, chế độ thi thật',
                'url': reverse('toeic:test_mix'), 'minutes': MINUTES['test'], 'done': False, 'this_week': False}

    def next_full(note=''):
        return test_item('fixed', fixed_todo.pop(0), note) if fixed_todo else test_item('mix', note=note)

    for week in weeks:
        plan, stage = week['items']['test'], week['stage']
        position = stage_weeks[stage].index(week)
        if week['index'] == 0 and not ever_tested and stage != 'final':
            plan.append(next_full('Đề mốc: làm ngay tuần đầu để biết mình đang ở đâu'))
        elif stage == 'skills' and position % 2 == 1:
            plan.append(test_item('mix'))
        elif stage == 'tests':
            plan.append(next_full() if position == 0 else test_item('mix'))
            plan.append(test_item('reading'))
        elif stage == 'sprint':
            plan += [next_full(), test_item('mix')]
        elif stage == 'final' and (end - max(week['start'], today)).days >= 4:
            plan.append(test_item('mix', note='Đề cuối: làm chậm nhất 3 ngày trước ngày thi'))
    # đề đã làm trong tuần này: đánh dấu xong theo loại, làm dư thì ghi thêm
    current = weeks[0]['items']['test']
    for ref in taken['fixed']:
        exam_ = content.test(ref)
        match = next((t for t in current if t['key'] == ref and not t['done']), None) or \
            next((t for t in current if t['key'] == 'mix' and not t['done']), None)
        if match is None and exam_:
            match = test_item('fixed', exam_)
            current.append(match)
        if match:
            match.update(done=True, this_week=True)
    for key in ('mix', 'mixr'):
        for _ in range(taken[key]):
            match = next((t for t in current if not t['done'] and (t['key'] == key or (key == 'mix' and t['key'].startswith('test-')))), None)
            if match is None:
                match = test_item('reading' if key == 'mixr' else 'mix')
                current.append(match)
            match.update(done=True, this_week=True)

    # ── từ vựng ──
    learned = {wid: timezone.localtime(at).date() for wid, at in WordProgress.objects.filter(user=user).values_list('word_id', 'learned_at')}
    levels = vocab_levels(profile.target_score)
    queue = [(t, [w for w in t['words'] if w['id'] not in learned]) for level in levels for t in content.section_topics(level)]
    queue = [(t, words) for t, words in queue if words]
    remaining = sum(len(words) for _, words in queue)
    learn_weeks = [w for w in weeks if w['stage'] in ('foundation', 'skills', 'tests')]
    learn_days = sum((w['end'] - max(w['start'], today)).days + 1 for w in learn_weeks)
    if assumed:
        per_day = profile.daily_new_words
    else:
        per_day = min(MAX_NEW_WORDS, max(5, math.ceil(remaining / learn_days))) if learn_days and remaining else 0
    learned_week = sum(1 for d in learned.values() if d >= monday)
    learned_today = sum(1 for d in learned.values() if d == today)
    left, cursor = remaining, 0
    for week in weeks:
        days = (week['end'] - max(week['start'], today)).days + 1
        count = min(left, per_day * days) if week in learn_weeks else 0
        names, need = [], count
        while need > 0 and cursor < len(queue):
            topic, words = queue[cursor]
            names.append(topic)
            if len(words) > need:
                queue[cursor] = (topic, words[need:])
                need = 0
            else:
                need -= len(words)
                cursor += 1
        left -= count
        week['vocab'] = {'count': count, 'topics': names[:3], 'more': max(0, len(names) - 3), 'per_day': per_day if count else 0}
    first = weeks[0]['vocab']
    first['target'] = first['count'] + learned_week - learned_today if first['count'] else learned_week
    first['target'] = max(first['target'], learned_week)
    first['done'] = learned_week

    # ── tổng kết từng tuần ──
    for week in weeks:
        entries = [e for group in week['items'].values() for e in group]
        days = (week['end'] - max(week['start'], today)).days + 1
        todo_minutes = sum(e['minutes'] for e in entries if not e['done'])
        week['count'] = len(entries)
        week['done'] = sum(1 for e in entries if e['done'])
        week['days'] = days
        week['minutes_per_day'] = round((todo_minutes / days + (week['vocab']['per_day'] * 0.5) + 10) / 5) * 5
        week['fallback'] = {
            'listening': not week['items']['listening'] and week['stage'] != 'final',
            'reading': not week['items']['reading'] and week['stage'] != 'final',
        }

    # ── đánh giá khả thi ──
    best = max((a.score or 0 for a in PracticeAttempt.objects.filter(user=user, kind='test')
                if a.detail.get('section', 'full') == 'full' and len(a.detail.get('answers') or {}) >= 100), default=None)
    days_left = None if assumed else (exam - today).days
    planned = sum(w['minutes_per_day'] * w['days'] for w in weeks)
    outlook = {'baseline': best, 'gap': None, 'hours': None, 'per_day': None, 'planned_per_day': round(planned / max(1, sum(w['days'] for w in weeks)) / 5) * 5}
    if best is not None:
        gap = max(0, profile.target_score - best)
        hours = round(gap / 100 * HOURS_PER_100_POINTS)
        total_days = max(1, (end - today).days + 1)
        outlook.update(gap=gap, hours=hours, per_day=round(hours * 60 / total_days / 5) * 5)
        outlook['tight'] = outlook['per_day'] > 180
    return {
        'weeks': weeks, 'assumed': assumed, 'expired': exam is not None and exam < today, 'end': end, 'days_left': days_left,
        'stages': [{'key': key, **STAGES[key], 'weeks': len(stage_weeks[key]),
                    'start': stage_weeks[key][0]['start'], 'end': stage_weeks[key][-1]['end']}
                   for key in STAGES if stage_weeks[key]],
        'vocab': {'levels': [content.SECTIONS[k]['band'] for k in levels], 'remaining': remaining, 'per_day': per_day,
                  'unreachable': left, 'learned_today': learned_today, 'next_topic': queue_first(levels, learned)},
        'unscheduled': len(unscheduled), 'outlook': outlook, 'current': weeks[0],
    }


def queue_first(levels, learned):
    """Bộ từ đầu tiên còn từ chưa học, theo đúng thứ tự các chặng."""
    for level in levels:
        for topic in content.section_topics(level):
            if any(w['id'] not in learned for w in topic['words']):
                return topic
    return None


def next_item(plan, track):
    """Việc tiếp theo của một mạch (nghe, đọc, ngữ pháp…): ưu tiên tuần này, hết thì lấy trước của tuần sau."""
    for week in plan['weeks']:
        for entry in week['items'][track]:
            if not entry['done']:
                return entry, week['index'] == 0
    return None, False
