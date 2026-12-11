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


class FriendDecline(models.Model):
    """
    `addressee` đã từ chối lời mời của `requester`. Dòng này chỉ để chặn gửi lại ngay (social/services.py):
    người gửi không được báo là mình bị từ chối.
    """
    requester = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    addressee = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    created_at = models.DateTimeField()

    class Meta:
        constraints = [models.UniqueConstraint(fields=['requester', 'addressee'], name='friend_decline_once')]


class Mute(models.Model):
    """`user` tắt tiếng `target`: bài của họ không lên bảng tin và họ không tạo được thông báo cho `user`."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='mutes_made')
    target = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='mutes_received')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-id']
        constraints = [
            models.UniqueConstraint(fields=['user', 'target'], name='mute_once'),
            models.CheckConstraint(condition=~Q(user=F('target')), name='mute_not_self'),
        ]


class Suspension(models.Model):
    """
    Tài khoản bị khoá tạm trên mạng xã hội tới `until`: vẫn đăng nhập và đọc được, nhưng không đăng bài,
    bình luận, nhắn tin hay kết bạn (social/middleware.py). Quản trị viên đặt ở trang admin.
    """
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='suspension')
    until = models.DateTimeField()
    reason = models.CharField(max_length=300, blank=True, default='')
    created_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    def __str__(self):
        return f'{self.user} bị khoá tới {self.until:%H:%M %d/%m/%Y}'


class Presence(models.Model):
    """Lần cuối một người mở ứng dụng (cập nhật thưa, xem social/presence.py), để hiện "Đang hoạt động"."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, primary_key=True,
                                related_name='presence')
    last_seen = models.DateTimeField()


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
    # Tin này trả lời tin nào (hiện một đoạn trích phía trên)
    reply_to = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)  # người nhận đã mở cuộc trò chuyện (chat hai người)
    # Đã thu hồi: nội dung và file bị xoá hẳn, chỉ còn dòng "Tin nhắn đã thu hồi"
    deleted_at = models.DateTimeField(null=True, blank=True)
    # Lần cuối tin đổi sau khi gửi (thu hồi, cảm xúc): trang chat đang mở hỏi theo mốc này để vẽ lại
    updated_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['id']
        indexes = [models.Index(fields=['conversation', 'read_at']),
                   models.Index(fields=['conversation', 'updated_at']),
                   # đếm tin vừa gửi của một người (giới hạn tốc độ gửi)
                   models.Index(fields=['sender', 'created_at'])]

    def __str__(self):
        return f'{self.sender}: {self.body[:40] or self.sticker or self.attachment_name}'

    @property
    def is_image(self):
        return self.attachment_kind == self.Kind.IMAGE

    @property
    def is_audio(self):
        return self.attachment_kind == self.Kind.AUDIO

    @property
    def is_deleted(self):
        return self.deleted_at is not None


class MessageReaction(models.Model):
    """Cảm xúc về một tin nhắn: mỗi người một cảm xúc cho mỗi tin (cùng bộ cảm xúc với bài viết)."""
    message = models.ForeignKey(Message, on_delete=models.CASCADE, related_name='reactions')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='message_reactions')
    kind = models.CharField(max_length=6)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['message', 'user'], name='one_reaction_per_user_per_message')]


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

    class Role(models.TextChoices):
        MEMBER = 'member', 'Thành viên'
        MOD = 'mod', 'Quản trị viên'

    community = models.ForeignKey(Community, on_delete=models.CASCADE, related_name='memberships')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='community_memberships')
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.ACTIVE)
    # Quản trị viên: duyệt người mới, mời thành viên ra, xoá bài và bình luận. Chủ cộng đồng nằm ở Community.owner.
    role = models.CharField(max_length=6, choices=Role.choices, default=Role.MEMBER)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['id']
        constraints = [models.UniqueConstraint(fields=['community', 'user'], name='community_member_once')]
        indexes = [models.Index(fields=['user', 'status'])]


def post_image_path(instance, filename):
    return f'posts/{instance.post.author_id}/{uuid.uuid4().hex}.jpg'


class Post(models.Model):
    """Bài viết trên bảng tin. `shared` là bài gốc khi đây là một lượt chia sẻ."""

    class Visibility(models.TextChoices):
        ME = 'me', 'Chỉ mình tôi'
        FRIENDS = 'friends', 'Bạn bè'
        PUBLIC = 'public', 'Công khai'

    author = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='posts')
    body = models.TextField(max_length=5000, blank=True, default='')
    visibility = models.CharField(max_length=8, choices=Visibility.choices, default=Visibility.FRIENDS)
    # Bài đăng trong một cộng đồng: ai xem được do cộng đồng quyết định, không theo `visibility`
    community = models.ForeignKey(Community, null=True, blank=True, on_delete=models.CASCADE, related_name='posts')
    is_share = models.BooleanField(default=False)
    shared = models.ForeignKey('self', null=True, blank=True, on_delete=models.SET_NULL, related_name='shares')
    # Lượt chia sẻ một bình luận: `shared` là bài chứa bình luận đó. Xoá bình luận thì lượt chia sẻ cũng mất.
    shared_comment = models.ForeignKey('Comment', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)
    edited_at = models.DateTimeField(null=True, blank=True)  # tác giả đã sửa nội dung sau khi đăng

    class Meta:
        ordering = ['-id']
        indexes = [models.Index(fields=['author', '-id']), models.Index(fields=['visibility', '-id']),
                   models.Index(fields=['community', '-id']), models.Index(fields=['author', 'created_at'])]

    def __str__(self):
        return f'{self.author}: {self.body[:40]}'


class PostImage(models.Model):
    """
    Một ảnh của bài viết (một bài có thể có vài ảnh). Ảnh nằm ở kho riêng tư vì bài có thể chỉ dành cho
    bạn bè: trả qua social:post_image sau khi kiểm tra quyền.
    """
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='images')
    image = models.FileField(storage=private_storage, upload_to=post_image_path)
    position = models.PositiveSmallIntegerField(default=0)

    class Meta:
        ordering = ['position', 'id']


class HiddenPost(models.Model):
    """`user` đã ẩn bài này khỏi bảng tin, trang tìm kiếm và trang cộng đồng của mình."""
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='hidden_posts')
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='+')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['user', 'post'], name='hide_post_once')]


class PostTag(models.Model):
    """Một hashtag trong bài viết (chữ thường, không có dấu #) để tìm bài theo chủ đề."""
    post = models.ForeignKey(Post, on_delete=models.CASCADE, related_name='tags')
    tag = models.CharField(max_length=50, db_index=True)

    class Meta:
        ordering = ['id']
        constraints = [models.UniqueConstraint(fields=['post', 'tag'], name='post_tag_once')]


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
    edited_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['id']
        indexes = [models.Index(fields=['post', 'parent', '-id']), models.Index(fields=['author', 'created_at'])]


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
        MENTION = 'mention', 'Nhắc tới trong bài viết hoặc bình luận'
        CHALLENGE = 'challenge', 'Mời tham gia thử thách'

    recipient = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='alerts')
    actor = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    kind = models.CharField(max_length=14, choices=Kind.choices)
    post = models.ForeignKey(Post, null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    comment = models.ForeignKey(Comment, null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    challenge = models.ForeignKey('social.Challenge', null=True, blank=True, on_delete=models.CASCADE, related_name='+')
    text = models.CharField(max_length=140, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    # seen_at: đã mở chuông (huy hiệu hết đếm). read_at: đã bấm vào đúng thông báo này (hết in đậm).
    seen_at = models.DateTimeField(null=True, blank=True)
    read_at = models.DateTimeField(null=True, blank=True)
    # Đã gỡ (bỏ thích, bỏ theo dõi, gỡ cảm xúc): ẩn khỏi chuông nhưng còn giữ dòng một thời gian, để bấm
    # bật / tắt liên tục không gửi lại thông báo đẩy mỗi lần (xem social/alerts.py)
    retracted_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-id']
        indexes = [models.Index(fields=['recipient', '-id']), models.Index(fields=['recipient', 'read_at']),
                   models.Index(fields=['recipient', 'seen_at'])]


class Report(models.Model):
    """
    Một báo cáo vi phạm về bài viết, bình luận, tin nhắn, người dùng hoặc cộng đồng. Quản trị viên xử lý ở
    trang admin; báo cáo về bài / bình luận trong một cộng đồng thì chủ và quản trị viên cộng đồng cũng xử lý được.
    `excerpt` chụp lại nội dung lúc báo cáo để vẫn xem được sau khi nội dung gốc bị xoá.
    """

    class Reason(models.TextChoices):
        SPAM = 'spam', 'Spam, quảng cáo'
        HARASSMENT = 'harassment', 'Quấy rối, xúc phạm'
        HATE = 'hate', 'Ngôn từ thù ghét'
        NUDITY = 'nudity', 'Nội dung nhạy cảm'
        VIOLENCE = 'violence', 'Bạo lực, nguy hiểm'
        FALSE = 'false', 'Thông tin sai sự thật'
        OTHER = 'other', 'Lý do khác'

    class Status(models.TextChoices):
        OPEN = 'open', 'Chờ xử lý'
        RESOLVED = 'resolved', 'Đã xử lý'
        DISMISSED = 'dismissed', 'Bỏ qua'

    reporter = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='reports_made')
    post = models.ForeignKey(Post, null=True, blank=True, on_delete=models.SET_NULL, related_name='reports')
    comment = models.ForeignKey(Comment, null=True, blank=True, on_delete=models.SET_NULL, related_name='reports')
    person = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                               related_name='reports_received')
    community = models.ForeignKey(Community, null=True, blank=True, on_delete=models.SET_NULL, related_name='reports')
    message = models.ForeignKey(Message, null=True, blank=True, on_delete=models.SET_NULL, related_name='reports')
    target_kind = models.CharField(max_length=9)   # post | comment | message | person | community
    reason = models.CharField(max_length=10, choices=Reason.choices)
    note = models.CharField(max_length=500, blank=True, default='')
    excerpt = models.CharField(max_length=300, blank=True, default='')
    status = models.CharField(max_length=9, choices=Status.choices, default=Status.OPEN)
    created_at = models.DateTimeField(auto_now_add=True)
    handled_at = models.DateTimeField(null=True, blank=True)
    handled_by = models.ForeignKey(settings.AUTH_USER_MODEL, null=True, blank=True, on_delete=models.SET_NULL,
                                   related_name='+')

    class Meta:
        ordering = ['-id']
        indexes = [models.Index(fields=['status', '-id'])]

    def __str__(self):
        return f'{self.reporter} báo cáo {self.target_kind}: {self.get_reason_display()}'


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


@receiver(post_delete, sender=PostImage)
def delete_post_image(sender, instance, **kwargs):
    """Xoá bài (hoặc gỡ một ảnh khi sửa bài) thì xoá luôn file ảnh."""
    if instance.image:
        instance.image.storage.delete(instance.image.name)


@receiver(post_delete, sender=Message)
def delete_attachment_file(sender, instance, **kwargs):
    """Xoá tin nhắn (kể cả khi xoá tài khoản) thì xoá luôn file đính kèm."""
    if instance.attachment:
        instance.attachment.storage.delete(instance.attachment.name)


class Challenge(models.Model):
    """
    Thử thách thi đua giữa bạn bè trong một khoảng ngày, theo một chỉ số (XP, phút tập trung, thói quen...).
    Điểm không lưu ở đây: bảng xếp hạng tính từ dữ liệu thật của từng người lúc xem (social/arena.py).
    """

    class Metric(models.TextChoices):
        XP = 'xp', 'XP kiếm được'
        FOCUS = 'focus', 'Phút tập trung (Pomodoro)'
        HABIT = 'habit', 'Lượt check-in thói quen'
        TASK = 'task', 'Task hoàn thành'
        WORDS = 'words', 'Từ vựng tiếng Anh đã học'

    creator = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='challenges_created')
    title = models.CharField(max_length=80)
    metric = models.CharField(max_length=6, choices=Metric.choices, default=Metric.XP)
    start_date = models.DateField()
    end_date = models.DateField()
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ['-end_date', '-id']

    def __str__(self):
        return f'{self.title} ({self.start_date:%d/%m} – {self.end_date:%d/%m/%Y})'


class ChallengeMember(models.Model):
    """Một người trong thử thách: được mời, đã tham gia, hoặc đã từ chối / rời đi."""

    class Status(models.TextChoices):
        INVITED = 'invited', 'Được mời'
        JOINED = 'joined', 'Đã tham gia'
        DECLINED = 'declined', 'Đã từ chối'

    challenge = models.ForeignKey(Challenge, on_delete=models.CASCADE, related_name='members')
    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='challenge_memberships')
    status = models.CharField(max_length=8, choices=Status.choices, default=Status.INVITED)
    created_at = models.DateTimeField(auto_now_add=True)
    responded_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        constraints = [models.UniqueConstraint(fields=['challenge', 'user'], name='unique_challenge_member')]
        indexes = [models.Index(fields=['user', 'status'])]

    def __str__(self):
        return f'{self.user} · {self.challenge.title} ({self.get_status_display()})'
