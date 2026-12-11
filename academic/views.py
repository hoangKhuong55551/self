from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Sum, F, FloatField, ExpressionWrapper, Q
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.editing import edit_page, is_response

from .models import Absence, Exam, GradeItem, Semester, Course, Tag, Note, CodeSnippet
from .forms import AbsenceForm, ExamForm, GradeItemForm, SemesterForm, CourseForm, NoteForm, CodeSnippetForm
from .services import gpa_trend, study_time_by_course


@login_required
def academic_dashboard(request):
    """Trang chủ phân hệ Học tập & Second Brain."""
    semesters = Semester.objects.filter(user=request.user).prefetch_related('courses')
    current_sem = semesters.filter(is_current=True).first()

    # Tính cGPA (Cumulative GPA - Điểm trung bình tích lũy toàn khóa)
    all_completed_courses = Course.objects.filter(
        semester__user=request.user,
        is_completed=True,
        grade__isnull=False
    )
    res = all_completed_courses.aggregate(
        weighted_sum=Sum(ExpressionWrapper(F('grade') * F('credits'), output_field=FloatField())),
        total_credits=Sum('credits')
    )
    weighted = res['weighted_sum'] or 0.0
    total_credits = res['total_credits'] or 0
    cgpa = round(weighted / total_credits, 2) if total_credits > 0 else 0.0

    recent_notes = Note.objects.filter(user=request.user)[:5]
    recent_snippets = CodeSnippet.objects.filter(user=request.user)[:5]

    study_courses = study_time_by_course(request.user, current_sem)
    max_minutes = max((c.focus_minutes for c in study_courses), default=0)
    for c in study_courses:
        c.bar_percent = round(c.focus_minutes / max_minutes * 100) if max_minutes else 0

    context = {
        'gpa_trend': gpa_trend(request.user),
        'study_courses': study_courses,
        'semesters': semesters,
        'current_sem': current_sem,
        'cgpa': cgpa,
        'total_credits': total_credits,
        'recent_notes': recent_notes,
        'recent_snippets': recent_snippets,
    }
    return render(request, 'academic/dashboard.html', context)


# --- GPA TRACKER & SIMULATOR ---
@login_required
def gpa_tracker(request):
    semesters = Semester.objects.filter(user=request.user).prefetch_related('courses')
    sem_form = SemesterForm(user=request.user, auto_id='sem_%s')
    course_form = CourseForm(user=request.user)

    if request.method == 'POST':
        # Form không hợp lệ được giữ lại để hiển thị lỗi
        if 'add_semester' in request.POST:
            form = sem_form = SemesterForm(request.POST, user=request.user, auto_id='sem_%s')
            if form.is_valid():
                sem = form.save(commit=False)
                sem.user = request.user
                if sem.is_current:
                    Semester.objects.filter(user=request.user).update(is_current=False)
                sem.save()
                messages.success(request, f"Đã thêm học kỳ: {sem.name}")
                return redirect('academic:gpa_tracker')
        elif 'add_course' in request.POST:
            cform = course_form = CourseForm(request.POST, user=request.user)
            if cform.is_valid():
                course = cform.save()
                messages.success(request, f"Đã thêm môn học: {course.name}")
                return redirect('academic:gpa_tracker')
        messages.error(request, "Vui lòng kiểm tra lại thông tin đã nhập.")

    return render(request, 'academic/gpa_tracker.html', {
        'semesters': semesters,
        'sem_form': sem_form,
        'course_form': course_form,
    })


@login_required
def gpa_simulator(request):
    """Mô phỏng điểm GPA cần đạt cho các học kỳ tương lai để đạt mục tiêu."""
    all_completed = Course.objects.filter(
        semester__user=request.user, is_completed=True, grade__isnull=False
    )
    res = all_completed.aggregate(
        weighted_sum=Sum(ExpressionWrapper(F('grade') * F('credits'), output_field=FloatField())),
        total_credits=Sum('credits')
    )
    current_weighted = res['weighted_sum'] or 0.0
    current_credits = res['total_credits'] or 0
    current_cgpa = round(current_weighted / current_credits, 2) if current_credits > 0 else 0.0

    target_gpa = None
    remaining_credits = None
    required_gpa = None
    possible = True

    if request.method == 'GET' and 'target_gpa' in request.GET:
        try:
            target_gpa = float(request.GET.get('target_gpa'))
            remaining_credits = int(request.GET.get('remaining_credits'))
            total_future_credits = current_credits + remaining_credits

            # Target = (current_weighted + required_gpa * remaining_credits) / total_future_credits
            # => required_gpa = (Target * total_future_credits - current_weighted) / remaining_credits
            if remaining_credits > 0 and 0 < target_gpa <= 4.0:
                required = (target_gpa * total_future_credits - current_weighted) / remaining_credits
                # Âm nghĩa là đã chắc chắn đạt mục tiêu dù các môn còn lại điểm 0
                required_gpa = max(round(required, 2), 0)
                if required_gpa > 4.0:
                    possible = False
        except (ValueError, TypeError):
            pass

    return render(request, 'academic/gpa_simulator.html', {
        'current_cgpa': current_cgpa,
        'current_credits': current_credits,
        'target_gpa': target_gpa,
        'remaining_credits': remaining_credits,
        'required_gpa': required_gpa,
        'possible': possible,
    })


# --- SECOND BRAIN: NOTES (MARKDOWN) ---
@login_required
def note_list(request):
    query = request.GET.get('q', '')
    tag_id = request.GET.get('tag')

    show_archived = request.GET.get('archived') == '1'
    notes = Note.objects.filter(user=request.user, is_archived=show_archived).prefetch_related('tags')
    if query:
        notes = notes.filter(Q(title__icontains=query) | Q(content__icontains=query))
    if tag_id and tag_id.isdigit():
        notes = notes.filter(tags__id=tag_id)

    tags = Tag.objects.filter(user=request.user)

    if request.method == 'POST':
        form = NoteForm(request.POST, user=request.user)
        if form.is_valid():
            note = form.save(commit=False)
            note.user = request.user
            note.save()
            form.save_m2m()
            messages.success(request, f"Đã lưu ghi chú: {note.title}")
            return redirect('academic:note_list')
    else:
        form = NoteForm(user=request.user)

    return render(request, 'academic/note_list.html', {
        'notes': notes,
        'tags': tags,
        'form': form,
        'query': query,
        'show_archived': show_archived,
    })


@login_required
def note_detail(request, pk):
    note = get_object_or_404(Note, pk=pk, user=request.user)
    return render(request, 'academic/note_detail.html', {'note': note})


@login_required
def note_edit(request, pk):
    note = get_object_or_404(Note, pk=pk, user=request.user)
    result = edit_page(
        request, note, NoteForm, user=request.user,
        title=f'Sửa ghi chú: {note.title}', back_url=reverse('academic:note_detail', args=[pk]),
        delete_url=reverse('academic:note_delete', args=[pk]),
    )
    if is_response(result):
        return result
    messages.success(request, "Đã cập nhật ghi chú.")
    return redirect('academic:note_detail', pk=pk)


@login_required
@require_POST
def note_delete(request, pk):
    note = get_object_or_404(Note, pk=pk, user=request.user)
    note.delete()
    messages.success(request, f"Đã xoá ghi chú {note.title}.")
    return redirect('academic:note_list')


# --- SỬA / XOÁ HỌC KỲ & MÔN HỌC ---
@login_required
def semester_edit(request, pk):
    sem = get_object_or_404(Semester, pk=pk, user=request.user)
    result = edit_page(
        request, sem, SemesterForm, user=request.user,
        title=f'Sửa học kỳ: {sem.name}', back_url=reverse('academic:gpa_tracker'),
        delete_url=reverse('academic:semester_delete', args=[pk]),
        delete_warning=f'Xoá học kỳ sẽ xoá luôn {sem.courses.count()} môn học bên trong.',
    )
    if is_response(result):
        return result
    if result.is_current:
        Semester.objects.filter(user=request.user).exclude(pk=pk).update(is_current=False)
    messages.success(request, f"Đã cập nhật học kỳ {result.name}.")
    return redirect('academic:gpa_tracker')


@login_required
@require_POST
def semester_delete(request, pk):
    sem = get_object_or_404(Semester, pk=pk, user=request.user)
    sem.delete()
    messages.success(request, f"Đã xoá học kỳ {sem.name}.")
    return redirect('academic:gpa_tracker')


@login_required
def course_edit(request, pk):
    course = get_object_or_404(Course, pk=pk, semester__user=request.user)
    result = edit_page(
        request, course, CourseForm, user=request.user,
        title=f'Sửa môn học: {course.name}', back_url=_safe_next(request) or reverse('academic:gpa_tracker'),
        delete_url=reverse('academic:course_delete', args=[pk]),
        delete_warning='Task gắn với môn này vẫn được giữ, chỉ bỏ liên kết môn học.',
    )
    if is_response(result):
        return result
    messages.success(request, f"Đã cập nhật môn {result.name}.")
    return redirect(_safe_next(request) or 'academic:gpa_tracker')


@login_required
@require_POST
def course_delete(request, pk):
    course = get_object_or_404(Course, pk=pk, semester__user=request.user)
    course.delete()
    messages.success(request, f"Đã xoá môn {course.name}.")
    return redirect('academic:gpa_tracker')


# --- SECOND BRAIN: CODE SNIPPETS ---
@login_required
def snippet_list(request):
    query = request.GET.get('q', '')
    lang = request.GET.get('lang', '')

    snippets = CodeSnippet.objects.filter(user=request.user).prefetch_related('tags')
    if query:
        snippets = snippets.filter(Q(title__icontains=query) | Q(code__icontains=query) | Q(description__icontains=query))
    if lang:
        snippets = snippets.filter(language=lang)

    if request.method == 'POST':
        form = CodeSnippetForm(request.POST, user=request.user)
        if form.is_valid():
            snippet = form.save(commit=False)
            snippet.user = request.user
            snippet.save()
            form.save_m2m()
            messages.success(request, f"Đã lưu đoạn code: {snippet.title}")
            return redirect('academic:snippet_list')
    else:
        form = CodeSnippetForm(user=request.user)

    return render(request, 'academic/snippet_list.html', {
        'snippets': snippets,
        'form': form,
        'query': query,
        'languages': CodeSnippet.LANGUAGE_CHOICES,
        'selected_lang': lang,
    })


@login_required
def snippet_detail(request, pk):
    snippet = get_object_or_404(CodeSnippet, pk=pk, user=request.user)
    return render(request, 'academic/snippet_detail.html', {'snippet': snippet})


@login_required
def snippet_edit(request, pk):
    snippet = get_object_or_404(CodeSnippet, pk=pk, user=request.user)
    result = edit_page(
        request, snippet, CodeSnippetForm, user=request.user,
        title=f'Sửa đoạn code: {snippet.title}', back_url=reverse('academic:snippet_detail', args=[pk]),
        delete_url=reverse('academic:snippet_delete', args=[pk]),
    )
    if is_response(result):
        return result
    messages.success(request, "Đã cập nhật đoạn code.")
    return redirect('academic:snippet_detail', pk=pk)


@login_required
@require_POST
def snippet_delete(request, pk):
    snippet = get_object_or_404(CodeSnippet, pk=pk, user=request.user)
    snippet.delete()
    messages.success(request, f"Đã xoá đoạn code {snippet.title}.")
    return redirect('academic:snippet_list')


# --- THỜI KHOÁ BIỂU ---
@login_required
def schedule(request):
    from .forms import ClassSessionForm
    from .models import ClassSession
    from .services_schedule import sessions_on

    form = ClassSessionForm(request.POST or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        session = form.save()
        messages.success(request, f"Đã thêm buổi {session.course.name} vào {session.get_weekday_display()}.")
        return redirect('academic:schedule')

    sessions = ClassSession.objects.filter(course__semester__user=request.user).select_related('course__semester')
    days = [{'value': v, 'label': label, 'sessions': [s for s in sessions if s.weekday == v]}
            for v, label in ClassSession.Weekday.choices]
    today = timezone.localdate()
    return render(request, 'academic/schedule.html', {
        'form': form, 'days': days, 'today_weekday': today.weekday(),
        'today_sessions': sessions_on(request.user, today),
        'has_courses': form.fields['course'].queryset.exists(),
    })


@login_required
def class_session_edit(request, pk):
    from .forms import ClassSessionForm
    from .models import ClassSession

    session = get_object_or_404(ClassSession, pk=pk, course__semester__user=request.user)
    result = edit_page(
        request, session, ClassSessionForm, user=request.user,
        title=f'Sửa buổi học: {session}', back_url=reverse('academic:schedule'),
        delete_url=reverse('academic:class_session_delete', args=[pk]),
    )
    if is_response(result):
        return result
    messages.success(request, "Đã cập nhật buổi học.")
    return redirect('academic:schedule')


@login_required
@require_POST
def class_session_delete(request, pk):
    from .models import ClassSession

    session = get_object_or_404(ClassSession, pk=pk, course__semester__user=request.user)
    session.delete()
    messages.success(request, "Đã xoá buổi học.")
    return redirect('academic:schedule')


# --- LỊCH THI & DEADLINE (tự sinh task ôn tập) ---
@login_required
def exam_list(request):
    from .services_exam import sync_exam_tasks

    today = timezone.localdate()
    form = ExamForm(request.POST or None, user=request.user)
    if request.method == 'POST' and form.is_valid():
        exam = form.save()
        count = sync_exam_tasks(exam, today)
        extra = f' App đã tự tạo {count} task chuẩn bị, xem ở trang Hôm nay hoặc Kanban.' if count else ''
        messages.success(request, f'Đã thêm {exam.title} ({exam.date:%d/%m/%Y}).{extra}')
        return redirect('academic:exam_list')

    exams = list(Exam.objects.filter(course__semester__user=request.user).select_related('course')
                 .prefetch_related('generated_tasks'))
    for e in exams:
        e.days_left = (e.date - today).days
        tasks = list(e.generated_tasks.all())
        e.task_total = len(tasks)
        e.task_done = sum(1 for t in tasks if t.status == 'done')
        e.next_task = min((t for t in tasks if t.status != 'done'), key=lambda t: t.due_date or today, default=None)
    return render(request, 'academic/exam_list.html', {
        'form': form,
        'upcoming': [e for e in exams if e.days_left >= 0],
        'past': [e for e in reversed(exams) if e.days_left < 0][:10],
        'has_courses': Course.objects.filter(semester__user=request.user).exists(),
    })


@login_required
def exam_edit(request, pk):
    from .services_exam import sync_exam_tasks

    exam = get_object_or_404(Exam, pk=pk, course__semester__user=request.user)
    result = edit_page(
        request, exam, ExamForm, user=request.user,
        title=f'Sửa: {exam.title}', back_url=reverse('academic:exam_list'),
        delete_url=reverse('academic:exam_delete', args=[pk]),
        delete_warning='Các task chuẩn bị chưa làm sẽ bị xoá theo; task đã xong được giữ lại.',
    )
    if is_response(result):
        return result
    sync_exam_tasks(result)  # đổi ngày / đổi môn: dựng lại các task chưa làm
    messages.success(request, f'Đã cập nhật {result.title}, các task chuẩn bị đã được dời theo.')
    return redirect('academic:exam_list')


@login_required
@require_POST
def exam_delete(request, pk):
    from .services_exam import remove_exam

    exam = get_object_or_404(Exam, pk=pk, course__semester__user=request.user)
    remove_exam(exam)
    messages.success(request, f'Đã xoá {exam.title} cùng các task chuẩn bị chưa làm.')
    return redirect('academic:exam_list')


# --- TRANG MÔN HỌC: ĐIỂM THÀNH PHẦN & ĐIỂM DANH ---
def _safe_next(request):
    """Đường dẫn quay về (?next=...) nếu nó nằm trong chính trang web này."""
    from django.utils.http import url_has_allowed_host_and_scheme

    target = request.GET.get('next', '')
    ok = target.startswith('/') and url_has_allowed_host_and_scheme(target, allowed_hosts={request.get_host()})
    return target if ok else ''


def _own_course(request, pk):
    return get_object_or_404(Course.objects.select_related('semester'), pk=pk, semester__user=request.user)


@login_required
def course_list(request):
    """Các môn học theo học kỳ, kèm tiến độ điểm thành phần và số buổi vắng."""
    from .services_course import absence_summary, grade_summary

    semesters = list(Semester.objects.filter(user=request.user)
                     .prefetch_related('courses__grade_items', 'courses__absences'))
    semesters.sort(key=lambda s: not s.is_current)
    for sem in semesters:
        sem.course_cards = []
        for course in sem.courses.all():
            course.grades = grade_summary(course.grade_items.all())
            course.attendance = absence_summary(course, course.absences.all())
            sem.course_cards.append(course)
    return render(request, 'academic/course_list.html', {'semesters': semesters})


def _course_page(request, course, grade_form=None, absence_form=None, status=200):
    from .services_course import LETTER_SCALE, absence_summary, grade_summary
    from .services_schedule import sessions_on

    today = timezone.localdate()
    exams = list(course.exams.filter(date__gte=today)[:5])
    for e in exams:
        e.days_left = (e.date - today).days
    has_class_today = any(s.course_id == course.pk for s in sessions_on(request.user, today))
    return render(request, 'academic/course_detail.html', {
        'course': course,
        'grades': grade_summary(course.grade_items.all()),
        'attendance': absence_summary(course),
        'grade_form': grade_form or GradeItemForm(course=course),
        'absence_form': absence_form or AbsenceForm(initial={'date': today}),
        'exams': exams,
        'sessions': course.class_sessions.all(),
        'has_class_today': has_class_today,
        'scale': LETTER_SCALE,
        'today': today,
    }, status=status)


@login_required
def course_detail(request, pk):
    return _course_page(request, _own_course(request, pk))


@login_required
@require_POST
def course_grade_add(request, pk):
    course = _own_course(request, pk)
    form = GradeItemForm(request.POST, course=course)
    if not form.is_valid():
        return _course_page(request, course, grade_form=form)
    item = form.save(commit=False)
    item.course = course
    item.save()
    messages.success(request, f'Đã thêm cột điểm {item.name} ({item.weight}%).')
    return redirect('academic:course_detail', pk=pk)


@login_required
def grade_item_edit(request, pk):
    item = get_object_or_404(GradeItem.objects.select_related('course'), pk=pk, course__semester__user=request.user)
    back = reverse('academic:course_detail', args=[item.course_id])
    result = edit_page(
        request, item, GradeItemForm, title=f'Sửa cột điểm: {item.name}', back_url=back,
        delete_url=reverse('academic:grade_item_delete', args=[pk]),
    )
    if is_response(result):
        return result
    messages.success(request, f'Đã cập nhật cột điểm {result.name}.')
    return redirect(back)


@login_required
@require_POST
def grade_item_delete(request, pk):
    item = get_object_or_404(GradeItem, pk=pk, course__semester__user=request.user)
    course_id = item.course_id
    item.delete()
    messages.success(request, f'Đã xoá cột điểm {item.name}.')
    return redirect('academic:course_detail', pk=course_id)


@login_required
@require_POST
def course_apply_grade(request, pk):
    """Ghi điểm tổng kết (đã quy đổi sang thang 4) vào bảng điểm và đánh dấu môn đã hoàn thành."""
    from .services_course import grade_summary

    course = _own_course(request, pk)
    grades = grade_summary(course.grade_items.all())
    if grades['final'] is None:
        messages.error(request, 'Cần đủ 100% trọng số và điểm của mọi cột mới tính được điểm tổng kết.')
    else:
        course.grade = grades['grade4']
        course.is_completed = True
        course.save(update_fields=['grade', 'is_completed'])
        messages.success(request, f'Đã ghi {grades["letter"]} ({grades["grade4"]}) cho môn {course.name} vào bảng điểm.')
    return redirect('academic:course_detail', pk=pk)


@login_required
@require_POST
def course_absence_add(request, pk):
    course = _own_course(request, pk)
    form = AbsenceForm(request.POST)
    if not form.is_valid():
        return _course_page(request, course, absence_form=form)
    absence = form.save(commit=False)
    absence.course = course
    absence.save()
    from .services_course import absence_summary

    info = absence_summary(course)
    if info['state'] == 'over':
        messages.warning(request, f'Đã ghi buổi vắng. Bạn đã vượt giới hạn {info["limit"]} buổi của môn này.')
    elif info['state'] == 'limit':
        messages.warning(request, 'Đã ghi buổi vắng. Bạn đã dùng hết số buổi được vắng của môn này.')
    else:
        messages.success(request, f'Đã ghi buổi vắng ngày {absence.date:%d/%m/%Y}.')
    return redirect('academic:course_detail', pk=pk)


@login_required
@require_POST
def absence_delete(request, pk):
    absence = get_object_or_404(Absence, pk=pk, course__semester__user=request.user)
    course_id = absence.course_id
    absence.delete()
    messages.success(request, 'Đã xoá buổi vắng.')
    return redirect('academic:course_detail', pk=course_id)
