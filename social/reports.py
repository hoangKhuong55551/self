"""
Báo cáo vi phạm: người dùng báo một bài viết, bình luận, người dùng hoặc cộng đồng; quản trị viên của
trang xử lý ở trang admin (social/admin.py). Người bị báo cáo không được biết ai đã báo.
"""
from datetime import timedelta

from django.utils import timezone

from . import communities, posts, services
from .models import Comment, Report
from .services import SocialError

MAX_REPORTS_PER_DAY = 20
MAX_NOTE = 500
POST, COMMENT, PERSON, COMMUNITY = 'post', 'comment', 'person', 'community'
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
    Gỡ nội dung bị báo cáo (bài viết hoặc bình luận) và đóng mọi báo cáo đang mở về nó. Trả về True nếu
    có thứ gì bị gỡ. Báo cáo về người dùng / cộng đồng không tự xoá gì: quản trị viên xử lý riêng.
    """
    target = report.post if report.target_kind == POST else report.comment if report.target_kind == COMMENT else None
    if target is None:
        return False
    same = {'post': target} if report.target_kind == POST else {'comment': target}
    siblings = list(Report.objects.filter(status=Report.Status.OPEN, **same))
    target.delete()
    for row in {report.pk: report, **{r.pk: r for r in siblings}}.values():
        close(row, staff, Report.Status.RESOLVED)
    return True
