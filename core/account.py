"""
Xoá tài khoản theo yêu cầu của chính người dùng.

Gần như mọi dữ liệu đều nối về User bằng CASCADE nên `user.delete()` đã dọn database. Phần còn lại ở đây:
- Cộng đồng và nhóm chat người này làm chủ: trao lại cho người khác (dùng đúng luật "rời đi" sẵn có),
  không còn ai thì mới xoá. Không làm bước này thì chúng thành vô chủ, không ai duyệt thành viên được.
- File tải lên không tự mất theo dòng database (ảnh đại diện, ảnh bìa, ảnh wishlist / tài sản / bìa sách).
  Ảnh bài viết, file trong tin nhắn và ảnh hoá đơn đã có signal post_delete lo.
"""
import logging

from django.db import transaction

logger = logging.getLogger(__name__)


def _uploaded_files(user):
    """Các file của người này mà việc xoá dòng database không tự xoá theo."""
    from finance.models import Asset, WishlistItem
    from library.models import MediaItem

    from .models import UserProfile

    files = []
    profile = UserProfile.objects.filter(user=user).first()
    if profile:
        files += [profile.avatar, profile.cover]
    for model, field in ((WishlistItem, 'image'), (Asset, 'image'), (MediaItem, 'cover')):
        rows = model.objects.filter(user=user).exclude(**{field: ''}).exclude(**{f'{field}__isnull': True})
        files += [getattr(row, field) for row in rows.only(field)]
    return [(f.storage, f.name) for f in files if f and f.name]


def _hand_over(user):
    """Trao lại cộng đồng và nhóm chat mà người này đang ở trong (làm chủ thì người khác lên thay)."""
    from social import communities, services
    from social.models import Community, Conversation

    owned_or_joined = Community.objects.filter(memberships__user=user) | Community.objects.filter(owner=user)
    for community in owned_or_joined.distinct():
        communities.leave(user, community)
    for group in Conversation.objects.filter(is_group=True, members__user=user).distinct():
        try:
            services.leave_group(user, group)
        except services.SocialError:
            pass   # vừa bị mời ra khỏi nhóm ở một yêu cầu khác: không còn gì để rời


def delete_account(user):
    """Xoá hẳn tài khoản cùng toàn bộ dữ liệu. Không hoàn tác được."""
    user_id = user.pk
    with transaction.atomic():
        files = _uploaded_files(user)
        _hand_over(user)
        user.delete()
    # Xoá file sau khi database đã chắc chắn xoá xong; lỗi ở đây chỉ để lại file mồ côi
    for storage, name in files:
        try:
            storage.delete(name)
        except Exception:
            logger.exception('Không xoá được file %s của tài khoản %s', name, user_id)
