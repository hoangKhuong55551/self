import json
from datetime import date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.paginator import Paginator
from django.http import Http404, JsonResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from . import content, services
from .models import LessonProgress, PracticeAttempt, ToeicProfile, WordProgress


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
        profile.save()
        messages.success(request, 'Đã lưu mục tiêu TOEIC.')
        return redirect('toeic:home')

    today = timezone.localdate()
    summary = services.home_summary(request.user, today)
    lesson = services.next_lesson(request.user)
    todo = []
    if summary['vocab']['due']:
        todo.append({'icon': 'bi-arrow-repeat', 'tone': 'warning', 'title': f'Ôn {summary["vocab"]["due"]} từ đến hạn',
                     'sub': 'Ôn đúng ngày thì nhớ lâu hơn nhiều so với học dồn.',
                     'url': reverse('toeic:vocab_review') + '?scope=due'})
    if summary['vocab']['hard']:
        todo.append({'icon': 'bi-exclamation-diamond', 'tone': 'danger', 'title': f'{summary["vocab"]["hard"]} từ dễ quên',
                     'sub': 'Những từ bạn từng trả lời sai.', 'url': reverse('toeic:vocab_review') + '?scope=hard'})
    if lesson:
        todo.append({'icon': 'bi-journal-text', 'tone': 'primary', 'title': f'Ngữ pháp: {lesson["title"]}',
                     'sub': lesson['summary'], 'url': reverse('toeic:grammar_lesson', args=[lesson['id']])})
    for area in ('listening', 'reading'):
        pending = next((s for p in summary['areas'][area]['parts'] for s in p['sets'] if not s['best']), None)
        if pending:
            todo.append({'icon': 'bi-headphones' if area == 'listening' else 'bi-book', 'tone': 'info',
                         'title': f'Part {pending["set"]["part"]} · {pending["set"]["title"]}',
                         'sub': f'{pending["set"]["count"]} câu chưa làm.',
                         'url': reverse('toeic:practice', args=[pending['set']['id']])})
    days_left = (profile.exam_date - today).days if profile.exam_date else None
    return render(request, 'toeic/home.html', {
        'profile': profile, 'summary': summary, 'todo': todo, 'days_left': days_left,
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
    elif kind in ('test', 'vocab', 'grammar'):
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


@login_required
def vocab_review(request):
    if request.method == 'POST':
        results = _payload(request).get('results')
        if not isinstance(results, list):
            return JsonResponse({'ok': False}, status=400)
        correct, total = services.save_quiz_result(request.user, [r for r in results if isinstance(r, dict)])
        return JsonResponse({'ok': True, 'correct': correct, 'total': total})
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
        attempt = services.save_set_attempt(request.user, practice_set, answers, _seconds(data))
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
    return render(request, 'toeic/dictation.html', {'lesson': lesson})


# ── Luyện đề ──────────────────────────────────────────────

@login_required
def test_list(request):
    best = services.best_by_ref(request.user, ['test'])
    exams = [{'exam': e, 'best': best.get(e['id'])} for e in content.tests()]
    attempts = PracticeAttempt.objects.filter(user=request.user, kind='test')[:10]
    return render(request, 'toeic/tests.html', {'exams': exams, 'attempts': attempts})


@login_required
def test_take(request, test_id):
    exam = _or_404(content.test(test_id))
    if request.method == 'POST':
        data = _payload(request)
        answers = data.get('answers') if isinstance(data.get('answers'), dict) else {}
        mode = 'free' if data.get('mode') == 'free' else 'exam'
        attempt = services.save_test_attempt(request.user, exam, answers, _seconds(data), mode)
        return JsonResponse({'ok': True, 'url': reverse('toeic:attempt', args=[attempt.pk])})
    mode = 'free' if request.GET.get('mode') == 'free' else 'exam'
    return render(request, 'toeic/test_take.html', {
        'exam': exam, 'mode': mode,
        'groups': content.client_groups(content.test_groups(exam), with_keys=False),
    })


# ── Xem lại một lần làm bài ───────────────────────────────

def _review_groups(groups, answers, default_part=None):
    review = []
    for g in groups:
        part = g.get('part', default_part)
        questions = []
        for q in g['questions']:
            chosen = answers.get(str(q['n']))
            questions.append({
                'n': q['n'], 'q': q.get('q', ''), 'explain': q.get('explain', ''),
                'skipped': chosen is None, 'ok': chosen == q['answer'],
                'options': [{'text': text, 'letter': 'ABCD'[i], 'correct': i == q['answer'], 'chosen': i == chosen}
                            for i, text in enumerate(q['options'])],
            })
        review.append({
            'part': part, 'title': g.get('title', ''), 'image': g.get('image', ''), 'image_alt': g.get('image_alt', ''),
            'audio': g.get('audio', []), 'questions': questions,
            'docs': [{'kind': content.DOC_LABELS.get(d['kind'], d['kind']), 'title': d.get('title', ''), 'text': d['text']}
                     for d in g.get('docs', [])],
            'wrong': sum(1 for q in questions if not q['ok']),
        })
    return review


@login_required
def attempt(request, pk):
    item = get_object_or_404(PracticeAttempt, pk=pk, user=request.user)
    context = {'attempt': item, 'only_wrong': request.GET.get('show') == 'wrong'}
    answers = item.detail.get('answers') or {}
    if item.kind == 'test':
        exam = content.test(item.ref)
        if exam:
            context['exam'] = exam
            context['review'] = _review_groups(content.test_groups(exam), answers)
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
            context['review'] = _review_groups(practice_set['groups'], answers, practice_set['part'])
            context['retry_url'] = reverse('toeic:practice', args=[practice_set['id']])
            siblings = content.part_sets(practice_set['part'])
            index = siblings.index(practice_set)
            context['next'] = siblings[index + 1] if index + 1 < len(siblings) else None
    elif item.kind == 'dictation':
        lesson = content.dictation(item.ref)
        if lesson:
            typed = item.detail.get('typed') or []
            rows = []
            for i, sentence in enumerate(lesson['items']):
                value = typed[i] if i < len(typed) else ''
                hit, size = services.grade_dictation(sentence['text'], value)
                rows.append({'text': sentence['text'], 'vi': sentence['vi'], 'typed': value, 'hit': hit, 'size': size,
                             'ok': hit == size and len(services.normalize(value).split()) == size})
            context['dictation'] = lesson
            context['rows'] = rows
            context['retry_url'] = reverse('toeic:dictation', args=[lesson['id']])
    if context.get('review') and context['only_wrong']:
        for group in context['review']:
            group['hidden'] = group['wrong'] == 0
    return render(request, 'toeic/attempt.html', context)
