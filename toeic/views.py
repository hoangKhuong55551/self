import json
import random
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import audio, content, services
from .models import LessonProgress, OfficialScore, PracticeAttempt, ToeicProfile, WordProgress


def _payload(request):
    try:
        data = json.loads(request.body or b'{}')
    except ValueError:
        return {}
    return data if isinstance(data, dict) else {}


def _seconds(data):
    try:
        return int(data.get('seconds') or 0)
    except (TypeError, ValueError):
        return 0


def _or_404(value):
    if value is None:
        raise Http404
    return value


def _target_level(score):
    """Chặng từ vựng ứng với điểm mục tiêu."""
    return 'lv1' if score <= 300 else 'lv2' if score <= 600 else 'lv3'


# ── Tổng quan ─────────────────────────────────────────────

@login_required
def home(request):
    profile, _ = ToeicProfile.objects.get_or_create(user=request.user)
    if request.method == 'POST':
        try:
            target = int(request.POST.get('target_score') or 0)
            daily = int(request.POST.get('daily_new_words') or profile.daily_new_words)
            raw_date = request.POST.get('exam_date') or ''
            exam_date = date.fromisoformat(raw_date) if raw_date else None
        except ValueError:
            messages.error(request, 'Điểm mục tiêu hoặc ngày thi không hợp lệ.')
            return redirect('toeic:home')
        if not 10 <= target <= 990:
            messages.error(request, 'Điểm mục tiêu phải nằm trong khoảng 10–990.')
            return redirect('toeic:home')
        profile.target_score = target // 5 * 5
        profile.exam_date = exam_date
        profile.daily_new_words = min(max(daily, 5), 60)
        profile.save()
        messages.success(request, 'Đã lưu mục tiêu. Đây là lộ trình học tới ngày thi của bạn.' if exam_date
                         else 'Đã lưu mục tiêu. Đặt thêm ngày thi để lộ trình chia đúng theo số ngày còn lại.')
        return redirect('toeic:roadmap')

    today = timezone.localdate()
    summary = services.home_summary(request.user, today)
    plan = services.daily_plan(request.user, profile, today)
    days_left = plan['days_left']
    history = services.score_history(request.user, profile, today)
    return render(request, 'toeic/home.html', {
        'history': history, 'score_chart': services.score_chart(history) if history else None,
        'profile': profile, 'summary': summary, 'plan': plan, 'todo': plan['tasks'], 'days_left': days_left,
        'offsets': services.calibration(request.user),
        'levels': summary['levels'], 'target_level': _target_level(profile.target_score),
        'gap': profile.target_score - summary['best_test'].score if summary['best_test'] else None,
        'recent': PracticeAttempt.objects.filter(user=request.user)[:8],
    })


@login_required
def history(request):
    attempts = PracticeAttempt.objects.filter(user=request.user)
    kind = request.GET.get('kind', '')
    if kind == 'listening':
        attempts = attempts.filter(kind__in=['part1', 'part2', 'part3', 'part4', 'dictation'])
    elif kind == 'reading':
        attempts = attempts.filter(kind__in=['part5', 'part6', 'part7'])
    elif kind in ('test', 'vocab', 'grammar', 'drill', 'skill', 'speak'):
        attempts = attempts.filter(kind=kind)
    page = Paginator(attempts, 30).get_page(request.GET.get('page'))
    return render(request, 'toeic/history.html', {'page': page, 'kind': kind})


# ── Ngữ pháp ──────────────────────────────────────────────

@login_required
def grammar_list(request):
    overview = services.grammar_overview(request.user)
    show = request.GET.get('show', '')
    if show in ('starred', 'done', 'todo'):
        for group in overview['groups']:
            group['items'] = [
                i for i in group['items']
                if (show == 'starred' and i['progress'] and i['progress'].starred)
                or (show == 'done' and i['progress'] and i['progress'].is_completed)
                or (show == 'todo' and not (i['progress'] and i['progress'].is_completed))]
        overview['groups'] = [g for g in overview['groups'] if g['items']]
    return render(request, 'toeic/grammar_list.html', {'overview': overview, 'show': show})


def _lesson_context(request, lesson_id):
    lesson = _or_404(content.grammar_lesson(lesson_id))
    lessons = content.grammar_lessons()
    index = lessons.index(lesson)
    progress = LessonProgress.objects.filter(user=request.user, lesson_id=lesson_id).first()
    return {'lesson': lesson, 'progress': progress,
            'prev': lessons[index - 1] if index else None,
            'next': lessons[index + 1] if index + 1 < len(lessons) else None,
            'counts': {k: sum(1 for e in lesson['exercises'] if e['type'] == k) for k in ('mcq', 'fill', 'error', 'order')}}


@login_required
def grammar_lesson(request, lesson_id):
    return render(request, 'toeic/grammar_lesson.html', _lesson_context(request, lesson_id))


@login_required
def grammar_practice(request, lesson_id):
    context = _lesson_context(request, lesson_id)
    context['submit_url'] = reverse('toeic:grammar_submit', args=[lesson_id])
    return render(request, 'toeic/grammar_practice.html', context)


@login_required
@require_POST
def grammar_submit(request, lesson_id):
    lesson = _or_404(content.grammar_lesson(lesson_id))
    answers = _payload(request).get('answers')
    if not isinstance(answers, list):
        return JsonResponse({'ok': False, 'error': 'Thiếu câu trả lời.'}, status=400)
    progress, results = services.save_lesson_result(request.user, lesson, answers)
    return JsonResponse({'ok': True, 'results': results, 'correct': sum(results), 'total': len(results),
                         'best': progress.best_correct, 'completed': progress.is_completed})


@login_required
def grammar_mix(request, level):
    """Luyện trộn: 20 câu ngẫu nhiên từ mọi chủ đề của một chặng, có tính giờ."""
    if level not in content.LEVELS:
        raise Http404
    refs, exercises = services.build_mix(level)
    meta = content.SECTIONS[level]
    here = reverse('toeic:grammar_mix', args=[level])
    return render(request, 'toeic/grammar_practice.html', {
        'lesson': {'title': f'Luyện trộn ngữ pháp · {meta["band"]}', 'exercises': exercises},
        'submit_url': reverse('toeic:grammar_mix_submit', args=[level]) + '?refs=' + ','.join(refs),
        'mix': True, 'back_url': reverse('toeic:grammar') + '#' + level, 'next_url': here,
    })


@login_required
@require_POST
def grammar_mix_submit(request, level):
    if level not in content.LEVELS:
        raise Http404
    data = _payload(request)
    refs = [r for r in request.GET.get('refs', '').split(',') if r][:60]
    answers = data.get('answers')
    if not isinstance(answers, list) or not refs or any(content.exercise_by_ref(r) is None for r in refs):
        return JsonResponse({'ok': False, 'error': 'Thiếu câu trả lời.'}, status=400)
    results = services.save_mix_result(request.user, level, refs, answers, _seconds(data))
    return JsonResponse({'ok': True, 'results': results, 'correct': sum(results), 'total': len(results)})


@login_required
@require_POST
def grammar_flag(request, lesson_id):
    """Gắn/bỏ sao một bài, hoặc đánh dấu đã đọc xong lý thuyết."""
    _or_404(content.grammar_lesson(lesson_id))
    progress, _ = LessonProgress.objects.get_or_create(user=request.user, lesson_id=lesson_id)
    action = request.POST.get('action') or _payload(request).get('action')
    if action == 'star':
        progress.starred = not progress.starred
    elif action == 'theory':
        progress.theory_done = True
    else:
        return JsonResponse({'ok': False}, status=400)
    progress.save()
    if request.headers.get('X-Requested-With') == 'XMLHttpRequest':
        return JsonResponse({'ok': True, 'starred': progress.starred, 'theory_done': progress.theory_done})
    if action == 'theory':
        return redirect('toeic:grammar_practice', lesson_id=lesson_id)
    return redirect(request.POST.get('next') or reverse('toeic:grammar_lesson', args=[lesson_id]))


# ── Từ vựng ───────────────────────────────────────────────

REVIEW_SCOPES = {'all': 'Từ đã học', 'topic': 'Mọi từ của chủ đề', 'due': 'Từ đến hạn ôn',
                 'hard': 'Từ dễ quên', 'starred': 'Từ đã gắn sao'}


@login_required
def vocab_home(request):
    stats = services.vocab_stats(request.user)
    profile, _ = ToeicProfile.objects.get_or_create(user=request.user)
    return render(request, 'toeic/vocab_home.html', {
        'stats': stats, 'levels': stats['levels'], 'target_level': _target_level(profile.target_score),
    })


@login_required
def vocab_level(request, level):
    """Một chặng theo mức điểm (0–300+, 300–600, 600–900+) với các bộ từ của chặng đó."""
    if level not in content.LEVELS:
        raise Http404
    stats = services.vocab_stats(request.user)
    section = next(s for s in stats['levels'] if s['key'] == level)
    upcoming = next((t for t in section['topics'] if t['stat']['learned'] < t['stat']['total']), None)
    return render(request, 'toeic/vocab_level.html', {
        'stats': stats, 's': section, 'next_topic': upcoming,
    })


def _topic_words(user, topic):
    progress = {p.word_id: p for p in WordProgress.objects.filter(user=user, topic_id=topic['id'])}
    return [{'word': w, 'progress': progress.get(w['id'])} for w in topic['words']]


@login_required
def vocab_topic(request, topic_id):
    topic = _or_404(content.vocab_topic(topic_id))
    words = _topic_words(request.user, topic)
    siblings = content.section_topics(topic['section'])
    index = siblings.index(topic)
    learned = sum(1 for w in words if w['progress'])
    return render(request, 'toeic/vocab_topic.html', {
        'topic': topic, 'section': content.SECTIONS[topic['section']], 'words': words, 'learned': learned,
        'back_url': (reverse('toeic:vocab_level', args=[topic['section']]) if topic['section'] in content.LEVELS
                     else reverse('toeic:vocab') + '#' + topic['section']),
        'percent': round(learned / len(words) * 100) if words else 0,
        'prev': siblings[index - 1] if index else None,
        'next': siblings[index + 1] if index + 1 < len(siblings) else None,
    })


@login_required
def vocab_learn(request, topic_id):
    topic = _or_404(content.vocab_topic(topic_id))
    if request.method == 'POST':
        ids = _payload(request).get('ids')
        if not isinstance(ids, list):
            return JsonResponse({'ok': False}, status=400)
        valid = {w['id'] for w in topic['words']}
        added = services.mark_learned(request.user, [str(i) for i in ids if str(i) in valid])
        return JsonResponse({'ok': True, 'added': added})
    known = set(WordProgress.objects.filter(user=request.user, topic_id=topic_id).values_list('word_id', flat=True))
    only_new = request.GET.get('all') != '1' and len(known) < len(topic['words'])
    words = [w for w in topic['words'] if not only_new or w['id'] not in known]
    return render(request, 'toeic/vocab_learn.html', {
        'topic': topic, 'section': content.SECTIONS[topic['section']],
        'cards': [{k: w[k] for k in ('id', 'w', 'pos', 'ipa', 'vi', 'ex', 'ex_vi')} for w in words],
        'review_url': reverse('toeic:vocab_review') + f'?scope=topic&topic={topic_id}',
    })


def speak_response(request, *, ref, title, words):
    """POST của trang luyện phát âm (dùng chung cho TOEIC và tiếng Anh chuyên ngành)."""
    data = _payload(request)
    attempt = services.save_speaking(request.user, ref, title, [w['id'] for w in words], data.get('results'),
                                     mode=data.get('mode'), seconds=_seconds(data))
    if attempt is None:
        return JsonResponse({'ok': False}, status=400)
    return JsonResponse({'ok': True, 'passed': attempt.correct, 'total': attempt.total,
                         'average': attempt.detail['average']})


@login_required
def vocab_speak(request, topic_id):
    topic = _or_404(content.vocab_topic(topic_id))
    if request.method == 'POST':
        return speak_response(request, ref=topic_id, title=topic['title_vi'], words=topic['words'])
    mode = 'sentence' if request.GET.get('mode') == 'sentence' else 'word'
    return render(request, 'toeic/speak.html', {
        'topic': topic, 'section': content.SECTIONS[topic['section']], 'mode': mode,
        'items': services.speak_items(topic['words'], mode), 'pass_score': services.SPEAK_PASS,
    })


@login_required
def vocab_review(request):
    if request.method == 'POST':
        results = _payload(request).get('results')
        if not isinstance(results, list):
            return JsonResponse({'ok': False}, status=400)
        correct, total = services.save_quiz_result(request.user, [r for r in results if isinstance(r, dict)])
        return JsonResponse(services.review_response(request.user, correct, total))
    if 'scope' not in request.GET:                        # chưa chọn gì: trang chọn phạm vi ôn tập
        return render(request, 'toeic/vocab_review_setup.html', {'stats': services.vocab_stats(request.user)})
    scope = request.GET.get('scope')
    if scope not in REVIEW_SCOPES:
        scope = 'due'
    topics = [t for t in dict.fromkeys(request.GET.getlist('topic')) if content.vocab_topic(t)]
    section = request.GET.get('section', '')
    try:
        size = min(max(int(request.GET.get('size', services.QUIZ_SIZE)), 5), 60)
    except ValueError:
        size = services.QUIZ_SIZE
    title = REVIEW_SCOPES[scope]
    if len(topics) == 1:
        title = content.vocab_topic(topics[0])['title_vi'] + (f' · {title.lower()}' if scope != 'topic' else '')
    elif topics:
        title = f'{len(topics)} chủ đề · {title.lower()}'
    elif section in content.SECTIONS:
        title = f'{content.SECTIONS[section]["title"]} · {title.lower()}'
    return render(request, 'toeic/vocab_review.html', {
        'title': title, 'scope': scope, 'need_topic': scope == 'topic' and not topics and section not in content.SECTIONS,
        'questions': services.build_quiz(request.user, scope, '', section, size, topics),
    })


@login_required
@require_POST
def word_learned(request):
    """Tick/bỏ tick "đã học" cho một từ."""
    data = _payload(request)
    word = content.word_index().get(str(data.get('id', '')))
    if word is None:
        return JsonResponse({'ok': False}, status=404)
    if data.get('learned'):
        services.mark_learned(request.user, [word['id']])
    else:
        services.unmark_learned(request.user, word['id'])
    count = WordProgress.objects.filter(user=request.user, topic_id=word['topic_id']).count()
    return JsonResponse({'ok': True, 'learned': bool(data.get('learned')), 'topic_learned': count})


@login_required
def vocab_words(request, scope):
    """Danh sách từ dễ quên hoặc từ đã gắn sao."""
    if scope not in ('hard', 'starred'):
        raise Http404
    index = content.word_index()
    rows = WordProgress.objects.filter(user=request.user, **{scope: True}).order_by('-wrong', 'word_id')
    words = [{'word': index[p.word_id], 'progress': p} for p in rows if p.word_id in index]
    return render(request, 'toeic/vocab_words.html', {'words': words, 'scope': scope})


@login_required
@require_POST
def word_star(request):
    word_id = str(_payload(request).get('id', ''))
    word = content.word_index().get(word_id)
    if word is None:
        return JsonResponse({'ok': False}, status=404)
    progress = WordProgress.objects.filter(user=request.user, word_id=word_id).first()
    if progress is None:
        return JsonResponse({'ok': False, 'error': 'Hãy học từ này trước khi gắn sao.'}, status=400)
    progress.starred = not progress.starred
    progress.save(update_fields=['starred'])
    return JsonResponse({'ok': True, 'starred': progress.starred})


# ── Nghe & Đọc ────────────────────────────────────────────

@login_required
def area(request, area):
    if area not in ('listening', 'reading'):
        raise Http404
    context = {'area': area, 'parts': services.area_overview(request.user, area)}
    if area == 'listening':
        best = services.best_by_ref(request.user, ['dictation'])
        context['dictations'] = [{'lesson': d, 'best': best.get(d['id'])} for d in content.dictations()]
    return render(request, 'toeic/area.html', context)


@login_required
def practice(request, set_id):
    practice_set = _or_404(content.practice_set(set_id))
    if request.method == 'POST':
        data = _payload(request)
        answers = data.get('answers') if isinstance(data.get('answers'), dict) else {}
        attempt = services.save_set_attempt(request.user, practice_set, answers, _seconds(data), data.get('times'))
        return JsonResponse({'ok': True, 'url': reverse('toeic:attempt', args=[attempt.pk])})
    siblings = content.part_sets(practice_set['part'])
    index = siblings.index(practice_set)
    return render(request, 'toeic/player.html', {
        'set': practice_set, 'part': content.PARTS[practice_set['part']],
        'groups': content.client_groups(practice_set['groups'], practice_set['part']),
        'next': siblings[index + 1] if index + 1 < len(siblings) else None,
    })


@login_required
def dictation(request, dictation_id):
    lesson = _or_404(content.dictation(dictation_id))
    if request.method == 'POST':
        data = _payload(request)
        typed = data.get('typed') if isinstance(data.get('typed'), list) else []
        attempt = services.save_dictation_attempt(request.user, lesson, typed, _seconds(data))
        return JsonResponse({'ok': True, 'url': reverse('toeic:attempt', args=[attempt.pk])})
    return render(request, 'toeic/dictation.html', {'lesson': lesson, 'items': content.dictation_items(lesson)})


# ── Luyện đề ──────────────────────────────────────────────

@login_required
def test_list(request):
    best = services.best_by_ref(request.user, ['test'])
    exams = [{'exam': e, 'best': best.get(e['id'])} for e in content.tests()]
    attempts = PracticeAttempt.objects.filter(user=request.user, kind='test')[:10]
    bank = {n: sum(s['count'] for s in content.part_sets(n)) for n in content.PARTS}
    return render(request, 'toeic/tests.html', {
        'exams': exams, 'attempts': attempts, 'bank': sum(bank.values()),
        'offsets': services.calibration(request.user),
    })


@login_required
def test_mix(request):
    """Tạo một đề ghép ngẫu nhiên mới từ ngân hàng bộ luyện rồi chuyển tới trang làm bài."""
    prefix = 'mixr' if request.GET.get('section') == 'reading' else 'mix'
    test_id = f'{prefix}-{random.randint(1000, 999999)}'
    url = reverse('toeic:test_take', args=[test_id])
    seen = services.seen_groups(request.user)
    query = ['refs=' + ','.join(content.fresh_refs(test_id, seen))] if seen else []      # chưa làm câu nào: mã số là đủ
    if request.GET.get('mode') == 'free':
        query.append('mode=free')
    return redirect(url + ('?' + '&'.join(query) if query else ''))


@login_required
def test_take(request, test_id):
    refs = request.GET.get('refs', '')
    exam = _or_404(content.mixed_from_refs(test_id, refs.split(',')) if refs else content.test(test_id))
    if request.method == 'POST':
        data = _payload(request)
        answers = data.get('answers') if isinstance(data.get('answers'), dict) else {}
        unsure = {str(n) for n in data['unsure']} if isinstance(data.get('unsure'), list) else set()
        mode = 'free' if data.get('mode') == 'free' else 'exam'
        attempt = services.save_test_attempt(request.user, exam, answers, _seconds(data), mode, data.get('times'), unsure)
        return JsonResponse({'ok': True, 'url': reverse('toeic:attempt', args=[attempt.pk])})
    mode = 'free' if request.GET.get('mode') == 'free' else 'exam'
    return render(request, 'toeic/test_take.html', {
        'exam': exam, 'mode': mode, 'refs': refs,
        'groups': content.client_groups(content.test_groups(exam), with_keys=False),
    })


# ── Xem lại một lần làm bài ───────────────────────────────

def _review_groups(groups, answers, default_part=None, times=None, unsure=()):
    review = []
    times = times or {}
    for g in groups:
        part = g.get('part', default_part)
        questions = []
        for q in g['questions']:
            chosen = answers.get(str(q['n']))
            questions.append({
                'n': q['n'], 'q': q.get('q', ''), 'explain': q.get('explain', ''),
                'tag': services.tag_label(services.tag_key(q['tag'])) if q.get('tag') else '',
                'seconds': times.get(str(q['n'])),
                'slow': bool(times.get(str(q['n'])) and part in services.PACE and times[str(q['n'])] > services.PACE[part] * 1.5),
                'unsure': q['n'] in unsure, 'skipped': chosen is None, 'ok': chosen == q['answer'],
                'options': [{'text': text, 'letter': 'ABCD'[i], 'correct': i == q['answer'], 'chosen': i == chosen}
                            for i, text in enumerate(q['options'])],
            })
        review.append({
            'part': part, 'title': g.get('title', ''), 'image': g.get('image', ''), 'image_alt': g.get('image_alt', ''),
            'audio': g.get('audio', []), 'questions': questions, 'ref': g.get('ref', ''),
            'lines': audio.client_lines(g) if part and part <= 4 and g.get('ref') else [],
            'docs': [{'kind': content.DOC_LABELS.get(d['kind'], d['kind']), 'title': d.get('title', ''), 'text': d['text']}
                     for d in g.get('docs', [])],
            'wrong': sum(1 for q in questions if not q['ok']),
        })
    return review


@login_required
def attempt(request, pk):
    item = get_object_or_404(PracticeAttempt, pk=pk, user=request.user)
    context = {'attempt': item, 'show': request.GET.get('show', '')}
    answers = item.detail.get('answers') or {}
    times = item.detail.get('times') or {}
    if item.kind == 'test':
        exam = content.test(item.ref)
        if exam:
            groups = content.test_groups(exam)
            if content.MIXED_TEST.match(item.ref) and item.detail.get('refs'):
                groups = content.collection(item.detail['refs'], groups[0]['first'] if groups else 1)   # đề ghép: đúng các câu đã làm
            context['exam'] = exam
            context['review'] = _review_groups(groups, answers, times=times, unsure=item.detail.get('unsure') or ())
            context['met_percent'] = round(item.detail.get('met', 0) / item.total * 100) if item.total else 0
            context['unsure_count'] = len(item.detail.get('unsure') or ())
            context['pace'] = services.pace_report(groups, times, answers)
            context['section'] = item.detail.get('section', 'full')
            context['calibrated'] = services.calibrated(item.detail.get('areas'), services.calibration(request.user))
            context['parts'] = [{**content.PARTS[p['part']], 'part': p['part'],
                                 **item.detail.get('parts', {}).get(str(p['part']), {'correct': 0, 'total': p['count']})}
                                for p in exam['parts']]
            for part in context['parts']:
                part['percent'] = round(part['correct'] / part['total'] * 100) if part['total'] else 0
            context['areas'] = item.detail.get('areas', {})
            profile = ToeicProfile.objects.filter(user=request.user).first()
            context['target'] = profile.target_score if profile else None
    elif item.kind.startswith('part'):
        practice_set = content.practice_set(item.ref)
        if practice_set:
            context['set'] = practice_set
            context['review'] = _review_groups(practice_set['groups'], answers, practice_set['part'], times)
            context['pace'] = services.pace_report(practice_set['groups'], times, answers)
            context['retry_url'] = reverse('toeic:practice', args=[practice_set['id']])
            siblings = content.part_sets(practice_set['part'])
            index = siblings.index(practice_set)
            context['next'] = siblings[index + 1] if index + 1 < len(siblings) else None
    elif item.kind == 'drill':
        groups = content.collection(item.detail.get('refs') or [])
        context['review'] = _review_groups(groups, answers, times=times)
        context['pace'] = services.pace_report(groups, times, answers)
        context['retry_url'] = reverse('toeic:insights')
        context['retry_label'] = 'Về trang phân tích'
    elif item.kind == 'dictation':
        lesson = content.dictation(item.ref)
        if lesson:
            typed = item.detail.get('typed') or []
            rows = []
            for i, sentence in enumerate(lesson['items']):
                value = typed[i] if i < len(typed) else ''
                hit, size = services.grade_dictation(sentence['text'], value)
                rows.append({'text': sentence['text'], 'vi': sentence.get('vi', ''), 'typed': value, 'hit': hit, 'size': size,
                             'src': content.dictation_items(lesson)[i].get('src', ''),
                             'ok': hit == size and len(services.normalize(value).split()) == size})
            context['dictation'] = lesson
            context['rows'] = rows
            context['retry_url'] = reverse('toeic:dictation', args=[lesson['id']])
    if context.get('review') and context['show'] in ('wrong', 'unsure'):
        for group in context['review']:
            for q in group['questions']:
                q['hidden'] = q['ok'] if context['show'] == 'wrong' else not q['unsure']
            group['hidden'] = all(q['hidden'] for q in group['questions'])
    return render(request, 'toeic/attempt.html', context)


# ── Lộ trình tới ngày thi ─────────────────────────────────

@login_required
def roadmap_view(request):
    from . import roadmap
    profile, _ = ToeicProfile.objects.get_or_create(user=request.user)
    plan = roadmap.build(request.user, profile)
    show_all = request.GET.get('all') == '1'
    return render(request, 'toeic/roadmap.html', {
        'profile': profile, 'plan': plan, 'show_all': show_all,
        'weeks': plan['weeks'] if show_all else plan['weeks'][:4], 'hidden': max(0, len(plan['weeks']) - 4),
    })


# ── Phân tích điểm yếu, sổ câu sai, luyện theo dạng câu ───

@login_required
def insights(request):
    if request.method == 'POST':
        if request.POST.get('delete'):
            OfficialScore.objects.filter(user=request.user, pk=request.POST['delete']).delete()
            return redirect(reverse('toeic:insights') + '#calibration')
        try:
            listening, reading = int(request.POST.get('listening') or 0), int(request.POST.get('reading') or 0)
            taken = date.fromisoformat(request.POST.get('date') or '')
        except ValueError:
            messages.error(request, 'Điểm hoặc ngày làm đề không hợp lệ.')
            return redirect(reverse('toeic:insights') + '#calibration')
        if not (5 <= listening <= 495 and 5 <= reading <= 495) or taken > timezone.localdate():
            messages.error(request, 'Mỗi phần phải từ 5 đến 495 điểm và ngày làm không ở tương lai.')
            return redirect(reverse('toeic:insights') + '#calibration')
        OfficialScore.objects.create(user=request.user, date=taken, listening=listening // 5 * 5, reading=reading // 5 * 5,
                                     note=(request.POST.get('note') or '')[:120])
        messages.success(request, 'Đã lưu điểm đề chính thức.')
        return redirect(reverse('toeic:insights') + '#calibration')
    data = services.insights(request.user)
    return render(request, 'toeic/insights.html', {
        'data': data, 'pace': services.PACE, 'official': OfficialScore.objects.filter(user=request.user)[:10],
        'offsets': services.calibration(request.user), 'today': timezone.localdate(),
        'projected_minutes': round(data['projected'] / 60) if data['projected'] else None,
    })


@login_required
def notebook(request):
    rows = services.notebook_rows(request.user)
    part = request.GET.get('part', '')
    if part.isdigit():
        rows = [r for r in rows if r['part'] == int(part)]
    return render(request, 'toeic/notebook.html', {
        'rows': rows, 'part': part, 'due': sum(1 for r in rows if r['is_due']), 'parts': list(content.PARTS),
    })


@login_required
def drill(request):
    """Một lượt luyện ghép động: điểm yếu, một dạng câu, hoặc câu trong sổ câu sai."""
    if request.method == 'POST':
        data = _payload(request)
        refs = [str(r) for r in data.get('refs') or [] if str(r) in content.group_index()][:60]
        answers = data.get('answers') if isinstance(data.get('answers'), dict) else {}
        if not refs:
            return JsonResponse({'ok': False, 'error': 'Thiếu danh sách câu hỏi.'}, status=400)
        attempt = services.save_drill_attempt(request.user, refs, answers, _seconds(data), data.get('times'),
                                              str(data.get('title') or ''))
        return JsonResponse({'ok': True, 'url': reverse('toeic:attempt', args=[attempt.pk])})
    mode = request.GET.get('mode', 'weak')
    if mode not in ('weak', 'tag', 'due', 'notebook'):
        mode = 'weak'
    part = int(request.GET['part']) if request.GET.get('part', '').isdigit() else None
    refs, title = services.build_drill(request.user, mode, part, request.GET.get('tag', ''))
    if not refs:
        messages.info(request, {
            'weak': 'Chưa đủ dữ liệu để tìm điểm yếu: hãy làm vài bộ luyện theo Part trước.',
            'tag': 'Không tìm thấy câu hỏi thuộc dạng này trong các bộ luyện.',
        }.get(mode, 'Không có câu sai nào cần làm lại lúc này.'))
        return redirect('toeic:insights')
    groups = content.collection(refs)
    return render(request, 'toeic/player.html', {
        'drill': True, 'title': title, 'refs': refs, 'groups': content.client_groups(groups),
        'wide': any(g['part'] >= 6 for g in groups),
        'count': sum(len(g['questions']) for g in groups),
    })


# ── Luyện chuyên sâu: collocation, họ từ, paraphrase ──────

@login_required
def skill_list(request):
    best = services.best_by_ref(request.user, ['skill'])
    kinds = [{'key': key, **meta, 'items': [{'skill': s, 'best': best.get(s['id'])} for s in content.skills() if s['kind'] == key]}
             for key, meta in content.SKILL_KINDS.items()]
    return render(request, 'toeic/skills.html', {'kinds': [k for k in kinds if k['items']]})


@login_required
def skill(request, skill_id):
    item = _or_404(content.skill(skill_id))
    return render(request, 'toeic/skill.html', {
        'skill': item, 'kind': content.SKILL_KINDS[item['kind']],
        'best': services.best_by_ref(request.user, ['skill']).get(item['id']),
    })


@login_required
def skill_practice(request, skill_id):
    item = _or_404(content.skill(skill_id))
    siblings = [s for s in content.skills() if s['kind'] == item['kind']]
    index = siblings.index(item)
    following = siblings[index + 1] if index + 1 < len(siblings) else None
    if request.method == 'POST':
        data = _payload(request)
        answers = data.get('answers')
        if not isinstance(answers, list):
            return JsonResponse({'ok': False, 'error': 'Thiếu câu trả lời.'}, status=400)
        results = services.save_skill_result(request.user, item, answers, _seconds(data))
        return JsonResponse({'ok': True, 'results': results, 'correct': sum(results), 'total': len(results)})
    return render(request, 'toeic/grammar_practice.html', {
        'lesson': {'title': item['title'], 'exercises': item['exercises']},
        'submit_url': reverse('toeic:skill_practice', args=[item['id']]), 'mix': True, 'back_label': 'Xem lại bảng tra cứu',
        'back_url': reverse('toeic:skill', args=[item['id']]),
        'next_url': reverse('toeic:skill', args=[following['id']]) if following else reverse('toeic:skills'),
        'next_label': 'Bài tiếp theo' if following else 'Về danh sách',
    })
