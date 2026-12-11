from django.db import models
from django.conf import settings
from django.db.models import Sum, F, FloatField, ExpressionWrapper


class Semester(models.Model):
    """Học kỳ."""

    class Term(models.TextChoices):
        SPRING = 'spring', 'Học kỳ 1'
        SUMMER = 'summer', 'Học kỳ hè'
        FALL = 'fall', 'Học kỳ 2'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='semesters'
    )
    name = models.CharField(max_length=100, help_text="VD: HK1 2025-2026")
    year = models.PositiveIntegerField()
    term = models.CharField(max_length=10, choices=Term.choices)
    is_current = models.BooleanField(default=False)
    # Khoảng thời gian học (tuỳ chọn): giới hạn lịch học trên trang Lịch và file .ics
    start_date = models.DateField(null=True, blank=True)
    end_date = models.DateField(null=True, blank=True)

    class Meta:
        ordering = ['-year', 'term']
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'year', 'term'],
                name='unique_semester_per_user'
            )
        ]

    def __str__(self):
        return self.name

    @property
    def gpa(self):
        """GPA của học kỳ = Σ(grade × credits) / Σ(credits)."""
        courses = self.courses.filter(is_completed=True, grade__isnull=False)

        result = courses.aggregate(
            weighted_sum=Sum(
                ExpressionWrapper(
                    F('grade') * F('credits'),
                    output_field=FloatField()
                )
            ),
            total_credits=Sum('credits')
        )

        weighted = result['weighted_sum']
        total_cred = result['total_credits']

        if not total_cred or total_cred == 0:
            return 0.0

        return round(weighted / total_cred, 2)


class Course(models.Model):
    """Môn học trong một học kỳ."""

    GRADE_CHOICES = [
        (4.0, 'A (4.0)'),
        (3.7, 'A- (3.7)'),
        (3.5, 'B+ (3.5)'),
        (3.0, 'B (3.0)'),
        (2.5, 'C+ (2.5)'),
        (2.0, 'C (2.0)'),
        (1.5, 'D+ (1.5)'),
        (1.0, 'D (1.0)'),
        (0.0, 'F (0.0)'),
    ]

    semester = models.ForeignKey(
        Semester,
        on_delete=models.CASCADE,
        related_name='courses'
    )
    name = models.CharField(max_length=200)
    code = models.CharField(max_length=20, blank=True, default='')
    credits = models.PositiveIntegerField(default=3)
    grade = models.FloatField(
        null=True, blank=True,
        choices=GRADE_CHOICES,
        help_text="Thang điểm 4"
    )
    is_completed = models.BooleanField(default=False)
    # Số buổi được vắng tối đa trước khi bị cấm thi (tuỳ chọn); dùng để cảnh báo ở trang môn học
    absence_limit = models.PositiveSmallIntegerField(null=True, blank=True)

    class Meta:
        ordering = ['name']

    def __str__(self):
        grade_str = f" - {self.grade}" if self.grade is not None else ""
        return f"{self.code} {self.name} ({self.credits} TC){grade_str}"


class Tag(models.Model):
    """Tag dùng chung cho Note và CodeSnippet (Many-to-Many)."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tags'
    )
    name = models.CharField(max_length=50)
    color = models.CharField(max_length=7, default='#6366f1')

    class Meta:
        constraints = [
            models.UniqueConstraint(
                fields=['user', 'name'],
                name='unique_tag_per_user'
            )
        ]
        ordering = ['name']

    def __str__(self):
        return f"🏷️ {self.name}"


class Note(models.Model):
    """Ghi chú Markdown — Bộ não thứ hai."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='notes'
    )
    title = models.CharField(max_length=300)
    content = models.TextField(
        help_text="Hỗ trợ Markdown"
    )
    tags = models.ManyToManyField(
        Tag,
        blank=True,
        related_name='notes'
    )
    is_pinned = models.BooleanField(default=False)
    is_archived = models.BooleanField(default=False)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-is_pinned', '-updated_at']
        indexes = [
            models.Index(fields=['user', '-updated_at']),
        ]

    def __str__(self):
        pin = "📌 " if self.is_pinned else ""
        return f"{pin}{self.title}"


class CodeSnippet(models.Model):
    """Kho đoạn code cá nhân với syntax highlighting."""

    LANGUAGE_CHOICES = [
        ('python', 'Python'),
        ('javascript', 'JavaScript'),
        ('html', 'HTML'),
        ('css', 'CSS'),
        ('sql', 'SQL'),
        ('java', 'Java'),
        ('cpp', 'C++'),
        ('csharp', 'C#'),
        ('go', 'Go'),
        ('rust', 'Rust'),
        ('bash', 'Bash/Shell'),
        ('typescript', 'TypeScript'),
        ('php', 'PHP'),
        ('ruby', 'Ruby'),
        ('markdown', 'Markdown'),
        ('json', 'JSON'),
        ('yaml', 'YAML'),
        ('other', 'Khác'),
    ]

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='snippets'
    )
    title = models.CharField(max_length=300)
    language = models.CharField(
        max_length=20,
        choices=LANGUAGE_CHOICES,
        default='python'
    )
    code = models.TextField()
    description = models.TextField(
        blank=True, default='',
        help_text="Giải thích đoạn code"
    )
    tags = models.ManyToManyField(
        Tag,
        blank=True,
        related_name='snippets'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f"💻 [{self.language}] {self.title}"


class ClassSession(models.Model):
    """Một buổi học lặp lại hằng tuần của môn học (thời khoá biểu)."""

    class Weekday(models.IntegerChoices):
        MON = 0, 'Thứ 2'
        TUE = 1, 'Thứ 3'
        WED = 2, 'Thứ 4'
        THU = 3, 'Thứ 5'
        FRI = 4, 'Thứ 6'
        SAT = 5, 'Thứ 7'
        SUN = 6, 'Chủ nhật'

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='class_sessions')
    weekday = models.PositiveSmallIntegerField(choices=Weekday.choices)
    start_time = models.TimeField()
    end_time = models.TimeField()
    room = models.CharField(max_length=60, blank=True, default='')
    note = models.CharField(max_length=120, blank=True, default='')

    class Meta:
        ordering = ['weekday', 'start_time']

    def __str__(self):
        return f'{self.course.name} · {self.get_weekday_display()} {self.start_time:%H:%M}'

    def runs_on(self, day):
        """Buổi học có diễn ra vào ngày `day` không (đúng thứ, trong khoảng học kỳ nếu có)."""
        sem = self.course.semester
        return (day.weekday() == self.weekday
                and (sem.start_date is None or day >= sem.start_date)
                and (sem.end_date is None or day <= sem.end_date))


class Exam(models.Model):
    """Kỳ thi hoặc hạn nộp bài của một môn. App tự sinh chuỗi task chuẩn bị lùi dần (academic/services_exam.py)."""

    class Kind(models.TextChoices):
        EXAM = 'exam', 'Thi / kiểm tra'
        DEADLINE = 'deadline', 'Nộp bài / đồ án'

    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='exams')
    title = models.CharField(max_length=200, help_text="VD: Thi cuối kỳ, Nộp đồ án")
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.EXAM)
    date = models.DateField()
    time = models.TimeField(null=True, blank=True)
    room = models.CharField(max_length=60, blank=True, default='')
    note = models.CharField(max_length=200, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date', 'time']

    def __str__(self):
        return f'{self.title} · {self.course.name} ({self.date:%d/%m/%Y})'

    @property
    def is_exam(self):
        return self.kind == self.Kind.EXAM


class GradeItem(models.Model):
    """Một cột điểm thành phần của môn (chuyên cần, giữa kỳ, cuối kỳ...), thang 10, có trọng số %."""
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='grade_items')
    name = models.CharField(max_length=100, help_text="VD: Chuyên cần, Giữa kỳ, Cuối kỳ")
    weight = models.PositiveSmallIntegerField(help_text="Trọng số, tính theo %")
    score = models.DecimalField(max_digits=4, decimal_places=2, null=True, blank=True, help_text="Thang 10; bỏ trống nếu chưa có điểm")

    class Meta:
        ordering = ['id']

    def __str__(self):
        return f'{self.name} ({self.weight}%) · {self.course.name}'


class Absence(models.Model):
    """Một buổi vắng học của môn. Vắng có phép vẫn được ghi lại nhưng không tính vào giới hạn."""
    course = models.ForeignKey(Course, on_delete=models.CASCADE, related_name='absences')
    date = models.DateField()
    excused = models.BooleanField(default=False)
    note = models.CharField(max_length=120, blank=True, default='')

    class Meta:
        ordering = ['-date', '-id']

    def __str__(self):
        return f'Vắng {self.course.name} ({self.date:%d/%m/%Y})'
