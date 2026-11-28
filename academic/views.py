from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db.models import Sum, F, FloatField, ExpressionWrapper, Q
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from core.editing import edit_page, is_response

from .models import Exam, Semester, Course, Tag, Note, CodeSnippet
from .forms import ExamForm, SemesterForm, CourseForm, NoteForm, CodeSnippetForm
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
        title=f'Sửa môn học: {course.name}', back_url=reverse('academic:gpa_tracker'),
        delete_url=reverse('academic:course_delete', args=[pk]),
        delete_warning='Task gắn với môn này vẫn được giữ, chỉ bỏ liên kết môn học.',
    )
    if is_response(result):
        return result
    messages.success(request, f"Đã cập nhật môn {result.name}.")
    return redirect('academic:gpa_tracker')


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
