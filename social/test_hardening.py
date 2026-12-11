"""
Chống lạm dụng (giới hạn tốc độ, mời lại sau khi bị từ chối, tắt tiếng, ẩn bài, khoá tạm tài khoản, báo cáo
tin nhắn, báo cáo trong cộng đồng, kiểm tra file tải lên, CSP), trạng thái hoạt động và "đang nhập", thông báo
đọc theo từng mục và phân trang, phân trang hộp thư / danh sách bạn, số truy vấn của huy hiệu.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.cache import cache
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import override_settings
from django.urls import reverse
from django.utils import timezone

from . import alerts, communities, limits, moderation, posts, presence, reports, services
from .models import FriendDecline, Friendship, Message, Notification, Post, Presence, Report
from .services import SocialError
from .test_network import png
from .test_upgrades import XHR, Upgrade

User = get_user_model()
Kind = Notification.Kind
# Test thường chạy với cache giả (không nhớ gì); các test về bộ đếm và "đang nhập" cần cache thật
REAL_CACHE = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'hardening-tests'}}


class Cached(Upgrade):
    """Test có cache thật, dọn sạch trước và sau mỗi test."""

    def setUp(self):
        override = override_settings(CACHES=REAL_CACHE)
        override.enable()
        self.addCleanup(override.disable)
        cache.clear()
        self.addCleanup(cache.clear)
        super().setUp()


# ─── Giới hạn tốc độ ───

class RateLimitTests(Cached):
    def test_reactions_are_limited(self):
        item = self.post(self.binh, 'bài của Bình', 'public')
        with mock.patch.dict(limits.RULES, {'react': (2, 60)}):
            posts.react(self.an, item, 'like')
            posts.react(self.an, item, 'love')
            with self.assertRaises(SocialError):
                posts.react(self.an, item, 'haha')
            # Giới hạn tính theo từng người
            posts.react(self.chi, item, 'like')
            response = self.act(item, 'react', kind='sad')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(response.json()['error'], limits.SLOW_DOWN)

    def test_follow_and_like_are_limited(self):
        with mock.patch.dict(limits.RULES, {'link': (1, 60)}):
            services.set_follow(self.an, self.dung, True)
            with self.assertRaises(SocialError):
                services.set_profile_like(self.an, self.dung, True)
            services.set_follow(self.an, self.dung, False)      # gỡ thì không bị chặn

    def test_mention_suggestions_answer_429_when_typing_too_fast(self):
        url = reverse('social:mention_suggest')
        with mock.patch.dict(limits.RULES, {'mention': (1, 60)}):
            self.assertEqual(self.client.get(url, {'q': 'bi'}).status_code, 200)
            response = self.client.get(url, {'q': 'bin'})
        self.assertEqual((response.status_code, response.json()), (429, {'people': []}))

    def test_search_is_limited_for_people_and_posts(self):
        self.post(self.binh, 'tìm thấy tôi không', 'public')
        with mock.patch.dict(limits.RULES, {'search': (2, 60)}):
            self.assertContains(self.client.get(reverse('social:search'), {'q': 'tìm thấy'}), 'tìm thấy tôi không')
            self.assertIsNotNone(self.client.get(reverse('social:hub'), {'q': 'binh'}).context['results'])
            page = self.client.get(reverse('social:search'), {'q': 'tìm thấy'})
            self.assertEqual(page.context['posts'], [])
            self.assertIsNone(self.client.get(reverse('social:hub'), {'q': 'binh'}).context['results'])

    def test_groups_and_calls_are_limited(self):
        with mock.patch.dict(limits.RULES, {'group': (1, 3600), 'call': (1, 300)}):
            services.create_group(self.an, 'Nhóm 1', [self.binh.pk, self.chi.pk])
            with self.assertRaises(SocialError):
                services.create_group(self.an, 'Nhóm 2', [self.binh.pk, self.chi.pk])
            from . import calls
            from .test_network import SDP

            calls.end(self.an, calls.start(self.an, self.binh, SDP))
            with self.assertRaises(SocialError):
                calls.start(self.an, self.binh, SDP)

    def test_without_a_real_cache_nothing_is_blocked(self):
        with override_settings(CACHES={'default': {'BACKEND': 'django.core.cache.backends.dummy.DummyCache'}}):
            self.assertTrue(all(limits.allow('x', 1, 60) for _ in range(5)))


# ─── Lời mời kết bạn và yêu cầu vào cộng đồng không dùng để làm phiền được ───

class RepeatRequestTests(Cached):
    def setUp(self):
        super().setUp()
        patcher = mock.patch('social.services.notify')
        self.push = patcher.start()
        self.addCleanup(patcher.stop)

    def test_declined_request_cannot_be_sent_again_right_away(self):
        services.send_request(self.dung, self.an)
        services.decline_request(self.an, self.dung)
        self.assertFalse(Friendship.objects.filter(requester=self.dung).exists())
        with self.assertRaisesMessage(SocialError, services.ASK_LATER):
            services.send_request(self.dung, self.an)
        self.assertEqual(self.push.call_count, 1)               # An chỉ bị báo đúng một lần
        # Người từ chối đổi ý thì tự mời được
        self.assertEqual(services.send_request(self.an, self.dung), services.OUTGOING)

    def test_after_the_cooldown_the_request_goes_through(self):
        services.send_request(self.dung, self.an)
        services.decline_request(self.an, self.dung)
        FriendDecline.objects.update(created_at=timezone.now() - services.DECLINE_COOLDOWN - timedelta(minutes=1))
        self.assertEqual(services.send_request(self.dung, self.an), services.OUTGOING)

    def test_declining_nothing_records_nothing(self):
        services.decline_request(self.an, self.dung)
        self.assertFalse(FriendDecline.objects.exists())

    def test_send_cancel_send_is_capped_per_pair(self):
        for _ in range(services.MAX_REQUESTS_PER_PAIR_PER_DAY):
            services.send_request(self.dung, self.an)
            services.cancel_request(self.dung, self.an)
        with self.assertRaisesMessage(SocialError, services.ASK_LATER):
            services.send_request(self.dung, self.an)
        self.assertEqual(services.send_request(self.dung, self.chi), services.OUTGOING)   # người khác thì vẫn mời được

    def test_private_community_join_requests_push_once_and_are_capped(self):
        club = communities.create(self.binh, 'Nhóm kín', is_private=True)
        for _ in range(communities.MAX_JOIN_REQUESTS_PER_DAY):
            self.assertEqual(communities.join(self.dung, club), communities.PENDING)
            communities.leave(self.dung, club)
        self.assertEqual(self.push.call_count, 1)               # chủ cộng đồng chỉ bị báo một lần mỗi ngày
        with self.assertRaises(SocialError):
            communities.join(self.dung, club)
        open_club = communities.create(self.binh, 'Nhóm mở')
        self.assertEqual(communities.join(self.dung, open_club), communities.MEMBER)


# ─── Tắt tiếng và ẩn bài ───

class MuteAndHideTests(Upgrade):
    def test_muted_person_leaves_the_feed_but_not_their_profile(self):
        self.post(self.binh, 'bài của Bình')
        self.post(self.chi, 'bài của Chi')
        moderation.mute(self.an, self.binh)
        moderation.mute(self.an, self.binh)                      # bấm hai lần vẫn một dòng
        self.assertEqual(self.feed_bodies(self.an), ['bài của Chi'])
        self.assertEqual([p.body for p in posts.posts_of(self.binh, self.an)[0]], ['bài của Bình'])
        self.assertTrue(services.are_friends(self.an, self.binh))
        moderation.unmute(self.an, self.binh)
        self.assertEqual(self.feed_bodies(self.an), ['bài của Chi', 'bài của Bình'])

    def test_muted_person_cannot_notify_me(self):
        item = self.post(self.an, 'bài của An', 'public')
        services.set_follow(self.an, self.binh, True)
        moderation.mute(self.an, self.binh)
        Notification.objects.all().delete()
        posts.react(self.binh, item, 'like')
        posts.add_comment(self.binh, item, 'này @an')
        self.post(self.binh, 'bài mới của Bình')
        self.assertFalse(Notification.objects.filter(recipient=self.an).exists())
        posts.react(self.chi, item, 'like')                      # người khác vẫn báo bình thường
        self.assertEqual(Notification.objects.filter(recipient=self.an).count(), 1)

    def test_mute_from_the_post_menu_and_unmute_from_the_list(self):
        self.post(self.binh, 'bài của Bình')
        self.assertContains(self.client.get(reverse('social:feed')), reverse('social:friend_action', args=['binh', 'mute']))
        self.client.post(reverse('social:friend_action', args=['binh', 'mute']))
        self.assertTrue(moderation.is_muted(self.an, self.binh))
        self.assertContains(self.client.get(reverse('social:blocked')), 'Bỏ tắt tiếng')
        self.client.post(reverse('social:friend_action', args=['binh', 'unmute']))
        self.assertFalse(moderation.is_muted(self.an, self.binh))
        self.client.post(reverse('social:friend_action', args=['an', 'mute']))   # không tự tắt tiếng mình được
        self.assertFalse(moderation.muted_people(self.an).exists())

    def test_hidden_post_leaves_feed_and_search_only_for_me(self):
        item = self.post(self.binh, 'bài phiền phức', 'public')
        self.post(self.binh, 'bài bình thường', 'public')
        self.client.post(reverse('social:post_action', args=[item.pk, 'hide']))
        self.assertEqual(self.feed_bodies(self.an), ['bài bình thường'])
        self.assertEqual([p.body for p in posts.search(self.an, 'bài')[0]], ['bài bình thường'])
        self.assertIsNotNone(posts.get_visible(self.an, item.pk))        # đường dẫn trực tiếp vẫn mở được
        self.assertEqual(len(self.feed_bodies(self.chi)), 0)             # Chi không phải bạn của Bình
        self.befriend(self.chi, self.binh)
        self.assertEqual(len(self.feed_bodies(self.chi)), 2)             # việc An ẩn bài không ảnh hưởng người khác
        self.assertEqual(moderation.hidden_count(self.an), 1)
        self.client.post(reverse('social:unhide_posts'))
        self.assertEqual(len(self.feed_bodies(self.an)), 2)

    def test_cannot_hide_my_own_post(self):
        mine = self.post(self.an, 'bài của tôi')
        self.client.post(reverse('social:post_action', args=[mine.pk, 'hide']))
        self.assertEqual(moderation.hidden_count(self.an), 0)


# ─── Khoá tạm tài khoản ───

class SuspensionTests(Upgrade):
    def setUp(self):
        super().setUp()
        moderation.suspend(self.an, 7, reason='Spam quảng cáo')

    def test_suspended_account_cannot_post_comment_or_message(self):
        item = self.post(self.binh, 'bài của Bình')
        response = self.client.post(reverse('social:feed'), {'body': 'bài mới', 'visibility': 'public'})
        self.assertEqual(response.status_code, 302)
        self.assertFalse(Post.objects.filter(author=self.an).exists())
        blocked = self.act(item, 'comment', body='bình luận')
        self.assertEqual(blocked.status_code, 403)
        self.assertIn('tạm khoá', blocked.json()['error'])
        self.assertIn('Spam quảng cáo', blocked.json()['error'])
        sent = self.client.post(reverse('social:thread_send', args=['binh']), {'body': 'chào'}, **XHR)
        self.assertEqual(sent.status_code, 403)
        self.assertFalse(Message.objects.exists())
        self.client.post(reverse('social:friend_action', args=['dung', 'add']))
        self.assertFalse(Friendship.objects.filter(requester=self.an, addressee=self.dung).exists())

    def test_suspended_account_can_still_read_block_report_and_leave(self):
        item = self.post(self.binh, 'bài của Bình')
        self.assertContains(self.client.get(reverse('social:feed')), 'bài của Bình')
        self.assertEqual(self.act(item, 'comments').status_code, 200)       # mở phần bình luận để đọc
        self.client.post(reverse('social:report'), {'kind': 'post', 'target': item.pk, 'reason': 'spam'})
        self.assertEqual(Report.objects.count(), 1)
        self.client.post(reverse('social:friend_action', args=['binh', 'block']))
        self.assertEqual(services.relation(self.an, self.binh), services.BLOCKED)

    def test_expired_or_lifted_suspension_no_longer_applies(self):
        self.an.suspension.until = timezone.now() - timedelta(minutes=1)
        self.an.suspension.save()
        self.client.post(reverse('social:feed'), {'body': 'hết hạn khoá', 'visibility': 'public'})
        self.assertEqual(Post.objects.filter(author=self.an).count(), 1)
        moderation.suspend(self.an, 1)
        self.assertIsNotNone(moderation.suspension_of(self.an))
        self.assertEqual(moderation.lift(self.an), 1)
        self.assertIsNone(moderation.suspension_of(self.an))

    def test_other_people_are_not_affected(self):
        self.as_user(self.binh).post(reverse('social:feed'), {'body': 'Bình vẫn đăng được', 'visibility': 'public'})
        self.assertEqual(Post.objects.filter(author=self.binh).count(), 1)


# ─── Báo cáo tin nhắn và báo cáo trong cộng đồng ───

class MessageReportTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.bad = services.send_message(self.binh, self.an, 'tin nhắn quấy rối')

    def test_recipient_reports_a_message_and_admin_takes_it_down(self):
        response = self.client.post(reverse('social:report'),
                                    {'kind': 'message', 'target': self.bad.pk, 'reason': 'harassment'}, **XHR)
        self.assertTrue(response.json()['ok'])
        row = Report.objects.get()
        self.assertEqual((row.target_kind, row.message, row.excerpt), ('message', self.bad, 'tin nhắn quấy rối'))
        self.assertTrue(reports.take_down(row, self.dung))
        self.bad.refresh_from_db()
        self.assertEqual((self.bad.body, self.bad.is_deleted), ('', True))
        row.refresh_from_db()
        self.assertEqual(row.status, Report.Status.RESOLVED)

    def test_only_people_in_the_conversation_can_report_and_not_their_own(self):
        for reporter in (self.chi, self.binh):                   # người ngoài; chính người gửi
            with self.assertRaises(SocialError):
                reports.file(reporter, 'message', self.bad.pk, 'spam')
        services.unsend_message(self.binh, self.bad)
        with self.assertRaises(SocialError):                     # tin đã thu hồi: không còn gì để báo
            reports.file(self.an, 'message', self.bad.pk, 'spam')
        self.assertFalse(Report.objects.exists())

    def test_group_message_can_be_reported_by_a_member(self):
        group = services.create_group(self.an, 'Nhóm', [self.binh.pk, self.chi.pk])
        message = services.send_group_message(self.binh, group, 'spam trong nhóm')
        self.assertEqual(reports.file(self.chi, 'message', message.pk, 'spam').message, message)
        with self.assertRaises(SocialError):
            reports.file(self.dung, 'message', message.pk, 'spam')

    def test_thread_page_has_the_report_dialog(self):
        self.assertContains(self.client.get(reverse('social:thread', args=['binh'])), 'id="reportModal"')


class CommunityReportTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.club = communities.create(self.binh, 'Câu lạc bộ')
        communities.join(self.an, self.club)
        communities.join(self.chi, self.club)
        self.bad = self.post(self.chi, 'bài quảng cáo', community=self.club)
        self.row = reports.file(self.an, 'post', self.bad.pk, 'spam', 'đăng mãi')

    def url(self, action):
        return reverse('social:community_action', args=[self.club.pk, action])

    def test_staff_see_reports_without_the_reporter(self):
        page = self.as_user(self.binh).get(reverse('social:community', args=[self.club.pk]))
        self.assertEqual(page.context['community_reports'], [self.row])
        self.assertContains(page, 'Báo cáo vi phạm')
        self.assertContains(page, 'đăng mãi')
        html = page.content.decode()
        card = html[html.index('id="reports"'):html.index('Bạn không biết ai đã báo cáo')]
        self.assertNotIn('Nguyễn An', card)                      # không lộ ai đã báo
        self.assertIn('Lê Chi', card)                            # người đăng bài bị báo cáo
        member_page = self.as_user(self.an).get(reverse('social:community', args=[self.club.pk]))
        self.assertNotIn('community_reports', member_page.context)
        self.assertNotContains(member_page, 'Báo cáo vi phạm')

    def test_owner_removes_reported_post(self):
        self.as_user(self.binh).post(self.url('report-remove'), {'report': self.row.pk})
        self.assertFalse(Post.objects.filter(pk=self.bad.pk).exists())
        self.row.refresh_from_db()
        self.assertEqual((self.row.status, self.row.handled_by), (Report.Status.RESOLVED, self.binh))

    def test_mod_dismisses_report_on_a_comment(self):
        comment = posts.add_comment(self.chi, self.bad, 'bình luận xấu')
        row = reports.file(self.an, 'comment', comment.pk, 'hate')
        communities.set_role(self.binh, self.club, self.an, True)
        self.assertEqual(len(reports.for_community(self.club)), 2)
        self.client.post(self.url('report-dismiss'), {'report': row.pk})
        row.refresh_from_db()
        self.assertEqual(row.status, Report.Status.DISMISSED)
        self.assertTrue(type(comment).objects.filter(pk=comment.pk).exists())

    def test_members_and_other_communities_cannot_moderate(self):
        self.client.post(self.url('report-remove'), {'report': self.row.pk})      # An chỉ là thành viên
        self.assertTrue(Post.objects.filter(pk=self.bad.pk).exists())
        other = communities.create(self.dung, 'Nhóm khác')
        with self.assertRaises(SocialError):                     # chủ nhóm khác không xử lý được báo cáo của nhóm này
            reports.moderate(self.dung, other, self.row.pk, True)
        with self.assertRaises(SocialError):
            reports.moderate(self.binh, self.club, 'abc', True)
        self.assertTrue(Post.objects.filter(pk=self.bad.pk).exists())


# ─── File tải lên, kích thước yêu cầu, CSP ───

class UploadAndHeaderTests(Upgrade):
    def test_programs_are_refused_but_documents_are_fine(self):
        for name in ('setup.exe', 'run.BAT', 'app.apk', 'macro.vbs'):
            with self.assertRaises(SocialError, msg=name):
                services.prepare_attachment(SimpleUploadedFile(name, b'MZ...'))
        for name in ('bao-cao.pdf', 'ban-ve.dwg', 'ghi chu', 'code.py'):
            kind, _, shown = services.prepare_attachment(SimpleUploadedFile(name, b'noi dung'))
            self.assertEqual((kind, shown), (Message.Kind.FILE, name))

    def test_images_with_too_many_pixels_are_refused_before_decoding(self):
        with mock.patch.object(services, 'MAX_IMAGE_PIXELS', 60 * 40 - 1):
            with self.assertRaisesMessage(SocialError, 'megapixel'):
                services.prepare_attachment(png())
        self.assertEqual(services.prepare_attachment(png())[0], Message.Kind.IMAGE)

    def test_oversized_request_body_is_refused_early(self):
        from .middleware import MAX_BODY_BYTES

        response = self.client.post(reverse('social:feed'), {'body': 'x'}, CONTENT_LENGTH=str(MAX_BODY_BYTES + 1))
        self.assertEqual(response.status_code, 413)
        self.assertFalse(Post.objects.exists())

    def test_html_pages_carry_a_content_security_policy(self):
        page = self.client.get(reverse('social:feed'))
        policy = page['Content-Security-Policy']
        for part in ("object-src 'none'", "frame-ancestors 'none'", "form-action 'self'", "base-uri 'self'",
                     "default-src 'self'"):
            self.assertIn(part, policy)
        self.assertNotIn('Content-Security-Policy', self.client.get(reverse('social:counts')))   # JSON: không cần


# ─── Đang hoạt động, đang nhập ───

class PresenceTests(Cached):
    def test_friends_see_me_online_and_strangers_do_not(self):
        self.assertIsNone(presence.of(self.binh, self.an))               # chưa từng mở ứng dụng
        self.client.get(reverse('social:counts'))
        self.assertEqual(presence.of(self.binh, self.an), {'online': True, 'label': 'Đang hoạt động'})
        self.assertIsNone(presence.of(self.dung, self.an))               # người lạ: mặc định chỉ bạn bè thấy
        self.assertIsNone(presence.of(self.an, self.an))

    def test_privacy_setting_hides_or_opens_it(self):
        presence.touch(self.an)
        self.an.profile.privacy = {'online': 'me'}
        self.an.profile.save()
        self.assertIsNone(presence.of(self.binh, self.an))
        self.an.profile.privacy = {'online': 'public'}
        self.an.profile.save()
        self.assertTrue(presence.of(self.dung, self.an)['online'])

    def test_last_seen_label_and_writes_are_spaced_out(self):
        presence.touch(self.an)
        with self.assertNumQueries(0):                                   # vừa ghi xong: lần gọi sau không chạm database
            presence.touch(self.an)
        for away, label in ((timedelta(minutes=5), 'Hoạt động 5 phút trước'), (timedelta(hours=3), 'Hoạt động 3 giờ trước'),
                            (timedelta(days=2), 'Hoạt động 2 ngày trước')):
            Presence.objects.update(last_seen=timezone.now() - away)
            self.assertEqual(presence.of(self.binh, self.an), {'online': False, 'label': label})
        Presence.objects.update(last_seen=timezone.now() - timedelta(days=30))
        self.assertIsNone(presence.of(self.binh, self.an))

    def test_lists_show_who_is_online(self):
        presence.touch(self.binh)
        people = presence.mark(self.an, list(services.friends_of(self.an)))
        self.assertEqual({p.username: p.is_online for p in people}, {'binh': True, 'chi': False})
        self.assertContains(self.client.get(reverse('social:hub')), 'online-dot', count=1)
        services.send_message(self.binh, self.an, 'chào')
        self.assertContains(self.client.get(reverse('social:inbox')), 'online-dot', count=1)

    def test_typing_shows_to_the_other_person_until_the_message_is_sent(self):
        services.send_message(self.an, self.binh, 'chào')
        mine = reverse('social:thread_messages', args=['binh'])
        theirs = reverse('social:thread_messages', args=['an'])
        self.assertEqual(self.client.get(mine, {'after': 0, 'typing': '1'}).json()['typing'], [])   # không thấy chính mình
        self.assertEqual(self.as_user(self.binh).get(theirs, {'after': 0}).json()['typing'], ['Nguyễn An'])
        self.as_user(self.an).post(reverse('social:thread_send', args=['binh']), {'body': 'gửi rồi'}, **XHR)
        self.assertEqual(self.as_user(self.binh).get(theirs, {'after': 0}).json()['typing'], [])

    def test_typing_in_a_group_names_everyone_else(self):
        group = services.create_group(self.an, 'Nhóm', [self.binh.pk, self.chi.pk])
        presence.set_typing(group, self.an)
        presence.set_typing(group, self.binh)
        self.assertEqual(sorted(presence.typing_in(group, self.chi)), ['Nguyễn An', 'Trần Bình'])
        self.assertEqual(presence.typing_in(group, self.an), ['Trần Bình'])
        presence.clear_typing(group, self.binh)
        self.assertEqual(presence.typing_in(group, self.an), [])


# ─── Thông báo: đọc theo từng mục, phân trang ───

class AlertReadingTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.items = [self.post(self.an, f'bài {i}', 'public') for i in range(5)]
        for item in self.items:
            posts.react(self.binh, item, 'like')

    def unread(self):
        return [item['unread'] for item in alerts.recent(self.an, 50)]

    def test_opening_one_alert_reads_its_whole_group_only(self):
        posts.react(self.chi, self.items[0], 'love')             # cùng cụm với lượt của Bình về bài 0
        first = Notification.objects.filter(recipient=self.an, post=self.items[0]).first()
        self.assertEqual(alerts.open_alert(self.an, first.pk), reverse('social:post', args=[self.items[0].pk]))
        self.assertEqual(Notification.objects.filter(recipient=self.an, post=self.items[0],
                                                     read_at__isnull=True).count(), 0)
        self.assertEqual(self.unread(), [False, True, True, True, True])
        self.assertEqual(alerts.unread_count(self.an), 4)

    def test_cannot_open_someone_elses_alert(self):
        mine = Notification.objects.filter(recipient=self.an).first()
        self.assertIsNone(alerts.open_alert(self.binh, mine.pk))
        response = self.as_user(self.binh).get(reverse('social:alert_open', args=[mine.pk]))
        self.assertRedirects(response, reverse('social:alerts'), fetch_redirect_response=False)
        self.assertEqual(alerts.unread_count(self.an), 5)

    def test_seeing_the_bell_clears_the_badge_not_the_highlight(self):
        alerts.mark_seen(self.an)
        self.assertEqual(alerts.unread_count(self.an), 0)
        self.assertEqual(self.unread(), [True] * 5)
        posts.react(self.chi, self.items[1], 'like')             # thông báo mới đến sau: huy hiệu đếm lại từ 1
        self.assertEqual(alerts.unread_count(self.an), 1)

    def test_mark_all_read(self):
        self.client.post(reverse('social:alerts_read'))
        self.assertEqual(self.unread(), [False] * 5)
        self.assertEqual(alerts.unread_count(self.an), 0)

    def test_pages_cover_every_group_once(self):
        posts.react(self.chi, self.items[0], 'love')             # cụm cũ nhất có thêm thông báo mới nhất
        seen, before, pages = [], None, 0
        with mock.patch.object(alerts, 'PAGE_LIMIT', 2):
            while True:
                items, before = alerts.page(self.an, alerts.PAGE_LIMIT, before)
                seen += [item['url'] for item in items]
                pages += 1
                if before is None:
                    break
        self.assertEqual(pages, 3)
        self.assertEqual(len(seen), len(set(seen)))              # không cụm nào hiện hai lần
        self.assertEqual(set(seen), {reverse('social:post', args=[item.pk]) for item in self.items})
        self.assertEqual(seen[0], reverse('social:post', args=[self.items[0].pk]))   # cụm vừa có thông báo mới đứng đầu

    def test_page_view_links_to_older_alerts(self):
        with mock.patch.object(alerts, 'PAGE_LIMIT', 2):
            page = self.client.get(reverse('social:alerts'))
            self.assertEqual(len(page.context['items']), 2)
            self.assertContains(page, f'?before={page.context["more"]}')
            older = self.client.get(reverse('social:alerts'), {'before': page.context['more']})
            self.assertEqual(len(older.context['items']), 2)
        self.assertContains(page, 'Đánh dấu tất cả đã đọc')


# ─── Phân trang hộp thư và danh sách bạn, đếm tin nhóm ───

class PagingTests(Upgrade):
    def test_inbox_loads_one_page_at_a_time(self):
        services.send_message(self.an, self.binh, 'tin cho Bình')
        services.send_message(self.an, self.chi, 'tin cho Chi')
        group = services.create_group(self.an, 'Nhóm', [self.binh.pk, self.chi.pk])
        with mock.patch.object(services, 'INBOX_PAGE', 2):
            first, cursor = services.inbox_page(self.an)
            self.assertEqual([row.pk for row in first][0], group.pk)
            self.assertEqual(len(first), 2)
            second, end = services.inbox_page(self.an, cursor)
            self.assertEqual((len(second), end), (1, None))
            self.assertFalse({row.pk for row in first} & {row.pk for row in second})
            page = self.client.get(reverse('social:inbox'))
            self.assertContains(page, 'Xem cuộc trò chuyện cũ hơn')
            self.assertEqual(len(self.client.get(reverse('social:inbox'), {'before': cursor}).context['conversations']), 1)
        self.assertEqual(services.inbox_page(self.an, 'khong-phai-so')[1], None)
        # Bạn đã nhắn rồi không nằm trong "Bắt đầu trò chuyện", kể cả khi cuộc trò chuyện ở trang sau
        self.assertEqual(services.talked_to(self.an), {self.binh.pk, self.chi.pk})
        self.assertEqual(page.context['fresh_friends'], [])

    def test_friend_list_is_paged(self):
        from . import views

        with mock.patch.object(views, 'FRIENDS_PER_PAGE', 1):
            page = self.client.get(reverse('social:hub'))
            self.assertEqual((len(page.context['friends']), page.context['friends'].paginator.count), (1, 2))
            self.assertContains(page, '?page=2')
            self.assertEqual(len(self.client.get(reverse('social:hub'), {'page': 2}).context['friends']), 1)
            self.assertEqual(self.client.get(reverse('social:hub'), {'page': 'abc'}).status_code, 200)

    def test_group_unread_counts_each_group_from_my_own_mark(self):
        one = services.create_group(self.an, 'Một', [self.binh.pk, self.chi.pk])
        two = services.create_group(self.an, 'Hai', [self.binh.pk, self.chi.pk])
        services.send_group_message(self.an, one, 'a')
        services.send_group_message(self.an, one, 'b')
        services.send_group_message(self.chi, two, 'c')
        # Bình: nhóm một có dòng "đã tạo nhóm" + 2 tin, nhóm hai có dòng tạo nhóm + 1 tin
        self.assertEqual(services.group_unread(self.binh), {one.pk: 3, two.pk: 2})
        services.mark_read(one, self.binh)
        self.assertEqual(services.group_unread(self.binh), {two.pk: 2})
        self.assertEqual(services.group_unread(self.chi), {one.pk: 3})      # Chi vừa nhắn ở nhóm hai: đã đọc hết
        self.assertEqual(services.group_unread(self.dung), {})


# ─── Số truy vấn ───

class QueryCountTests(Cached):
    def test_badge_counts_are_remembered_and_refreshed_when_something_changes(self):
        services.create_group(self.an, 'Nhóm', [self.binh.pk, self.chi.pk])
        # lời mời, tin chưa đọc (hai người), tin chưa đọc (nhóm), thông báo, chặn + lời mời thử thách
        with self.assertNumQueries(6):
            before = services.counts(self.binh)
        with self.assertNumQueries(0):
            self.assertEqual(services.counts(self.binh), before)
        services.send_message(self.an, self.binh, 'tin mới')      # việc làm đổi số: thấy ngay, không chờ hết hạn nhớ
        self.assertEqual(services.counts(self.binh)['unread'], before['unread'] + 1)
        services.send_request(self.dung, self.binh)
        self.assertEqual(services.counts(self.binh)['requests'], 1)
        item = self.post(self.binh, 'bài', 'public')
        posts.react(self.an, item, 'like')
        self.assertEqual(services.counts(self.binh)['alerts'], 1)
        alerts.mark_seen(self.binh)
        self.assertEqual(services.counts(self.binh)['alerts'], 0)
        conversation = services.get_conversation(self.an, self.binh)
        services.mark_read(conversation, self.binh)
        self.assertEqual(services.counts(self.binh)['unread'], before['unread'])

    def test_inbox_query_count_does_not_grow_with_conversations(self):
        services.send_message(self.an, self.binh, 'a')
        with self.assertNumQueries(1):
            services.conversations_of(self.an)
        services.send_message(self.an, self.chi, 'b')
        self.befriend(self.an, self.dung)
        services.send_message(self.dung, self.an, 'c')
        with self.assertNumQueries(1):
            self.assertEqual(len(services.conversations_of(self.an)), 3)
