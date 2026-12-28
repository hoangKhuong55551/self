import math
from django.db import models
from django.conf import settings


class UserProfile(models.Model):
    """
    Mở rộng User với hệ thống Gamification (XP/HP/Level).
    Mỗi user có đúng 1 profile, tạo tự động qua signal.
    """
    user = models.OneToOneField(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='profile'
    )
    avatar = models.ImageField(upload_to='avatars/', blank=True, null=True)
    # Ảnh bìa trên trang cá nhân (mục Cộng đồng): đổi ngay tại trang cá nhân, xem social.views.cover
    cover = models.ImageField(upload_to='covers/', blank=True, null=True)
    bio = models.CharField(max_length=160, blank=True, default='', db_default='')
    # Cho người khác tìm thấy trong mục Bạn bè và gửi lời mời kết bạn (bạn bè hiện có không bị ảnh hưởng)
    is_discoverable = models.BooleanField(default=True, db_default=True)

    # --- Hồ sơ mở rộng (mục Cộng đồng). Ai xem được từng mục: xem `privacy` và social/privacy.py ---
    about = models.TextField(max_length=1000, blank=True, default='', db_default='')
    location = models.CharField(max_length=80, blank=True, default='', db_default='')
    school = models.CharField(max_length=120, blank=True, default='', db_default='')
    interests = models.CharField(max_length=300, blank=True, default='', db_default='')  # cách nhau bằng dấu phẩy
    birth_date = models.DateField(null=True, blank=True)
    portfolio_url = models.URLField(max_length=300, blank=True, default='', db_default='')
    links = models.JSONField(default=dict, blank=True, null=True)    # {'github': 'https://...'}
    privacy = models.JSONField(default=dict, blank=True, null=True)  # {'location': 'friends'}; thiếu thì dùng mặc định

    # --- Cài đặt nhắc việc (thông báo đẩy) ---
    notify_digest = models.BooleanField(default=True, db_default=True)
    digest_hour = models.PositiveSmallIntegerField(null=True, blank=True)  # bỏ trống: giờ mặc định của hệ thống
    notify_weekly = models.BooleanField(default=True, db_default=True)

    # --- Giao diện (theo tài khoản): mã trong core/themes.py; dark_mode trống = theo lựa chọn cũ trên thiết bị ---
    theme = models.CharField(max_length=20, blank=True, default='', db_default='')
    dark_mode = models.BooleanField(null=True, blank=True)

    # --- Gamification ---
    xp = models.PositiveIntegerField(default=0, help_text="Experience Points")
    hp = models.PositiveIntegerField(default=100, help_text="Health Points (max 100)")
    level = models.PositiveIntegerField(default=1)
    longest_streak = models.PositiveIntegerField(default=0)
    # Link bí mật cho file lịch .ics (Google Calendar / điện thoại đăng ký theo link, không đăng nhập được)
    calendar_token = models.CharField(max_length=64, blank=True, default='', db_index=True)
    last_active = models.DateField(auto_now=True)

    class Meta:
        verbose_name = "User Profile"
        verbose_name_plural = "User Profiles"

    def __str__(self):
        return f"{self.user.username} (Lv.{self.level})"

    @property
    def effective_digest_hour(self):
        return settings.REMINDER_DIGEST_HOUR if self.digest_hour is None else self.digest_hour

    @property
    def xp_for_next_level(self):
        """XP cần để lên level tiếp: 100 * level^1.5 (tăng dần)."""
        return int(100 * math.pow(self.level, 1.5))

    @property
    def xp_progress_percent(self):
        """Phần trăm XP tiến tới level tiếp theo."""
        needed = self.xp_for_next_level
        return min(round((self.xp / needed) * 100, 1), 100) if needed > 0 else 100

    def award_xp_once(self, key, amount, reason=''):
        """
        Cộng XP đúng một lần cho mỗi nguồn thưởng (key), ví dụ 'task:12'.
        Trả về True nếu lần này thực sự được cộng.
        """
        _, created = XPEvent.objects.get_or_create(
            user_id=self.user_id, key=key,
            defaults={'amount': amount, 'reason': reason[:200]},
        )
        if created:
            # Profile có thể đã cũ trong bộ nhớ, đọc lại trước khi cộng dồn
            self.refresh_from_db(fields=['xp', 'level', 'hp'])
            self.add_xp(amount)
        return created

    def add_xp(self, amount):
        """Cộng XP và tự động level-up nếu đủ."""
        self.xp += amount
        while self.xp >= self.xp_for_next_level:
            self.xp -= self.xp_for_next_level
            self.level += 1
            self.hp = min(self.hp + 10, 100)  # Hồi 10 HP khi lên level
        self.save(update_fields=['xp', 'level', 'hp'])

    def lose_hp(self, amount):
        """Trừ HP (minimum 0)."""
        self.hp = max(self.hp - amount, 0)
        self.save(update_fields=['hp'])


class XPEvent(models.Model):
    """
    Sổ ghi XP: mỗi nguồn thưởng (task, habit log, pomodoro, media...)
    có một key duy nhất để không thể cộng XP lặp lại.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='xp_events'
    )
    key = models.CharField(max_length=100)
    amount = models.IntegerField()
    reason = models.CharField(max_length=200, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'key'], name='unique_xp_event_per_source')
        ]

    def __str__(self):
        return f"{self.user} +{self.amount} XP ({self.key})"


class UserAchievement(models.Model):
    """Huy hiệu đã mở khoá. Định nghĩa huy hiệu nằm trong core/achievements.py."""
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='achievements'
    )
    code = models.CharField(max_length=50)
    unlocked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-unlocked_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'code'], name='unique_user_achievement')
        ]

    def __str__(self):
        return f"{self.user} 🏅 {self.code}"


class SkillUnlock(models.Model):
    """
    Thời điểm một nút của cây kỹ năng mở lần đầu (mã nút: '<nhánh>-<thứ tự>').
    Trạng thái nút vẫn tính từ dữ liệu thật trong core/skills.py; bảng này chỉ phục vụ
    hiệu ứng mở khoá và lịch sử mở khoá.
    """
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='skill_unlocks'
    )
    code = models.CharField(max_length=50)
    unlocked_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-unlocked_at']
        constraints = [
            models.UniqueConstraint(fields=['user', 'code'], name='unique_user_skill_unlock')
        ]

    def __str__(self):
        return f"{self.user} 🌱 {self.code}"


class RoomLayout(models.Model):
    """Cách bày trí Căn phòng nhỏ. Danh mục vật phẩm và điều kiện mở khoá nằm trong core/room.py."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='room_layout')
    items = models.JSONField(default=dict, blank=True)  # {'bed': 'bed-sky', 'guest': 'none'}; thiếu thì dùng mặc định
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Phòng của {self.user}'


class DailyGift(models.Model):
    """Hộp quà đã mở của một ngày (core/gifts.py). Mỗi ngày một dòng nên không nhận trùng."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='daily_gifts')
    day = models.DateField()
    xp = models.PositiveSmallIntegerField()
    sticker = models.CharField(max_length=20, blank=True, default='')  # mã trong room.GIFT_STICKERS
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-day']
        constraints = [models.UniqueConstraint(fields=['user', 'day'], name='unique_gift_per_day')]

    def __str__(self):
        return f'Quà {self.day} của {self.user}'


class WeeklyReflection(models.Model):
    """Suy ngẫm cuối tuần, gắn với ngày thứ Hai đầu tuần."""

    class Mood(models.IntegerChoices):
        AWFUL = 1, '😫 Tệ'
        BAD = 2, '😕 Không ổn'
        OK = 3, '😐 Bình thường'
        GOOD = 4, '🙂 Tốt'
        GREAT = 5, '🤩 Tuyệt vời'

    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='weekly_reflections'
    )
    week_start = models.DateField()
    mood = models.PositiveSmallIntegerField(choices=Mood.choices, null=True, blank=True)
    went_well = models.TextField(blank=True, default='')
    to_improve = models.TextField(blank=True, default='')
    next_focus = models.TextField(blank=True, default='')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-week_start']
        constraints = [
            models.UniqueConstraint(fields=['user', 'week_start'], name='unique_weekly_reflection')
        ]

    def __str__(self):
        return f"{self.user} – tuần {self.week_start:%d/%m/%Y}"


class WeeklyAISummary(models.Model):
    """Nhận xét tuần do AI viết (core/ai.py). Lưu lại để mở trang không phải gọi (và trả tiền) API lần nữa."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='weekly_ai_summaries')
    week_start = models.DateField()
    text = models.TextField()
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'week_start'], name='unique_weekly_ai_summary')]

    def __str__(self):
        return f"{self.user} – AI tuần {self.week_start:%d/%m/%Y}"


class PushSubscription(models.Model):
    """Một trình duyệt/thiết bị đã bật nhận thông báo đẩy (Web Push)."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='push_subscriptions')
    endpoint = models.URLField(max_length=1000, unique=True)
    p256dh = models.CharField(max_length=255)
    auth = models.CharField(max_length=255)
    user_agent = models.CharField(max_length=255, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.user} · {self.user_agent[:40]}'

    def as_webpush(self):
        return {'endpoint': self.endpoint, 'keys': {'p256dh': self.p256dh, 'auth': self.auth}}


class ReminderLog(models.Model):
    """Đã nhắc gì cho ai (khoá duy nhất) để không gửi trùng."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='reminder_logs')
    key = models.CharField(max_length=120)
    sent_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'key'], name='unique_reminder_per_user')]


class Event(models.Model):
    """Sự kiện hoặc hạn chót tự đặt trên lịch (khác task: không thuộc mục tiêu nào, có thể có giờ bắt đầu–kết thúc)."""

    class Kind(models.TextChoices):
        EVENT = 'event', 'Sự kiện'
        DEADLINE = 'deadline', 'Deadline'

    class Remind(models.IntegerChoices):
        AT_TIME = 0, 'Đúng giờ'
        MIN_15 = 15, 'Trước 15 phút'
        HOUR_1 = 60, 'Trước 1 giờ'
        DAY_1 = 1440, 'Trước 1 ngày'

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='events')
    title = models.CharField(max_length=200)
    kind = models.CharField(max_length=10, choices=Kind.choices, default=Kind.EVENT)
    date = models.DateField()
    start_time = models.TimeField(null=True, blank=True, help_text='Bỏ trống: sự kiện cả ngày')
    end_time = models.TimeField(null=True, blank=True)
    location = models.CharField(max_length=120, blank=True, default='')
    note = models.CharField(max_length=300, blank=True, default='')
    # Nhắc bằng thông báo đẩy trước giờ bắt đầu bao nhiêu phút; None = không nhắc
    remind_minutes = models.PositiveIntegerField(choices=Remind.choices, null=True, blank=True)
    is_done = models.BooleanField(default=False, help_text='Dùng cho deadline')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['date', 'start_time']
        indexes = [models.Index(fields=['user', 'date'])]

    def __str__(self):
        return f'{self.title} ({self.date:%d/%m/%Y})'

    @property
    def is_deadline(self):
        return self.kind == self.Kind.DEADLINE


class StoredFile(models.Model):
    """File lưu trong database (DJANGO_FILE_STORAGE=db), xem core/storage.py."""
    name = models.CharField(max_length=255)
    is_private = models.BooleanField(default=False)
    content = models.BinaryField()
    size = models.PositiveIntegerField(default=0)
    content_type = models.CharField(max_length=100, default='application/octet-stream')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['name', 'is_private'], name='unique_stored_file_name')]

    def __str__(self):
        return self.name
