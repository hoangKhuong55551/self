"""
Bảng tin: bài viết, cảm xúc, bình luận (trả lời, cảm xúc), lưu và chia sẻ.
Mọi kiểm tra "ai xem được bài nào" nằm ở đây.
"""
from datetime import timedelta

from django.db import IntegrityError, transaction
from django.db.models import Count, Q
from django.utils import timezone

from . import alerts, limits, moderation, services, text
from .models import (Comment, CommentReaction, CommunityMember, Follow, Message, Notification, Post, PostImage,
                     PostTag, Reaction, SavedPost)
from .services import SocialError

PAGE_SIZE = 10
MAX_POST_LENGTH = 5000
MAX_COMMENT_LENGTH = 1000
MAX_POSTS_PER_HOUR = 20
MAX_COMMENTS_PER_MINUTE = 20
MAX_POST_IMAGES = 6
COMMENTS_PAGE = 20          # số bình luận gốc hiện mỗi lần; "Xem bình luận cũ hơn" tăng thêm chừng này
MAX_COMMENTS_SHOWN = 1000
MAX_REPLIES_SHOWN = 500     # tổng số câu trả lời tải cho các bình luận gốc đang hiện
MAX_MENTIONS = 20           # số người được báo trong một bài / bình luận (nhắc nhiều hơn thì phần sau bị bỏ qua)
SEARCH_MIN = 2
HOME, EXPLORE = 'home', 'explore'   # hai tab của bảng tin

REACTIONS = [(kind, Reaction.EMOJI[kind], label) for kind, label in Reaction.Kind.choices]
VISIBILITY_ICONS = {'me': 'bi-lock-fill', 'friends': 'bi-people-fill', 'public': 'bi-globe2'}
KIND_LABELS = dict(Reaction.Kind.choices)


def my_communities(viewer):
    """Truy vấn con: id các cộng đồng mà người xem là thành viên chính thức."""
    return CommunityMember.objects.filter(user=viewer, status=CommunityMember.Status.ACTIVE).values('community_id')


def visible_q(viewer, friends=None):
    """
    Bài mà `viewer` được xem.
    Bài cá nhân: bài của mình; bài "bạn bè" hoặc "công khai" của bạn bè; bài "công khai" của người khác,
    trừ người đã tắt "cho phép tìm thấy tôi" (họ chỉ hiện với bạn bè).
    Bài trong cộng đồng: cộng đồng công khai thì ai cũng xem được, riêng tư thì chỉ thành viên.
    Người mình chặn hoặc đã chặn mình: không thấy bài nào của nhau.
    """
    if friends is None:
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
    return (Post.objects.select_related('author__profile', 'shared__author__profile', 'community',
                                        'shared__community', 'shared_comment__author__profile')
            .prefetch_related('images', 'shared__images'))


def moderates(user, community):
    """Chủ cộng đồng và quản trị viên xoá được bài, bình luận của người khác trong cộng đồng."""
    if community is None:
        return False
    return community.owner_id == user.pk or CommunityMember.objects.filter(
        community=community, user=user, status=CommunityMember.Status.ACTIVE,
        role=CommunityMember.Role.MOD).exists()


def _moderated_ids(viewer, posts):
    """Id các cộng đồng (trong số cộng đồng của `posts`) mà người xem là chủ hoặc quản trị viên."""
    ids = {p.community_id for p in posts if p.community_id}
    if not ids:
        return set()
    mine = set(CommunityMember.objects.filter(
        user=viewer, community_id__in=ids, status=CommunityMember.Status.ACTIVE,
        role=CommunityMember.Role.MOD).values_list('community_id', flat=True))
    return mine | {p.community_id for p in posts if p.community_id and p.community.owner_id == viewer.pk}


def visible_posts(viewer):
    return base_queryset().filter(visible_q(viewer))


def get_visible(viewer, post_id):
    """Bài viết nếu người xem được phép thấy, ngược lại None (view trả 404, không lộ là bài có tồn tại)."""
    return visible_posts(viewer).filter(pk=post_id).first()


def page(queryset, before=None, viewer=None):
    """(các bài của trang, id để tải trang kế hoặc None). Có `viewer` thì bỏ những bài người đó đã ẩn."""
    if viewer is not None:
        queryset = queryset.exclude(pk__in=moderation.hidden_posts(viewer))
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


def _comment_threads(posts, viewer, blocked, moderated, shown):
    """
    ({id bài: [bình luận gốc]}, {id bài: còn bình luận cũ hơn không}). Mỗi bài hiện `shown` bình luận gốc
    mới nhất (cũ trước, mới sau) kèm các câu trả lời của chúng trong `reply_list`.
    """
    threads, more, rows = {}, {}, []
    for post in posts:
        roots = list(Comment.objects.filter(post=post, parent__isnull=True).exclude(author_id__in=blocked)
                     .select_related('author__profile').order_by('-id')[:shown + 1])
        more[post.pk] = len(roots) > shown
        roots = roots[:shown][::-1]
        threads[post.pk] = roots
        # Bình luận gốc bị ẩn (người đã chặn) thì câu trả lời của nó cũng không được tải
        replies = list(Comment.objects.filter(parent__in=roots).exclude(author_id__in=blocked)
                       .select_related('author__profile').order_by('id')[:MAX_REPLIES_SHOWN])
        by_id = {root.pk: root for root in roots}
        for root in roots:
            root.reply_list = []
        for reply in replies:
            reply.reply_list = []
            by_id[reply.parent_id].reply_list.append(reply)
        can_moderate = viewer.pk == post.author_id or post.community_id in moderated
        for comment in [*roots, *replies]:
            comment.can_delete = can_moderate or comment.author_id == viewer.pk
            comment.is_mine = comment.author_id == viewer.pk
            rows.append(comment)
    comment_ids = [c.pk for c in rows]
    counts = {}
    for row in (CommentReaction.objects.filter(comment_id__in=comment_ids).values('comment_id', 'kind')
                .annotate(n=Count('id'))):
        counts.setdefault(row['comment_id'], {})[row['kind']] = row['n']
    mine = dict(CommentReaction.objects.filter(comment_id__in=comment_ids, user=viewer)
                .values_list('comment_id', 'kind'))
    for comment in rows:
        _reaction_fields(comment, counts.get(comment.pk, {}), mine.get(comment.pk))
    return threads, more


def comments_needed(post, comment_id, viewer):
    """
    Cần hiện bao nhiêu bình luận gốc để thấy được bình luận `comment_id` (mở từ một thông báo cũ).
    Trả về COMMENTS_PAGE nếu bình luận không còn hoặc đã nằm trong trang đầu.
    """
    comment = Comment.objects.filter(pk=comment_id, post=post).values('id', 'parent_id').first()
    if comment is None:
        return COMMENTS_PAGE
    root_id = comment['parent_id'] or comment['id']
    newer = (Comment.objects.filter(post=post, parent__isnull=True, id__gte=root_id)
             .exclude(author_id__in=services.blocked_ids(viewer)).count())
    return clamp_shown(newer)


def clamp_shown(value):
    try:
        return min(max(int(value), COMMENTS_PAGE), MAX_COMMENTS_SHOWN)
    except (TypeError, ValueError):
        return COMMENTS_PAGE


def decorate(posts, viewer, with_comments=False):
    """
    Gắn số liệu hiển thị cho cả trang bài viết bằng vài truy vấn gộp (không truy vấn theo từng bài).
    `with_comments`: True để tải trang bình luận đầu, hoặc một số = số bình luận gốc cần hiện.
    """
    posts = list(posts)
    ids = [p.pk for p in posts]
    if not ids:
        return posts
    blocked = services.blocked_ids(viewer)
    counts = {}
    for row in Reaction.objects.filter(post_id__in=ids).values('post_id', 'kind').annotate(n=Count('id')):
        counts.setdefault(row['post_id'], {})[row['kind']] = row['n']
    mine = dict(Reaction.objects.filter(post_id__in=ids, user=viewer).values_list('post_id', 'kind'))
    # Câu trả lời dưới bình luận của người đã chặn cũng bị ẩn nên không tính vào số bình luận
    comment_counts = dict(Comment.objects.filter(post_id__in=ids).exclude(author_id__in=blocked)
                          .exclude(parent__author_id__in=blocked).values('post_id')
                          .annotate(n=Count('id')).values_list('post_id', 'n'))
    share_counts = dict(Post.objects.filter(shared_id__in=ids, shared_comment__isnull=True).values('shared_id')
                        .annotate(n=Count('id')).values_list('shared_id', 'n'))
    saved = set(SavedPost.objects.filter(user=viewer, post_id__in=ids).values_list('post_id', flat=True))
    shared_ids = [p.shared_id for p in posts if p.shared_id]
    shared_ok = set(Post.objects.filter(visible_q(viewer), pk__in=shared_ids).values_list('pk', flat=True)) \
        if shared_ids else set()
    moderated = _moderated_ids(viewer, posts)
    shown = clamp_shown(COMMENTS_PAGE if with_comments is True else with_comments)
    threads, older = _comment_threads(posts, viewer, blocked, moderated, shown) if with_comments else ({}, {})

    for post in posts:
        _reaction_fields(post, counts.get(post.pk, {}), mine.get(post.pk))
        post.comment_count = comment_counts.get(post.pk, 0)
        post.share_count = share_counts.get(post.pk, 0)
        post.is_saved = post.pk in saved
        post.is_mine = post.author_id == viewer.pk
        # Chủ cộng đồng và quản trị viên xoá được mọi bài trong cộng đồng của mình
        post.can_delete = post.is_mine or post.community_id in moderated
        post.can_set_visibility = post.is_mine and not post.community_id
        post.visibility_icon = 'bi-collection-fill' if post.community_id else VISIBILITY_ICONS[post.visibility]
        post.image_list = list(post.images.all())
        post.original = post.shared if post.shared_id in shared_ok else None
        # Bình luận được chia sẻ: chỉ hiện khi xem được bài chứa nó và không dính chặn với người viết
        quoted = post.shared_comment if post.original else None
        post.quoted = quoted if quoted and quoted.author_id not in blocked else None
        # Chia sẻ một lượt chia sẻ thì chia sẻ bài gốc
        target = post.original if post.is_share else post
        post.share_target = target if _shareable(target) else None
        post.show_comments = bool(with_comments)
        if with_comments:
            post.comment_list = threads.get(post.pk, [])
            post.comments_shown = shown
            post.comments_more = older.get(post.pk, False)
            post.comments_next = min(shown + COMMENTS_PAGE, MAX_COMMENTS_SHOWN)
    return posts


def feed(viewer, before=None, tab=HOME):
    """
    Bảng tin có hai tab. "Dành cho bạn": bài của mình, của bạn bè, của người mình theo dõi và của những
    cộng đồng mình đã tham gia. "Khám phá": bài công khai của người khác và của cộng đồng công khai mình
    chưa vào. Cả hai chỉ gồm bài người xem được phép thấy.
    """
    friends = services.friend_ids(viewer)
    circle = friends | {viewer.pk}
    circle.update(Follow.objects.filter(user=viewer).values_list('target_id', flat=True))
    joined = my_communities(viewer)
    if tab == EXPLORE:
        scope = ((Q(community__isnull=True) & ~Q(author_id__in=circle))
                 | (Q(community__isnull=False) & ~Q(community_id__in=joined) & ~Q(author=viewer)))
    else:
        scope = (Q(community__isnull=True) & Q(author_id__in=circle)) | Q(community_id__in=joined)
    # Người đã tắt tiếng: bài của họ không lên bảng tin (vẫn xem được ở trang cá nhân của họ)
    found = (base_queryset().filter(visible_q(viewer, friends)).filter(scope)
             .exclude(author_id__in=moderation.muted_targets(viewer)))
    rows, more = page(found, before, viewer)
    return decorate(rows, viewer), more


def search(viewer, query, before=None):
    """
    Tìm trong những bài người xem được phép thấy. '#chủđề' tìm đúng hashtag; còn lại tìm theo chữ trong bài.
    Trả về (bài, id trang kế, câu truy vấn đã chuẩn hoá).
    """
    query = ' '.join((query or '').split())[:100]
    if query.startswith('#'):
        tag = text.clean_tag(query)
        if not tag:
            return [], None, query
        found, query = visible_posts(viewer).filter(tags__tag=tag), '#' + tag
    elif len(query) < SEARCH_MIN:
        return [], None, query
    else:
        found = visible_posts(viewer).filter(body__icontains=query)
    rows, more = page(found, before, viewer)
    return decorate(rows, viewer), more, query


def trending_tags(viewer, days=7, limit=8):
    """Hashtag được dùng nhiều nhất gần đây trong các bài người xem thấy được: [(tag, số bài)]."""
    since = timezone.now() - timedelta(days=days)
    rows = (PostTag.objects.filter(post__in=Post.objects.filter(visible_q(viewer), created_at__gte=since))
            .values('tag').annotate(n=Count('post_id')).order_by('-n', 'tag')[:limit])
    return [(row['tag'], row['n']) for row in rows]


def posts_of(person, viewer, before=None):
    rows, more = page(visible_posts(viewer).filter(author=person, community__isnull=True), before)
    return decorate(rows, viewer), more


def community_posts(community, viewer, before=None):
    rows, more = page(visible_posts(viewer).filter(community=community), before, viewer)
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


def _clean_body(body, limit=MAX_POST_LENGTH, what='Bài viết'):
    body = (body or '').replace('\r\n', '\n').strip()
    if len(body) > limit:
        raise SocialError(f'{what} dài quá {limit} ký tự.')
    return body


def _sync_tags(post):
    """Bảng hashtag của bài khớp với nội dung hiện tại (gọi sau khi đăng hoặc sửa bài)."""
    wanted = text.tags(post.body)
    have = set(PostTag.objects.filter(post=post).values_list('tag', flat=True))
    PostTag.objects.filter(post=post).exclude(tag__in=wanted).delete()
    PostTag.objects.bulk_create([PostTag(post=post, tag=tag) for tag in wanted if tag not in have],
                                ignore_conflicts=True)


def _notify_mentions(actor, post, body, comment=None, skip_names=(), skip_ids=()):
    """Báo cho những người được @nhắc tên, nếu họ xem được bài. `skip_*`: người đã được báo bằng cách khác."""
    names = [name for name in text.mentions(body) if name not in skip_names][:MAX_MENTIONS]
    if not names:
        return
    people = (services.User.objects.filter(username__in=names, is_active=True)
              .exclude(pk=actor.pk).exclude(pk__in=skip_ids))
    for person in people:
        if Post.objects.filter(visible_q(person), pk=post.pk).exists():
            alerts.send(person, actor, Notification.Kind.MENTION, post=post, comment=comment, text=body)


def _prepare_images(uploads):
    """Kiểm tra và nén mọi ảnh trước khi lưu bất cứ thứ gì: một ảnh hỏng thì cả bài không được đăng dở."""
    uploads = [upload for upload in (uploads or []) if upload]
    if len(uploads) > MAX_POST_IMAGES:
        raise SocialError(f'Mỗi bài viết tối đa {MAX_POST_IMAGES} ảnh.')
    contents = []
    for upload in uploads:
        kind, content, _ = services.prepare_attachment(upload)
        if kind != Message.Kind.IMAGE:
            raise SocialError('Bài viết chỉ đính kèm được ảnh (JPG, PNG, WebP...).')
        contents.append(content)
    return contents


def create_post(author, body, visibility, upload=None, community=None, uploads=None):
    """`uploads`: danh sách ảnh (tối đa MAX_POST_IMAGES); `upload`: một ảnh, giữ cho tiện gọi."""
    uploads = [*(uploads or []), *([upload] if upload else [])]
    body = _clean_body(body)
    if not body and not uploads:
        raise SocialError('Bài viết đang trống.')
    if community is not None and not CommunityMember.objects.filter(
            community=community, user=author, status=CommunityMember.Status.ACTIVE).exists():
        raise SocialError('Bạn cần tham gia cộng đồng trước khi đăng bài.')
    _check_post_rate(author)
    contents = _prepare_images(uploads)
    with transaction.atomic():
        post = Post.objects.create(
            author=author, body=body, community=community,
            visibility=Post.Visibility.PUBLIC if community else _clean_visibility(visibility))
        for position, content in enumerate(contents):
            image = PostImage(post=post, position=position)
            image.image.save('post.jpg', content, save=False)
            image.save()
        _sync_tags(post)
    alerts.announce_post(post)
    _notify_mentions(author, post, body)
    return post


def edit_post(user, post, body, remove_image_ids=()):
    """Tác giả sửa chữ của bài và gỡ bớt ảnh. Bài không được thành rỗng (trừ lượt chia sẻ: lời dẫn bỏ trống được)."""
    if post.author_id != user.pk:
        raise SocialError('Bạn chỉ sửa được bài mình đăng.')
    body = _clean_body(body)
    wanted = set()
    for value in remove_image_ids:
        if str(value).isdigit():
            wanted.add(int(value))
    doomed = list(PostImage.objects.filter(post=post, pk__in=wanted))
    left = PostImage.objects.filter(post=post).count() - len(doomed)
    if not body and not left and not post.is_share:
        raise SocialError('Bài viết đang trống.')
    if body == post.body and not doomed:
        return post
    before = text.mentions(post.body)
    with transaction.atomic():
        for image in doomed:
            image.delete()
        if body != post.body:
            post.body = body
            post.edited_at = timezone.now()
            post.save(update_fields=['body', 'edited_at'])
            _sync_tags(post)
    _notify_mentions(user, post, body, skip_names=before)   # chỉ báo cho người mới được nhắc thêm
    return post


def _share(user, original, body, visibility, comment=None):
    body = _clean_body(body)
    _check_post_rate(user)
    with transaction.atomic():
        share = Post.objects.create(author=user, body=body, visibility=_clean_visibility(visibility),
                                    is_share=True, shared=original, shared_comment=comment)
        _sync_tags(share)
    return share, body


def share_post(user, post, body, visibility):
    """Chia sẻ lên trang của mình. Người xem lượt chia sẻ vẫn chỉ thấy bài gốc nếu họ được phép xem nó."""
    original = _share_source(user, post)
    share, body = _share(user, original, body, visibility)
    alerts.send(original.author, user, Notification.Kind.POST_SHARE, post=original, text=body)
    _notify_mentions(user, share, body)
    return share


def share_comment(user, comment, body='', visibility=''):
    """Chia sẻ một bình luận lên trang của mình, kèm đường dẫn về bài chứa nó."""
    original = _share_source(user, comment.post)
    if services.is_blocked(user, comment.author):
        raise SocialError('Bình luận này không chia sẻ được.')
    share, body = _share(user, original, body, visibility, comment=comment)
    alerts.send(comment.author, user, Notification.Kind.COMMENT_SHARE, post=original, comment=comment,
                text=comment.body)
    _notify_mentions(user, share, body)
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
    """Tác giả xoá được bài của mình; chủ cộng đồng và quản trị viên xoá được bài trong cộng đồng."""
    if post.author_id != user.pk and not moderates(user, post.community):
        raise SocialError('Bạn chỉ xoá được bài của mình.')
    post.delete()


def react(user, post, kind):
    limits.check(user, 'react')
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
    try:
        with transaction.atomic():
            model.objects.update_or_create(user=user, defaults={'kind': kind}, **{target_field: target})
    except IntegrityError:
        # Bấm đúp: hai yêu cầu cùng tạo một dòng. Yêu cầu kia đã thắng, chỉ cần đặt lại đúng cảm xúc.
        model.objects.filter(user=user, **{target_field: target}).update(kind=kind)
    return kind


def react_comment(user, comment, kind):
    limits.check(user, 'react')
    now = _toggle_reaction(CommentReaction, 'comment', comment, user, kind)
    if now:
        alerts.send(comment.author, user, Notification.Kind.COMMENT_REACT, post=comment.post, comment=comment,
                    text=Reaction.EMOJI[now])
    else:
        alerts.retract(comment.author, user, Notification.Kind.COMMENT_REACT, post=comment.post, comment=comment)
    return now


def add_comment(user, post, body, parent_id=None):
    body = _clean_body(body, MAX_COMMENT_LENGTH, 'Bình luận')
    if not body:
        raise SocialError('Bình luận đang trống.')
    minute_ago = timezone.now() - timedelta(minutes=1)
    if Comment.objects.filter(author=user, created_at__gte=minute_ago).count() >= MAX_COMMENTS_PER_MINUTE:
        raise SocialError('Bạn bình luận nhanh quá, chờ một chút nhé.')
    parent = None
    if parent_id:
        parent = Comment.objects.filter(pk=parent_id, post=post).select_related('parent__author', 'author').first() \
            if str(parent_id).isdigit() else None
        if parent is None or services.is_blocked(user, parent.author):
            raise SocialError('Bình luận bạn muốn trả lời không còn nữa.')
        parent = parent.parent or parent   # chỉ một tầng trả lời
    with transaction.atomic():
        comment = Comment.objects.create(post=post, author=user, body=body, parent=parent)
    told = {post.author_id}
    if parent is not None:
        alerts.send(parent.author, user, Notification.Kind.REPLY, post=post, comment=comment, text=body)
        told.add(parent.author_id)
    if parent is None or parent.author_id != post.author_id:
        alerts.send(post.author, user, Notification.Kind.COMMENT, post=post, comment=comment, text=body)
    _notify_mentions(user, post, body, comment=comment, skip_ids=told)
    return comment


def edit_comment(user, comment, body):
    if comment.author_id != user.pk:
        raise SocialError('Bạn chỉ sửa được bình luận của mình.')
    body = _clean_body(body, MAX_COMMENT_LENGTH, 'Bình luận')
    if not body:
        raise SocialError('Bình luận đang trống.')
    if body == comment.body:
        return comment
    before = text.mentions(comment.body)
    comment.body = body
    comment.edited_at = timezone.now()
    comment.save(update_fields=['body', 'edited_at'])
    _notify_mentions(user, comment.post, body, comment=comment, skip_names=before,
                     skip_ids={comment.post.author_id})
    return comment


def delete_comment(user, comment):
    """Người viết bình luận, chủ bài viết, hoặc chủ / quản trị viên của cộng đồng chứa bài xoá được."""
    post = comment.post
    if user.pk not in (comment.author_id, post.author_id) and not moderates(user, post.community):
        raise SocialError('Bạn không xoá được bình luận này.')
    comment.delete()


def toggle_save(user, post):
    try:
        with transaction.atomic():
            saved, created = SavedPost.objects.get_or_create(user=user, post=post)
    except IntegrityError:   # bấm đúp: yêu cầu kia vừa lưu xong
        return True
    if not created:
        saved.delete()
    return created
