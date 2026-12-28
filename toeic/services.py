"""Chấm bài, lịch ôn từ vựng và số liệu tổng kết cho phân hệ TOEIC."""
import math
import random
import re
from datetime import timedelta
from difflib import SequenceMatcher

from django.db.models import Count, Q, Sum
from django.urls import reverse
from django.utils import timezone

from . import content
from .models import LessonProgress, OfficialScore, PracticeAttempt, QuestionProgress, WordProgress

# Hộp Leitner → số ngày tới lần ôn kế tiếp
BOX_DAYS = {1: 1, 2: 3, 3: 7, 4: 16, 5: 35}
MASTERED_BOX = 4
HARD_CLEAR_STREAK = 3
QUIZ_SIZE = 20
XP = {'lesson': 20, 'topic': 15, 'set': 15, 'dictation': 10, 'test': 60, 'skill': 15, 'speak': 10, 'review': 10}
SPEAK_PASS = 80   # điểm phát âm (0-100) từ mức này trở lên tính là đạt
WRONG_BOX_DROP = 2       # trả lời sai một từ: lùi 2 hộp thay vì về thẳng hộp 1
DUE_BACKLOG = 80         # số từ đến hạn từ mức này trở lên thì tạm ngừng giao từ mới

# Sổ câu sai: hộp → số ngày tới lần làm lại; đúng liên tiếp đủ số lần thì ra khỏi sổ
NOTE_DAYS = {1: 1, 2: 3, 3: 7, 4: 14}
NOTE_CLEAR_STREAK = 2
# Nhịp làm bài phần đọc (giây mỗi câu) để kịp 100 câu trong 75 phút: 10 + 8 + 55 phút, dư 2 phút tô đáp án
PACE = {5: 20, 6: 30, 7: 61}
READING_LIMIT = 75 * 60
TAG_LABELS = {
    'gist': 'Ý chính / mục đích', 'main-idea': 'Ý chính / mục đích', 'detail': 'Chi tiết', 'inference': 'Suy luận',
    'intention': 'Ý người nói / người viết', 'next-action': 'Hành động tiếp theo', 'graphic': 'Kết hợp bảng biểu',
    'request': 'Yêu cầu / đề nghị', 'not-true': 'NOT / EXCEPT', 'vocabulary': 'Từ vựng', 'cross-reference': 'Liên kết nhiều văn bản',
    'sentence-placement': 'Chèn câu vào vị trí', 'sentence-insert': 'Chèn câu vào đoạn', 'transition': 'Từ nối / chuyển ý',
    'word-form': 'Từ loại', 'preposition': 'Giới từ', 'tense': 'Thì của động từ', 'conjunction': 'Liên từ',
    'pronoun': 'Đại từ', 'voice': 'Chủ động / bị động', 'passive': 'Chủ động / bị động', 'collocation': 'Collocation',
    'agreement': 'Hòa hợp chủ ngữ – động từ', 'determiner': 'Từ hạn định', 'relative': 'Mệnh đề quan hệ',
    'relative-pronoun': 'Mệnh đề quan hệ', 'participle': 'Phân từ', 'subjunctive': 'Giả định', 'wh': 'Câu hỏi Wh-',
    'yes-no': 'Câu hỏi Yes/No', 'negative-tag': 'Câu hỏi phủ định / đuôi', 'negative': 'Câu hỏi phủ định / đuôi',
    'tag': 'Câu hỏi phủ định / đuôi', 'choice': 'Câu hỏi lựa chọn', 'statement': 'Câu trần thuật',
    'suggestion': 'Gợi ý / đề nghị', 'offer': 'Gợi ý / đề nghị', '': 'Mô tả hình',
}
# Các tag khác tên nhưng cùng một dạng câu: gộp về một mã khi thống kê
TAG_ALIASES = {'main-idea': 'gist', 'passive': 'voice', 'relative-pronoun': 'relative', 'negative': 'negative-tag',
               'tag': 'negative-tag', 'offer': 'suggestion', 'sentence-insert': 'sentence-placement'}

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
    if fresh:
        from automation.events import english_studied
        english_studied(user)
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
        progress.box = max(1, progress.box - WRONG_BOX_DROP)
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
    """Các từ cần ôn. Trình duyệt cho nối nghĩa, rồi hỏi mỗi từ thêm một dạng: nghe, xếp chữ cái
    hoặc điền vào chỗ trống (`cloze` là None nếu câu ví dụ không tách được chỗ trống)."""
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


def review_response(user, correct, total):
    """Dữ liệu trả về sau một lượt ôn từ (dùng chung cho TOEIC, chuyên ngành và ôn chung). Thưởng XP một lần mỗi ngày."""
    day = timezone.localdate().isoformat()
    rewarded = total and user.profile.award_xp_once(f'english:review:{day}', XP['review'], 'Ôn từ vựng tiếng Anh')
    return {'ok': True, 'correct': correct, 'total': total, 'xp_gained': XP['review'] if rewarded else 0}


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


def clean_times(groups, times):
    """Thời gian từng câu (giây) do trình duyệt gửi lên: chỉ giữ số hợp lệ của các câu có thật."""
    valid = {}
    if not isinstance(times, dict):
        return valid
    for g in groups:
        for q in g['questions']:
            try:
                value = round(float(times.get(str(q['n']))))
            except (TypeError, ValueError):
                continue
            if 0 < value <= 3600:
                valid[str(q['n'])] = value
    return valid


def record_questions(user, groups, answers, times=None, today=None):
    """Ghi kết quả từng câu đã trả lời vào tiến độ câu hỏi và sổ câu sai. Câu bỏ trống không được ghi."""
    today = today or timezone.localdate()
    times = times or {}
    asked = [(g, q) for g in groups for q in g['questions'] if q.get('qid') and str(q['n']) in answers]
    known = {p.qid: p for p in QuestionProgress.objects.filter(user=user, qid__in=[q['qid'] for _, q in asked])}
    fresh, changed = [], []
    for g, q in asked:
        given = answers[str(q['n'])]
        row = known.get(q['qid'])
        if row is None:
            row = QuestionProgress(user=user, qid=q['qid'], part=g['part'], tag=q.get('tag') or '')
            known[q['qid']] = row
            fresh.append(row)
        else:
            changed.append(row)
        row.part, row.tag = g['part'], q.get('tag') or ''
        row.last_answer, row.last_seen = given, timezone.now()
        spent = times.get(str(q['n']))
        if spent:
            row.seconds += spent
            row.timed += 1
        if str(given) == str(q['answer']):
            row.correct += 1
            row.streak += 1
            if row.noted:
                row.box = min(row.box + 1, max(NOTE_DAYS))
                row.due = today + timedelta(days=NOTE_DAYS[row.box])
                if row.streak >= NOTE_CLEAR_STREAK:
                    row.noted, row.due = False, None
        else:
            row.wrong += 1
            row.streak = 0
            row.noted, row.box = True, 1
            row.due = today + timedelta(days=NOTE_DAYS[1])
    QuestionProgress.objects.bulk_create(fresh)
    QuestionProgress.objects.bulk_update(
        changed, ['part', 'tag', 'last_answer', 'last_seen', 'seconds', 'timed', 'correct', 'wrong', 'streak', 'noted',
                  'box', 'due'])


def save_set_attempt(user, practice, answers, seconds=0, times=None):
    answers = clean_answers(practice['groups'], answers)
    times = clean_times(practice['groups'], times)
    graded = grade_groups(practice['groups'], answers)
    part = content.PARTS[practice['part']]
    attempt = PracticeAttempt.objects.create(
        user=user, kind=f'part{practice["part"]}', ref=practice['id'],
        title=f'Part {practice["part"]} · {practice["title"]}'[:120],
        correct=sum(graded.values()), total=len(graded), seconds=min(max(seconds, 0), 86400),
        detail={'answers': answers, 'area': part['area'], 'times': times})
    record_questions(user, practice['groups'], answers, times)
    user.profile.award_xp_once(f'toeic:set:{practice["id"]}', XP['set'], f'TOEIC: làm xong {attempt.title}')
    return attempt


def save_drill_attempt(user, refs, answers, seconds=0, times=None, title=''):
    """Một lượt luyện điểm yếu / làm lại câu sai: các group lấy theo danh sách ref."""
    groups = content.collection(refs)
    answers = clean_answers(groups, answers)
    times = clean_times(groups, times)
    graded = grade_groups(groups, answers)
    attempt = PracticeAttempt.objects.create(
        user=user, kind='drill', title=(title or 'Luyện điểm yếu')[:120],
        correct=sum(graded.values()), total=len(graded), seconds=min(max(seconds, 0), 86400),
        detail={'answers': answers, 'times': times, 'refs': [g['ref'] for g in groups]})
    record_questions(user, groups, answers, times)
    return attempt


def save_skill_result(user, skill, answers, seconds=0):
    exercises = skill['exercises']
    answers = list(answers) + [''] * len(exercises)
    results = [grade_exercise(ex, answers[i]) for i, ex in enumerate(exercises)]
    PracticeAttempt.objects.create(user=user, kind='skill', ref=skill['id'], title=skill['title'][:120],
                                   correct=sum(results), total=len(results), seconds=max(0, min(seconds, 86400)))
    if sum(results) * 2 >= len(results):
        user.profile.award_xp_once(f'toeic:skill:{skill["id"]}', XP['skill'], f'TOEIC: {skill["title"]}')
    return results


def seen_groups(user):
    """{ref: thời điểm gặp gần nhất} của các group có câu người học đã từng trả lời."""
    seen = {}
    for qid, when in QuestionProgress.objects.filter(user=user).values_list('qid', 'last_seen'):
        ref = qid.rsplit('-q', 1)[0]
        seen[ref] = max(seen.get(ref, 0), when.timestamp())
    return seen


def save_test_attempt(user, exam, answers, seconds=0, mode='exam', times=None, unsure=()):
    groups = content.test_groups(exam)
    qids = {q['qid'] for g in groups for q in g['questions']}
    met = QuestionProgress.objects.filter(user=user, qid__in=qids).count()      # đếm trước khi ghi kết quả lần này
    answers = clean_answers(groups, answers)
    times = clean_times(groups, times)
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
        detail={'answers': answers, 'parts': by_part, 'areas': areas, 'mode': mode, 'times': times,
                'section': exam.get('section', 'full'), 'refs': [g['ref'] for g in groups],
                'met': met, 'unsure': [n for n in graded if str(n) in unsure]})
    record_questions(user, groups, answers, times)
    if len(answers) * 2 >= len(graded):      # nộp bài gần như trắng thì không thưởng
        key = 'mixed' if content.MIXED_TEST.match(exam['id']) else exam['id']
        user.profile.award_xp_once(f'toeic:test:{key}', XP['test'], f'TOEIC: hoàn thành {exam["title"]}')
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


# ── Luyện phát âm ─────────────────────────────────────────

def speak_items(words, mode):
    """Dữ liệu cho trang luyện phát âm: đọc từng từ, hoặc đọc câu ví dụ của từ."""
    keys = ('id', 'w', 'pos', 'ipa', 'vi', 'ex', 'ex_vi')
    return [{k: w.get(k, '') for k in keys} for w in words if mode != 'sentence' or w.get('ex')]


def save_speaking(user, ref, title, valid_ids, results, mode='word', seconds=0):
    """
    Lưu một buổi luyện phát âm. Điểm từng mục do trình duyệt chấm (nhận diện giọng nói so với từ mẫu),
    máy chủ chỉ nhận mã từ hợp lệ, mỗi từ một lần, điểm trong khoảng 0-100.
    Trả về lần làm bài, hoặc None nếu không có mục nào hợp lệ.
    """
    valid, scores = set(valid_ids), {}
    for row in results if isinstance(results, list) else []:
        if not isinstance(row, dict) or str(row.get('id')) not in valid:
            continue
        try:
            score = int(row.get('score'))
        except (TypeError, ValueError):
            continue
        scores[str(row['id'])] = min(max(score, 0), 100)
    if not scores:
        return None
    mode = 'sentence' if mode == 'sentence' else 'word'
    passed = sum(1 for s in scores.values() if s >= SPEAK_PASS)
    label = 'câu ví dụ' if mode == 'sentence' else 'từ'
    attempt = PracticeAttempt.objects.create(
        user=user, kind='speak', ref=ref[:40], title=f'Phát âm {label} · {title}'[:120],
        correct=passed, total=len(scores), seconds=min(max(seconds, 0), 86400),
        detail={'mode': mode, 'average': round(sum(scores.values()) / len(scores)), 'scores': scores})
    # Thưởng XP một lần cho mỗi bài và mỗi kiểu luyện, khi đã nói ít nhất nửa số mục
    if len(scores) * 2 >= len(valid):
        user.profile.award_xp_once(f'toeic:speak:{ref}:{mode}', XP['speak'], f'Luyện phát âm: {title}')
    return attempt


# ── Phân tích điểm yếu, sổ câu sai, nhịp làm bài ──────────

def tag_key(tag):
    return TAG_ALIASES.get(tag, tag)


def tag_label(tag):
    return TAG_LABELS.get(tag, tag)


def insights(user, today=None):
    """Tỉ lệ đúng theo Part và theo dạng câu, gộp mọi lần làm; kèm nhịp đọc và số câu trong sổ câu sai."""
    today = today or timezone.localdate()
    rows = QuestionProgress.objects.filter(user=user).values('part', 'tag').annotate(
        right=Sum('correct'), miss=Sum('wrong'), spent=Sum('seconds'), timed=Sum('timed'), questions=Count('id'),
        noted=Count('id', filter=Q(noted=True)))
    parts, tags = {}, {}
    for row in rows:
        part = parts.setdefault(row['part'], {'part': row['part'], 'right': 0, 'miss': 0, 'spent': 0, 'timed': 0,
                                              'questions': 0, 'noted': 0})
        key = (row['part'], tag_key(row['tag']))
        tag = tags.setdefault(key, {'part': row['part'], 'tag': key[1], 'label': tag_label(key[1]), 'right': 0,
                                    'miss': 0, 'questions': 0, 'noted': 0})
        for bucket in (part, tag):
            bucket['right'] += row['right'] or 0
            bucket['miss'] += row['miss'] or 0
            bucket['questions'] += row['questions']
            bucket['noted'] += row['noted']
        part['spent'] += row['spent'] or 0
        part['timed'] += row['timed'] or 0

    def finish(bucket):
        bucket['answered'] = bucket['right'] + bucket['miss']
        bucket['percent'] = round(bucket['right'] / bucket['answered'] * 100) if bucket['answered'] else 0
        return bucket

    part_rows = []
    for number in sorted(parts):
        part = finish(parts[number])
        part.update(title=content.PARTS[number]['title'], area=content.PARTS[number]['area'])
        part['pace'] = round(part['spent'] / part['timed']) if part['timed'] else None
        part['pace_target'] = PACE.get(number)
        part['slow'] = bool(part['pace'] and part['pace_target'] and part['pace'] > part['pace_target'] * 1.1)
        part['tags'] = sorted((finish(t) for (p, _), t in tags.items() if p == number), key=lambda t: (t['percent'], -t['answered']))
        part_rows.append(part)
    ranked = sorted((t for t in tags.values() if t['answered'] >= MIN_TAG_ANSWERS), key=lambda t: (t['percent'], -t['answered']))
    notebook = QuestionProgress.objects.filter(user=user, noted=True)
    reading = {p['part']: p['pace'] for p in part_rows if p['pace'] and p['part'] in PACE}
    projected = sum(reading.get(k, PACE[k]) * content.TEST_BLUEPRINT[k] for k in PACE) if reading else None
    return {
        'parts': part_rows, 'weak': [t for t in ranked if t['percent'] < WEAK_BELOW][:5],
        'strong': [t for t in reversed(ranked) if t['percent'] >= 85][:3],
        'answered': sum(p['answered'] for p in part_rows),
        'notebook': notebook.count(), 'notebook_due': notebook.filter(due__lte=today).count(),
        'projected': projected, 'projected_over': bool(projected and projected > READING_LIMIT),
    }


MIN_TAG_ANSWERS = 4
WEAK_BELOW = 80
DRILL_SIZE = 20


def _take(groups, size=DRILL_SIZE):
    refs, count = [], 0
    for g in groups:
        if count >= size:
            break
        refs.append(g['ref'])
        count += len(g['questions'])
    return refs


def build_drill(user, mode='weak', part=None, tag='', today=None):
    """Chọn các group cho một lượt luyện. Trả về (danh sách ref, tiêu đề).
    weak: các dạng câu đang sai nhiều nhất; tag: một dạng câu cụ thể; due / notebook: câu trong sổ câu sai."""
    today = today or timezone.localdate()
    index = content.question_index()
    mine = {p.qid: p for p in QuestionProgress.objects.filter(user=user)}
    if mode in ('due', 'notebook'):
        noted = [p for p in mine.values() if p.noted and p.qid in index and (mode == 'notebook' or (p.due and p.due <= today))]
        noted.sort(key=lambda p: (p.due or today, -p.wrong))
        groups = list({index[p.qid][0]['ref']: index[p.qid][0] for p in noted}.values())
        return _take(groups), 'Làm lại câu sai đến hạn' if mode == 'due' else 'Làm lại câu trong sổ câu sai'
    if mode == 'tag':
        targets = {(part, tag_key(tag))}
        title = f'Part {part} · {tag_label(tag_key(tag))}'
    else:
        weak = insights(user, today)['weak'][:3]
        targets = {(t['part'], t['tag']) for t in weak}
        title = 'Luyện điểm yếu: ' + ', '.join(f'P{t["part"]} {t["label"].lower()}' for t in weak)
    pool = {}
    for set_ in content.practice_sets():                  # chỉ lấy từ bộ luyện, để dành đề thi cho lần thi thử
        for g in set_['groups']:
            hits = [q for q in g['questions'] if (g['part'], tag_key(q.get('tag') or '')) in targets]
            if hits:
                seen = [mine.get(q['qid']) for q in hits]
                # ưu tiên: câu đang trong sổ câu sai → câu chưa làm → câu từng sai → còn lại
                rank = 0 if any(p and p.noted for p in seen) else 1 if any(p is None for p in seen) else \
                    2 if any(p.wrong for p in seen) else 3
                pool[g['ref']] = (rank, random.random(), g)
    groups = [g for _, _, g in sorted(pool.values(), key=lambda item: item[:2])]
    return _take(groups), title[:120]


def notebook_rows(user, today=None):
    """Các câu đang nằm trong sổ câu sai, câu đến hạn làm lại xếp trước."""
    today = today or timezone.localdate()
    index = content.question_index()
    rows = []
    for p in QuestionProgress.objects.filter(user=user, noted=True).order_by('due', '-wrong'):
        found = index.get(p.qid)
        if not found:
            continue
        group, question = found
        text = question.get('q') or (group.get('image_alt') if group['part'] == 1 else f'Chỗ trống trong: {group["docs"][0].get("title") or "đoạn văn"}' if group.get('docs') else '')
        rows.append({'progress': p, 'part': group['part'], 'source': group['source'], 'text': text,
                     'answer': question['options'][question['answer']], 'label': tag_label(tag_key(p.tag)),
                     'is_due': bool(p.due and p.due <= today),
                     'given': question['options'][p.last_answer] if p.last_answer is not None and p.last_answer < len(question['options']) else ''})
    return rows


def pace_report(groups, times, answers=None):
    """Nhịp làm bài phần đọc của một lần làm: thời gian mỗi câu theo Part so với nhịp cần có, và các câu chậm nhất."""
    if not times:
        return None
    by_part, slow = {}, []
    for g in groups:
        for q in g['questions']:
            spent = times.get(str(q['n']))
            if not spent:
                continue
            bucket = by_part.setdefault(g['part'], {'part': g['part'], 'seconds': 0, 'count': 0})
            bucket['seconds'] += spent
            bucket['count'] += 1
            if g['part'] in PACE:
                slow.append({'n': q['n'], 'part': g['part'], 'seconds': spent, 'over': spent - PACE[g['part']],
                             'ok': answers is not None and str(answers.get(str(q['n']))) == str(q['answer'])})
    rows = []
    for part in sorted(by_part):
        row = by_part[part]
        row['average'] = round(row['seconds'] / row['count'])
        row['target'] = PACE.get(part)
        row['title'] = content.PARTS[part]['title']
        row['slow'] = bool(row['target'] and row['average'] > row['target'] * 1.1)
        row['fast'] = bool(row['target'] and row['average'] < row['target'] * 0.6)
        rows.append(row)
    reading = [r for r in rows if r['target']]
    if not reading:
        return None
    averages = {r['part']: r['average'] for r in reading}
    projected = sum(averages.get(k, PACE[k]) * content.TEST_BLUEPRINT[k] for k in PACE)
    return {'rows': reading, 'projected': projected, 'over': projected > READING_LIMIT, 'limit': READING_LIMIT,
            'slowest': sorted((s for s in slow if s['over'] > 0), key=lambda s: -s['over'])[:6]}


# ── Hiệu chỉnh điểm theo đề chính thức ────────────────────

def calibration(user):
    """Độ lệch giữa điểm đề chính thức và điểm ước tính của đề trong ứng dụng làm gần ngày đó nhất (±45 ngày).
    Trả về {'listening': lệch, 'reading': lệch, 'pairs': số cặp} hoặc None nếu chưa đủ dữ liệu."""
    tests = [a for a in PracticeAttempt.objects.filter(user=user, kind='test')
             if a.detail.get('mode') == 'exam' and a.detail.get('section', 'full') == 'full'
             and (a.detail.get('areas') or {}).get('listening', {}).get('total') == 100
             and len(a.detail.get('answers') or {}) >= 150]
    pairs = []
    for official in OfficialScore.objects.filter(user=user):
        near = [a for a in tests if abs((timezone.localtime(a.created_at).date() - official.date).days) <= 45]
        if not near:
            continue
        mock = min(near, key=lambda a: abs((timezone.localtime(a.created_at).date() - official.date).days))
        pairs.append((official.listening - mock.detail['areas']['listening']['score'],
                      official.reading - mock.detail['areas']['reading']['score']))
    if not pairs:
        return None
    mean = lambda values: int(round(sum(values) / len(values) / 5) * 5)
    return {'listening': mean([p[0] for p in pairs]), 'reading': mean([p[1] for p in pairs]), 'pairs': len(pairs)}


def calibrated(areas, offsets):
    """Điểm một đề sau khi cộng độ lệch hiệu chỉnh, giữ trong thang 5–495 mỗi phần."""
    if not offsets or not areas:
        return None
    clamp = lambda value: max(5, min(495, value))
    listening = clamp(areas['listening']['score'] + offsets['listening']) if areas['listening']['total'] else 0
    reading = clamp(areas['reading']['score'] + offsets['reading']) if areas['reading']['total'] else 0
    return {'listening': listening, 'reading': reading, 'total': listening + reading}


# ── Kế hoạch hằng ngày theo ngày thi ──────────────────────

def study_phase(days_left):
    if days_left is None:
        return {'key': 'open', 'name': 'Chưa đặt ngày thi', 'note': 'Đặt ngày thi để kế hoạch tự chia theo số ngày còn lại.'}
    if days_left < 0:
        return {'key': 'past', 'name': 'Ngày thi đã qua', 'note': 'Đặt ngày thi mới để lập lại kế hoạch.'}
    if days_left <= 1:
        return {'key': 'rest', 'name': 'Giữ sức', 'note': 'Chỉ ôn nhẹ từ đến hạn và xem lại sổ câu sai, ngủ đủ.'}
    if days_left <= 14:
        return {'key': 'sprint', 'name': 'Nước rút', 'note': 'Mỗi tuần 2 đề đủ giờ, thời gian còn lại dành cho sổ câu sai.'}
    if days_left <= 56:
        return {'key': 'push', 'name': 'Tăng tốc', 'note': 'Mỗi tuần 1 đề đủ giờ, mỗi ngày một Part trọng tâm và luyện điểm yếu.'}
    return {'key': 'base', 'name': 'Nền tảng', 'note': 'Ưu tiên ngữ pháp, từ vựng và làm hết các bộ luyện theo Part.'}


def daily_plan(user, profile, today=None):
    """Việc cần làm hôm nay: lấy từ tuần hiện tại của lộ trình, cộng với từ đến hạn và câu sai đến hạn."""
    from . import roadmap

    today = today or timezone.localdate()
    days_left = (profile.exam_date - today).days if profile.exam_date else None
    phase = study_phase(days_left)
    plan = roadmap.build(user, profile, today)
    week = plan['current']
    kinds = set(PracticeAttempt.objects.filter(user=user, created_at__date=today).values_list('kind', flat=True))
    resting = phase['key'] == 'rest'
    tasks = []

    def add(key, icon, tone, title, sub, url, done=False, minutes=0):
        tasks.append({'key': key, 'icon': icon, 'tone': tone, 'title': title, 'sub': sub, 'url': url, 'done': done,
                      'minutes': minutes})

    words = WordProgress.objects.filter(user=user)
    due = words.filter(due__lte=today).count()
    if due or 'vocab' in kinds:
        add('due', 'bi-arrow-repeat', 'warning', f'Ôn {due} từ đến hạn' if due else 'Đã ôn hết từ đến hạn',
            'Ôn đúng ngày thì nhớ lâu hơn nhiều so với học dồn.', reverse('toeic:vocab_review') + '?scope=due',
            done=not due, minutes=min(20, math.ceil(due / 4)))

    vocab = plan['vocab']
    quota, topic, new_today = vocab['per_day'], vocab['next_topic'], vocab['learned_today']
    if not resting and topic and quota and (week['vocab']['count'] or plan['assumed'] or new_today):
        if due >= DUE_BACKLOG and new_today == 0:
            add('new', 'bi-pause-circle', 'secondary', 'Tạm ngừng học từ mới',
                f'Đang dồn {due} từ đến hạn. Ôn bớt xuống dưới {DUE_BACKLOG} từ rồi mới học thêm.',
                reverse('toeic:vocab_review') + '?scope=due', done=False)
        else:
            add('new', 'bi-plus-circle', 'success', f'Học {quota} từ mới · {topic["title_vi"]}',
                f'Hôm nay đã học {new_today}/{quota} từ. Còn {vocab["remaining"]} từ của chặng {" và ".join(vocab["levels"])}.',
                reverse('toeic:vocab_learn', args=[topic['id']]), done=new_today >= quota, minutes=math.ceil(quota / 2))

    if not resting:
        heard = bool(kinds & {'part1', 'part2', 'part3', 'part4', 'dictation'})
        read = bool(kinds & {'part5', 'part6', 'part7'})
        for track, key, label, icon, done in (('listening', 'listen', 'Nghe', 'bi-headphones', heard),
                                              ('reading', 'read', 'Đọc', 'bi-book', read)):
            entry, in_week = roadmap.next_item(plan, track)
            parts = [n for n, meta in content.PARTS.items() if meta['area'] == track]
            best = best_by_ref(user, [f'part{n}' for n in parts])
            redo = min((a for a in best.values() if a.percent < 90 and content.practice_set(a.ref)), key=lambda a: a.percent, default=None)
            if entry and in_week:
                add(key, icon, 'info', f'{label} hôm nay: {entry["title"]}', entry['sub'], entry['url'], done=done, minutes=entry['minutes'])
            elif redo:                                # hết bài mới của tuần: làm lại bộ điểm thấp nhất thay vì học vượt
                add(key, icon, 'info', f'{label} hôm nay: làm lại {redo.title}',
                    f'Lần tốt nhất mới đúng {redo.percent}%. Bài mới của tuần này đã xong.',
                    reverse('toeic:practice', args=[redo.ref]), done=done, minutes=20)
            elif entry:
                add(key, icon, 'info', f'{label} hôm nay: {entry["title"]}',
                    entry['sub'] + ' · đã xong phần của tuần này, làm trước bài tuần sau', entry['url'], done=done, minutes=entry['minutes'])
            else:
                add(key, icon, 'info', f'{label} hôm nay: luyện lại dạng câu yếu nhất',
                    'Đã làm hết bộ luyện: chọn dạng câu đang đúng thấp nhất ở trang Điểm yếu.',
                    reverse('toeic:insights'), done=done or 'drill' in kinds, minutes=20)

    notebook_due = QuestionProgress.objects.filter(user=user, noted=True, due__lte=today).count()
    if notebook_due:
        add('notebook', 'bi-journal-x', 'danger', f'Làm lại {notebook_due} câu sai đến hạn',
            'Làm đúng 2 lần liên tiếp thì câu ra khỏi sổ câu sai.', reverse('toeic:drill') + '?mode=due', minutes=min(25, notebook_due * 2))

    if not resting:
        for track, key, icon, kind in (('grammar', 'grammar', 'bi-journal-text', 'grammar'), ('skill', 'skill', 'bi-puzzle', 'skill')):
            entry, in_week = roadmap.next_item(plan, track)
            if entry and in_week:
                add(key, icon, 'primary', entry['title'], f'{entry["sub"]} · thuộc phần việc của tuần này',
                    entry['url'], done=kind in kinds, minutes=entry['minutes'])
        exam, in_week = roadmap.next_item(plan, 'test')
        if exam and in_week:
            add('test', 'bi-stopwatch', 'primary', f'Đề của tuần: {exam["title"]}',
                f'{exam["sub"]}. Chọn một ngày rảnh trọn 2 giờ trong tuần này.', exam['url'], done=False, minutes=0)
        weak = insights(user, today)['weak']
        if weak:
            top = weak[0]
            add('weak', 'bi-crosshair', 'danger', f'Luyện điểm yếu: Part {top["part"]} · {top["label"].lower()}',
                f'Đang đúng {top["percent"]}% trong {top["answered"]} lượt trả lời.', reverse('toeic:drill') + '?mode=weak',
                done='drill' in kinds and not notebook_due, minutes=20)

    return {'phase': phase, 'stage': week['stage_meta'], 'week': week, 'days_left': days_left, 'tasks': tasks,
            'done': sum(1 for t in tasks if t['done']), 'minutes': sum(t['minutes'] for t in tasks if not t['done']),
            'new_quota': quota, 'assumed': plan['assumed'], 'weeks': len(plan['weeks'])}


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
            'best_test': max((a for a in tests if a.detail.get('section', 'full') == 'full'),
                             key=lambda a: a.score or 0, default=None),
            'days': days, 'week_questions': sum(by_day.values()), 'streak': streak}


# ── Diễn biến điểm theo thời gian ─────────────────────────

def score_history(user, profile=None, today=None):
    """
    Điểm ước tính của các đề thi thử đủ 200 câu (cộng hiệu chỉnh nếu có đề chính thức) và điểm các đề chính thức,
    xếp theo ngày, kèm điểm mục tiêu và ngày thi để vẽ biểu đồ. None khi chưa có điểm nào.
    """
    today = today or timezone.localdate()
    offsets = calibration(user)
    mocks = []
    for attempt in PracticeAttempt.objects.filter(user=user, kind='test', score__isnull=False).order_by('created_at'):
        if attempt.detail.get('section', 'full') != 'full':
            continue
        fixed = calibrated(attempt.detail.get('areas'), offsets)
        mocks.append({'date': timezone.localtime(attempt.created_at).date(),
                      'score': fixed['total'] if fixed else attempt.score, 'title': attempt.title})
    officials = [{'date': o.date, 'score': o.total, 'title': o.note or 'Đề chính thức'}
                 for o in OfficialScore.objects.filter(user=user).order_by('date', 'id')]
    if not (mocks or officials):
        return None
    exam_date = profile.exam_date if profile and profile.exam_date and profile.exam_date >= today else None
    latest = max(mocks + officials, key=lambda p: p['date'])
    target = profile.target_score if profile else None
    return {
        'mocks': mocks, 'officials': officials, 'calibrated': bool(offsets),
        'target': target, 'exam_date': exam_date, 'latest': latest,
        'gap': target - latest['score'] if target else None,
        'first': (mocks + officials)[0] if len(mocks + officials) > 1 else None,
    }


def score_chart(history):
    """Dữ liệu cho Chart.js: một trục ngày chung (thêm ngày thi ở cuối nếu có), giá trị null ở ngày không có điểm."""
    days = sorted({p['date'] for p in history['mocks'] + history['officials']}
                  | ({history['exam_date']} if history['exam_date'] else set()))
    mocks = {p['date']: p['score'] for p in history['mocks']}
    officials = {p['date']: p['score'] for p in history['officials']}
    return {
        'labels': [('Thi ' if d == history['exam_date'] else '') + d.strftime('%d/%m') for d in days],
        'mocks': [mocks.get(d) for d in days],
        'officials': [officials.get(d) for d in days],
        'target': history['target'],
    }
