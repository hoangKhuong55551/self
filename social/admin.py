from django.contrib import admin, messages
from django.urls import reverse
from django.utils.html import format_html

from . import reports
from .models import Community, Conversation, Friendship, Report


@admin.register(Friendship)
class FriendshipAdmin(admin.ModelAdmin):
    list_display = ('requester', 'addressee', 'status', 'created_at', 'responded_at')
    list_filter = ('status',)
    search_fields = ('requester__username', 'addressee__username')
    raw_id_fields = ('requester', 'addressee')


# Nội dung tin nhắn là chuyện riêng của người dùng nên không đưa Message lên trang admin
@admin.register(Conversation)
class ConversationAdmin(admin.ModelAdmin):
    list_display = ('user_low', 'user_high', 'last_message_at')
    search_fields = ('user_low__username', 'user_high__username')
    raw_id_fields = ('user_low', 'user_high')


@admin.register(Community)
class CommunityAdmin(admin.ModelAdmin):
    """Cộng đồng: tên và giới thiệu là thông tin ai cũng thấy. Xoá cộng đồng thì bài trong đó bị xoá theo."""
    list_display = ('name', 'owner', 'is_private', 'created_at')
    list_filter = ('is_private',)
    search_fields = ('name', 'description', 'owner__username')
    raw_id_fields = ('owner',)


# Bài viết và bình luận có thể chỉ dành cho bạn bè nên không có trang duyệt toàn bộ: quản trị viên chỉ
# thấy những nội dung đã bị người dùng báo cáo (đoạn trích chụp lúc báo cáo) và gỡ chúng từ đây.
@admin.register(Report)
class ReportAdmin(admin.ModelAdmin):
    list_display = ('created_at', 'status', 'target_kind', 'reason', 'short_excerpt', 'target_owner', 'reporter')
    list_filter = ('status', 'target_kind', 'reason')
    search_fields = ('excerpt', 'note', 'reporter__username', 'person__username')
    date_hierarchy = 'created_at'
    actions = ('take_down', 'resolve', 'dismiss')
    readonly_fields = ('reporter', 'target_kind', 'reason', 'note', 'excerpt', 'target_owner', 'target_link',
                       'created_at', 'handled_at', 'handled_by')
    fields = ('status', *readonly_fields)
    list_select_related = ('reporter', 'post__author', 'comment__author', 'person', 'community')

    def has_add_permission(self, request):
        return False

    @admin.display(description='Nội dung lúc báo cáo')
    def short_excerpt(self, report):
        return report.excerpt[:80] or '—'

    @admin.display(description='Người bị báo cáo')
    def target_owner(self, report):
        if report.post_id:
            return report.post.author
        if report.comment_id:
            return report.comment.author
        if report.person_id:
            return report.person
        if report.community_id:
            return report.community.owner or '—'
        return 'Đã bị xoá'

    @admin.display(description='Mở trên trang')
    def target_link(self, report):
        if report.post_id:
            url = reverse('social:post', args=[report.post_id])
        elif report.comment_id:
            url = (reverse('social:post', args=[report.comment.post_id])
                   + f'?c={report.comment_id}#comment-{report.comment_id}')
        elif report.person_id:
            url = reverse('social:profile', args=[report.person.username])
        elif report.community_id:
            url = reverse('social:community', args=[report.community_id])
        else:
            return 'Nội dung đã bị xoá'
        return format_html('<a href="{}" target="_blank" rel="noopener">{}</a> '
                           '(chỉ mở được nếu tài khoản của bạn có quyền xem)', url, url)

    def save_model(self, request, obj, form, change):
        if 'status' in form.changed_data:
            reports.close(obj, request.user, obj.status)
        else:
            super().save_model(request, obj, form, change)

    @admin.action(description='Gỡ bài viết / bình luận bị báo cáo và đóng báo cáo')
    def take_down(self, request, queryset):
        removed = skipped = 0
        for report in queryset.filter(status=Report.Status.OPEN).select_related('post', 'comment'):
            # Một báo cáo trước trong lượt này có thể vừa gỡ đúng nội dung này
            report.refresh_from_db()
            if report.status != Report.Status.OPEN:
                continue
            if reports.take_down(report, request.user):
                removed += 1
            else:
                skipped += 1
        self.message_user(request, f'Đã gỡ {removed} nội dung.', messages.SUCCESS)
        if skipped:
            self.message_user(request, f'{skipped} báo cáo không có bài viết / bình luận để gỡ (báo cáo về người '
                                       'dùng, cộng đồng, hoặc nội dung đã bị xoá): hãy xử lý riêng.', messages.WARNING)

    @admin.action(description='Đánh dấu đã xử lý')
    def resolve(self, request, queryset):
        for report in queryset.filter(status=Report.Status.OPEN):
            reports.close(report, request.user, Report.Status.RESOLVED)

    @admin.action(description='Bỏ qua (không vi phạm)')
    def dismiss(self, request, queryset):
        for report in queryset.filter(status=Report.Status.OPEN):
            reports.close(report, request.user, Report.Status.DISMISSED)
