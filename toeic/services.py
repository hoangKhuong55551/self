"""Chấm bài, lịch ôn từ vựng và số liệu tổng kết cho phân hệ TOEIC."""
import random
import re
from datetime import timedelta
from difflib import SequenceMatcher

from django.db.models import Count, Q, Sum
from django.utils import timezone

from . import content
from .models import LessonProgress, PracticeAttempt, WordProgress

# Hộp Leitner → số ngày tới lần ôn kế tiếp
BOX_DAYS = {1: 1, 2: 3, 3: 7, 4: 16, 5: 35}
MASTERED_BOX = 4
HARD_CLEAR_STREAK = 3
QUIZ_SIZE = 20
XP = {'lesson': 20, 'topic': 15, 'set': 15, 'dictation': 10, 'test': 60}

# Bảng quy đổi ước tính: (số câu đúng, điểm). Bảng thật thay đổi theo từng đề.
SCALE = {
    'listening': ((0, 5), (5, 15), (10, 40), (20, 95), (30, 150), (40, 215), (50, 275), (60, 335), (70, 395),
                  (80, 445), (90, 485), (95, 495), (100, 495)),
    'reading': ((0, 5), (8, 15), (15, 45), (20, 70), (30, 120), (40, 175), (50, 230), (60, 290), (70, 345),
                (80, 400), (90, 450), (97, 490), (100, 495)),
}


def normalize(text):
    """Chuẩn hoá câu trả lời gõ tay: thường hoá, bỏ dấu câu, gộp khoảng trắng."""
    text = (text or '').lower().replace('’', "'").replace('‘', "'")
    text = re.sub(r"[^\w'\- ]+", ' ', text)
    return re.sub(r'\s+', ' ', text).strip()


def scaled_score(area, correct, total=100):
    """Điểm quy đổi ước tính (5–495) từ số câu đúng, nội suy tuyến tính rồi làm tròn tới 5."""
    if not total:
        return 5
    raw = correct / total * 100
    table = SCALE[area]
    for (x0, y0), (x1, y1) in zip(table, table[1:]):
        if raw <= x1:
            value = y0 + (y1 - y0) * (raw - x0) / (x1 - x0)
            return max(5, min(495, int(round(value / 5) * 5)))
    return 495


# ── Ngữ pháp ──────────────────────────────────────────────

def grade_exercise(exercise, answer):
    kind = exercise['type']
    if kind in ('mcq', 'error'):
        return str(answer).strip() == str(exercise['answer'])
    return normalize(answer) in {normalize(a) for a in exercise['answers']} and normalize(answer) != ''


def grade_lesson(lesson, answers):
    """answers: danh sách câu trả lời theo thứ tự bài tập. Trả về danh sách đúng/sai."""
    answers = list(answers) + [''] * len(lesson['exercises'])
    return [grade_exercise(ex, answers[i]) for i, ex in enumerate(lesson['exercises'])]


def save_lesson_result(user, lesson, answers):
    results = grade_lesson(lesson, answers)
    correct = sum(results)
    progress, _ = LessonProgress.objects.get_or_create(user=user, lesson_id=lesson['id'])
    progress.attempts += 1
    progress.total = len(results)
    progress.last_correct = correct
    progress.best_correct = max(progress.best_correct, correct)
    progress.last_answers = [str(a)[:200] for a in answers][:len(results)]
    # Làm bài tập xong tức là đã qua phần lý thuyết
    progress.theory_done = True
    newly_completed = progress.completed_at is None
    if newly_completed:
        progress.completed_at = timezone.now()
    progress.save()
    PracticeAttempt.objects.create(user=user, kind='grammar', ref=lesson['id'], title=lesson['title'][:120],
                                   correct=correct, total=len(results))
    if newly_completed:
        user.profile.award_xp_once(f'toeic:lesson:{lesson["id"]}', XP['lesson'], f'TOEIC: học xong {lesson["title"]}')
    return progress, results


MIX_SIZE = 20
MIX_BANK_SHARE = 14      # chặng có ngân hàng câu riêng: lấy phần lớn từ ngân hàng, còn lại từ bài tập các bài


def build_mix(level, size=MIX_SIZE):
    """Chọn ngẫu nhiên các câu ngữ pháp của một chặng, trộn mọi chủ đề. Trả về (mã câu, câu hỏi)."""
    bank = content.level_exercise_refs(level, 'bank')
    lessons = content.level_exercise_refs(level, 'lesson')
    refs = random.sample(bank, min(len(bank), MIX_BANK_SHARE, size))
    refs += random.sample(lessons, min(len(lessons), size - len(refs)))
    random.shuffle(refs)
    return refs, [content.exercise_by_ref(r) for r in refs]


def save_mix_result(user, level, refs, answers, seconds=0):
    exercises = [content.exercise_by_ref(r) for r in refs]
    answers = list(answers) + [''] * len(exercises)
    results = [grade_exercise(ex, answers[i]) for i, ex in enumerate(exercises)]
    band = content.SECTIONS[level]['band']
    PracticeAttempt.objects.create(user=user, kind='grammar', ref=f'mix-{level}', title=f'Luyện trộn ngữ pháp · {band}',
                                   correct=sum(results), total=len(results), seconds=max(0, min(seconds, 86400)))
    return results


def grammar_overview(user):
    progress = {p.lesson_id: p for p in LessonProgress.objects.filter(user=user)}
    groups = {key: [] for key in content.LEVELS}
    for lesson in content.grammar_lessons():
        groups[content.level_key(lesson['level'])].append({'lesson': lesson, 'progress': progress.get(lesson['id'])})
    total = len(content.grammar_lessons())
    done = sum(1 for p in progress.values() if p.completed_at)
    mixes = {r['ref']: r for r in PracticeAttempt.objects.filter(user=user, kind='grammar', ref__startswith='mix-')
             .values('ref').annotate(times=Count('id'), correct=Sum('correct'), total=Sum('total'))}

    def level_group(key):
        meta, items = content.SECTIONS[key], groups[key]
        finished = sum(1 for i in items if i['progress'] and i['progress'].completed_at)
        mix = mixes.get(f'mix-{key}')
        return {'key': key, 'title': meta['title'], 'band': meta['band'], 'name': meta['name'], 'tone': meta['tone'],
                'level': meta['level'], 'items': items, 'done': finished, 'total': len(items),
                'percent': round(finished / len(items) * 100) if items else 0,
                'pool': len(content.level_exercise_refs(key, 'lesson')) + len(content.level_exercise_refs(key, 'bank')),
                'advanced': len(content.level_exercise_refs(key, 'bank')),
                'mix_times': mix['times'] if mix else 0,
                'mix_percent': round(mix['correct'] / mix['total'] * 100) if mix and mix['total'] else None}

    return {
        'groups': [level_group(key) for key in content.LEVELS],
        'total': total, 'done': done, 'percent': round(done / total * 100) if total else 0,
        'starred': sum(1 for p in progress.values() if p.starred),
    }


def next_lesson(user):
    done = set(LessonProgress.objects.filter(user=user, completed_at__isnull=False).values_list('lesson_id', flat=True))
    return next((lesson for lesson in content.grammar_lessons() if lesson['id'] not in done), None)


# ── Từ vựng ───────────────────────────────────────────────

def mark_learned(user, word_ids):
    """Đánh dấu các từ đã học: đưa vào hộp 1, hẹn ôn ngày mai."""
    index = content.word_index()
    known = set(WordProgress.objects.filter(user=user, word_id__in=word_ids).values_list('word_id', flat=True))
    today = timezone.localdate()
    fresh = [WordProgress(user=user, word_id=wid, topic_id=index[wid]['topic_id'], due=today + timedelta(days=1))
             for wid in dict.fromkeys(word_ids) if wid in index and wid not in known]
    WordProgress.objects.bulk_create(fresh)
    for topic_id in {p.topic_id for p in fresh}:
        topic = content.vocab_topic(topic_id)
        if WordProgress.objects.filter(user=user, topic_id=topic_id).count() >= len(topic['words']):
            user.profile.award_xp_once(f'toeic:topic:{topic_id}', XP['topic'], f'TOEIC: học hết chủ đề {topic["title_vi"]}')
    return len(fresh)


def record_answer(user, word_id, is_correct, today=None):
    """Cập nhật một từ sau khi ôn. Sai → về hộp 1 và vào mục Dễ quên."""
    word = content.word_index().get(word_id)
    if word is None:
        return None
    today = today or timezone.localdate()
    progress, _ = WordProgress.objects.get_or_create(
        user=user, word_id=word_id, defaults={'topic_id': word['topic_id'], 'due': today})
    if is_correct:
        progress.correct += 1
        progress.streak += 1
        progress.box = min(progress.box + 1, max(BOX_DAYS))
        if progress.hard and progress.streak >= HARD_CLEAR_STREAK:
            progress.hard = False
    else:
        progress.wrong += 1
        progress.streak = 0
        progress.box = 1
        progress.hard = True
    progress.due = today + timedelta(days=BOX_DAYS[progress.box])
    progress.last_seen = timezone.now()
    progress.save()
    return progress


def unmark_learned(user, word_id):
    """Bỏ dấu đã học của một từ: xoá tiến độ của từ đó."""
    return WordProgress.objects.filter(user=user, word_id=word_id).delete()[0]


def _quiz_words(user, scope, topic_ids, section):
    index = content.word_index()
    today = timezone.localdate()
    if section in content.SECTIONS:
        in_section = [t['id'] for t in content.section_topics(section)]
        topic_ids = [t for t in topic_ids if t in in_section] if topic_ids else in_section
    if scope == 'topic':                                  # mọi từ của các chủ đề đã chọn, kể cả từ chưa học
        words = [w for t in topic_ids for w in (content.vocab_topic(t) or {}).get('words', [])]
        random.shuffle(words)
        return words
    mine = WordProgress.objects.filter(user=user)
    if topic_ids:
        mine = mine.filter(topic_id__in=topic_ids)
    if scope == 'hard':
        mine = mine.filter(hard=True).order_by('due')
    elif scope == 'due':
        mine = mine.filter(due__lte=today).order_by('due', 'box')
    elif scope == 'starred':
        mine = mine.filter(starred=True)
    else:
        mine = mine.order_by('due', 'box')
    return [index[i] for i in mine.values_list('word_id', flat=True) if i in index]


def build_quiz(user, scope='due', topic_id='', section='', size=QUIZ_SIZE, topics=()):
    """Các từ cần ôn. Mỗi từ được kiểm tra bằng 3 dạng ở phía trình duyệt: nối nghĩa, sắp xếp chữ cái,
    điền vào chỗ trống (`cloze` là None nếu câu ví dụ không tách được chỗ trống)."""
    topic_ids = list(dict.fromkeys(t for t in [topic_id, *topics] if t))
    words = _quiz_words(user, scope, topic_ids, section)[:size]
    random.shuffle(words)
    keys = ('id', 'w', 'pos', 'ipa', 'vi', 'ex', 'ex_vi', 'cloze')
    return [{k: word[k] for k in keys} for word in words]


def save_quiz_result(user, results):
    """results: [{'id': word_id, 'ok': bool}]. Mỗi từ chỉ tính lần trả lời đầu trong phiên."""
    seen, correct = set(), 0
    for row in results:
        word_id = str(row.get('id', ''))
        if word_id in seen:
            continue
        seen.add(word_id)
        if record_answer(user, word_id, bool(row.get('ok'))) is not None:
            correct += bool(row.get('ok'))
    total = len(seen)
    if total:
        PracticeAttempt.objects.create(user=user, kind='vocab', title='Ôn từ vựng', correct=correct, total=total)
    return correct, total


def vocab_stats(user, today=None):
    """Tổng kết từ vựng: số từ đã học, tỉ lệ đúng/sai, số từ đến hạn và dễ quên; chia theo mục và chủ đề."""
    today = today or timezone.localdate()
    rows = WordProgress.objects.filter(user=user).values('topic_id').annotate(
        learned=Count('id'), correct=Sum('correct'), wrong=Sum('wrong'),
        hard=Count('id', filter=Q(hard=True)), due=Count('id', filter=Q(due__lte=today)),
        mastered=Count('id', filter=Q(box__gte=MASTERED_BOX)))
    by_topic = {r['topic_id']: r for r in rows}
    empty = {'learned': 0, 'correct': 0, 'wrong': 0, 'hard': 0, 'due': 0, 'mastered': 0}

    def finish(bucket, total):
        answered = bucket['correct'] + bucket['wrong']
        bucket['total'] = total
        bucket['percent'] = round(bucket['learned'] / total * 100) if total else 0
        bucket['answered'] = answered
        bucket['correct_percent'] = round(bucket['correct'] / answered * 100) if answered else 0
        bucket['wrong_percent'] = 100 - bucket['correct_percent'] if answered else 0
        return bucket

    sections, overall = [], dict(empty)
    for key, meta in content.SECTIONS.items():
        section = dict(empty)
        topics = []
        for topic in content.section_topics(key):
            stat = {k: by_topic.get(topic['id'], {}).get(k) or 0 for k in empty}
            for k in empty:
                section[k] += stat[k]
            topics.append({'topic': topic, 'stat': finish(stat, len(topic['words']))})
        total = sum(len(t['topic']['words']) for t in topics)
        for k in empty:
            overall[k] += section[k]
        sections.append({'key': key, **meta, 'topics': topics, 'stat': finish(section, total)})
    return {'sections': sections, 'overall': finish(overall, sum(s['stat']['total'] for s in sections)),
            'levels': [s for s in sections if s.get('level')], 'extras': [s for s in sections if not s.get('level')]}


# ── Bộ luyện Nghe / Đọc, chép chính tả, đề thi ────────────

def grade_groups(groups, answers):
    """answers: {số câu: chỉ số phương án}. Trả về {số câu: đúng/sai} cho mọi câu của các group."""
    result = {}
    for g in groups:
        for q in g['questions']:
            given = answers.get(str(q['n']))
            result[q['n']] = given is not None and str(given) == str(q['answer'])
    return result


def clean_answers(groups, answers):
    """Chỉ giữ câu trả lời hợp lệ (đúng số câu, chỉ số trong khoảng)."""
    valid = {}
    for g in groups:
        for q in g['questions']:
            try:
                value = int(answers.get(str(q['n'])))
            except (TypeError, ValueError):
                continue
            if 0 <= value < len(q['options']):
                valid[str(q['n'])] = value
    return valid


def save_set_attempt(user, practice, answers, seconds=0):
    answers = clean_answers(practice['groups'], answers)
    graded = grade_groups(practice['groups'], answers)
    part = content.PARTS[practice['part']]
    attempt = PracticeAttempt.objects.create(
        user=user, kind=f'part{practice["part"]}', ref=practice['id'],
        title=f'Part {practice["part"]} · {practice["title"]}'[:120],
        correct=sum(graded.values()), total=len(graded), seconds=min(max(seconds, 0), 86400),
        detail={'answers': answers, 'area': part['area']})
    user.profile.award_xp_once(f'toeic:set:{practice["id"]}', XP['set'], f'TOEIC: làm xong {attempt.title}')
    return attempt


def save_test_attempt(user, exam, answers, seconds=0, mode='exam'):
    groups = content.test_groups(exam)
    answers = clean_answers(groups, answers)
    graded = grade_groups(groups, answers)
    by_part = {}
    for part in exam['parts']:
        numbers = [q['n'] for g in part['groups'] for q in g['questions']]
        by_part[str(part['part'])] = {'correct': sum(graded[n] for n in numbers), 'total': len(numbers)}
    areas = {}
    for area in ('listening', 'reading'):
        parts = [by_part[str(p['part'])] for p in exam['parts'] if p['area'] == area]
        correct, total = sum(p['correct'] for p in parts), sum(p['total'] for p in parts)
        areas[area] = {'correct': correct, 'total': total, 'score': scaled_score(area, correct, total) if total else 0}
    attempt = PracticeAttempt.objects.create(
        user=user, kind='test', ref=exam['id'], title=exam['title'],
        correct=sum(graded.values()), total=len(graded), seconds=min(max(seconds, 0), 86400),
        score=areas['listening']['score'] + areas['reading']['score'],
        detail={'answers': answers, 'parts': by_part, 'areas': areas, 'mode': mode})
    if len(answers) * 2 >= len(graded):      # nộp bài gần như trắng thì không thưởng
        user.profile.award_xp_once(f'toeic:test:{exam["id"]}', XP['test'], f'TOEIC: hoàn thành {exam["title"]}')
    return attempt


def grade_dictation(text, typed):
    """So từng từ giữa câu gốc và câu gõ lại. Trả về (số từ đúng, tổng số từ)."""
    target, given = normalize(text).split(), normalize(typed).split()
    matched = sum(block.size for block in SequenceMatcher(None, target, given, autojunk=False).get_matching_blocks())
    return matched, len(target)


def save_dictation_attempt(user, lesson, typed, seconds=0):
    typed = list(typed) + [''] * len(lesson['items'])
    correct = total = perfect = 0
    for item, value in zip(lesson['items'], typed):
        hit, size = grade_dictation(item['text'], str(value))
        correct += hit
        total += size
        perfect += hit == size and len(normalize(str(value)).split()) == size
    attempt = PracticeAttempt.objects.create(
        user=user, kind='dictation', ref=lesson['id'], title=f'Chép chính tả · {lesson["title"]}'[:120],
        correct=correct, total=total, seconds=min(max(seconds, 0), 86400),
        detail={'typed': [str(t)[:300] for t in typed[:len(lesson['items'])]], 'perfect': perfect,
                'sentences': len(lesson['items'])})
    user.profile.award_xp_once(f'toeic:dictation:{lesson["id"]}', XP['dictation'], f'TOEIC: {attempt.title}')
    return attempt


def best_by_ref(user, kinds):
    """{ref: lần làm tốt nhất} cho các loại bài đã chọn."""
    best = {}
    for attempt in PracticeAttempt.objects.filter(user=user, kind__in=kinds).order_by('created_at'):
        current = best.get(attempt.ref)
        if current is None or attempt.percent >= current.percent:
            attempt.times = (current.times if current else 0) + 1
            best[attempt.ref] = attempt
        else:
            current.times += 1
    return best


def area_overview(user, area):
    """Các Part của Nghe hoặc Đọc kèm bộ câu hỏi và kết quả tốt nhất của người học."""
    numbers = [n for n, p in content.PARTS.items() if p['area'] == area]
    best = best_by_ref(user, [f'part{n}' for n in numbers])
    parts = []
    for n in numbers:
        sets = [{'set': s, 'best': best.get(s['id'])} for s in content.part_sets(n)]
        done = [s['best'] for s in sets if s['best']]
        parts.append({
            'part': n, **content.PARTS[n], 'sets': sets, 'done': len(done),
            'questions': sum(s['set']['count'] for s in sets),
            'accuracy': round(sum(a.correct for a in done) / sum(a.total for a in done) * 100) if done else None,
        })
    return parts


def home_summary(user, today=None):
    today = today or timezone.localdate()
    grammar = grammar_overview(user)
    vocab_all = vocab_stats(user, today)
    vocab = vocab_all['overall']
    areas = {}
    for area in ('listening', 'reading'):
        parts = area_overview(user, area)
        total = sum(len(p['sets']) for p in parts)
        done = sum(p['done'] for p in parts)
        scored = [p for p in parts if p['accuracy'] is not None]
        areas[area] = {'parts': parts, 'total': total, 'done': done,
                       'percent': round(done / total * 100) if total else 0,
                       'accuracy': round(sum(p['accuracy'] for p in scored) / len(scored)) if scored else None}
    tests = list(PracticeAttempt.objects.filter(user=user, kind='test').order_by('-created_at')[:6])
    week_start = today - timedelta(days=6)
    recent = PracticeAttempt.objects.filter(user=user, created_at__date__gte=week_start)
    by_day = {}
    for created, total in recent.values_list('created_at', 'total'):
        day = timezone.localtime(created).date()
        by_day[day] = by_day.get(day, 0) + total
    top = max(by_day.values(), default=0)
    days = []
    for offset in range(7):
        day = week_start + timedelta(days=offset)
        count = by_day.get(day, 0)
        days.append({'label': ('T2', 'T3', 'T4', 'T5', 'T6', 'T7', 'CN')[day.weekday()], 'count': count,
                     'height': round(count / top * 100) if top else 0, 'is_today': day == today})
    streak, day = 0, today
    active = {timezone.localtime(c).date() for c in PracticeAttempt.objects.filter(
        user=user, created_at__date__gte=today - timedelta(days=120)).values_list('created_at', flat=True)}
    if day not in active:
        day -= timedelta(days=1)
    while day in active:
        streak += 1
        day -= timedelta(days=1)
    return {'grammar': grammar, 'vocab': vocab, 'levels': vocab_all['levels'], 'areas': areas, 'tests': tests, 'last_test': tests[0] if tests else None,
            'best_test': max(tests, key=lambda a: a.score or 0) if tests else None,
            'days': days, 'week_questions': sum(by_day.values()), 'streak': streak}
