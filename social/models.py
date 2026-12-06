import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.signals import post_delete
from django.dispatch import receiver

from finance.models import private_storage


def attachment_path(instance, filename):
    # Tên trên đĩa do máy chủ đặt (ảnh luôn là .jpg, còn lại là .bin); tên gốc nằm ở attachment_name
    ext = '.jpg' if instance.attachment_kind == Message.Kind.IMAGE else '.bin'
    return f'chat/{instance.conversation_id}/{uuid.uuid4().hex}{ext}'


class Friendship(models.Model):
    """
    Một lời mời kết bạn (pending) hoặc một tình bạn (accepted) giữa hai người.
    Mỗi cặp chỉ có tối đa một dòng, theo chiều nào cũng vậy: social/services.py kiểm tra chiều ngược lại.
    """

    class Status(models.TextChoices):
        PENDING = 'pending', 'Đang chờ'
        ACCEPTED = 'accepted', 'Bạn bè'

    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='friendships_sent')
    addressee = models.ForeignKey(
        settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='friendships_received')
    status = models.CharField(max_length=10, choices=Status.choices, default=Status.PENDING)
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']
        constraints = [
            models.UniqueConstraint(fields=['requester', 'addressee'], name='unique_friendship_direction'),
            models.CheckConstraint(condition=~Q(requester=F('addressee')), name='friendship_not_self'),
        ]
        indexes = [models.Index(fields=['addressee', 'status'])]

    def __str__(self):
        return f'{self.requester} → {self.addressee} ({self.get_status_display()})'

    def other(self, user):
        return self.addressee if self.requester_id == user.pk else self.requester


class Block(models.Model):
    """`blocker` đã chặn `blocked`: hai người không còn thấy hồ sơ, bài viết, bình luận của nhau và không nhắn riêng được."""
    blocker = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='blocks_made')
    blocked = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='blocks_received')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        constraints = [
            models.UniqueConstraint(fields=['blocker', 'blocked'], name='block_once'),
            models.CheckConstraint(condition=~Q(blocker=F('blocked')), name='block_not_self'),
        ]

    def __str__(self):
        return f'{self.blocker} ⛔ {self.blocked}'


class Conversation(models.Model):
    """
    Cuộc trò chuyện. Hai người: user_low luôn là người có id nhỏ hơn để mỗi cặp chỉ có một dòng.
    Nhóm (is_group): user_low / user_high để trống, thành viên nằm ở ConversationMember.
    """
    user_low = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+',
                                 null=True, blank=True)
    user_high = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+',
                                  null=True, blank=True)
    is_group = models.BooleanField(default=False)
    title = models.CharField(max_length=80, blank=True, default='')
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, related_name='+',
                              null=True, blank=True)
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user_low', 'user_high'], name='unique_conversation_pair'),
            models.CheckConstraint(condition=Q(user_low__lt=F('user_high')), name='conversation_pair_ordered'),
        ]

    def __str__(self):
        return f'Nhóm {self.title}' if self.is_group else f'{self.user_low} ↔ {self.user_high}'

    def other(self, user):
        return self.user_high if self.user_low_id == user.pk else self.user_low


class ConversationMember(models.Model):
    """Thành viên của một nhóm chat. last_read_id: tin mới nhất người này đã xem (để đếm tin chưa đọc)."""
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='members')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='group_memberships')
    last_read_id = models.PositiveBigIntegerField(default=0)
    joined_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        constraints = [models.UniqueConstraint(fields=['conversation', 'user'], name='group_member_once')]


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='messages_sent')
    class Kind(models.TextChoices):
        IMAGE = 'image', 'Ảnh'
        FILE = 'file', 'File'
        AUDIO = 'audio', 'Tin nhắn thoại'

    body = models.TextField(max_length=2000, blank=True, default='')
    # Ảnh / file đính kèm là dữ liệu riêng tư: không có URL công khai, chỉ trả qua social:attachment
    attachment = models.FileField(storage=private_storage, upload_to=attachment_path, blank=True, default='')
    attachment_kind = models.CharField(max_length=5, choices=Kind.choices, blank=True, default='')
    attachment_name = models.CharField(max_length=255, blank=True, default='')
    attachment_size = models.PositiveIntegerField(default=0)
    duration = models.PositiveSmallIntegerField(default=0)  # số giây của tin nhắn thoại
    sticker = models.CharField(max_length=16, blank=True, default='')  # một sticker trong social/stickers.py
    is_system = models.BooleanField(default=False)  # dòng thông báo của nhóm ("A đã thêm B")
    shared_post = models.ForeignKey('Post', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)  # người nhận đã mở cuộc trò chuyện (chat hai người)

    class Meta:
        ordering = ['id']
        indexes = [models.Index(fields=['conversation', 'read_at'])]

    def __str__(self):
        return f'{self.sender}: {self.body[:40] or self.sticker or self.attachment_name}'

    @property
    def is_image(self):
        return self.attachment_kind == self.Kind.IMAGE

    @property
    def is_audio(self):
        return self.attachment_kind == self.Kind.AUDIO


class Community(models.Model):
    """
    Cộng đồng: một nhóm người cùng đăng bài vào một bảng tin riêng. Công khai: ai cũng đọc được và
    vào được ngay. Riêng tư: chỉ thành viên đọc được bài, muốn vào phải được chủ cộng đồng duyệt.
    """
    name = models.CharField(max_length=80)
    description = models.TextField(max_length=500, blank=True, default='')
    is_private = models.BooleanField(default=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.SET_NULL, null=True, blank=True,
                              related_name='communities_owned')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['name', 'id']
        verbose_name_plural = 'communities'

    def __str__(self):
        return self.name


class CommunityMember(models.Model):
    class Status(models.TextChoices):
        ACTIVE = 'active', 'Thành viên'
        PENDING = 'pending', 'Chờ duyệt'

    community = models.ForeignKey(Community, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='community_memberships')
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        constraints = [models.UniqueConstraint(fields=['community', 'user'], name='community_member_once')]
        indexes = [models.Index(fields=['user', 'status'])]


def post_image_path(instance, filename):
    return f'posts/{instance.author_id}/{uuid.uuid4().hex}.jpg'


class Post(models.Model):
    """Bài viết trên bảng tin. `shared` là bài gốc khi đây là một lượt chia sẻ."""

    class Visibility(models.TextChoices):
        ME = 'me', 'Chỉ mình tôi'
        FRIENDS = 'friends', 'Bạn bè'
        PUBLIC = 'public', 'Công khai'

    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='posts')
    body = models.TextField(max_length=5000, blank=True, default='')
    # Ảnh nằm ở kho riêng tư vì bài có thể chỉ dành cho bạn bè: trả qua social:post_image sau khi kiểm tra quyền
    image = models.FileField(storage=private_storage, upload_to=post_image_path, blank=True, default='')
    visibility = models.CharField(max_length=8, choices=Visibility.choices, default=Visibility.FRIENDS)
    # Bài đăng trong một cộng đồng: ai xem được do cộng đồng quyết định, không theo `visibility`
    community = models.ForeignKey(Community, null=True, blank=True, on_delete=models.CASCADE, related_name='posts')
    is_share = models.BooleanField(default=False)
    shared = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='shares')
    # Lượt chia sẻ một bình luận: `shared` là bài chứa bình luận đó. Xoá bình luận thì lượt chia sẻ cũng mất.
    shared_comment = models.ForeignKey('Comment', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        indexes = [models.Index(fields=['author', '-id']), models.Index(fields=['visibility', '-id'])]

    def __str__(self):
        return f'{self.author}: {self.body[:40]}'


class Reaction(models.Model):
    class Kind(models.TextChoices):
        LIKE = 'like', 'Thích'
        LOVE = 'love', 'Tim'
        CARE = 'care', 'Thương thương'
        HAHA = 'haha', 'Haha'
        SAD = 'sad', 'Buồn'
        ANGRY = 'angry', 'Phẫn nộ'

    EMOJI = {'like': '👍', 'love': '❤️', 'care': '🥰', 'haha': '😆', 'sad': '😢', 'angry': '😡'}

    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='reactions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='post_reactions')
    kind = models.CharField(max_length=6, choices=Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['post', 'user'], name='one_reaction_per_user_per_post')]


class Comment(models.Model):
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='comments')
    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='post_comments')
    # Trả lời một bình luận. Chỉ có một tầng: trả lời một câu trả lời thì gắn vào bình luận gốc.
    parent = models.ForeignKey('self', null=True, blank=True, on_delete=models.CASCADE, related_name='replies')
    body = models.TextField(max_length=1000)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']


class CommentReaction(models.Model):
    comment = models.ForeignKey(Comment, on_delete=models.CASCADE, related_name='reactions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='comment_reactions')
    kind = models.CharField(max_length=6, choices=Reaction.Kind.choices)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['comment', 'user'], name='one_reaction_per_user_per_comment')]


class SavedPost(models.Model):
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='saved_posts')
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='saves')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        constraints = [models.UniqueConstraint(fields=['user', 'post'], name='save_post_once')]


class ProfileLike(models.Model):
    """`user` đã thích trang cá nhân của `target`."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile_likes_given')
    target = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile_likes')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'target'], name='profile_like_once'),
            models.CheckConstraint(condition=~Q(user=F('target')), name='profile_like_not_self'),
        ]


class Follow(models.Model):
    """`user` theo dõi `target`: được báo khi `target` đăng bài mới mà `user` xem được."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='following')
    target = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='followers')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user', 'target'], name='follow_once'),
            models.CheckConstraint(condition=~Q(user=F('target')), name='follow_not_self'),
        ]


class Notification(models.Model):
    """
    Một thông báo trong chuông: `actor` đã làm gì đó liên quan tới `recipient`.
    Câu chữ và đường dẫn dựng lúc hiển thị (social/alerts.py); `text` chỉ giữ đoạn trích (bình luận, emoji).
    """

    class Kind(models.TextChoices):
        POST_REACT = 'post_react', 'Cảm xúc về bài viết'
        COMMENT = 'comment', 'Bình luận bài viết'
        COMMENT_REACT = 'comment_react', 'Cảm xúc về bình luận'
        REPLY = 'reply', 'Trả lời bình luận'
        POST_SHARE = 'post_share', 'Chia sẻ bài viết'
        COMMENT_SHARE = 'comment_share', 'Chia sẻ bình luận'
        PROFILE_LIKE = 'profile_like', 'Thích trang cá nhân'
        FOLLOW = 'follow', 'Theo dõi'
        NEW_POST = 'new_post', 'Bài viết mới của người đang theo dõi'

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='alerts')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    kind = models.CharField(max_length=14, choices=Kind.choices)
    post = models.ForeignKey(Post, null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    comment = models.ForeignKey(Comment, null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    text = models.CharField(max_length=140, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-id']
        indexes = [models.Index(fields=['recipient', '-id']), models.Index(fields=['recipient', 'read_at'])]


class Call(models.Model):
    """
    Cuộc gọi thoại / video giữa hai người bạn. Âm thanh và hình đi thẳng giữa hai trình duyệt (WebRTC);
    máy chủ chỉ chuyển lời mời (offer) và lời đáp (answer) để hai bên tìm thấy nhau.
    """

    class Kind(models.TextChoices):
        VOICE = 'voice', 'Gọi thoại'
        VIDEO = 'video', 'Gọi video'

    class Status(models.TextChoices):
        RINGING = 'ringing', 'Đang đổ chuông'
        ACTIVE = 'active', 'Đang gọi'
        ENDED = 'ended', 'Đã kết thúc'
        DECLINED = 'declined', 'Bị từ chối'
        MISSED = 'missed', 'Gọi nhỡ'

    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='calls')
    caller = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='calls_made')
    callee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='calls_received')
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.RINGING)
    kind = models.CharField(max_length=5, choices=Kind.choices, default=Kind.VOICE)
    offer = models.TextField()
    answer = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    answered_at = models.DateTimeField(null=True, blank=True)
    ended_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        indexes = [models.Index(fields=['callee', 'status'])]

    @property
    def is_open(self):
        return self.status in (self.Status.RINGING, self.Status.ACTIVE)


@receiver(post_delete, sender=Post)
def delete_post_image(sender, instance, **kwargs):
    if instance.image:
        instance.image.storage.delete(instance.image.name)


@receiver(post_delete, sender=Message)
def delete_attachment_file(sender, instance, **kwargs):
    """Xoá tin nhắn (kể cả khi xoá tài khoản) thì xoá luôn file đính kèm."""
    if instance.attachment:
        instance.attachment.storage.delete(instance.attachment.name)
