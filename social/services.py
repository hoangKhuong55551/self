"""Nghiệp vụ kết bạn và nhắn tin. View chỉ gọi các hàm ở đây; mọi kiểm tra quyền nằm trong file này."""
import threading
from datetime import timedelta

from django.contrib.auth import get_user_model
from django.db import IntegrityError, connection, transaction
from django.db.models import Count, OuterRef, Q, Subquery
from django.urls import reverse
from django.utils import timezone

from .models import Conversation, Friendship, Message

User = get_user_model()

MAX_MESSAGE_LENGTH = 2000
# Bản chạy online lưu file ngay trong Postgres nên giới hạn phải nhỏ
MAX_IMAGE_BYTES = 8 * 1024 * 1024   # ảnh gốc; sau đó được thu về IMAGE_MAX_SIDE và nén JPEG
MAX_FILE_BYTES = 5 * 1024 * 1024
IMAGE_MAX_SIDE = 1600
MAX_PENDING_REQUESTS = 50       # số lời mời đang chờ một người được gửi đi
MAX_MESSAGES_PER_MINUTE = 30
PAGE_SIZE = 50
SEARCH_LIMIT = 20

# Quan hệ của người xem với người kia
SELF, FRIENDS, OUTGOING, INCOMING, NONE = 'self', 'friends', 'outgoing', 'incoming', 'none'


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
        return NONE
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
    return other.is_active and (is_discoverable(other) or relation(viewer, other) != NONE)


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
    if sender.pk == target.pk:
        raise SocialError('Bạn không thể kết bạn với chính mình.')
    with transaction.atomic():
        link = friendship_between(sender, target)
        if link:
            if link.status == Friendship.Status.ACCEPTED:
                raise SocialError('Hai bạn đã là bạn bè.')
            if link.requester_id == sender.pk:
                raise SocialError('Bạn đã gửi lời mời cho người này rồi.')
            _accept(link)
            return FRIENDS
        if not is_discoverable(target):
            raise SocialError('Người này không nhận lời mời kết bạn.')
        if outgoing_requests(sender).count() >= MAX_PENDING_REQUESTS:
            raise SocialError('Bạn đang có quá nhiều lời mời chưa được trả lời.')
        try:
            with transaction.atomic():
                Friendship.objects.create(requester=sender, addressee=target)
        except IntegrityError:
            raise SocialError('Bạn đã gửi lời mời cho người này rồi.')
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


def decline_request(user, other):
    """Từ chối: xoá lời mời, người gửi không được báo."""
    Friendship.objects.filter(requester=other, addressee=user, status=Friendship.Status.PENDING).delete()


def cancel_request(user, other):
    Friendship.objects.filter(requester=user, addressee=other, status=Friendship.Status.PENDING).delete()


def unfriend(user, other):
    """Huỷ kết bạn. Tin nhắn cũ vẫn còn nhưng hai bên không nhắn tiếp được."""
    link = friendship_between(user, other)
    if link and link.status == Friendship.Status.ACCEPTED:
        link.delete()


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
                      .exclude(pk=viewer.pk).select_related('profile').order_by('username')[:200])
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


def suggestions(user, limit=6):
    """
    Gợi ý kết bạn: bạn chung, cùng trường, cùng nơi sống, chung sở thích. Chỉ dùng những mục
    mà người được gợi ý để công khai. Trả về [user] kèm thuộc tính `reason`.
    """
    from collections import Counter

    from . import privacy

    mine = friend_ids(user)
    pending = Friendship.objects.filter(Q(requester=user) | Q(addressee=user), status=Friendship.Status.PENDING)
    excluded = mine | {user.pk}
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


def conversations_of(user):
    """Hộp thư: cuộc trò chuyện mới nhất trước, kèm tin cuối và số tin chưa đọc."""
    last = Message.objects.filter(conversation=OuterRef('pk')).order_by('-id')
    rows = (Conversation.objects.filter(Q(user_low=user) | Q(user_high=user), last_message_at__isnull=False)
            .select_related('user_low__profile', 'user_high__profile')
            .annotate(
                last_body=Subquery(last.values('body')[:1]),
                last_sender_id=Subquery(last.values('sender_id')[:1]),
                last_kind=Subquery(last.values('attachment_kind')[:1]),
                last_name=Subquery(last.values('attachment_name')[:1]),
                unread=Count('messages', filter=Q(messages__read_at__isnull=True) & ~Q(messages__sender=user)))
            .order_by('-last_message_at'))
    out = []
    for row in rows:
        row.partner = row.other(user)
        row.last_is_mine = row.last_sender_id == user.pk
        row.preview = preview_text(row.last_body, row.last_kind, row.last_name)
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
    try:
        image = Image.open(upload)
        image.load()
    except Exception:  # không phải ảnh (hoặc ảnh hỏng): gửi như file thường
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
    upload.seek(0)
    return Message.Kind.FILE, ContentFile(upload.read()), name


def preview_text(body, kind, name):
    """Một dòng tóm tắt tin nhắn cho hộp thư và thông báo đẩy."""
    if body:
        return body
    return '📷 Ảnh' if kind == Message.Kind.IMAGE else f'📎 {name}' if kind else ''


def send_message(sender, recipient, body, upload=None):
    body = (body or '').replace('\r\n', '\n').strip()
    if not body and not upload:
        raise SocialError('Tin nhắn đang trống.')
    if len(body) > MAX_MESSAGE_LENGTH:
        raise SocialError(f'Tin nhắn dài quá {MAX_MESSAGE_LENGTH} ký tự.')
    if not are_friends(sender, recipient):
        raise SocialError('Chỉ nhắn tin được với bạn bè.')
    minute_ago = timezone.now() - timedelta(minutes=1)
    if Message.objects.filter(sender=sender, created_at__gte=minute_ago).count() >= MAX_MESSAGES_PER_MINUTE:
        raise SocialError('Bạn gửi nhanh quá, chờ một chút rồi gửi tiếp.')
    kind, content, filename = prepare_attachment(upload) if upload else ('', None, '')

    with transaction.atomic():
        conversation = get_conversation(sender, recipient, create=True)
        # Người nhận đang có tin chưa đọc thì đã được báo rồi: không đẩy thông báo cho từng tin
        already_waiting = conversation.messages.filter(sender=sender, read_at__isnull=True).exists()
        message = Message(conversation=conversation, sender=sender, body=body, attachment_kind=kind,
                          attachment_name=filename, attachment_size=content.size if content else 0)
        if content:
            message.attachment.save(filename, content, save=False)
        message.save()
        Conversation.objects.filter(pk=conversation.pk).update(last_message_at=message.created_at)
    if not already_waiting:
        notify(recipient, f'💬 {display_name(sender)}', preview_text(body, kind, filename)[:120],
               reverse('social:thread', args=[sender.username]), tag=f'chat-{sender.pk}')
    return message


def mark_read(conversation, reader):
    return (conversation.messages.filter(read_at__isnull=True).exclude(sender=reader)
            .update(read_at=timezone.now()))


def last_seen_id(conversation, user):
    """Id tin mới nhất của `user` mà người kia đã đọc (để hiện "Đã xem")."""
    return (conversation.messages.filter(sender=user, read_at__isnull=False)
            .order_by('-id').values_list('id', flat=True).first()) or 0


def serialize(message, viewer):
    local = timezone.localtime(message.created_at)
    attachment = None
    if message.attachment:
        attachment = {
            'url': reverse('social:attachment', args=[message.pk]), 'image': message.is_image,
            'name': message.attachment_name, 'size': size_label(message.attachment_size),
        }
    return {
        'id': message.pk, 'mine': message.sender_id == viewer.pk, 'body': message.body,
        'attachment': attachment, 'time': local.strftime('%H:%M'), 'day': local.strftime('%d/%m/%Y'),
    }


def counts(user):
    """Số trên huy hiệu ở menu: lời mời đang chờ và tin nhắn chưa đọc."""
    unread = (Message.objects.filter(Q(conversation__user_low=user) | Q(conversation__user_high=user),
                                     read_at__isnull=True).exclude(sender=user).count())
    return {'requests': incoming_requests(user).count(), 'unread': unread}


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
