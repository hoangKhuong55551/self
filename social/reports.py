"""
Báo cáo vi phạm: người dùng báo một bài viết, bình luận, tin nhắn, người dùng hoặc cộng đồng; quản trị
viên của trang xử lý ở trang admin (social/admin.py). Báo cáo về bài viết / bình luận trong một cộng đồng
thì chủ và quản trị viên của cộng đồng đó cũng thấy và xử lý được ngay trên trang cộng đồng.
Người bị báo cáo không được biết ai đã báo.
"""
from datetime import timedelta

from django.db.models import Q
from django.utils import timezone

from . import communities, posts, services
from .models import Comment, Report
from .services import SocialError

MAX_REPORTS_PER_DAY = 20
MAX_NOTE = 500
POST, COMMENT, PERSON, COMMUNITY, MESSAGE = 'post', 'comment', 'person', 'community', 'message'
REASONS = Report.Reason.choices


def _target(reporter, kind, key):
    """(tên trường, đối tượng, đoạn trích) của thứ bị báo cáo; SocialError nếu người báo không thấy được nó."""
    missing = SocialError('Nội dung bạn muốn báo cáo không còn nữa.')
    if kind == PERSON:
        person = services.User.objects.filter(username=key, is_active=True).select_related('profile').first()
        if person is None or not services.can_view(reporter, person):
            raise missing
        if person.pk == reporter.pk:
            raise SocialError('Bạn không thể tự báo cáo mình.')
        return 'person', person, f'@{person.username} · {services.display_name(person)}'
    if not str(key).isdigit():
        raise missing
    if kind == POST:
        post = posts.get_visible(reporter, int(key))
        if post is None:
            raise missing
        if post.author_id == reporter.pk:
            raise SocialError('Đây là bài của bạn: bạn có thể sửa hoặc xoá nó.')
        return 'post', post, post.body or ('[Bài chỉ có ảnh]' if post.images.all() else '[Lượt chia sẻ]')
    if kind == COMMENT:
        comment = Comment.objects.filter(pk=int(key)).select_related('author').first()
        if (comment is None or posts.get_visible(reporter, comment.post_id) is None
                or services.is_blocked(reporter, comment.author)):
            raise missing
        if comment.author_id == reporter.pk:
            raise SocialError('Đây là bình luận của bạn: bạn có thể sửa hoặc xoá nó.')
        return 'comment', comment, comment.body
    if kind == COMMUNITY:
        community = communities.get(int(key))
        if community is None:
            raise missing
        return 'community', community, community.name
    if kind == MESSAGE:
        # Chỉ người trong cuộc trò chuyện mới báo cáo được tin; đoạn trích là thứ duy nhất quản trị viên thấy
        message = services.get_message(reporter, int(key))
        if message is None or message.is_system or message.deleted_at:
            raise missing
        if message.sender_id == reporter.pk:
            raise SocialError('Đây là tin nhắn của bạn: bạn có thể thu hồi nó.')
        return 'message', message, services.preview_text(
            message.body, message.attachment_kind, message.attachment_name, message.sticker, message.shared_post_id)
    raise SocialError('Không rõ bạn muốn báo cáo gì.')


def file(reporter, kind, key, reason, note=''):
    """Ghi một báo cáo. Báo lại cùng một thứ khi báo cáo trước còn chờ xử lý thì chỉ cập nhật lý do."""
    if reason not in Report.Reason.values:
        raise SocialError('Hãy chọn một lý do báo cáo.')
    field, target, excerpt = _target(reporter, kind, key)
    note = ' '.join((note or '').split())[:MAX_NOTE]
    existing = Report.objects.filter(reporter=reporter, status=Report.Status.OPEN, **{field: target}).first()
    if existing:
        existing.reason, existing.note = reason, note
        existing.save(update_fields=['reason', 'note'])
        return existing
    day_ago = timezone.now() - timedelta(days=1)
    if Report.objects.filter(reporter=reporter, created_at__gte=day_ago).count() >= MAX_REPORTS_PER_DAY:
        raise SocialError('Bạn đã gửi nhiều báo cáo hôm nay. Hãy thử lại vào ngày mai.')
    return Report.objects.create(reporter=reporter, target_kind=kind, reason=reason, note=note,
                                 excerpt=' '.join(excerpt.split())[:300], **{field: target})


def open_count():
    return Report.objects.filter(status=Report.Status.OPEN).count()


def close(report, staff, status):
    report.status, report.handled_at, report.handled_by = status, timezone.now(), staff
    report.save(update_fields=['status', 'handled_at', 'handled_by'])


def take_down(report, staff):
    """
    Gỡ nội dung bị báo cáo (bài viết, bình luận, tin nhắn) và đóng mọi báo cáo đang mở về nó. Trả về True
    nếu có thứ gì bị gỡ. Báo cáo về người dùng / cộng đồng không tự xoá gì: quản trị viên xử lý riêng.
    Tin nhắn bị gỡ giống như bị thu hồi: hai bên chỉ còn thấy dòng "Tin nhắn đã thu hồi".
    """
    if report.target_kind not in (POST, COMMENT, MESSAGE):
        return False
    target = getattr(report, report.target_kind)
    if target is None:
        return False
    siblings = list(Report.objects.filter(status=Report.Status.OPEN, **{report.target_kind: target}))
    if report.target_kind == MESSAGE:
        services.wipe_message(target)
    else:
        target.delete()
    for row in {report.pk: report, **{r.pk: r for r in siblings}}.values():
        close(row, staff, Report.Status.RESOLVED)
    return True


# ─── Chủ và quản trị viên cộng đồng xử lý báo cáo trong cộng đồng của mình ───

def _in_community(community):
    return Q(post__community=community) | Q(comment__post__community=community)


def for_community(community, limit=30):
    """Báo cáo đang chờ về bài viết / bình luận trong cộng đồng (không kèm ai đã báo)."""
    return list(Report.objects.filter(_in_community(community), status=Report.Status.OPEN)
                .select_related('post__author', 'comment__author').order_by('-id')[:limit])


def moderate(user, community, report_id, remove):
    """Gỡ nội dung bị báo cáo (`remove`) hoặc bỏ qua báo cáo. Chỉ chủ và quản trị viên cộng đồng."""
    if not communities.can_moderate(community, user):
        raise SocialError('Chỉ chủ cộng đồng và quản trị viên mới xử lý được báo cáo.')
    report = (Report.objects.filter(_in_community(community), status=Report.Status.OPEN)
              .filter(pk=report_id if str(report_id).isdigit() else 0).select_related('post', 'comment').first())
    if report is None:
        raise SocialError('Báo cáo này đã được xử lý.')
    if remove:
        take_down(report, user)
    else:
        close(report, user, Report.Status.DISMISSED)
    return report
