"""Bảng tin: bài viết, cảm xúc, bình luận, lưu và chia sẻ. Mọi kiểm tra "ai xem được bài nào" nằm ở đây."""
from datetime import timedelta

from django.db import transaction
from django.db.models import Count, Q
from django.urls import reverse
from django.utils import timezone

from . import services
from .models import Comment, Message, Post, Reaction, SavedPost
from .services import SocialError

PAGE_SIZE = 10
MAX_POST_LENGTH = 5000
MAX_COMMENT_LENGTH = 1000
MAX_POSTS_PER_HOUR = 20
MAX_COMMENTS_PER_MINUTE = 20
COMMENTS_SHOWN = 100

REACTIONS = [(kind, Reaction.EMOJI[kind], label) for kind, label in Reaction.Kind.choices]
VISIBILITY_ICONS = {'me': 'bi-lock-fill', 'friends': 'bi-people-fill', 'public': 'bi-globe2'}


def visible_q(viewer):
    """
    Bài mà `viewer` được xem: bài của mình; bài "bạn bè" hoặc "công khai" của bạn bè; bài "công khai"
    của người khác, trừ người đã tắt "cho phép tìm thấy tôi" (họ chỉ hiện với bạn bè).
    """
    friends = services.friend_ids(viewer)
    others = (Q(author_id__in=friends, visibility__in=[Post.Visibility.FRIENDS, Post.Visibility.PUBLIC])
              | Q(visibility=Post.Visibility.PUBLIC, author__profile__is_discoverable=True))
    return Q(author=viewer) | (Q(author__is_active=True) & others)


def base_queryset():
    return Post.objects.select_related('author__profile', 'shared__author__profile')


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


def decorate(posts, viewer, with_comments=False):
    """Gắn số liệu hiển thị cho cả trang bài viết bằng vài truy vấn gộp (không truy vấn theo từng bài)."""
    posts = list(posts)
    ids = [p.pk for p in posts]
    if not ids:
        return posts
    counts = {}
    for row in Reaction.objects.filter(post_id__in=ids).values('post_id', 'kind').annotate(n=Count('id')):
        counts.setdefault(row['post_id'], {})[row['kind']] = row['n']
    mine = dict(Reaction.objects.filter(post_id__in=ids, user=viewer).values_list('post_id', 'kind'))
    comment_counts = dict(Comment.objects.filter(post_id__in=ids).values('post_id')
                          .annotate(n=Count('id')).values_list('post_id', 'n'))
    share_counts = dict(Post.objects.filter(shared_id__in=ids).values('shared_id')
                        .annotate(n=Count('id')).values_list('shared_id', 'n'))
    saved = set(SavedPost.objects.filter(user=viewer, post_id__in=ids).values_list('post_id', flat=True))
    shared_ids = [p.shared_id for p in posts if p.shared_id]
    shared_ok = set(Post.objects.filter(visible_q(viewer), pk__in=shared_ids).values_list('pk', flat=True)) \
        if shared_ids else set()
    comments = {}
    if with_comments:
        for comment in (Comment.objects.filter(post_id__in=ids).select_related('author__profile')
                        .order_by('-id')[:COMMENTS_SHOWN * len(ids)]):
            comments.setdefault(comment.post_id, []).append(comment)

    for post in posts:
        by_kind = counts.get(post.pk, {})
        post.reaction_total = sum(by_kind.values())
        post.reaction_top = [Reaction.EMOJI[k] for k, _ in sorted(by_kind.items(), key=lambda kv: -kv[1])[:3]]
        post.my_reaction = mine.get(post.pk, '')
        post.my_emoji = Reaction.EMOJI.get(post.my_reaction, '')
        post.my_label = dict(Reaction.Kind.choices).get(post.my_reaction, 'Thích')
        post.comment_count = comment_counts.get(post.pk, 0)
        post.share_count = share_counts.get(post.pk, 0)
        post.is_saved = post.pk in saved
        post.is_mine = post.author_id == viewer.pk
        post.visibility_icon = VISIBILITY_ICONS[post.visibility]
        post.original = post.shared if post.shared_id in shared_ok else None
        # Bài "chỉ mình tôi" không chia sẻ được; chia sẻ một lượt chia sẻ thì chia sẻ bài gốc
        target = post.original if post.is_share else post
        post.share_target = target if target and target.visibility != Post.Visibility.ME else None
        post.show_comments = with_comments
        if with_comments:
            rows = comments.get(post.pk, [])[:COMMENTS_SHOWN][::-1]
            for comment in rows:
                comment.can_delete = viewer.pk in (comment.author_id, post.author_id)
            post.comment_list = rows
    return posts


def feed(viewer, before=None):
    rows, more = page(visible_posts(viewer), before)
    return decorate(rows, viewer), more


def posts_of(person, viewer, before=None):
    rows, more = page(visible_posts(viewer).filter(author=person), before)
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


def create_post(author, body, visibility, upload=None):
    body = (body or '').replace('\r\n', '\n').strip()
    if not body and not upload:
        raise SocialError('Bài viết đang trống.')
    if len(body) > MAX_POST_LENGTH:
        raise SocialError(f'Bài viết dài quá {MAX_POST_LENGTH} ký tự.')
    _check_post_rate(author)
    content = None
    if upload:
        kind, content, _ = services.prepare_attachment(upload)
        if kind != Message.Kind.IMAGE:
            raise SocialError('Bài viết chỉ đính kèm được ảnh (JPG, PNG, WebP...).')
    post = Post(author=author, body=body, visibility=_clean_visibility(visibility))
    if content:
        post.image.save('post.jpg', content, save=False)
    post.save()
    return post


def share_post(user, post, body, visibility):
    """Chia sẻ lên trang của mình. Người xem lượt chia sẻ vẫn chỉ thấy bài gốc nếu họ được phép xem nó."""
    original = post.shared if post.is_share else post
    if original is None or original.visibility == Post.Visibility.ME:
        raise SocialError('Bài viết này không chia sẻ được.')
    if not Post.objects.filter(visible_q(user), pk=original.pk).exists():
        raise SocialError('Bài viết này không chia sẻ được.')
    body = (body or '').replace('\r\n', '\n').strip()
    if len(body) > MAX_POST_LENGTH:
        raise SocialError(f'Bài viết dài quá {MAX_POST_LENGTH} ký tự.')
    _check_post_rate(user)
    share = Post.objects.create(author=user, body=body, visibility=_clean_visibility(visibility),
                                is_share=True, shared=original)
    if original.author_id != user.pk:
        services.notify(original.author, '🔁 Bài viết được chia sẻ',
                        f'{services.display_name(user)} đã chia sẻ bài viết của bạn.',
                        reverse('social:post', args=[original.pk]), tag=f'post-{original.pk}')
    return share


def delete_post(user, post):
    if post.author_id != user.pk:
        raise SocialError('Bạn chỉ xoá được bài của mình.')
    post.delete()


def react(user, post, kind):
    """Bấm lại đúng cảm xúc đang chọn (hoặc gửi rỗng) thì gỡ; chọn cảm xúc khác thì đổi."""
    current = Reaction.objects.filter(post=post, user=user).first()
    if not kind or (current and current.kind == kind):
        if current:
            current.delete()
        return ''
    if kind not in Reaction.Kind.values:
        raise SocialError('Cảm xúc không hợp lệ.')
    Reaction.objects.update_or_create(post=post, user=user, defaults={'kind': kind})
    return kind


def add_comment(user, post, body):
    body = (body or '').replace('\r\n', '\n').strip()
    if not body:
        raise SocialError('Bình luận đang trống.')
    if len(body) > MAX_COMMENT_LENGTH:
        raise SocialError(f'Bình luận dài quá {MAX_COMMENT_LENGTH} ký tự.')
    minute_ago = timezone.now() - timedelta(minutes=1)
    if Comment.objects.filter(author=user, created_at__gte=minute_ago).count() >= MAX_COMMENTS_PER_MINUTE:
        raise SocialError('Bạn bình luận nhanh quá, chờ một chút nhé.')
    with transaction.atomic():
        comment = Comment.objects.create(post=post, author=user, body=body)
    if post.author_id != user.pk:
        services.notify(post.author, f'💬 {services.display_name(user)} đã bình luận', body[:120],
                        reverse('social:post', args=[post.pk]), tag=f'post-{post.pk}')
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
