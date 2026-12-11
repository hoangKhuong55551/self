"""Nghiệp vụ kết bạn và nhắn tin. View chỉ gọi các hàm ở đây; mọi kiểm tra quyền nằm trong file này."""
import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.db import IntegrityError, connection, transaction
from django.db.models import Count, F, OuterRef, Q, Subquery
from django.urls import reverse
from django.utils import timezone

from . import stickers
from .models import (Block, Conversation, ConversationMember, Follow, FriendDecline, Friendship, Message,
                     MessageReaction, ProfileLike, Reaction)

User = get_user_model()

MAX_MESSAGE_LENGTH = 2000
# Bản chạy online lưu file ngay trong Postgres nên giới hạn phải nhỏ
MAX_IMAGE_BYTES = 8 * 1024 * 1024   # ảnh gốc; sau đó được thu về IMAGE_MAX_SIDE và nén JPEG
MAX_FILE_BYTES = 5 * 1024 * 1024
MAX_VOICE_BYTES = 3 * 1024 * 1024
MAX_VOICE_SECONDS = 180
MAX_GROUP_MEMBERS = 50
MAX_GROUP_TITLE = 80
# Tin nhắn thoại: đuôi file (theo chữ ký đầu file) -> kiểu nội dung khi phát lại
AUDIO_TYPES = {'webm': 'audio/webm', 'ogg': 'audio/ogg', 'm4a': 'audio/mp4'}
IMAGE_MAX_SIDE = 1600
MAX_IMAGE_PIXELS = 40_000_000   # ảnh lớn hơn thế này bị từ chối trước khi giải nén (tránh ngốn RAM máy chủ)
# File chạy được trên máy người nhận: không cho gửi qua chat. Mọi loại khác vẫn gửi được vì máy chủ luôn
# trả file dưới dạng tải về, không bao giờ mở trong trình duyệt (xem views.attachment).
BLOCKED_FILE_TYPES = frozenset({
    'exe', 'msi', 'msix', 'bat', 'cmd', 'com', 'scr', 'pif', 'cpl', 'dll', 'sys', 'vbs', 'vbe', 'js', 'jse',
    'wsf', 'wsh', 'ps1', 'psm1', 'hta', 'lnk', 'reg', 'jar', 'apk', 'app', 'dmg', 'pkg', 'deb', 'rpm', 'sh',
    'run', 'bin', 'iso', 'img', 'gadget', 'inf', 'scf',
})
MAX_PENDING_REQUESTS = 50       # số lời mời đang chờ một người được gửi đi
# Bị từ chối rồi thì phải chờ chừng này mới mời lại được người đó; thu hồi rồi mời lại cũng chỉ vài lần mỗi ngày
DECLINE_COOLDOWN = timedelta(days=7)
MAX_REQUESTS_PER_PAIR_PER_DAY = 3
ASK_LATER = 'Bạn vừa gửi lời mời cho người này gần đây. Hãy thử lại sau.'
INBOX_PAGE = 30                 # số cuộc trò chuyện mỗi trang hộp thư
COUNTS_TTL = 10                 # giây: số trên huy hiệu được nhớ lại chừng này giữa các trang
MAX_MESSAGES_PER_MINUTE = 30
PAGE_SIZE = 50
SEARCH_LIMIT = 20
MAX_CHANGED = 100               # số tin vừa đổi (thu hồi, cảm xúc) trả về trong một lần hỏi
DELETED_TEXT = 'Tin nhắn đã thu hồi'

# Quan hệ của người xem với người kia
SELF, FRIENDS, OUTGOING, INCOMING, NONE = 'self', 'friends', 'outgoing', 'incoming', 'none'
BLOCKED = 'blocked'   # người xem đã chặn người kia


class SocialError(Exception):
    """Thao tác không hợp lệ; nội dung là câu báo cho người dùng."""


def display_name(user):
    return user.get_full_name() or user.username


# ─── Kết bạn ───

def friendship_between(a, b):
    return Friendship.objects.filter(
        Q(requester=a, addressee=b) | Q(requester=b, addressee=a)).first()


def relation(viewer, other):
    if viewer.pk == other.pk:
        return SELF
    link = friendship_between(viewer, other)
    if link is None:
        # Chặn luôn xoá quan hệ bạn bè nên chỉ cần xem khi hai người không có liên kết nào
        return BLOCKED if Block.objects.filter(blocker=viewer, blocked=other).exists() else NONE
    if link.status == Friendship.Status.ACCEPTED:
        return FRIENDS
    return OUTGOING if link.requester_id == viewer.pk else INCOMING


def are_friends(a, b):
    return relation(a, b) == FRIENDS


def is_discoverable(user):
    profile = getattr(user, 'profile', None)
    return user.is_active and (profile is None or profile.is_discoverable)


def can_view(viewer, other):
    """Người đã tắt "cho phép tìm thấy tôi" chỉ hiện với bạn bè và người họ đã gửi / nhận lời mời."""
    if not other.is_active or Block.objects.filter(blocker=other, blocked=viewer).exists():
        return False  # người đã chặn mình: coi như không tồn tại
    return is_discoverable(other) or relation(viewer, other) != NONE


# ─── Chặn ───

def blocked_ids(user):
    """Id những người `user` đã chặn và những người đã chặn `user`: hai bên không thấy nhau."""
    ids = set()
    for blocker_id, blocked_id in Block.objects.filter(Q(blocker=user) | Q(blocked=user)) \
            .values_list('blocker_id', 'blocked_id'):
        ids.add(blocked_id if blocker_id == user.pk else blocker_id)
    return ids


def is_blocked(a, b):
    return Block.objects.filter(Q(blocker=a, blocked=b) | Q(blocker=b, blocked=a)).exists()


def blocked_people(user):
    """Danh sách người `user` đã chặn, mới nhất trước."""
    return Block.objects.filter(blocker=user).select_related('blocked__profile')


def block(user, target):
    """Chặn: huỷ kết bạn / lời mời giữa hai người, đóng cuộc gọi đang mở. Người bị chặn không được báo."""
    from . import alerts
    from .models import Call

    if user.pk == target.pk:
        raise SocialError('Bạn không thể chặn chính mình.')
    with transaction.atomic():
        Block.objects.get_or_create(blocker=user, blocked=target)
        ProfileLike.objects.filter(Q(user=user, target=target) | Q(user=target, target=user)).delete()
        Follow.objects.filter(Q(user=user, target=target) | Q(user=target, target=user)).delete()
        alerts.forget_between(user, target)
        Friendship.objects.filter(Q(requester=user, addressee=target) | Q(requester=target, addressee=user)).delete()
        Call.objects.filter(Q(caller=user, callee=target) | Q(caller=target, callee=user),
                            status__in=[Call.Status.RINGING, Call.Status.ACTIVE]) \
            .update(status=Call.Status.ENDED, ended_at=timezone.now())


def unblock(user, target):
    Block.objects.filter(blocker=user, blocked=target).delete()


# ─── Thích và theo dõi trang cá nhân ───

def _set_link(model, kind, user, target, on, mine, error):
    from . import alerts, limits

    if user.pk == target.pk:
        raise SocialError(mine)
    if on:
        if is_blocked(user, target):
            raise SocialError(error)
        limits.check(user, 'link')
        _, created = model.objects.get_or_create(user=user, target=target)
        if created:
            alerts.send(target, user, kind)
    else:
        model.objects.filter(user=user, target=target).delete()
        alerts.retract(target, user, kind)


def set_profile_like(user, target, on):
    from .models import Notification

    _set_link(ProfileLike, Notification.Kind.PROFILE_LIKE, user, target, on,
              'Bạn không thể tự thích trang cá nhân của mình.', 'Bạn không thích được trang cá nhân này.')


def set_follow(user, target, on):
    from .models import Notification

    _set_link(Follow, Notification.Kind.FOLLOW, user, target, on,
              'Bạn không thể tự theo dõi mình.', 'Bạn không theo dõi được người này.')


def profile_counts(person, viewer):
    """Số lượt thích / người theo dõi trang cá nhân của `person` và việc `viewer` đã thích, đã theo dõi chưa."""
    active = Q(user__is_active=True)
    return {
        'likes': ProfileLike.objects.filter(active, target=person).count(),
        'followers': Follow.objects.filter(active, target=person).count(),
        'liked': ProfileLike.objects.filter(user=viewer, target=person).exists(),
        'following': Follow.objects.filter(user=viewer, target=person).exists(),
    }


def friend_ids(user):
    links = Friendship.objects.filter(status=Friendship.Status.ACCEPTED)
    ids = set(links.filter(requester=user).values_list('addressee_id', flat=True))
    ids.update(links.filter(addressee=user).values_list('requester_id', flat=True))
    return ids


def friends_of(user):
    return (User.objects.filter(pk__in=friend_ids(user), is_active=True).select_related('profile')
            .order_by('first_name', 'last_name', 'username'))


def incoming_requests(user):
    return (Friendship.objects.filter(addressee=user, status=Friendship.Status.PENDING, requester__is_active=True)
            .select_related('requester__profile'))


def outgoing_requests(user):
    return (Friendship.objects.filter(requester=user, status=Friendship.Status.PENDING, addressee__is_active=True)
            .select_related('addressee__profile'))


def send_request(sender, target):
    """Gửi lời mời. Nếu người kia đã mời mình trước thì thành bạn luôn. Trả về quan hệ mới."""
    from . import limits

    if sender.pk == target.pk:
        raise SocialError('Bạn không thể kết bạn với chính mình.')
    if is_blocked(sender, target):
        raise SocialError('Bạn không gửi được lời mời cho người này.')
    with transaction.atomic():
        link = friendship_between(sender, target)
        if link:
            if link.status == Friendship.Status.ACCEPTED:
                raise SocialError('Hai bạn đã là bạn bè.')
            if link.requester_id == sender.pk:
                raise SocialError('Bạn đã gửi lời mời cho người này rồi.')
            _accept(link)
            bump_counts(sender.pk)
            return FRIENDS
        if not is_discoverable(target):
            raise SocialError('Người này không nhận lời mời kết bạn.')
        if outgoing_requests(sender).count() >= MAX_PENDING_REQUESTS:
            raise SocialError('Bạn đang có quá nhiều lời mời chưa được trả lời.')
        # Cùng một câu cho cả hai trường hợp: người gửi không biết được mình vừa bị từ chối
        if FriendDecline.objects.filter(requester=sender, addressee=target,
                                        created_at__gt=timezone.now() - DECLINE_COOLDOWN).exists():
            raise SocialError(ASK_LATER)
        limits.check(sender, 'friend')
        if not limits.allow(f'friend:{sender.pk}:{target.pk}', MAX_REQUESTS_PER_PAIR_PER_DAY, 86400):
            raise SocialError(ASK_LATER)
        try:
            with transaction.atomic():
                Friendship.objects.create(requester=sender, addressee=target)
        except IntegrityError:
            raise SocialError('Bạn đã gửi lời mời cho người này rồi.')
    bump_counts(target.pk)
    notify(target, '👋 Lời mời kết bạn', f'{display_name(sender)} muốn kết bạn với bạn.',
           reverse('social:hub'), tag=f'friend-{sender.pk}')
    return OUTGOING


def _accept(link):
    link.status = Friendship.Status.ACCEPTED
    link.responded_at = timezone.now()
    link.save(update_fields=['status', 'responded_at'])
    notify(link.requester, '🤝 Đã là bạn bè', f'{display_name(link.addressee)} đã chấp nhận lời mời kết bạn.',
           reverse('social:profile', args=[link.addressee.username]), tag=f'friend-{link.addressee_id}')


def accept_request(user, other):
    link = Friendship.objects.filter(requester=other, addressee=user, status=Friendship.Status.PENDING).first()
    if not link:
        raise SocialError('Không còn lời mời nào từ người này.')
    _accept(link)
    bump_counts(user.pk)


def decline_request(user, other):
    """
    Từ chối: xoá lời mời, người gửi không được báo. Ghi lại lần từ chối để người đó không mời lại ngay được
    (send_request); người từ chối đổi ý thì vẫn tự gửi lời mời được.
    """
    with transaction.atomic():
        gone, _ = Friendship.objects.filter(requester=other, addressee=user,
                                            status=Friendship.Status.PENDING).delete()
        if gone:
            FriendDecline.objects.update_or_create(requester=other, addressee=user,
                                                   defaults={'created_at': timezone.now()})
    bump_counts(user.pk)


def cancel_request(user, other):
    Friendship.objects.filter(requester=user, addressee=other, status=Friendship.Status.PENDING).delete()
    bump_counts(other.pk)


def unfriend(user, other):
    """Huỷ kết bạn. Tin nhắn cũ vẫn còn nhưng hai bên không nhắn tiếp được."""
    from . import alerts

    link = friendship_between(user, other)
    if link and link.status == Friendship.Status.ACCEPTED:
        link.delete()
        # Bài "bạn bè" của nhau giờ không còn xem được: gỡ các thông báo dẫn tới chúng
        alerts.prune(user)
        alerts.prune(other)


def _relations(viewer, people):
    """{id người kia: quan hệ} cho cả danh sách bằng một truy vấn."""
    state = {}
    links = Friendship.objects.filter(
        Q(requester=viewer, addressee__in=people) | Q(addressee=viewer, requester__in=people))
    for link in links:
        other_id = link.addressee_id if link.requester_id == viewer.pk else link.requester_id
        if link.status == Friendship.Status.ACCEPTED:
            state[other_id] = FRIENDS
        else:
            state[other_id] = OUTGOING if link.requester_id == viewer.pk else INCOMING
    return state


# Mục hồ sơ tìm được -> (mục quyền riêng tư, nhãn hiện trong kết quả)
SEARCH_FIELDS = {'location': ('location', 'Sống tại'), 'school': ('school', 'Học tại'),
                 'interests': ('interests', 'Sở thích'), 'about': ('about', 'Tiểu sử')}


def search_people(viewer, query):
    """
    Tìm theo tên đăng nhập, họ tên, nơi sống, trường, sở thích, tiểu sử; trả về [(user, quan hệ)].
    Một mục hồ sơ chỉ được dùng để tìm khi người tìm được phép xem mục đó: tìm "Đà Nẵng"
    không làm lộ người đang để nơi sống ở chế độ kín.
    """
    from . import privacy

    query = ' '.join((query or '').split()).lstrip('@')[:50]
    if len(query) < 2:
        return []
    match = Q(username__icontains=query)
    for word in query.split():
        match |= Q(first_name__icontains=word) | Q(last_name__icontains=word)
    for field in SEARCH_FIELDS:
        match |= Q(**{f'profile__{field}__icontains': query})
    candidates = list(User.objects.filter(match, is_active=True, profile__is_discoverable=True)
                      .exclude(pk=viewer.pk).exclude(pk__in=blocked_ids(viewer))
                      .select_related('profile').order_by('username')[:200])
    state = _relations(viewer, candidates)
    needle, words = query.casefold(), query.casefold().split()
    out = []
    for person in candidates:
        rel = state.get(person.pk, NONE)
        person.match_note = ''
        names = (person.username.casefold(), person.first_name.casefold(), person.last_name.casefold())
        by_name = needle in names[0] or any(word in name for word in words for name in names[1:])
        if not by_name:
            for field, (section, label) in SEARCH_FIELDS.items():
                value = getattr(person.profile, field)
                if needle in value.casefold() and privacy.can_see(person.profile, section, rel):
                    person.match_note = f'{label}: {value}' if field != 'about' else 'Khớp phần tiểu sử'
                    break
            else:
                continue
        out.append((person, rel))
        if len(out) >= SEARCH_LIMIT:
            break
    return out


def mention_candidates(viewer, query, limit=8):
    """
    Người để gợi ý khi đang gõ "@..." trong bài viết, bình luận: bạn bè trước, rồi tới người khác cho phép
    tìm thấy mình. Chỉ khớp theo tên đăng nhập và họ tên; chưa gõ gì sau @ thì chỉ gợi ý bạn bè.
    """
    query = (query or '').strip().lstrip('@')[:50]
    match = Q()
    if query:
        match = Q(username__icontains=query) | Q(first_name__icontains=query) | Q(last_name__icontains=query)
    hidden = blocked_ids(viewer)
    out = list(friends_of(viewer).filter(match).exclude(pk__in=hidden)[:limit])
    if query and len(out) < limit:
        out += list(User.objects.filter(match, is_active=True, profile__is_discoverable=True)
                    .exclude(pk=viewer.pk).exclude(pk__in=hidden).exclude(pk__in=[p.pk for p in out])
                    .select_related('profile').order_by('username')[:limit - len(out)])
    # Tên bắt đầu bằng chữ đang gõ lên trước; sort ổn định nên bạn bè vẫn đứng trên người lạ
    needle = query.casefold()
    out.sort(key=lambda p: not p.username.casefold().startswith(needle))
    return out


def suggestions(user, limit=6):
    """
    Gợi ý kết bạn: bạn chung, cùng trường, cùng nơi sống, chung sở thích. Chỉ dùng những mục
    mà người được gợi ý để công khai. Trả về [user] kèm thuộc tính `reason`.
    """
    from collections import Counter

    from . import privacy

    mine = friend_ids(user)
    pending = Friendship.objects.filter(Q(requester=user) | Q(addressee=user), status=Friendship.Status.PENDING)
    excluded = mine | {user.pk} | blocked_ids(user)
    for link in pending:
        excluded.update((link.requester_id, link.addressee_id))

    mutual = Counter()
    if mine:
        links = Friendship.objects.filter(Q(requester__in=mine) | Q(addressee__in=mine),
                                          status=Friendship.Status.ACCEPTED)
        for a, b in links.values_list('requester_id', 'addressee_id'):
            for other in (a, b):
                if other not in excluded:
                    mutual[other] += 1

    profile = getattr(user, 'profile', None)
    my_interests = {i.casefold() for i in privacy.split_interests(getattr(profile, 'interests', ''))}
    alike = Q(pk__in=list(mutual))
    if profile and profile.school:
        alike |= Q(profile__school__iexact=profile.school)
    if profile and profile.location:
        alike |= Q(profile__location__iexact=profile.location)
    for interest in my_interests:
        alike |= Q(profile__interests__icontains=interest)
    people = (User.objects.filter(alike, is_active=True, profile__is_discoverable=True)
              .exclude(pk__in=excluded).select_related('profile')[:300])

    scored = []
    for person in people:
        info = privacy.visible_info(person, NONE)
        reasons, score = [], mutual[person.pk] * 3
        if mutual[person.pk]:
            reasons.append(f'{mutual[person.pk]} bạn chung')
        if profile and profile.school and info.get('school', '').casefold() == profile.school.casefold():
            reasons.append('Cùng trường')
            score += 2
        if profile and profile.location and info.get('location', '').casefold() == profile.location.casefold():
            reasons.append('Cùng nơi sống')
            score += 1
        shared = [i for i in info.get('interests', []) if i.casefold() in my_interests]
        if shared:
            reasons.append('Cùng thích ' + ', '.join(shared[:2]))
            score += len(shared)
        if score:
            person.reason = ' · '.join(reasons)
            scored.append((score, person.pk, person))
    scored.sort(key=lambda row: (-row[0], row[1]))
    return [person for _, _, person in scored[:limit]]


# ─── Nhắn tin ───

def _pair(a, b):
    return (a, b) if a.pk < b.pk else (b, a)


def get_conversation(a, b, create=False):
    low, high = _pair(a, b)
    if create:
        return Conversation.objects.get_or_create(user_low=low, user_high=high)[0]
    return Conversation.objects.filter(user_low=low, user_high=high).first()


def is_member(conversation, user):
    if conversation.is_group:
        return ConversationMember.objects.filter(conversation=conversation, user=user).exists()
    return user.pk in (conversation.user_low_id, conversation.user_high_id)


def get_group(user, group_id):
    """Nhóm chat nếu `user` là thành viên, ngược lại None."""
    return Conversation.objects.filter(pk=group_id, is_group=True, members__user=user).first()


def group_members(group):
    return (User.objects.filter(group_memberships__conversation=group).select_related('profile')
            .order_by('group_memberships__id'))


def groups_of(user):
    return Conversation.objects.filter(is_group=True, members__user=user).order_by('-last_message_at')


def group_unread(user):
    """{id nhóm: số tin chưa đọc}. Nhóm đếm theo mốc đã xem của từng thành viên, không theo read_at."""
    # Hai điều kiện trong cùng một filter() nên cùng nói về một dòng thành viên: dòng của chính `user`
    rows = (Message.objects.filter(conversation__members__user=user,
                                   id__gt=F('conversation__members__last_read_id'))
            .exclude(sender=user).values('conversation_id').annotate(n=Count('id')).order_by())
    return {row['conversation_id']: row['n'] for row in rows}


def inbox_page(user, before=None):
    """(một trang hộp thư, mốc để tải trang kế hoặc None). `before`: mốc của trang trước trả về."""
    rows = conversations_of(user, before, INBOX_PAGE + 1)
    more = len(rows) > INBOX_PAGE
    rows = rows[:INBOX_PAGE]
    return rows, (f'{rows[-1].last_message_at.timestamp():.6f}' if more else None)


def talked_to(user):
    """Id những người `user` đã từng nhắn tin riêng (để gợi ý bạn chưa trò chuyện)."""
    ids = set()
    for low, high in (Conversation.objects.filter(Q(user_low=user) | Q(user_high=user), is_group=False,
                                                  last_message_at__isnull=False)
                      .values_list('user_low_id', 'user_high_id')):
        ids.add(high if low == user.pk else low)
    return ids


def conversations_of(user, before=None, limit=None):
    """
    Hộp thư: cuộc trò chuyện (hai người và nhóm) mới nhất trước, kèm tin cuối và số tin chưa đọc.
    `before` (giây, dạng chuỗi) và `limit` để tải từng trang; bỏ trống thì lấy tất cả.
    """
    from datetime import datetime, timezone as dt_timezone

    last = Message.objects.filter(conversation=OuterRef('pk')).order_by('-id')
    groups = ConversationMember.objects.filter(user=user).values('conversation_id')
    scope = Conversation.objects.filter(Q(user_low=user) | Q(user_high=user) | Q(pk__in=groups),
                                        last_message_at__isnull=False)
    if before:
        try:
            scope = scope.filter(last_message_at__lt=datetime.fromtimestamp(float(before), tz=dt_timezone.utc))
        except (TypeError, ValueError, OverflowError, OSError):
            pass
    rows = (scope
            .select_related('user_low__profile', 'user_high__profile')
            .annotate(
                last_body=Subquery(last.values('body')[:1]),
                last_sender_id=Subquery(last.values('sender_id')[:1]),
                last_sender_name=Subquery(last.values('sender__first_name')[:1]),
                last_sender_username=Subquery(last.values('sender__username')[:1]),
                last_kind=Subquery(last.values('attachment_kind')[:1]),
                last_name=Subquery(last.values('attachment_name')[:1]),
                last_sticker=Subquery(last.values('sticker')[:1]),
                last_shared=Subquery(last.values('shared_post_id')[:1]),
                last_system=Subquery(last.values('is_system')[:1]),
                last_deleted=Subquery(last.values('deleted_at')[:1]),
                unread=Count('messages', filter=Q(messages__read_at__isnull=True) & ~Q(messages__sender=user)))
            .order_by('-last_message_at'))
    if limit:
        rows = rows[:limit]
    unread_in_groups = None
    out = []
    for row in rows:
        row.last_is_mine = row.last_sender_id == user.pk and not row.last_system
        row.preview = DELETED_TEXT if row.last_deleted else preview_text(
            row.last_body, row.last_kind, row.last_name, row.last_sticker, row.last_shared)
        if row.is_group:
            if unread_in_groups is None:
                unread_in_groups = group_unread(user)
            row.partner = None
            row.unread = unread_in_groups.get(row.pk, 0)
            row.url = reverse('social:group', args=[row.pk])
            if not row.last_is_mine and not row.last_system:
                row.preview = f'{row.last_sender_name or row.last_sender_username}: {row.preview}'
        else:
            row.partner = row.other(user)
            row.url = reverse('social:thread', args=[row.partner.username])
        out.append(row)
    return out


def size_label(size):
    if size < 1024:
        return f'{size} B'
    if size < 1024 * 1024:
        return f'{size / 1024:.0f} KB'
    return f'{size / 1024 / 1024:.1f} MB'.replace('.', ',')


def clean_filename(name):
    """Tên gốc chỉ dùng để hiển thị và đặt tên khi tải về: bỏ đường dẫn và ký tự điều khiển."""
    name = str(name or '').replace('\\', '/').rsplit('/', 1)[-1]
    name = ''.join(ch for ch in name if ch.isprintable()).strip().strip('.')
    if len(name) > 120:
        root, dot, ext = name.rpartition('.')
        name = f'{root[:110]}.{ext[:8]}' if dot else name[:120]
    return name or 'file'


def prepare_attachment(upload):
    """
    Trả về (kind, content, tên hiển thị). Ảnh (JPG, PNG, WebP, GIF...) được xoay theo EXIF, thu nhỏ
    và lưu lại thành JPEG nên mất EXIF (vị trí GPS, máy chụp). Mọi thứ khác giữ nguyên, chỉ cho tải về.
    """
    from io import BytesIO

    from django.core.files.base import ContentFile
    from PIL import Image, ImageOps

    if not upload.size:
        raise SocialError('File đang trống.')
    if upload.size > MAX_IMAGE_BYTES:
        raise SocialError('File lớn quá: ảnh tối đa 8 MB, file khác tối đa 5 MB.')
    name = clean_filename(upload.name)
    too_big = SocialError('Ảnh có kích thước quá lớn (tối đa 40 megapixel). Hãy thu nhỏ rồi gửi lại.')
    try:
        image = Image.open(upload)   # mới đọc phần đầu file: biết kích thước mà chưa giải nén điểm ảnh
    except Image.DecompressionBombError:
        raise too_big
    except Exception:  # không phải ảnh: gửi như file thường
        image = None
    if image is not None:
        if image.width * image.height > MAX_IMAGE_PIXELS:
            raise too_big
        try:
            image.load()
        except Exception:  # ảnh hỏng: gửi như file thường
            image = None
    if image is not None:
        image = ImageOps.exif_transpose(image)
        if image.mode in ('RGBA', 'LA', 'P'):
            # Nền trong suốt thành nền trắng thay vì đen
            image = image.convert('RGBA')
            flat = Image.new('RGB', image.size, '#ffffff')
            flat.paste(image, mask=image.getchannel('A'))
            image = flat
        else:
            image = image.convert('RGB')
        image.thumbnail((IMAGE_MAX_SIDE, IMAGE_MAX_SIDE))
        out = BytesIO()
        image.save(out, 'JPEG', quality=82, optimize=True)
        return Message.Kind.IMAGE, ContentFile(out.getvalue()), name.rpartition('.')[0] + '.jpg' if '.' in name else name + '.jpg'
    if upload.size > MAX_FILE_BYTES:
        raise SocialError('File tối đa 5 MB.')
    if name.rpartition('.')[2].lower() in BLOCKED_FILE_TYPES and '.' in name:
        raise SocialError('Không gửi được file chương trình (.exe, .bat, .apk...). Hãy nén thành .zip nếu cần.')
    upload.seek(0)
    return Message.Kind.FILE, ContentFile(upload.read()), name


def prepare_voice(upload):
    """Tin nhắn thoại thu từ trình duyệt: chỉ nhận WebM / Ogg / MP4, nhận ra bằng chữ ký đầu file."""
    from django.core.files.base import ContentFile

    if not upload.size:
        raise SocialError('Tin nhắn thoại đang trống.')
    if upload.size > MAX_VOICE_BYTES:
        raise SocialError('Tin nhắn thoại dài quá, tối đa khoảng 3 phút.')
    head = upload.read(12)
    upload.seek(0)
    if head[:4] == b'\x1aE\xdf\xa3':
        ext = 'webm'
    elif head[:4] == b'OggS':
        ext = 'ogg'
    elif head[4:8] == b'ftyp':
        ext = 'm4a'
    else:
        raise SocialError('Tin nhắn thoại không hợp lệ.')
    return Message.Kind.AUDIO, ContentFile(upload.read()), f'voice.{ext}'


def preview_text(body, kind, name, sticker='', shared=None):
    """Một dòng tóm tắt tin nhắn cho hộp thư và thông báo đẩy."""
    if sticker:
        # Nhãn dán hình lưu bằng mã ('ck:07'), không phải thứ để hiện ra
        return 'Nhãn dán' if ':' in sticker else f'{sticker} Sticker'
    if body:
        return body
    if kind == Message.Kind.IMAGE:
        return '📷 Ảnh'
    if kind == Message.Kind.AUDIO:
        return '🎤 Tin nhắn thoại'
    if kind:
        return f'📎 {name}'
    return '🔗 Đã chia sẻ một bài viết' if shared else ''


def _reply_target(conversation, reply_to):
    """Tin được trả lời: phải nằm trong chính cuộc trò chuyện này. Id lạ hoặc tin hệ thống thì bỏ qua."""
    if not reply_to or conversation is None or not str(reply_to).isdigit():
        return None
    return Message.objects.filter(pk=int(reply_to), conversation=conversation, is_system=False).first()


def _prepare(sender, body, upload, voice, duration, sticker, shared_post):
    """Kiểm tra và chuẩn bị nội dung một tin nhắn (dùng chung cho chat hai người và nhóm)."""
    from .stickers import STICKER_SET

    body = (body or '').replace('\r\n', '\n').strip()
    sticker = (sticker or '').strip()
    if sticker:
        if sticker not in STICKER_SET:
            raise SocialError('Sticker không hợp lệ.')
        body, upload, shared_post = '', None, None
    if not body and not upload and not sticker and not shared_post:
        raise SocialError('Tin nhắn đang trống.')
    if len(body) > MAX_MESSAGE_LENGTH:
        raise SocialError(f'Tin nhắn dài quá {MAX_MESSAGE_LENGTH} ký tự.')
    minute_ago = timezone.now() - timedelta(minutes=1)
    if Message.objects.filter(sender=sender, created_at__gte=minute_ago, is_system=False).count() \
            >= MAX_MESSAGES_PER_MINUTE:
        raise SocialError('Bạn gửi nhanh quá, chờ một chút rồi gửi tiếp.')
    kind, content, filename, seconds = '', None, '', 0
    if upload and voice:
        kind, content, filename = prepare_voice(upload)
        try:
            seconds = min(max(int(float(duration or 0)), 1), MAX_VOICE_SECONDS)
        except (TypeError, ValueError):
            seconds = 1
    elif upload:
        kind, content, filename = prepare_attachment(upload)
    return {'body': body, 'sticker': sticker, 'shared_post': shared_post, 'kind': kind, 'content': content,
            'filename': filename, 'duration': seconds}


def _store(sender, conversation, parts, reply_to=None):
    """Lưu tin nhắn đã chuẩn bị vào cuộc trò chuyện (gọi bên trong transaction)."""
    content = parts['content']
    message = Message(conversation=conversation, sender=sender, body=parts['body'], sticker=parts['sticker'],
                      shared_post=parts['shared_post'], reply_to=_reply_target(conversation, reply_to),
                      attachment_kind=parts['kind'],
                      attachment_name=parts['filename'], attachment_size=content.size if content else 0,
                      duration=parts['duration'])
    if content:
        message.attachment.save(parts['filename'], content, save=False)
    message.save()
    Conversation.objects.filter(pk=conversation.pk).update(last_message_at=message.created_at)
    return message


def _preview(parts):
    return preview_text(parts['body'], parts['kind'], parts['filename'], parts['sticker'], parts['shared_post'])[:120]


def send_message(sender, recipient, body, upload=None, *, voice=False, duration=0, sticker='', shared_post=None,
                 reply_to=None):
    if not are_friends(sender, recipient):
        raise SocialError('Chỉ nhắn tin được với bạn bè.')
    parts = _prepare(sender, body, upload, voice, duration, sticker, shared_post)
    with transaction.atomic():
        conversation = get_conversation(sender, recipient, create=True)
        # Người nhận đang có tin chưa đọc thì đã được báo rồi: không đẩy thông báo cho từng tin
        already_waiting = conversation.messages.filter(sender=sender, read_at__isnull=True).exists()
        message = _store(sender, conversation, parts, reply_to)
    bump_counts(recipient.pk)
    if not already_waiting:
        notify(recipient, f'💬 {display_name(sender)}', _preview(parts),
               reverse('social:thread', args=[sender.username]), tag=f'chat-{sender.pk}')
    return message


def send_group_message(sender, group, body, upload=None, *, voice=False, duration=0, sticker='', shared_post=None,
                       reply_to=None):
    if not group.is_group or not is_member(group, sender):
        raise SocialError('Bạn không ở trong nhóm này.')
    parts = _prepare(sender, body, upload, voice, duration, sticker, shared_post)
    with transaction.atomic():
        previous = group.messages.order_by('-id').values_list('id', flat=True).first() or 0
        message = _store(sender, group, parts, reply_to)
        ConversationMember.objects.filter(conversation=group, user=sender).update(last_read_id=message.pk)
        # Chỉ báo cho người đã đọc hết tin trước đó: người đang có tin chờ thì đã được báo rồi
        caught_up = list(User.objects.filter(group_memberships__conversation=group, is_active=True,
                                             group_memberships__last_read_id__gte=previous).exclude(pk=sender.pk))
    bump_counts(*[member.pk for member in caught_up])
    for member in caught_up:
        notify(member, f'👥 {group.title}', f'{display_name(sender)}: {_preview(parts)}'[:120],
               reverse('social:group', args=[group.pk]), tag=f'group-{group.pk}')
    return message


def mark_read(conversation, reader):
    if conversation.is_group:
        latest = conversation.messages.order_by('-id').values_list('id', flat=True).first() or 0
        changed = (ConversationMember.objects.filter(conversation=conversation, user=reader, last_read_id__lt=latest)
                   .update(last_read_id=latest))
    else:
        changed = (conversation.messages.filter(read_at__isnull=True).exclude(sender=reader)
                   .update(read_at=timezone.now()))
    if changed:
        bump_counts(reader.pk)
    return changed


def last_seen_id(conversation, user):
    """Id tin mới nhất của `user` mà người kia đã đọc (để hiện "Đã xem"). Nhóm không hiện "Đã xem"."""
    if conversation.is_group:
        return 0
    return (conversation.messages.filter(sender=user, read_at__isnull=False)
            .order_by('-id').values_list('id', flat=True).first()) or 0


def _post_card(post):
    """Thẻ tóm tắt bài viết được gửi kèm tin nhắn."""
    return {
        'url': reverse('social:post', args=[post.pk]), 'author': display_name(post.author),
        'text': post.body[:160], 'image': reverse('social:post_image', args=[post.pk]) if post.images.all() else '',
    }


def _reply_card(message, original):
    """Đoạn trích của tin được trả lời, hiện phía trên tin trả lời."""
    if original is None:
        return None
    if original.deleted_at:
        text = DELETED_TEXT
    else:
        text = preview_text(original.body, original.attachment_kind, original.attachment_name, original.sticker,
                            original.shared_post_id)
    return {'id': original.pk, 'sender': display_name(original.sender), 'text': text[:120]}


def _reaction_summary(by_kind):
    """[{emoji, n}] nhiều nhất trước, theo thứ tự cố định của bộ cảm xúc khi bằng nhau."""
    order = list(Reaction.EMOJI)
    rows = sorted(by_kind.items(), key=lambda kv: (-kv[1], order.index(kv[0]) if kv[0] in order else 99))
    return [{'emoji': Reaction.EMOJI.get(kind, ''), 'n': n} for kind, n in rows]


def serialize(message, viewer, group=False, visible=None, reactions=None):
    """
    `visible`: {id: bài viết} người xem được phép thấy; `reactions`: {id tin: ({kind: số}, cảm xúc của người xem)}.
    serialize_many tính sẵn cả hai cho cả trang; để None thì hàm này tự truy vấn cho riêng tin này.
    """
    local = timezone.localtime(message.created_at)
    out = {
        'id': message.pk, 'mine': message.sender_id == viewer.pk and not message.is_system, 'body': message.body,
        'attachment': None, 'time': local.strftime('%H:%M'), 'day': local.strftime('%d/%m/%Y'),
        'sticker': message.sticker, 'sticker_url': stickers.image_url(message.sticker),
        'system': message.is_system, 'post': None, 'sender': '', 'deleted': False, 'reply': None,
        'reactions': [], 'my_reaction': '',
    }
    if group and not out['mine'] and not message.is_system:
        out['sender'] = display_name(message.sender)
    if message.deleted_at:
        # Đã thu hồi: không gửi xuống bất cứ phần nào của nội dung cũ
        out.update({'deleted': True, 'body': '', 'sticker': '', 'sticker_url': ''})
        return out
    if message.attachment:
        out['attachment'] = {
            'url': reverse('social:attachment', args=[message.pk]), 'image': message.is_image,
            'audio': message.is_audio, 'duration': message.duration,
            'name': message.attachment_name, 'size': size_label(message.attachment_size),
        }
    if message.shared_post_id:
        if visible is None:
            from . import posts

            post = posts.get_visible(viewer, message.shared_post_id)
        else:
            post = visible.get(message.shared_post_id)
        out['post'] = _post_card(post) if post else {'gone': True}
    if message.reply_to_id:
        out['reply'] = _reply_card(message, message.reply_to)
    if reactions is None:
        reactions = _reactions_for([message.pk], viewer)
    by_kind, mine = reactions.get(message.pk, ({}, ''))
    out['reactions'] = _reaction_summary(by_kind)
    out['my_reaction'] = mine
    return out


def _reactions_for(message_ids, viewer):
    """{id tin: ({kind: số lượt}, cảm xúc của `viewer` hoặc '')} bằng hai truy vấn cho cả trang."""
    out = {}
    if not message_ids:
        return out
    for row in (MessageReaction.objects.filter(message_id__in=message_ids).values('message_id', 'kind')
                .annotate(n=Count('id'))):
        out.setdefault(row['message_id'], ({}, ''))[0][row['kind']] = row['n']
    for message_id, kind in (MessageReaction.objects.filter(message_id__in=message_ids, user=viewer)
                             .values_list('message_id', 'kind')):
        out[message_id] = (out.get(message_id, ({}, ''))[0], kind)
    return out


def serialize_many(messages, viewer, group=False):
    from . import posts

    messages = list(messages)
    ids = {m.shared_post_id for m in messages if m.shared_post_id and not m.deleted_at}
    visible = {p.pk: p for p in posts.visible_posts(viewer).filter(pk__in=ids)} if ids else {}
    reactions = _reactions_for([m.pk for m in messages], viewer)
    return [serialize(m, viewer, group, visible, reactions) for m in messages]


def history(conversation):
    """Tin nhắn của một cuộc trò chuyện kèm sẵn người gửi và tin được trả lời (để dựng JSON không truy vấn thêm)."""
    return conversation.messages.select_related('sender', 'reply_to__sender')


def get_message(user, message_id):
    """Tin nhắn nếu `user` đang ở trong cuộc trò chuyện chứa nó (hai người hoặc nhóm), ngược lại None."""
    return (Message.objects.select_related('conversation', 'sender', 'reply_to__sender')
            .filter(Q(conversation__user_low=user) | Q(conversation__user_high=user)
                    | Q(conversation__members__user=user), pk=message_id).distinct().first())


def unsend_message(user, message):
    """
    Thu hồi tin mình đã gửi: chữ, sticker, bài chia sẻ và file đính kèm bị xoá hẳn khỏi máy chủ, cả hai
    bên chỉ còn thấy dòng "Tin nhắn đã thu hồi". Cảm xúc về tin đó cũng bị xoá.
    """
    if message.is_system or message.sender_id != user.pk:
        raise SocialError('Bạn chỉ thu hồi được tin nhắn của mình.')
    return wipe_message(message)


def wipe_message(message):
    """Xoá hẳn nội dung một tin (người gửi thu hồi, hoặc quản trị viên gỡ tin bị báo cáo)."""
    if message.deleted_at:
        return message
    now = timezone.now()
    with transaction.atomic():
        name = message.attachment.name if message.attachment else ''
        storage = message.attachment.storage
        message.body, message.sticker, message.shared_post, message.reply_to = '', '', None, None
        message.attachment, message.attachment_kind, message.attachment_name = '', '', ''
        message.attachment_size, message.duration = 0, 0
        message.deleted_at = message.updated_at = now
        message.save()
        MessageReaction.objects.filter(message=message).delete()
        if name:
            transaction.on_commit(lambda: _delete_file(storage, name))
    return message


def _delete_file(storage, name):
    """Xoá file sau khi tin đã được thu hồi. Tin đã mất nội dung rồi nên lỗi xoá file không được làm hỏng yêu cầu."""
    try:
        storage.delete(name)
    except OSError:
        import logging

        logging.getLogger(__name__).warning('Chưa xoá được file của tin nhắn đã thu hồi: %s', name)


def react_message(user, message, kind):
    """Bấm lại đúng cảm xúc đang chọn (hoặc gửi rỗng) thì gỡ; chọn cảm xúc khác thì đổi. Trả về cảm xúc mới."""
    from . import limits

    if message.is_system or message.deleted_at:
        raise SocialError('Không bày tỏ cảm xúc được với tin nhắn này.')
    if not is_member(message.conversation, user):
        raise SocialError('Bạn không ở trong cuộc trò chuyện này.')
    limits.check(user, 'react')
    current = MessageReaction.objects.filter(message=message, user=user).first()
    if not kind or (current and current.kind == kind):
        if current:
            current.delete()
        now = ''
    elif kind not in Reaction.Kind.values:
        raise SocialError('Cảm xúc không hợp lệ.')
    else:
        try:
            with transaction.atomic():
                MessageReaction.objects.update_or_create(message=message, user=user, defaults={'kind': kind})
        except IntegrityError:   # bấm đúp
            MessageReaction.objects.filter(message=message, user=user).update(kind=kind)
        now = kind
    Message.objects.filter(pk=message.pk).update(updated_at=timezone.now())
    return now


def changed_since(conversation, since):
    """Các tin đã đổi (bị thu hồi, đổi cảm xúc) sau mốc `since`, để trang chat đang mở vẽ lại."""
    if since is None:
        return []
    return list(history(conversation).filter(updated_at__gt=since).order_by('updated_at')[:MAX_CHANGED])


# ─── Nhóm chat ───

def _system(group, actor, text):
    message = Message.objects.create(conversation=group, sender=actor, body=text[:MAX_MESSAGE_LENGTH], is_system=True)
    Conversation.objects.filter(pk=group.pk).update(last_message_at=message.created_at)
    ConversationMember.objects.filter(conversation=group, user=actor).update(last_read_id=message.pk)
    return message


def _clean_title(title):
    return ' '.join((title or '').split())[:MAX_GROUP_TITLE]


def _friends_among(user, user_ids):
    """Những người trong `user_ids` đang là bạn của `user` (chỉ thêm được bạn bè vào nhóm)."""
    wanted = set()
    for value in user_ids:
        try:
            wanted.add(int(value))
        except (TypeError, ValueError):
            continue
    return list(User.objects.filter(pk__in=wanted & friend_ids(user), is_active=True))


def create_group(owner, title, user_ids):
    from . import limits

    people = _friends_among(owner, user_ids)
    if len(people) < 2:
        raise SocialError('Chọn ít nhất 2 người bạn để tạo nhóm.')
    if len(people) + 1 > MAX_GROUP_MEMBERS:
        raise SocialError(f'Nhóm tối đa {MAX_GROUP_MEMBERS} người.')
    limits.check(owner, 'group', 'Bạn tạo nhiều nhóm quá, chờ một lúc rồi tạo tiếp.')
    title = _clean_title(title) or _clean_title(', '.join(display_name(p) for p in [owner, *people]))
    with transaction.atomic():
        group = Conversation.objects.create(is_group=True, title=title, owner=owner)
        ConversationMember.objects.bulk_create(
            [ConversationMember(conversation=group, user=person) for person in [owner, *people]])
        _system(group, owner, f'{display_name(owner)} đã tạo nhóm.')
    for person in people:
        notify(person, f'👥 {title}', f'{display_name(owner)} đã thêm bạn vào nhóm.',
               reverse('social:group', args=[group.pk]), tag=f'group-{group.pk}')
    return group


def add_to_group(user, group, user_ids):
    """Thành viên nào cũng thêm được bạn của mình vào nhóm."""
    current = set(ConversationMember.objects.filter(conversation=group).values_list('user_id', flat=True))
    if user.pk not in current:
        raise SocialError('Bạn không ở trong nhóm này.')
    people = [p for p in _friends_among(user, user_ids) if p.pk not in current]
    if not people:
        raise SocialError('Chọn ít nhất một người bạn chưa ở trong nhóm.')
    if len(current) + len(people) > MAX_GROUP_MEMBERS:
        raise SocialError(f'Nhóm tối đa {MAX_GROUP_MEMBERS} người.')
    with transaction.atomic():
        latest = group.messages.order_by('-id').values_list('id', flat=True).first() or 0
        # Người mới không bị đếm các tin cũ là "chưa đọc"
        ConversationMember.objects.bulk_create(
            [ConversationMember(conversation=group, user=person, last_read_id=latest) for person in people])
        _system(group, user, f'{display_name(user)} đã thêm {", ".join(display_name(p) for p in people)}.')
    for person in people:
        notify(person, f'👥 {group.title}', f'{display_name(user)} đã thêm bạn vào nhóm.',
               reverse('social:group', args=[group.pk]), tag=f'group-{group.pk}')
    return people


def leave_group(user, group):
    """Rời nhóm. Trưởng nhóm rời thì người vào sớm nhất lên thay; không còn ai thì nhóm bị xoá."""
    with transaction.atomic():
        if not ConversationMember.objects.filter(conversation=group, user=user).delete()[0]:
            raise SocialError('Bạn không ở trong nhóm này.')
        heir = ConversationMember.objects.filter(conversation=group).select_related('user').first()
        if heir is None:
            group.delete()
            return
        if group.owner_id == user.pk or group.owner_id is None:
            group.owner = heir.user
            group.save(update_fields=['owner'])
        _system(group, user, f'{display_name(user)} đã rời nhóm.')


def remove_from_group(user, group, target):
    if group.owner_id != user.pk:
        raise SocialError('Chỉ trưởng nhóm mới xoá được thành viên.')
    if target.pk == user.pk:
        raise SocialError('Muốn rời nhóm, hãy bấm "Rời nhóm".')
    with transaction.atomic():
        if not ConversationMember.objects.filter(conversation=group, user=target).delete()[0]:
            raise SocialError('Người này không ở trong nhóm.')
        _system(group, user, f'{display_name(user)} đã xoá {display_name(target)} khỏi nhóm.')


def rename_group(user, group, title):
    title = _clean_title(title)
    if not title:
        raise SocialError('Tên nhóm đang trống.')
    if not is_member(group, user):
        raise SocialError('Bạn không ở trong nhóm này.')
    if title != group.title:
        with transaction.atomic():
            group.title = title
            group.save(update_fields=['title'])
            _system(group, user, f'{display_name(user)} đã đổi tên nhóm thành "{title}".')


def counts(user):
    """
    Số trên huy hiệu ở menu: lời mời đang chờ, tin nhắn chưa đọc, thông báo, lời mời thử thách.
    Trang nào cũng cần các số này (và cứ 20 giây lại hỏi một lần) nên kết quả được nhớ COUNTS_TTL giây;
    việc làm đổi số của một người thì gọi bump_counts để người đó thấy ngay.
    """
    key = _counts_key(user.pk)
    found = cache.get(key)
    if found is None:
        from . import alerts, arena

        unread = (Message.objects.filter(Q(conversation__user_low=user) | Q(conversation__user_high=user),
                                         read_at__isnull=True).exclude(sender=user).count())
        found = {'requests': incoming_requests(user).count(), 'unread': unread + sum(group_unread(user).values()),
                 'alerts': alerts.unread_count(user), 'challenges': arena.pending_invites(user)}
        cache.set(key, found, COUNTS_TTL)
    return dict(found)


def _counts_key(user_id):
    return f'social-counts:{user_id}'


def bump_counts(*user_ids):
    """Quên số huy hiệu đang nhớ của những người này: lần hỏi kế tiếp sẽ đếm lại."""
    if user_ids:
        cache.delete_many([_counts_key(user_id) for user_id in user_ids])


def age_of(birth_date, today=None):
    today = today or timezone.localdate()
    return today.year - birth_date.year - ((today.month, today.day) < (birth_date.month, birth_date.day))


# ─── Thông báo đẩy ───

def notify(user, title, body, url, tag=''):
    """Gửi push sau khi transaction xong, trên luồng riêng để người gửi không phải chờ máy chủ push."""
    from core.push import is_configured, send_push

    if not is_configured():
        return

    def run():
        try:
            send_push(user, title, body, url, tag=tag)
        finally:
            connection.close()

    transaction.on_commit(lambda: threading.Thread(target=run, daemon=True).start())
