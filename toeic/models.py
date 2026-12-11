"""Tiến độ học TOEIC của từng người. Nội dung bài học nằm trong toeic/content (file JSON)."""
from django.conf import settings
from django.db import models
from django.utils import timezone


class ToeicProfile(models.Model):
    """Mục tiêu thi của người học."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='toeic_profile')
    target_score = models.PositiveSmallIntegerField('Điểm mục tiêu', default=650)
    exam_date = models.DateField('Ngày thi', null=True, blank=True)
    daily_new_words = models.PositiveSmallIntegerField('Số từ mới mỗi ngày', default=20)

    class Meta:
        verbose_name = 'Mục tiêu TOEIC'
        verbose_name_plural = 'Mục tiêu TOEIC'

    def __str__(self):
        return f'{self.user} → {self.target_score}'


class LessonProgress(models.Model):
    """Một bài ngữ pháp: đã đọc lý thuyết chưa, kết quả bài tập, có gắn sao không."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='toeic_lessons')
    lesson_id = models.CharField(max_length=20)
    theory_done = models.BooleanField(default=False)
    starred = models.BooleanField(default=False)
    attempts = models.PositiveSmallIntegerField(default=0)
    best_correct = models.PositiveSmallIntegerField(default=0)
    last_correct = models.PositiveSmallIntegerField(default=0)
    total = models.PositiveSmallIntegerField(default=0)
    last_answers = models.JSONField(default=list, blank=True)
    completed_at = models.DateTimeField(null=True, blank=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'lesson_id'], name='toeic_lesson_once')]
        verbose_name = 'Tiến độ bài ngữ pháp'
        verbose_name_plural = 'Tiến độ bài ngữ pháp'

    def __str__(self):
        return f'{self.user} · {self.lesson_id}'

    @property
    def is_completed(self):
        return self.completed_at is not None

    @property
    def best_percent(self):
        return round(self.best_correct / self.total * 100) if self.total else 0


class WordProgress(models.Model):
    """Một từ vựng đã học: số lần đúng/sai, hộp ôn tập (Leitner) và ngày ôn kế tiếp."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='toeic_words')
    word_id = models.CharField(max_length=120)
    topic_id = models.CharField(max_length=20, db_index=True)
    box = models.PositiveSmallIntegerField(default=1)
    due = models.DateField(default=timezone.localdate)
    correct = models.PositiveIntegerField(default=0)
    wrong = models.PositiveIntegerField(default=0)
    streak = models.PositiveSmallIntegerField(default=0)
    hard = models.BooleanField('Dễ quên', default=False)
    starred = models.BooleanField(default=False)
    learned_at = models.DateTimeField(default=timezone.now)
    last_seen = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'word_id'], name='toeic_word_once')]
        indexes = [models.Index(fields=['user', 'due'])]
        verbose_name = 'Tiến độ từ vựng'
        verbose_name_plural = 'Tiến độ từ vựng'

    def __str__(self):
        return f'{self.user} · {self.word_id}'


class PracticeAttempt(models.Model):
    """Một lần làm bài: bộ luyện Nghe/Đọc, chép chính tả, ôn từ vựng hoặc đề thi thử."""
    KINDS = [
        ('part1', 'Part 1 · Mô tả hình'), ('part2', 'Part 2 · Hỏi – đáp'),
        ('part3', 'Part 3 · Hội thoại ngắn'), ('part4', 'Part 4 · Bài nói ngắn'),
        ('part5', 'Part 5 · Hoàn thành câu'), ('part6', 'Part 6 · Hoàn thành đoạn văn'),
        ('part7', 'Part 7 · Đọc hiểu'), ('dictation', 'Chép chính tả'),
        ('vocab', 'Ôn từ vựng'), ('grammar', 'Bài tập ngữ pháp'), ('test', 'Đề thi thử'),
        ('drill', 'Luyện điểm yếu / câu sai'), ('skill', 'Luyện chuyên sâu'), ('speak', 'Luyện phát âm'),
    ]
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='toeic_attempts')
    kind = models.CharField(max_length=12, choices=KINDS)
    ref = models.CharField(max_length=40, blank=True)
    title = models.CharField(max_length=120, blank=True)
    correct = models.PositiveSmallIntegerField(default=0)
    total = models.PositiveSmallIntegerField(default=0)
    seconds = models.PositiveIntegerField(default=0)
    score = models.PositiveSmallIntegerField('Điểm quy đổi', null=True, blank=True)
    detail = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(default=timezone.now, db_index=True)

    class Meta:
        ordering = ['-created_at']
        indexes = [models.Index(fields=['user', 'kind', 'ref'])]
        verbose_name = 'Lần làm bài'
        verbose_name_plural = 'Lần làm bài'

    def __str__(self):
        return f'{self.user} · {self.kind} {self.ref} · {self.correct}/{self.total}'

    @property
    def percent(self):
        return round(self.correct / self.total * 100) if self.total else 0

    @property
    def wrong(self):
        return self.total - self.correct


class QuestionProgress(models.Model):
    """Một câu hỏi Nghe/Đọc đã từng trả lời: số lần đúng/sai, thời gian, và lịch ôn lại nếu nằm trong sổ câu sai."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='toeic_questions')
    qid = models.CharField(max_length=60)
    part = models.PositiveSmallIntegerField(db_index=True)
    tag = models.CharField(max_length=30, blank=True)
    correct = models.PositiveIntegerField(default=0)
    wrong = models.PositiveIntegerField(default=0)
    streak = models.PositiveSmallIntegerField(default=0)
    noted = models.BooleanField('Trong sổ câu sai', default=False)
    box = models.PositiveSmallIntegerField(default=1)
    due = models.DateField(null=True, blank=True)
    seconds = models.PositiveIntegerField('Tổng thời gian', default=0)
    timed = models.PositiveIntegerField('Số lần có đo giờ', default=0)
    last_answer = models.PositiveSmallIntegerField(null=True, blank=True)
    last_seen = models.DateTimeField(default=timezone.now)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'qid'], name='toeic_question_once')]
        indexes = [models.Index(fields=['user', 'noted', 'due'])]
        verbose_name = 'Tiến độ câu hỏi'
        verbose_name_plural = 'Tiến độ câu hỏi'

    def __str__(self):
        return f'{self.user} · {self.qid}'


class OfficialScore(models.Model):
    """Điểm một đề chính thức (ETS) làm ngoài ứng dụng, dùng để hiệu chỉnh điểm ước tính của đề tự soạn."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='toeic_official_scores')
    date = models.DateField('Ngày làm', default=timezone.localdate)
    listening = models.PositiveSmallIntegerField('Listening')
    reading = models.PositiveSmallIntegerField('Reading')
    note = models.CharField('Ghi chú', max_length=120, blank=True)

    class Meta:
        ordering = ['-date', '-id']
        verbose_name = 'Điểm đề chính thức'
        verbose_name_plural = 'Điểm đề chính thức'

    def __str__(self):
        return f'{self.user} · {self.date} · {self.total}'

    @property
    def total(self):
        return self.listening + self.reading
