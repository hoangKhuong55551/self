"""
Thông báo trong chuông (bên cạnh phần nhắc hạn của core/notifications.py): ai đó bày tỏ cảm xúc, bình luận,
trả lời, chia sẻ bài viết / bình luận của mình, thích trang cá nhân, theo dõi mình, hoặc người mình theo dõi đăng bài.
Mỗi thông báo là một dòng Notification; câu chữ và đường dẫn dựng ở đây lúc hiển thị.
"""
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Follow, Notification, Post

Kind = Notification.Kind
BELL_LIMIT = 8          # số thông báo trong chuông
PAGE_LIMIT = 60         # số thông báo trên trang "Tất cả thông báo"
SCAN_LIMIT = 400        # số dòng mới nhất được đọc để gộp thành cụm
MAX_FOLLOWERS_NOTIFIED = 500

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
}
# Bấm lại thì gỡ được: mỗi (người làm, đối tượng) chỉ có một thông báo, gỡ thì thông báo cũng mất
REPEATABLE = (Kind.POST_REACT, Kind.COMMENT_REACT, Kind.PROFILE_LIKE, Kind.FOLLOW)


def _url(alert):
    if alert.post_id:
        url = reverse('social:post', args=[alert.post_id])
        return f'{url}#comment-{alert.comment_id}' if alert.comment_id else url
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
    if alert.kind in (Kind.COMMENT_REACT, Kind.COMMENT_SHARE):
        return (alert.kind, alert.comment_id)
    if alert.kind == Kind.NEW_POST:
        return (alert.kind, alert.post_id, alert.actor_id)
    return (alert.kind, alert.post_id)


def send(recipient, actor, kind, post=None, comment=None, text=''):
    """Ghi một thông báo cho `recipient` và gửi push. Không báo cho chính mình hay giữa hai người đã chặn nhau."""
    if recipient.pk == actor.pk or not recipient.is_active or services.is_blocked(recipient, actor):
        return None
    text = ' '.join((text or '').split())[:140]
    if kind in REPEATABLE:
        alert = Notification.objects.filter(recipient=recipient, actor=actor, kind=kind, post=post,
                                            comment=comment).first()
        if alert is None:
            alert = Notification.objects.create(recipient=recipient, actor=actor, kind=kind, post=post,
                                                comment=comment, text=text)
        else:
            # Đổi cảm xúc: sửa thông báo cũ, không báo lại
            if alert.text != text:
                alert.text = text
                alert.save(update_fields=['text'])
            return alert
    else:
        alert = Notification.objects.create(recipient=recipient, actor=actor, kind=kind, post=post,
                                            comment=comment, text=text)
    item = describe(alert)
    services.notify(recipient, f'{item["name"]} {item["phrase"]}', text, item['url'],
                    tag=f'post-{post.pk}' if post else f'profile-{actor.pk}')
    return alert


def retract(recipient, actor, kind, post=None, comment=None):
    """Gỡ cảm xúc / bỏ thích / bỏ theo dõi: thông báo tương ứng cũng biến mất."""
    Notification.objects.filter(recipient=recipient, actor=actor, kind=kind, post=post, comment=comment).delete()


def forget_between(a, b):
    """Hai người chặn nhau: xoá thông báo họ từng gửi cho nhau."""
    Notification.objects.filter(Q(recipient=a, actor=b) | Q(recipient=b, actor=a)).delete()


def announce_post(post):
    """Báo cho người theo dõi tác giả khi có bài cá nhân mới mà họ xem được."""
    if post.community_id or post.visibility == Post.Visibility.ME:
        return
    author = post.author
    followers = Follow.objects.filter(target=author, user__is_active=True) \
        .exclude(user_id__in=services.blocked_ids(author))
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


def _visible(user):
    return Notification.objects.filter(recipient=user, actor__is_active=True).select_related('actor__profile')


def unread_count(user):
    return Notification.objects.filter(recipient=user, read_at__isnull=True, actor__is_active=True).count()


def recent(user, limit=BELL_LIMIT):
    """Các thông báo mới nhất, đã gộp theo cụm. Cụm nào còn một thông báo chưa xem thì cả cụm là chưa xem."""
    groups = {}
    for alert in _visible(user)[:SCAN_LIMIT]:
        group = groups.setdefault(_group_key(alert), {'first': alert, 'actors': {}, 'unread': False})
        group['actors'].setdefault(alert.actor_id, alert.actor)
        group['unread'] = group['unread'] or alert.read_at is None
    return [describe(g['first'], list(g['actors'].values()), g['unread']) for g in list(groups.values())[:limit]]


def mark_read(user):
    Notification.objects.filter(recipient=user, read_at__isnull=True).update(read_at=timezone.now())
