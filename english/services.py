"""Lịch ôn thuật ngữ, chấm bài và số liệu tiến độ cho phần tiếng Anh chuyên ngành."""
import random
from datetime import timedelta

from django.db.models import Count, Max, Q, Sum
from django.utils import timezone

from automation.events import english_studied
from toeic.services import BOX_DAYS, HARD_CLEAR_STREAK, MASTERED_BOX, QUIZ_SIZE, WRONG_BOX_DROP, grade_exercise

from . import content
from .models import TermProgress, UnitActivity

XP = {'words': 15, 'focus': 15, 'reading': 10, 'unit': 20}
REVIEW_SCOPES = {'due': 'Từ đến hạn ôn', 'unit': 'Mọi từ của bài', 'all': 'Từ đã học', 'hard': 'Từ dễ quên',
                 'starred': 'Từ đã gắn sao'}


# ── Thuật ngữ ─────────────────────────────────────────────

def _reward_unit(user, unit):
    """Thưởng thêm khi học xong cả ba phần của một bài: thuật ngữ, trọng tâm ngôn ngữ, bài đọc."""
    learned = TermProgress.objects.filter(user=user, unit_id=unit['id']).count()
    parts = UnitActivity.objects.filter(user=user, unit_id=unit['id'], completed_at__isnull=False).count()
    if learned >= len(unit['words']) and parts >= 2:
        user.profile.award_xp_once(f'english:{unit["id"]}:unit', XP['unit'], f'Tiếng Anh chuyên ngành: xong bài {unit["title"]}')


def mark_learned(user, word_ids):
    """Đánh dấu các từ đã học: đưa vào hộp 1, hẹn ôn ngày mai. Trả về số từ mới thêm."""
    index = content.word_index()
    known = set(TermProgress.objects.filter(user=user, word_id__in=word_ids).values_list('word_id', flat=True))
    tomorrow = timezone.localdate() + timedelta(days=1)
    fresh = []
    for word_id in dict.fromkeys(word_ids):
        word = index.get(word_id)
        if word is None or word_id in known:
            continue
        unit = content.unit(word['unit_id'])
        fresh.append(TermProgress(user=user, course=unit['course'], unit_id=unit['id'], word_id=word_id, due=tomorrow))
    TermProgress.objects.bulk_create(fresh)
    if fresh:
        english_studied(user)
    for unit_id in {p.unit_id for p in fresh}:
        unit = content.unit(unit_id)
        if TermProgress.objects.filter(user=user, unit_id=unit_id).count() >= len(unit['words']):
            user.profile.award_xp_once(f'english:{unit_id}:words', XP['words'],
                                       f'Tiếng Anh chuyên ngành: học hết thuật ngữ bài {unit["title"]}')
            _reward_unit(user, unit)
    return len(fresh)


def unmark_learned(user, word_id):
    return TermProgress.objects.filter(user=user, word_id=word_id).delete()[0]


def schedule(progress, is_correct, today):
    """
    Lịch Leitner dùng chung cho mọi loại từ (TermProgress, CustomWord): đúng → lên một hộp, sai → lùi hộp và vào
    mục Dễ quên. Đặt ngày ôn kế tiếp rồi lưu.
    """
    if is_correct:
        progress.correct += 1
        progress.streak += 1
        progress.box = min(progress.box + 1, max(BOX_DAYS))
        if progress.hard and progress.streak >= HARD_CLEAR_STREAK:
            progress.hard = False
    else:
        progress.wrong += 1
        progress.streak = 0
        progress.box = max(1, progress.box - WRONG_BOX_DROP)
        progress.hard = True
    progress.due = today + timedelta(days=BOX_DAYS[progress.box])
    progress.last_seen = timezone.now()
    progress.save()
    return progress


def record_answer(user, word_id, is_correct, today=None):
    """Cập nhật một thuật ngữ sau khi ôn."""
    word = content.word_index().get(word_id)
    if word is None:
        return None
    today = today or timezone.localdate()
    unit = content.unit(word['unit_id'])
    progress, _ = TermProgress.objects.get_or_create(
        user=user, word_id=word_id, defaults={'course': unit['course'], 'unit_id': unit['id'], 'due': today})
    return schedule(progress, is_correct, today)


def build_quiz(user, course, scope='due', unit_ids=(), size=QUIZ_SIZE):
    """Các từ cần ôn của một ngành. Trình duyệt cho nối nghĩa, rồi hỏi mỗi từ thêm một dạng: nghe, xếp chữ cái hoặc điền chỗ trống."""
    index = content.word_index()
    own = [u['id'] for u in course['units']]
    unit_ids = [u for u in unit_ids if u in own]
    if scope == 'unit':                                   # mọi từ của các bài đã chọn, kể cả từ chưa học
        words = [w for u in unit_ids for w in content.unit(u)['words']]
        random.shuffle(words)
    else:
        mine = TermProgress.objects.filter(user=user, course=course['id'])
        if unit_ids:
            mine = mine.filter(unit_id__in=unit_ids)
        if scope == 'hard':
            mine = mine.filter(hard=True).order_by('due')
        elif scope == 'due':
            mine = mine.filter(due__lte=timezone.localdate()).order_by('due', 'box')
        elif scope == 'starred':
            mine = mine.filter(starred=True)
        else:
            mine = mine.order_by('due', 'box')
        words = [index[i] for i in mine.values_list('word_id', flat=True) if i in index]
    words = words[:size]
    random.shuffle(words)
    keys = ('id', 'w', 'pos', 'ipa', 'vi', 'ex', 'ex_vi', 'cloze', 'clip')
    return [{k: word[k] for k in keys} for word in words]


def save_quiz_result(user, results):
    """results: [{'id': word_id, 'ok': bool}]. Mỗi từ chỉ tính lần trả lời đầu trong phiên."""
    seen, correct = set(), 0
    for row in results:
        word_id = str(row.get('id', ''))
        if word_id in seen:
            continue
        if record_answer(user, word_id, bool(row.get('ok'))) is not None:
            seen.add(word_id)
            correct += bool(row.get('ok'))
    if seen:
        english_studied(user)
    return correct, len(seen)


# ── Bài tập trọng tâm ngôn ngữ và bài đọc ─────────────────

def exercises_of(unit, kind):
    return unit['focus']['exercises'] if kind == 'focus' else unit['reading']['questions']


def save_activity(user, unit, kind, answers):
    """Chấm một lượt làm bài tập (focus) hoặc câu hỏi bài đọc (reading). Trả về (tiến độ, danh sách đúng/sai)."""
    exercises = exercises_of(unit, kind)
    answers = list(answers) + [''] * len(exercises)
    results = [grade_exercise(ex, answers[i]) for i, ex in enumerate(exercises)]
    correct = sum(results)
    activity, _ = UnitActivity.objects.get_or_create(user=user, unit_id=unit['id'], kind=kind,
                                                     defaults={'course': unit['course']})
    activity.attempts += 1
    activity.total = len(results)
    activity.last_correct = correct
    activity.best_correct = max(activity.best_correct, correct)
    first = activity.completed_at is None
    if first:
        activity.completed_at = timezone.now()
    activity.save()
    if first:
        label = 'trọng tâm ngôn ngữ' if kind == 'focus' else 'bài đọc'
        user.profile.award_xp_once(f'english:{unit["id"]}:{kind}', XP[kind],
                                   f'Tiếng Anh chuyên ngành: {label} bài {unit["title"]}')
        _reward_unit(user, unit)
    return activity, results


# ── Số liệu tiến độ ───────────────────────────────────────

def course_overview(user, course, today=None):
    """Tiến độ một ngành: từng bài (thuật ngữ, trọng tâm ngôn ngữ, bài đọc) và tổng cộng."""
    today = today or timezone.localdate()
    rows = TermProgress.objects.filter(user=user, course=course['id']).values('unit_id').annotate(
        learned=Count('id'), right=Sum('correct'), miss=Sum('wrong'), hard=Count('id', filter=Q(hard=True)),
        due=Count('id', filter=Q(due__lte=today)), mastered=Count('id', filter=Q(box__gte=MASTERED_BOX)))
    by_unit = {r['unit_id']: r for r in rows}
    activities = {(a.unit_id, a.kind): a for a in UnitActivity.objects.filter(user=user, course=course['id'])}
    units = []
    total = {'learned': 0, 'words': 0, 'due': 0, 'hard': 0, 'mastered': 0, 'right': 0, 'miss': 0, 'done': 0}
    for unit in course['units']:
        row = by_unit.get(unit['id'], {})
        words = len(unit['words'])
        learned = min(row.get('learned') or 0, words)
        focus, reading = activities.get((unit['id'], 'focus')), activities.get((unit['id'], 'reading'))
        steps = [learned >= words, bool(focus and focus.completed_at), bool(reading and reading.completed_at)]
        item = {
            'unit': unit, 'learned': learned, 'words': words, 'due': row.get('due') or 0, 'hard': row.get('hard') or 0,
            'focus': focus, 'reading': reading, 'steps': steps, 'steps_done': sum(steps), 'done': all(steps),
            'started': bool(learned or focus or reading),
            'percent': round((learned / words + steps[1] + steps[2]) / 3 * 100) if words else 0,
        }
        units.append(item)
        for key in ('due', 'hard', 'mastered', 'right', 'miss'):
            total[key] += row.get(key) or 0
        total['learned'] += learned
        total['words'] += words
        total['done'] += item['done']
    answered = total['right'] + total['miss']
    return {
        'course': course, 'units': units, **total, 'unit_count': len(units),
        'percent': round(sum(u['percent'] for u in units) / len(units)) if units else 0,
        'answered': answered, 'correct_percent': round(total['right'] / answered * 100) if answered else 0,
        'started': any(u['started'] for u in units),
        'next': next((u for u in units if not u['done']), None),
    }


def current_overview(user, overviews):
    """Ngành đang học: ngành chưa xong có hoạt động gần nhất. None nếu chưa học ngành nào."""
    last = {}
    for model, field in ((TermProgress, 'learned_at'), (TermProgress, 'last_seen'), (UnitActivity, 'updated_at')):
        rows = model.objects.filter(user=user, **{f'{field}__isnull': False}).order_by().values_list('course')
        for course_id, stamp in rows.annotate(stamp=Max(field)):
            last[course_id] = max(stamp, last.get(course_id, stamp))
    studying = [o for o in overviews if o['course']['id'] in last and o['next']]
    return max(studying, key=lambda o: last[o['course']['id']], default=None)


def next_step(item):
    """Phần nên học tiếp của một bài: 'words' → 'focus' → 'reading' (None nếu đã xong)."""
    for key, done in zip(('words', 'focus', 'reading'), item['steps']):
        if not done:
            return key
    return None
