import uuid

from django.conf import settings
from django.db import models
from django.db.models import F, Q
from django.db.models.signals import post_delete
from django.dispatch import receiver

from finance.models import private_storage


def attachment_path(instance, filename):
    # Tên trên đĩa do máy chủ đặt (ảnh luôn là .jpg, file khác là .bin); tên gốc nằm ở attachment_name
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


class Conversation(models.Model):
    """Cuộc trò chuyện giữa hai người. user_low luôn là người có id nhỏ hơn để mỗi cặp chỉ có một dòng."""
    user_low = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    user_high = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='+')
    last_message_at = models.DateTimeField(null=True, blank=True, db_index=True)
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        constraints = [
            models.UniqueConstraint(fields=['user_low', 'user_high'], name='unique_conversation_pair'),
            models.CheckConstraint(condition=Q(user_low__lt=F('user_high')), name='conversation_pair_ordered'),
        ]

    def __str__(self):
        return f'{self.user_low} ↔ {self.user_high}'

    def other(self, user):
        return self.user_high if self.user_low_id == user.pk else self.user_low


class Message(models.Model):
    conversation = models.ForeignKey(Conversation, on_delete=models.CASCADE, related_name='messages')
    sender = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='messages_sent')
    class Kind(models.TextChoices):
        IMAGE = 'image', 'Ảnh'
        FILE = 'file', 'File'

    body = models.TextField(max_length=2000, blank=True, default='')
    # Ảnh / file đính kèm là dữ liệu riêng tư: không có URL công khai, chỉ trả qua social:attachment
    attachment = models.FileField(storage=private_storage, upload_to=attachment_path, blank=True, default='')
    attachment_kind = models.CharField(max_length=5, choices=Kind.choices, blank=True, default='')
    attachment_name = models.CharField(max_length=255, blank=True, default='')
    attachment_size = models.PositiveIntegerField(default=0)
    created_at = models.DateTimeField(auto_now_add=True)
    read_at = models.DateTimeField(null=True, blank=True)  # người nhận đã mở cuộc trò chuyện

    class Meta:
        ordering = ['id']
        indexes = [models.Index(fields=['conversation', 'read_at'])]

    def __str__(self):
        return f'{self.sender}: {self.body[:40] or self.attachment_name}'

    @property
    def is_image(self):
        return self.attachment_kind == self.Kind.IMAGE


@receiver(post_delete, sender=Message)
def delete_attachment_file(sender, instance, **kwargs):
    """Xoá tin nhắn (kể cả khi xoá tài khoản) thì xoá luôn file đính kèm."""
    if instance.attachment:
        instance.attachment.storage.delete(instance.attachment.name)
