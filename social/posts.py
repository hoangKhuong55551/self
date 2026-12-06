"""
Bảng tin: bài viết, cảm xúc, bình luận (trả lời, cảm xúc), lưu và chia sẻ.
Mọi kiểm tra "ai xem được bài nào" nằm ở đây.
"""
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.utils import timezone

from . import alerts, services
from .models import Comment, CommentReaction, CommunityMember, Message, Notification, Post, Reaction, SavedPost
from .services import SocialError

PAGE_SIZE = 10
MAX_POST_LENGTH = 5000
MAX_COMMENT_LENGTH = 1000
MAX_POSTS_PER_HOUR = 20
MAX_COMMENTS_PER_MINUTE = 20
COMMENTS_SHOWN = 100

REACTIONS = [(kind, Reaction.EMOJI[kind], label) for kind, label in Reaction.Kind.choices]
VISIBILITY_ICONS = {'me': 'bi-lock-fill', 'friends': 'bi-people-fill', 'public': 'bi-globe2'}
KIND_LABELS = dict(Reaction.Kind.choices)


def my_communities(viewer):
    """Truy vấn con: id các cộng đồng mà người xem là thành viên chính thức."""
    return CommunityMember.objects.filter(user=viewer, status=CommunityMember.Status.ACTIVE).values('community_id')


def visible_q(viewer):
    """
    Bài mà `viewer` được xem.
    Bài cá nhân: bài của mình; bài "bạn bè" hoặc "công khai" của bạn bè; bài "công khai" của người khác,
    trừ người đã tắt "cho phép tìm thấy tôi" (họ chỉ hiện với bạn bè).
    Bài trong cộng đồng: cộng đồng công khai thì ai cũng xem được, riêng tư thì chỉ thành viên.
    Người mình chặn hoặc đã chặn mình: không thấy bài nào của nhau.
    """
    friends = services.friend_ids(viewer)
    others = (Q(author_id__in=friends, visibility__in=[Post.Visibility.FRIENDS, Post.Visibility.PUBLIC])
              | Q(visibility=Post.Visibility.PUBLIC, author__profile__is_discoverable=True))
    personal = Q(community__isnull=True) & (Q(author=viewer) | (Q(author__is_active=True) & others))
    in_community = (Q(community__isnull=False) & (Q(author=viewer) | Q(author__is_active=True))
                    & (Q(community__is_private=False) | Q(community_id__in=my_communities(viewer))))
    allowed = personal | in_community
    blocked = services.blocked_ids(viewer)
    if blocked:
        allowed &= ~Q(author_id__in=blocked)
    return allowed


def base_queryset():
    return Post.objects.select_related('author__profile', 'shared__author__profile', 'community',
                                       'shared__community', 'shared_comment__author__profile')


def visible_posts(viewer):
    return base_queryset().filter(visible_q(viewer))


def get_visible(viewer, post_id):
    """Bài viết nếu người xem được phép thấy, ngược lại None (view trả 404, không lộ là bài có tồn tại)."""
    return visible_posts(viewer).filter(pk=post_id).first()


def page(queryset, before=None):
    """(các bài của trang, id để tải trang kế hoặc None)."""
    if before:
        queryset = queryset.filter(id__lt=before)
    rows = list(queryset.order_by('-id')[:PAGE_SIZE + 1])
    more = len(rows) > PAGE_SIZE
    rows = rows[:PAGE_SIZE]
    return rows, (rows[-1].pk if more else None)


def _reaction_fields(item, by_kind, mine):
    """Gắn số liệu cảm xúc (dùng chung cho bài viết và bình luận)."""
    item.reaction_total = sum(by_kind.values())
    item.reaction_top = [Reaction.EMOJI[k] for k, _ in sorted(by_kind.items(), key=lambda kv: -kv[1])[:3]]
    item.my_reaction = mine or ''
    item.my_emoji = Reaction.EMOJI.get(item.my_reaction, '')
    item.my_label = KIND_LABELS.get(item.my_reaction, 'Thích')


def _shareable(post):
    """Bài "chỉ mình tôi" và bài trong cộng đồng riêng tư không chia sẻ ra ngoài được."""
    return (post is not None and post.visibility != Post.Visibility.ME
            and not (post.community_id and post.community.is_private))


def _comment_threads(ids, viewer, blocked, post_authors):
    """{id bài: [bình luận gốc]}; mỗi bình luận gốc có `reply_list`. Vài truy vấn cho cả trang."""
    rows = list(Comment.objects.filter(post_id__in=ids).exclude(author_id__in=blocked)
                .select_related('author__profile').order_by('-id')[:COMMENTS_SHOWN * len(ids)])[::-1]
    comment_ids = [c.pk for c in rows]
    counts = {}
    for row in (CommentReaction.objects.filter(comment_id__in=comment_ids).values('comment_id', 'kind')
                .annotate(n=Count('id'))):
        counts.setdefault(row['comment_id'], {})[row['kind']] = row['n']
    mine = dict(CommentReaction.objects.filter(comment_id__in=comment_ids, user=viewer)
                .values_list('comment_id', 'kind'))
    by_id, threads = {}, {}
    for comment in rows:
        _reaction_fields(comment, counts.get(comment.pk, {}), mine.get(comment.pk))
        comment.can_delete = viewer.pk in (comment.author_id, post_authors[comment.post_id])
        comment.is_mine = comment.author_id == viewer.pk
        comment.reply_list = []
        by_id[comment.pk] = comment
    for comment in rows:
        if comment.parent_id is None:
            threads.setdefault(comment.post_id, []).append(comment)
        elif comment.parent_id in by_id:   # bình luận gốc bị ẩn (người đã chặn) thì ẩn luôn câu trả lời
            by_id[comment.parent_id].reply_list.append(comment)
    return threads


def decorate(posts, viewer, with_comments=False):
    """Gắn số liệu hiển thị cho cả trang bài viết bằng vài truy vấn gộp (không truy vấn theo từng bài)."""
    posts = list(posts)
    ids = [p.pk for p in posts]
    if not ids:
        return posts
    blocked = services.blocked_ids(viewer)
    counts = {}
    for row in Reaction.objects.filter(post_id__in=ids).values('post_id', 'kind').annotate(n=Count('id')):
        counts.setdefault(row['post_id'], {})[row['kind']] = row['n']
    mine = dict(Reaction.objects.filter(post_id__in=ids, user=viewer).values_list('post_id', 'kind'))
    comment_counts = dict(Comment.objects.filter(post_id__in=ids).exclude(author_id__in=blocked).values('post_id')
                          .annotate(n=Count('id')).values_list('post_id', 'n'))
    share_counts = dict(Post.objects.filter(shared_id__in=ids, shared_comment__isnull=True).values('shared_id')
                        .annotate(n=Count('id')).values_list('shared_id', 'n'))
    saved = set(SavedPost.objects.filter(user=viewer, post_id__in=ids).values_list('post_id', flat=True))
    shared_ids = [p.shared_id for p in posts if p.shared_id]
    shared_ok = set(Post.objects.filter(visible_q(viewer), pk__in=shared_ids).values_list('pk', flat=True)) \
        if shared_ids else set()
    threads = _comment_threads(ids, viewer, blocked, {p.pk: p.author_id for p in posts}) if with_comments else {}

    for post in posts:
        _reaction_fields(post, counts.get(post.pk, {}), mine.get(post.pk))
        post.comment_count = comment_counts.get(post.pk, 0)
        post.share_count = share_counts.get(post.pk, 0)
        post.is_saved = post.pk in saved
        post.is_mine = post.author_id == viewer.pk
        # Chủ cộng đồng xoá được mọi bài trong cộng đồng của mình
        post.can_delete = post.is_mine or bool(post.community_id and post.community.owner_id == viewer.pk)
        post.can_set_visibility = post.is_mine and not post.community_id
        post.visibility_icon ='bi-collection-fill' if post.community_id else VISIBILITY_ICONS[post.visibility]
        post.original = post.shared if post.shared_id in shared_ok else None
        # Bình luận được chia sẻ: chỉ hiện khi xem được bài chứa nó và không dính chặn với người viết
        quoted = post.shared_comment if post.original else None
        post.quoted = quoted if quoted and quoted.author_id not in blocked else None
        # Chia sẻ một lượt chia sẻ thì chia sẻ bài gốc
        target = post.original if post.is_share else post
        post.share_target = target if _shareable(target) else None
        post.show_comments = with_comments
        if with_comments:
            post.comment_list = threads.get(post.pk, [])
    return posts


def feed(viewer, before=None):
    """Bảng tin: bài cá nhân xem được và bài của những cộng đồng mình đã tham gia."""
    mine = Q(community__isnull=True) | Q(community_id__in=my_communities(viewer))
    rows, more = page(visible_posts(viewer).filter(mine), before)
    return decorate(rows, viewer), more


def posts_of(person, viewer, before=None):
    rows, more = page(visible_posts(viewer).filter(author=person, community__isnull=True), before)
    return decorate(rows, viewer), more


def community_posts(community, viewer, before=None):
    rows, more = page(visible_posts(viewer).filter(community=community), before)
    return decorate(rows, viewer), more


def saved_of(owner, viewer, before=None):
    """Bài `owner` đã lưu, lọc theo những bài `viewer` được xem (xem hộ danh sách không mở thêm quyền)."""
    saved_ids = SavedPost.objects.filter(user=owner).values('post_id')
    rows, more = page(visible_posts(viewer).filter(pk__in=saved_ids), before)
    return decorate(rows, viewer), more


def _clean_visibility(value):
    return value if value in Post.Visibility.values else Post.Visibility.FRIENDS


def _check_post_rate(author):
    hour_ago = timezone.now() - timedelta(hours=1)
    if Post.objects.filter(author=author, created_at__gte=hour_ago).count() >= MAX_POSTS_PER_HOUR:
        raise SocialError('Bạn đăng nhiều bài quá, nghỉ một chút rồi đăng tiếp.')


def create_post(author, body, visibility, upload=None, community=None):
    body = (body or '').replace('\r\n', '\n').strip()
    if not body and not upload:
        raise SocialError('Bài viết đang trống.')
    if len(body) > MAX_POST_LENGTH:
        raise SocialError(f'Bài viết dài quá {MAX_POST_LENGTH} ký tự.')
    if community is not None and not CommunityMember.objects.filter(
            community=community, user=author, status=CommunityMember.Status.ACTIVE).exists():
        raise SocialError('Bạn cần tham gia cộng đồng trước khi đăng bài.')
    _check_post_rate(author)
    content = None
    if upload:
        kind, content, _ = services.prepare_attachment(upload)
        if kind != Message.Kind.IMAGE:
            raise SocialError('Bài viết chỉ đính kèm được ảnh (JPG, PNG, WebP...).')
    post = Post(author=author, body=body, community=community,
                visibility=Post.Visibility.PUBLIC if community else _clean_visibility(visibility))
    if content:
        post.image.save('post.jpg', content, save=False)
    post.save()
    alerts.announce_post(post)
    return post


def share_post(user, post, body, visibility):
    """Chia sẻ lên trang của mình. Người xem lượt chia sẻ vẫn chỉ thấy bài gốc nếu họ được phép xem nó."""
    original = _share_source(user, post)
    body = (body or '').replace('\r\n', '\n').strip()
    if len(body) > MAX_POST_LENGTH:
        raise SocialError(f'Bài viết dài quá {MAX_POST_LENGTH} ký tự.')
    _check_post_rate(user)
    share = Post.objects.create(author=user, body=body, visibility=_clean_visibility(visibility),
                                is_share=True, shared=original)
    alerts.send(original.author, user, Notification.Kind.POST_SHARE, post=original, text=body)
    return share


def share_comment(user, comment, body='', visibility=''):
    """Chia sẻ một bình luận lên trang của mình, kèm đường dẫn về bài chứa nó."""
    original = _share_source(user, comment.post)
    if services.is_blocked(user, comment.author):
        raise SocialError('Bình luận này không chia sẻ được.')
    body = (body or '').replace('\r\n', '\n').strip()
    if len(body) > MAX_POST_LENGTH:
        raise SocialError(f'Bài viết dài quá {MAX_POST_LENGTH} ký tự.')
    _check_post_rate(user)
    share = Post.objects.create(author=user, body=body, visibility=_clean_visibility(visibility),
                                is_share=True, shared=original, shared_comment=comment)
    alerts.send(comment.author, user, Notification.Kind.COMMENT_SHARE, post=original, comment=comment,
                text=comment.body)
    return share


def _share_source(user, post):
    """Bài gốc sẽ được chia sẻ, hoặc SocialError nếu không chia sẻ được."""
    original = post.shared if post.is_share else post
    if not _shareable(original) or not Post.objects.filter(visible_q(user), pk=original.pk).exists():
        raise SocialError('Bài viết này không chia sẻ được.')
    return original


def send_in_message(user, post, to, note=''):
    """Gửi bài viết vào một cuộc trò chuyện. `to`: 'u:<tên đăng nhập>' hoặc 'g:<id nhóm>'."""
    original = _share_source(user, post)
    kind, _, key = (to or '').partition(':')
    if kind == 'u':
        person = services.User.objects.filter(username=key, is_active=True).first()
        if person is None:
            raise SocialError('Không tìm thấy người nhận.')
        return services.send_message(user, person, note, shared_post=original)
    if kind == 'g' and key.isdigit():
        group = services.get_group(user, int(key))
        if group is None:
            raise SocialError('Không tìm thấy nhóm.')
        return services.send_group_message(user, group, note, shared_post=original)
    raise SocialError('Chọn người hoặc nhóm để gửi.')


def set_visibility(user, post, visibility):
    """Tác giả đổi ai xem được bài sau khi đã đăng. Bài trong cộng đồng theo quyền của cộng đồng nên không đổi được."""
    if post.author_id != user.pk:
        raise SocialError('Bạn chỉ đổi được chế độ của bài mình đăng.')
    if post.community_id:
        raise SocialError('Bài trong cộng đồng hiển thị theo quyền của cộng đồng.')
    if visibility not in Post.Visibility.values:
        raise SocialError('Chế độ hiển thị không hợp lệ.')
    if visibility == post.visibility:
        return post
    post.visibility = visibility
    post.save(update_fields=['visibility'])
    alerts.forget_hidden_post(post)
    return post


def delete_post(user, post):
    if post.author_id != user.pk and not (post.community_id and post.community.owner_id == user.pk):
        raise SocialError('Bạn chỉ xoá được bài của mình.')
    post.delete()


def react(user, post, kind):
    now = _toggle_reaction(Reaction, 'post', post, user, kind)
    if now:
        alerts.send(post.author, user, Notification.Kind.POST_REACT, post=post, text=Reaction.EMOJI[now])
    else:
        alerts.retract(post.author, user, Notification.Kind.POST_REACT, post=post)
    return now


def _toggle_reaction(model, target_field, target, user, kind):
    """Bấm lại đúng cảm xúc đang chọn (hoặc gửi rỗng) thì gỡ; chọn cảm xúc khác thì đổi."""
    current = model.objects.filter(user=user, **{target_field: target}).first()
    if not kind or (current and current.kind == kind):
        if current:
            current.delete()
        return ''
    if kind not in Reaction.Kind.values:
        raise SocialError('Cảm xúc không hợp lệ.')
    model.objects.update_or_create(user=user, defaults={'kind': kind}, **{target_field: target})
    return kind


def react_comment(user, comment, kind):
    now = _toggle_reaction(CommentReaction, 'comment', comment, user, kind)
    if now:
        alerts.send(comment.author, user, Notification.Kind.COMMENT_REACT, post=comment.post, comment=comment,
                    text=Reaction.EMOJI[now])
    else:
        alerts.retract(comment.author, user, Notification.Kind.COMMENT_REACT, post=comment.post, comment=comment)
    return now


def add_comment(user, post, body, parent_id=None):
    body = (body or '').replace('\r\n', '\n').strip()
    if not body:
        raise SocialError('Bình luận đang trống.')
    if len(body) > MAX_COMMENT_LENGTH:
        raise SocialError(f'Bình luận dài quá {MAX_COMMENT_LENGTH} ký tự.')
    minute_ago = timezone.now() - timedelta(minutes=1)
    if Comment.objects.filter(author=user, created_at__gte=minute_ago).count() >= MAX_COMMENTS_PER_MINUTE:
        raise SocialError('Bạn bình luận nhanh quá, chờ một chút nhé.')
    parent = None
    if parent_id:
        parent = Comment.objects.filter(pk=parent_id, post=post).select_related('parent__author', 'author').first() \
            if str(parent_id).isdigit() else None
        if parent is None:
            raise SocialError('Bình luận bạn muốn trả lời không còn nữa.')
        parent = parent.parent or parent   # chỉ một tầng trả lời
    with transaction.atomic():
        comment = Comment.objects.create(post=post, author=user, body=body, parent=parent)
    if parent is not None:
        alerts.send(parent.author, user, Notification.Kind.REPLY, post=post, comment=comment, text=body)
    if parent is None or parent.author_id != post.author_id:
        alerts.send(post.author, user, Notification.Kind.COMMENT, post=post, comment=comment, text=body)
    return comment


def delete_comment(user, comment):
    """Người viết bình luận hoặc chủ bài viết xoá được."""
    if user.pk not in (comment.author_id, comment.post.author_id):
        raise SocialError('Bạn không xoá được bình luận này.')
    comment.delete()


def toggle_save(user, post):
    saved, created = SavedPost.objects.get_or_create(user=user, post=post)
    if not created:
        saved.delete()
    return created
