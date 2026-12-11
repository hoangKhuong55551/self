"""
Thông báo trong chuông (bên cạnh phần nhắc hạn của core/notifications.py): ai đó bày tỏ cảm xúc, bình luận,
trả lời, chia sẻ bài viết / bình luận của mình, thích trang cá nhân, theo dõi mình, hoặc người mình theo dõi đăng bài.
Mỗi thông báo là một dòng Notification; câu chữ và đường dẫn dựng ở đây lúc hiển thị.
"""
from datetime import timedelta

from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Follow, Mute, Notification, Post

Kind = Notification.Kind
BELL_LIMIT = 8          # số thông báo trong chuông
PAGE_LIMIT = 30         # số cụm thông báo mỗi trang ở "Tất cả thông báo"
SCAN_LIMIT = 400        # số dòng được đọc mỗi lần để gộp thành cụm
MAX_FOLLOWERS_NOTIFIED = 500
# Gỡ rồi bật lại (thích / bỏ thích, theo dõi / bỏ theo dõi, thả / gỡ cảm xúc) trong khoảng này thì
# thông báo cũ hiện lại, không gửi thông báo đẩy mới: bấm liên tục không làm phiền được người kia.
RETRACT_COOLDOWN = timedelta(hours=1)

# loại -> (icon, màu, câu sau tên người làm)
STYLES = {
    Kind.POST_REACT: ('bi-emoji-smile-fill', 'warning', 'đã bày tỏ cảm xúc về bài viết của bạn'),
    Kind.COMMENT: ('bi-chat-fill', 'info', 'đã bình luận về bài viết của bạn'),
    Kind.COMMENT_REACT: ('bi-emoji-smile-fill', 'warning', 'đã bày tỏ cảm xúc về bình luận của bạn'),
    Kind.REPLY: ('bi-reply-fill', 'info', 'đã trả lời bình luận của bạn'),
    Kind.POST_SHARE: ('bi-arrow-90deg-right', 'success', 'đã chia sẻ bài viết của bạn'),
    Kind.COMMENT_SHARE: ('bi-arrow-90deg-right', 'success', 'đã chia sẻ bình luận của bạn'),
    Kind.PROFILE_LIKE: ('bi-hand-thumbs-up-fill', 'primary', 'đã thích trang cá nhân của bạn'),
    Kind.FOLLOW: ('bi-person-plus-fill', 'primary', 'đã bắt đầu theo dõi bạn'),
    Kind.NEW_POST: ('bi-newspaper', 'success', 'vừa đăng bài viết mới'),
    Kind.MENTION: ('bi-at', 'primary', 'đã nhắc tới bạn trong một bài viết'),
    Kind.CHALLENGE: ('bi-trophy-fill', 'warning', 'mời bạn tham gia một thử thách'),
}
# Bấm lại thì gỡ được: mỗi (người làm, đối tượng) chỉ có một thông báo, gỡ thì thông báo cũng mất
REPEATABLE = (Kind.POST_REACT, Kind.COMMENT_REACT, Kind.PROFILE_LIKE, Kind.FOLLOW)


def _url(alert):
    if alert.challenge_id:
        return reverse('social:challenge', args=[alert.challenge_id])
    if alert.post_id:
        url = reverse('social:post', args=[alert.post_id])
        # ?c=: trang bài viết tải đủ bình luận để bình luận này (có thể đã cũ) nằm trong trang
        return f'{url}?c={alert.comment_id}#comment-{alert.comment_id}' if alert.comment_id else url
    return reverse('social:profile', args=[alert.actor.username])


def _names(actors):
    """'An' / 'An và Bình' / 'An, Bình và 3 người khác' (người mới nhất đứng trước)."""
    names = [services.display_name(actor) for actor in actors[:2]]
    if len(actors) <= 2:
        return ' và '.join(names)
    return f'{", ".join(names)} và {len(actors) - 2} người khác'


def describe(alert, actors=None, unread=None):
    """`alert` là thông báo mới nhất của một cụm; `actors` là mọi người trong cụm đó."""
    icon, tone, phrase = STYLES[alert.kind]
    if alert.kind == Kind.MENTION and alert.comment_id:
        phrase = 'đã nhắc tới bạn trong một bình luận'
    actors = actors or [alert.actor]
    return {
        'id': alert.pk, 'icon': icon, 'tone': tone, 'actor': alert.actor, 'count': len(actors),
        'name': _names(actors), 'phrase': phrase, 'text': alert.text if len(actors) == 1 else '',
        'url': _url(alert), 'unread': alert.read_at is None if unread is None else unread,
        'created_at': alert.created_at,
    }


def _group_key(alert):
    """Thông báo cùng loại về cùng một thứ gộp làm một: "An, Bình và 3 người khác đã thích trang cá nhân của bạn"."""
    if alert.kind in (Kind.PROFILE_LIKE, Kind.FOLLOW):
        return (alert.kind,)
    if alert.kind == Kind.CHALLENGE:
        return (alert.kind, alert.challenge_id)
    if alert.kind in (Kind.COMMENT_REACT, Kind.COMMENT_SHARE):
        return (alert.kind, alert.comment_id)
    if alert.kind == Kind.MENTION:
        return (alert.kind, alert.post_id, alert.comment_id)
    if alert.kind == Kind.NEW_POST:
        return (alert.kind, alert.post_id, alert.actor_id)
    return (alert.kind, alert.post_id)


def send(recipient, actor, kind, post=None, comment=None, text='', challenge=None):
    """
    Ghi một thông báo cho `recipient` và gửi push. Không báo cho chính mình, giữa hai người đã chặn nhau,
    hay khi người nhận đã tắt tiếng người làm.
    """
    if recipient.pk == actor.pk or not recipient.is_active or services.is_blocked(recipient, actor):
        return None
    if Mute.objects.filter(user=recipient, target=actor).exists():
        return None
    text = ' '.join((text or '').split())[:140]
    if kind in REPEATABLE:
        alert = Notification.objects.filter(recipient=recipient, actor=actor, kind=kind, post=post,
                                            comment=comment).first()
        if alert is not None:
            fresh = alert.retracted_at is None or timezone.now() - alert.retracted_at < RETRACT_COOLDOWN
            if fresh:
                # Đổi cảm xúc, hoặc vừa gỡ đã bật lại: dùng lại thông báo cũ, không báo lại
                if alert.text != text or alert.retracted_at is not None:
                    alert.text, alert.retracted_at = text, None
                    alert.save(update_fields=['text', 'retracted_at'])
                return alert
            alert.delete()   # gỡ đã lâu: coi như một lần mới
        alert = Notification.objects.create(recipient=recipient, actor=actor, kind=kind, post=post,
                                            comment=comment, text=text)
    else:
        alert = Notification.objects.create(recipient=recipient, actor=actor, kind=kind, post=post,
                                            comment=comment, challenge=challenge, text=text)
    services.bump_counts(recipient.pk)
    item = describe(alert)
    tag = f'post-{post.pk}' if post else f'challenge-{challenge.pk}' if challenge else f'profile-{actor.pk}'
    services.notify(recipient, f'{item["name"]} {item["phrase"]}', text, item['url'], tag=tag)
    return alert


def retract(recipient, actor, kind, post=None, comment=None):
    """
    Gỡ cảm xúc / bỏ thích / bỏ theo dõi: thông báo tương ứng biến mất khỏi chuông. Dòng được giữ lại (đánh
    dấu đã gỡ) để `send` biết người này vừa gỡ xong; `mark_read` dọn các dòng đã gỡ lâu.
    """
    Notification.objects.filter(recipient=recipient, actor=actor, kind=kind, post=post, comment=comment,
                                retracted_at__isnull=True).update(retracted_at=timezone.now())


def forget_between(a, b):
    """Hai người chặn nhau: xoá thông báo họ từng gửi cho nhau."""
    Notification.objects.filter(Q(recipient=a, actor=b) | Q(recipient=b, actor=a)).delete()


def announce_post(post):
    """Báo cho người theo dõi tác giả khi có bài cá nhân mới mà họ xem được."""
    if post.community_id or post.visibility == Post.Visibility.ME:
        return
    author = post.author
    followers = Follow.objects.filter(target=author, user__is_active=True) \
        .exclude(user_id__in=services.blocked_ids(author)) \
        .exclude(user_id__in=Mute.objects.filter(target=author).values('user_id'))
    if post.visibility == Post.Visibility.FRIENDS or not services.is_discoverable(author):
        followers = followers.filter(user_id__in=services.friend_ids(author))
    text = ' '.join(post.body.split())[:140]
    Notification.objects.bulk_create([
        Notification(recipient_id=user_id, actor=author, kind=Kind.NEW_POST, post=post, text=text)
        for user_id in followers.values_list('user_id', flat=True)[:MAX_FOLLOWERS_NOTIFIED]])


def forget_hidden_post(post):
    """Tác giả thu hẹp người xem: gỡ thông báo về bài này của những ai không còn mở được nó."""
    stale = Notification.objects.filter(post=post).exclude(recipient_id=post.author_id)
    if post.visibility == Post.Visibility.PUBLIC and services.is_discoverable(post.author):
        return
    if post.visibility != Post.Visibility.ME:
        stale = stale.exclude(recipient_id__in=services.friend_ids(post.author))
    stale.delete()


def prune(user):
    """
    Gỡ thông báo về những bài `user` không còn mở được (vừa huỷ kết bạn, rời hoặc bị mời khỏi cộng đồng
    riêng tư...), để chuông không dẫn tới trang 404 và không còn giữ đoạn trích của bài đã kín.
    """
    from . import posts

    mine = Notification.objects.filter(recipient=user, post__isnull=False)
    post_ids = set(mine.values_list('post_id', flat=True))
    if not post_ids:
        return 0
    visible = set(Post.objects.filter(posts.visible_q(user), pk__in=post_ids).values_list('pk', flat=True))
    return mine.filter(post_id__in=post_ids - visible).delete()[0]


def _visible(user):
    return (Notification.objects.filter(recipient=user, actor__is_active=True, retracted_at__isnull=True)
            .select_related('actor__profile'))


def unread_count(user):
    """Số trên chuông: thông báo đến sau lần mở chuông gần nhất."""
    return Notification.objects.filter(recipient=user, seen_at__isnull=True, read_at__isnull=True,
                                       actor__is_active=True, retracted_at__isnull=True).count()


def _group_filter(alert):
    """Điều kiện lọc ra mọi thông báo cùng cụm với `alert` (khớp với _group_key)."""
    kind = alert.kind
    if kind in (Kind.PROFILE_LIKE, Kind.FOLLOW):
        return Q(kind=kind)
    if kind == Kind.CHALLENGE:
        return Q(kind=kind, challenge_id=alert.challenge_id)
    if kind in (Kind.COMMENT_REACT, Kind.COMMENT_SHARE):
        return Q(kind=kind, comment_id=alert.comment_id)
    if kind == Kind.MENTION:
        return Q(kind=kind, post_id=alert.post_id, comment_id=alert.comment_id)
    if kind == Kind.NEW_POST:
        return Q(kind=kind, post_id=alert.post_id, actor_id=alert.actor_id)
    return Q(kind=kind, post_id=alert.post_id)


def page(user, limit=None, before=None):
    """
    (các cụm thông báo mới nhất, id để tải trang kế hoặc None). Cụm nào còn một thông báo chưa đọc thì cả
    cụm là chưa đọc. `before`: chỉ lấy cụm có thông báo mới nhất cũ hơn id này (trang kế của danh sách).
    """
    limit = limit or PAGE_LIMIT
    rows = _visible(user)
    if before:
        rows = rows.filter(id__lt=before)
    rows = list(rows[:SCAN_LIMIT])
    groups = {}
    for alert in rows:
        group = groups.setdefault(_group_key(alert), {'first': alert, 'actors': {}, 'unread': False})
        group['actors'].setdefault(alert.actor_id, alert.actor)
        group['unread'] = group['unread'] or alert.read_at is None
    if before and groups:
        # Cụm đã hiện ở trang trước (còn thông báo mới hơn mốc) thì không hiện lại ở trang này
        match = Q()
        for group in groups.values():
            match |= _group_filter(group['first'])
        shown = {_group_key(alert) for alert in _visible(user).filter(match, id__gte=before)}
        groups = {key: group for key, group in groups.items() if key not in shown}
    found = list(groups.values())
    # Còn trang kế khi còn cụm chưa hiện, hoặc khi lần đọc này đã chạm giới hạn (có thể còn dòng cũ hơn)
    more = len(found) > limit or len(rows) == SCAN_LIMIT
    found = found[:limit]
    items = [describe(g['first'], list(g['actors'].values()), g['unread']) for g in found]
    return items, (found[-1]['first'].pk if more and found else None)


def recent(user, limit=BELL_LIMIT):
    """Các cụm thông báo mới nhất (cho chuông)."""
    return page(user, limit)[0]


def mark_seen(user):
    """Đã mở chuông: huy hiệu hết đếm. Từng thông báo vẫn in đậm cho tới khi được bấm vào (mark_read)."""
    changed = Notification.objects.filter(recipient=user, seen_at__isnull=True).update(seen_at=timezone.now())
    # Dọn các thông báo đã gỡ từ lâu (không còn cần để chống gửi lại)
    Notification.objects.filter(recipient=user, retracted_at__lt=timezone.now() - RETRACT_COOLDOWN).delete()
    if changed:
        services.bump_counts(user.pk)


def open_alert(user, alert_id):
    """
    Bấm vào một thông báo: cả cụm của nó thành đã đọc. Trả về đường dẫn cần mở, hoặc None nếu thông báo
    không còn (đã bị gỡ, hoặc không phải của người này).
    """
    alert = Notification.objects.filter(recipient=user, pk=alert_id).select_related('actor').first()
    if alert is None:
        return None
    now = timezone.now()
    Notification.objects.filter(_group_filter(alert), recipient=user, read_at__isnull=True) \
        .update(read_at=now, seen_at=now)
    services.bump_counts(user.pk)
    return _url(alert)


def mark_read(user):
    """Đánh dấu tất cả là đã đọc."""
    now = timezone.now()
    Notification.objects.filter(recipient=user, seen_at__isnull=True).update(seen_at=now)
    Notification.objects.filter(recipient=user, read_at__isnull=True).update(read_at=now)
    Notification.objects.filter(recipient=user, retracted_at__lt=now - RETRACT_COOLDOWN).delete()
    services.bump_counts(user.pk)
