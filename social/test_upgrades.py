"""
Phân trang bình luận, chống spam thông báo, quản trị viên cộng đồng, giữ bản nháp khi đăng lỗi, dọn thông báo cũ,
bấm đúp, sửa bài / bình luận, nhiều ảnh trong một bài.
"""
from datetime import timedelta
from unittest import mock

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.db import IntegrityError
from django.urls import reverse
from django.utils import timezone

from . import alerts, communities, posts, services
from .models import Comment, CommunityMember, Follow, Notification, Post, PostImage, Reaction, SavedPost
from .services import SocialError
from .test_features import Base
from .test_network import png

User = get_user_model()
Kind = Notification.Kind
XHR = {'HTTP_X_REQUESTED_WITH': 'XMLHttpRequest'}


class Upgrade(Base):
    def act(self, post, action, **data):
        """Bấm một nút trên thẻ bài viết như social.js làm (trả về thẻ bài mới)."""
        return self.client.post(reverse('social:post_action', args=[post.pk, action]), data, **XHR)

    def shown_alerts(self, user):
        return [item['phrase'] for item in alerts.recent(user, 50)]


# ─── Bình luận cũ vẫn xem được ───

class CommentPagingTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.item = self.post(self.an, 'Bài nhiều bình luận', 'public')
        self.roots = [Comment.objects.create(post=self.item, author=self.binh, body=f'gốc {i:02d}')
                      for i in range(posts.COMMENTS_PAGE + 5)]

    def card(self, shown=True):
        return posts.decorate([posts.get_visible(self.an, self.item.pk)], self.an, with_comments=shown)[0]

    def test_first_page_shows_the_newest_roots_oldest_first(self):
        card = self.card()
        bodies = [c.body for c in card.comment_list]
        self.assertEqual(len(bodies), posts.COMMENTS_PAGE)
        self.assertEqual((bodies[0], bodies[-1]), ('gốc 05', 'gốc 24'))
        self.assertTrue(card.comments_more)
        self.assertEqual((card.comments_shown, card.comments_next), (posts.COMMENTS_PAGE, posts.COMMENTS_PAGE * 2))
        self.assertEqual(card.comment_count, 25)

    def test_asking_for_more_reaches_the_oldest_comment(self):
        card = self.card(shown=posts.COMMENTS_PAGE * 2)
        self.assertEqual([c.body for c in card.comment_list][0], 'gốc 00')
        self.assertEqual(len(card.comment_list), 25)
        self.assertFalse(card.comments_more)

    def test_replies_come_with_their_root_and_do_not_use_up_the_page(self):
        for i in range(30):
            Comment.objects.create(post=self.item, author=self.chi, body=f'trả lời {i}', parent=self.roots[-1])
        card = self.card()
        self.assertEqual(len(card.comment_list), posts.COMMENTS_PAGE)     # 30 câu trả lời không chiếm chỗ
        self.assertEqual(len(card.comment_list[-1].reply_list), 30)
        self.assertEqual(card.comment_list[-1].reply_list[0].body, 'trả lời 0')

    def test_button_loads_older_comments_and_actions_keep_them(self):
        r = self.act(self.item, 'comments')
        self.assertContains(r, 'Xem các bình luận cũ hơn')
        self.assertContains(r, 'data-shown="20"')
        self.assertNotContains(r, 'gốc 00')
        r = self.act(self.item, 'comments', shown=40)
        self.assertContains(r, 'gốc 00')
        self.assertContains(r, 'data-shown="40"')
        self.assertNotContains(r, 'Xem các bình luận cũ hơn')
        # Thao tác khác trên thẻ (thả cảm xúc) gửi kèm số đang hiện: danh sách không co lại
        r = self.act(self.item, 'react', kind='like', open='1', shown=40)
        self.assertContains(r, 'gốc 00')
        r = self.client.post(reverse('social:comment_react', args=[self.roots[0].pk]), {'kind': 'love', 'shown': 40},
                             **XHR)
        self.assertContains(r, 'gốc 00')

    def test_without_js_the_button_goes_to_the_post_page_with_more_comments(self):
        url = reverse('social:post', args=[self.item.pk])
        r = self.client.post(reverse('social:post_action', args=[self.item.pk, 'comments']),
                             {'shown': 40, 'next': f'{url}?shown=40'})
        self.assertRedirects(r, f'{url}?shown=40')
        self.assertContains(self.client.get(f'{url}?shown=40'), 'gốc 00')
        self.assertNotContains(self.client.get(url), 'gốc 00')

    def test_a_notification_about_an_old_comment_opens_a_page_that_contains_it(self):
        old = self.roots[2]
        reply = Comment.objects.create(post=self.item, author=self.chi, body='trả lời rất cũ', parent=old)
        alert = alerts.send(self.an, self.chi, Kind.COMMENT, post=self.item, comment=reply, text='x')
        url = alerts.describe(alert)['url']
        self.assertIn(f'?c={reply.pk}#comment-{reply.pk}', url)
        page = self.client.get(url)
        self.assertContains(page, 'trả lời rất cũ')
        self.assertContains(page, f'id="comment-{old.pk}"')
        self.assertEqual(posts.comments_needed(self.item, old.pk, self.an), 23)
        self.assertEqual(posts.comments_needed(self.item, 999999, self.an), posts.COMMENTS_PAGE)

    def test_shown_is_clamped(self):
        self.assertEqual(posts.clamp_shown('abc'), posts.COMMENTS_PAGE)
        self.assertEqual(posts.clamp_shown(-5), posts.COMMENTS_PAGE)
        self.assertEqual(posts.clamp_shown(10 ** 9), posts.MAX_COMMENTS_SHOWN)
        self.assertEqual(self.client.get(reverse('social:post', args=[self.item.pk]), {'shown': 'x', 'c': 'y'})
                         .status_code, 200)

    def test_blocked_peoples_comments_and_their_replies_are_not_counted(self):
        Comment.objects.create(post=self.item, author=self.chi, body='trả lời Bình', parent=self.roots[0])
        services.block(self.an, self.binh)      # mọi bình luận gốc là của Bình
        card = self.card(shown=100)
        self.assertEqual((card.comment_count, card.comment_list), (0, []))


# ─── Bấm bật / tắt liên tục không gửi lại thông báo đẩy ───

class NotificationThrottleTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.item = self.post(self.an, 'Bài của An', 'public')
        patcher = mock.patch('social.alerts.services.notify')
        self.push = patcher.start()
        self.addCleanup(patcher.stop)

    def test_toggling_a_profile_like_pushes_once(self):
        for _ in range(5):
            services.set_profile_like(self.binh, self.an, True)
            services.set_profile_like(self.binh, self.an, False)
        services.set_profile_like(self.binh, self.an, True)
        self.assertEqual(self.push.call_count, 1)
        self.assertEqual(Notification.objects.filter(recipient=self.an).count(), 1)
        self.assertEqual(alerts.unread_count(self.an), 1)

    def test_toggling_follow_and_reactions_pushes_once_each(self):
        comment = posts.add_comment(self.an, self.item, 'bình luận của An')
        for _ in range(3):
            services.set_follow(self.binh, self.an, True)
            services.set_follow(self.binh, self.an, False)
            posts.react(self.binh, self.item, 'like')
            posts.react(self.binh, self.item, 'like')
            posts.react_comment(self.binh, comment, 'haha')
            posts.react_comment(self.binh, comment, 'haha')
        self.assertEqual(self.push.call_count, 3)
        self.assertEqual(self.shown_alerts(self.an), [])        # đang ở trạng thái gỡ: chuông trống
        self.assertEqual(alerts.unread_count(self.an), 0)

    def test_retracted_alert_comes_back_with_the_new_reaction(self):
        posts.react(self.binh, self.item, 'like')
        posts.react(self.binh, self.item, 'like')
        posts.react(self.binh, self.item, 'love')
        alert = Notification.objects.get(recipient=self.an)
        self.assertEqual((alert.text, alert.retracted_at), ('❤️', None))
        self.assertEqual(len(alerts.recent(self.an)), 1)

    def test_after_the_cooldown_it_counts_as_a_new_notification(self):
        services.set_follow(self.binh, self.an, True)
        services.set_follow(self.binh, self.an, False)
        Notification.objects.update(retracted_at=timezone.now() - alerts.RETRACT_COOLDOWN - timedelta(minutes=1))
        first = Notification.objects.get().pk
        services.set_follow(self.binh, self.an, True)
        self.assertEqual(self.push.call_count, 2)
        fresh = Notification.objects.get()
        self.assertNotEqual(fresh.pk, first)
        self.assertIsNone(fresh.read_at)

    def test_opening_the_bell_clears_old_retracted_rows_only(self):
        services.set_follow(self.binh, self.an, True)
        services.set_follow(self.binh, self.an, False)
        alerts.mark_read(self.an)
        self.assertEqual(Notification.objects.count(), 1)       # vừa gỡ: còn giữ để chống gửi lại
        Notification.objects.update(retracted_at=timezone.now() - alerts.RETRACT_COOLDOWN - timedelta(minutes=1))
        alerts.mark_read(self.an)
        self.assertEqual(Notification.objects.count(), 0)


# ─── Quản trị viên của cộng đồng; chủ / quản trị viên xoá được bình luận ───

class CommunityModeratorTests(Upgrade):
    def setUp(self):
        super().setUp()
        self.club = communities.create(self.an, 'Câu lạc bộ sách')
        for person in (self.binh, self.chi, self.dung):
            communities.join(person, self.club)
        self.item = posts.create_post(self.chi, 'Bài của Chi trong cộng đồng', '', community=self.club)
        self.comment = posts.add_comment(self.dung, self.item, 'Bình luận của Dũng')

    def action(self, name, username):
        return self.client.post(reverse('social:community_action', args=[self.club.pk, name]), {'username': username})

    def test_owner_deletes_a_comment_in_the_community(self):
        card = posts.decorate([posts.get_visible(self.an, self.item.pk)], self.an, with_comments=True)[0]
        self.assertTrue(card.comment_list[0].can_delete)
        r = self.client.post(reverse('social:comment_delete', args=[self.comment.pk]), **XHR)
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Comment.objects.exists())

    def test_plain_member_cannot_delete_others_content(self):
        self.as_user(self.binh)
        card = posts.decorate([posts.get_visible(self.binh, self.item.pk)], self.binh, with_comments=True)[0]
        self.assertFalse(card.can_delete or card.comment_list[0].can_delete)
        self.assertEqual(self.client.post(reverse('social:comment_delete', args=[self.comment.pk])).status_code, 404)
        self.assertEqual(self.act(self.item, 'delete').status_code, 400)
        self.assertTrue(Comment.objects.exists() and Post.objects.exists())

    def test_owner_promotes_and_the_moderator_moderates(self):
        self.action('promote', 'binh')
        self.assertEqual(communities.state(self.club, self.binh), communities.MOD)
        self.assertEqual({c.pk: c.my_state for c in communities.mine(self.binh)}, {self.club.pk: 'mod'})
        self.as_user(self.binh)
        page = self.client.get(reverse('social:community', args=[self.club.pk]))
        self.assertContains(page, 'Bạn là quản trị viên')
        self.assertNotContains(page, 'Quản lý cộng đồng')          # sửa / xoá cộng đồng vẫn chỉ của chủ
        self.assertEqual(self.client.post(reverse('social:comment_delete', args=[self.comment.pk]), **XHR).status_code,
                         200)
        self.assertEqual(self.act(self.item, 'delete').status_code, 302)
        self.assertFalse(Post.objects.exists())

    def test_moderator_handles_requests_but_not_staff(self):
        communities.update(self.an, self.club, self.club.name, '', True)
        communities.set_role(self.an, self.club, self.binh, True)
        communities.set_role(self.an, self.club, self.chi, True)
        em = User.objects.create_user('em', password='password123')
        self.assertEqual(communities.join(em, self.club), communities.PENDING)
        self.as_user(self.binh)
        self.assertContains(self.client.get(reverse('social:community', args=[self.club.pk])), 'Yêu cầu tham gia')
        self.action('approve', 'em')
        self.assertEqual(communities.state(self.club, em), communities.MEMBER)
        self.action('remove', 'dung')
        self.assertEqual(communities.state(self.club, self.dung), communities.NONE)
        for target in (self.chi, self.an):                          # quản trị viên khác và chủ: không được
            with self.assertRaises(SocialError):
                communities.remove(self.binh, self.club, target)
        with self.assertRaises(SocialError):
            communities.set_role(self.binh, self.club, em, True)    # chỉ chủ chọn quản trị viên
        with self.assertRaises(SocialError):
            communities.update(self.binh, self.club, 'Tên mới', '', False)
        self.assertEqual(self.action('promote', 'em').status_code, 302)
        self.assertEqual(communities.state(self.club, em), communities.MEMBER)

    def test_member_cannot_approve_remove_or_promote(self):
        self.as_user(self.binh)
        for name in ('remove', 'promote', 'approve'):
            self.action(name, 'chi')
        self.assertEqual(communities.state(self.club, self.chi), communities.MEMBER)

    def test_demote_and_roles_of_outsiders(self):
        self.action('promote', 'binh')
        self.action('demote', 'binh')
        self.assertEqual(communities.state(self.club, self.binh), communities.MEMBER)
        outsider = User.objects.create_user('ngoai', password='password123')
        with self.assertRaises(SocialError):
            communities.set_role(self.an, self.club, outsider, True)
        with self.assertRaises(SocialError):
            communities.set_role(self.an, self.club, self.an, True)

    def test_when_the_owner_leaves_a_moderator_takes_over(self):
        communities.set_role(self.an, self.club, self.chi, True)    # Bình vào trước nhưng Chi là quản trị viên
        communities.leave(self.an, self.club)
        self.club.refresh_from_db()
        self.assertEqual(self.club.owner, self.chi)
        self.assertEqual(communities.state(self.club, self.chi), communities.OWNER)
        self.assertEqual(CommunityMember.objects.get(community=self.club, user=self.chi).role, 'member')

    def test_member_list_shows_roles_and_buttons(self):
        communities.set_role(self.an, self.club, self.binh, True)
        page = self.client.get(reverse('social:community', args=[self.club.pk]))
        self.assertContains(page, 'Quản trị viên')
        self.assertContains(page, 'Thôi làm quản trị viên')
        self.assertContains(page, 'Chọn làm quản trị viên')
        self.assertEqual([(m.username, m.member_role) for m in communities.members(self.club)],
                         [('an', 'member'), ('binh', 'mod'), ('chi', 'member'), ('dung', 'member')])


# ─── Đăng lỗi không làm mất chữ đã gõ ───

class DraftTests(Upgrade):
    def test_feed_keeps_the_text_when_the_image_is_rejected(self):
        r = self.client.post(reverse('social:feed'), {
            'body': 'Bài viết rất dài tôi đã gõ', 'visibility': 'public',
            'image': SimpleUploadedFile('a.txt', b'khong phai anh')})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Bài viết rất dài tôi đã gõ</textarea>')
        self.assertContains(r, 'Bài viết chỉ đính kèm được ảnh')
        self.assertContains(r, 'hãy chọn lại ảnh')
        self.assertContains(r, '<option value="public" selected>')
        self.assertFalse(Post.objects.exists())

    def test_feed_keeps_the_chosen_community(self):
        club = communities.create(self.an, 'Nhóm học')
        r = self.client.post(reverse('social:feed'), {'body': 'x' * (posts.MAX_POST_LENGTH + 1),
                                                      'community': str(club.pk)})
        self.assertContains(r, f'<option value="{club.pk}" selected>')
        self.assertContains(r, 'dài quá')
        self.assertFalse(Post.objects.exists())

    def test_community_page_keeps_the_text(self):
        club = communities.create(self.an, 'Nhóm học')
        with mock.patch.object(posts, 'MAX_POSTS_PER_HOUR', 0):
            r = self.client.post(reverse('social:community', args=[club.pk]), {'body': 'Đừng mất chữ này'})
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'Đừng mất chữ này</textarea>')

    def test_success_still_redirects(self):
        self.assertRedirects(self.client.post(reverse('social:feed'), {'body': 'ổn'}), reverse('social:feed'))


# ─── Thông báo không dẫn tới bài đã hết quyền xem ───

class PruneTests(Upgrade):
    def test_unfriending_drops_alerts_about_friends_only_posts(self):
        Follow.objects.create(user=self.binh, target=self.an)
        private = self.post(self.an, 'Chỉ bạn bè @binh', 'friends')
        public = self.post(self.an, 'Công khai', 'public')
        mine = self.post(self.binh, 'Bài của Bình', 'friends')
        posts.react(self.an, mine, 'like')
        self.assertEqual(Notification.objects.filter(recipient=self.binh, post=private).count(), 2)
        services.unfriend(self.binh, self.an)
        self.assertFalse(Notification.objects.filter(recipient=self.binh, post=private).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.binh, post=public).exists())
        # Thông báo về bài của chính mình thì vẫn còn (mình luôn xem được bài mình)
        self.assertTrue(Notification.objects.filter(recipient=self.binh, post=mine).exists())
        self.as_user(self.binh)
        for item in alerts.recent(self.binh, 50):
            self.assertEqual(self.client.get(item['url']).status_code, 200)

    def test_leaving_or_being_removed_from_a_private_community(self):
        club = communities.create(self.an, 'Kín', is_private=True)
        for person in (self.binh, self.chi):
            communities.join(person, club)
            communities.approve(self.an, club, person)
        item = posts.create_post(self.an, 'Bài kín @binh @chi', '', community=club)
        self.assertEqual(Notification.objects.filter(post=item).count(), 2)
        communities.remove(self.an, club, self.binh)
        self.assertFalse(Notification.objects.filter(recipient=self.binh).exists())
        communities.leave(self.chi, club)
        self.assertFalse(Notification.objects.filter(recipient=self.chi).exists())

    def test_closing_a_public_community_drops_outsiders_alerts(self):
        club = communities.create(self.an, 'Nhóm mở')
        communities.join(self.binh, club)
        item = posts.create_post(self.an, 'Xin chào @binh @chi', '', community=club)
        self.assertEqual(Notification.objects.filter(post=item).count(), 2)   # Chi đọc được vì cộng đồng công khai
        communities.update(self.an, club, club.name, '', True)
        self.assertEqual(list(Notification.objects.values_list('recipient__username', flat=True)), ['binh'])

    def test_prune_with_nothing_to_do(self):
        self.assertEqual(alerts.prune(self.an), 0)


# ─── Bấm đúp không làm lỗi máy chủ ───

class DoubleClickTests(Upgrade):
    def test_reaction_race_ends_with_the_chosen_reaction(self):
        item = self.post(self.binh, 'x', 'public')
        Reaction.objects.create(post=item, user=self.an, kind='like')
        # Yêu cầu thứ hai không thấy dòng của yêu cầu thứ nhất lúc kiểm tra, rồi vấp ràng buộc unique khi ghi
        real_filter = Reaction.objects.filter
        calls = {'n': 0}

        def filter_once(*args, **kwargs):
            calls['n'] += 1
            return real_filter(pk=0) if calls['n'] == 1 else real_filter(*args, **kwargs)

        with mock.patch.object(Reaction.objects, 'update_or_create', side_effect=IntegrityError), \
                mock.patch.object(Reaction.objects, 'filter', side_effect=filter_once), \
                mock.patch('social.posts.alerts.send'):
            self.assertEqual(posts.react(self.an, item, 'love'), 'love')
        self.assertEqual(Reaction.objects.get().kind, 'love')

    def test_save_race_reports_saved(self):
        item = self.post(self.binh, 'x', 'public')
        with mock.patch.object(SavedPost.objects, 'get_or_create', side_effect=IntegrityError):
            self.assertTrue(posts.toggle_save(self.an, item))
        self.assertEqual(self.act(item, 'save').status_code, 200)


# ─── Sửa bài viết và bình luận ───

class EditTests(Upgrade):
    def test_author_edits_text_and_tags_follow(self):
        item = self.post(self.an, 'Bài cũ #sách', 'public')
        r = self.act(item, 'edit', body=' Bài mới #phim ')
        self.assertContains(r, 'Bài mới')
        self.assertContains(r, 'đã chỉnh sửa')
        item.refresh_from_db()
        self.assertEqual(item.body, 'Bài mới #phim')
        self.assertIsNotNone(item.edited_at)
        self.assertEqual(list(item.tags.values_list('tag', flat=True)), ['phim'])

    def test_unchanged_text_is_not_marked_edited(self):
        item = self.post(self.an, 'Giữ nguyên', 'public')
        posts.edit_post(self.an, item, 'Giữ nguyên')
        item.refresh_from_db()
        self.assertIsNone(item.edited_at)

    def test_only_the_author_edits(self):
        item = self.post(self.an, 'Của An', 'public')
        self.as_user(self.binh)
        r = self.act(item, 'edit', body='Bình sửa')
        self.assertEqual(r.status_code, 400)
        self.assertNotContains(self.client.get(reverse('social:feed')), 'data-edit-toggle')
        item.refresh_from_db()
        self.assertEqual(item.body, 'Của An')

    def test_a_community_moderator_cannot_edit_someone_elses_post(self):
        club = communities.create(self.an, 'Nhóm')
        communities.join(self.binh, club)
        item = posts.create_post(self.binh, 'Bài của Bình', '', community=club)
        with self.assertRaises(SocialError):
            posts.edit_post(self.an, item, 'Chủ cộng đồng sửa')

    def test_cannot_become_empty_or_too_long(self):
        item = self.post(self.an, 'Có chữ', 'public')
        self.assertEqual(self.act(item, 'edit', body='   ').status_code, 400)
        self.assertEqual(self.act(item, 'edit', body='x' * (posts.MAX_POST_LENGTH + 1)).status_code, 400)
        item.refresh_from_db()
        self.assertEqual(item.body, 'Có chữ')

    def test_removing_images_deletes_the_files_but_not_the_last_content(self):
        item = posts.create_post(self.an, '', 'public', uploads=[png(), png()])
        first, second = item.images.all()
        storage, name = first.image.storage, first.image.name
        posts.edit_post(self.an, item, '', [str(first.pk), 'abc'])
        self.assertFalse(storage.exists(name))
        self.assertEqual(list(item.images.all()), [second])
        with self.assertRaises(SocialError):                        # không chữ, gỡ nốt ảnh cuối: bài rỗng
            posts.edit_post(self.an, item, '', [second.pk])
        posts.edit_post(self.an, item, 'Giờ có chữ', [second.pk])
        self.assertFalse(item.images.exists())

    def test_cannot_remove_images_of_another_post(self):
        mine = posts.create_post(self.an, 'của tôi', 'public')
        other = posts.create_post(self.binh, 'của Bình', 'public', upload=png())
        posts.edit_post(self.an, mine, 'vẫn của tôi', [other.images.get().pk])
        self.assertEqual(other.images.count(), 1)

    def test_a_share_may_have_an_empty_caption(self):
        original = self.post(self.binh, 'gốc', 'public')
        share = posts.share_post(self.an, original, 'lời dẫn', 'public')
        posts.edit_post(self.an, share, '')
        share.refresh_from_db()
        self.assertEqual(share.body, '')

    def test_edit_form_is_in_the_card_of_the_author_only(self):
        item = posts.create_post(self.an, 'Bài có ảnh', 'public', upload=png())
        page = self.client.get(reverse('social:post', args=[item.pk]))
        self.assertContains(page, 'class="js-post-form post-edit" hidden')
        self.assertContains(page, f'name="remove_image" value="{item.images.get().pk}"')
        self.assertNotContains(self.as_user(self.binh).get(reverse('social:post', args=[item.pk])), 'post-edit')

    def test_comment_edit(self):
        item = self.post(self.binh, 'bài', 'public')
        comment = posts.add_comment(self.an, item, 'sai chính tã')
        url = reverse('social:comment_edit', args=[comment.pk])
        r = self.client.post(url, {'body': 'sai chính tả'}, **XHR)
        self.assertContains(r, 'sai chính tả')
        self.assertContains(r, 'đã sửa')
        self.assertEqual(self.client.post(url, {'body': '  '}, **XHR).status_code, 400)
        self.assertRedirects(self.client.post(url, {'body': 'không JS'}), reverse('social:post', args=[item.pk]))
        self.as_user(self.binh)     # chủ bài xoá được bình luận nhưng không sửa được lời người khác
        self.assertEqual(self.client.post(url, {'body': 'Bình sửa'}, **XHR).status_code, 404)
        comment.refresh_from_db()
        self.assertEqual(comment.body, 'không JS')
        self.assertIsNotNone(comment.edited_at)

    def test_comment_edit_needs_the_post_to_be_visible(self):
        item = self.post(self.binh, 'bài', 'friends')
        comment = posts.add_comment(self.an, item, 'lúc còn là bạn')
        services.unfriend(self.an, self.binh)
        r = self.client.post(reverse('social:comment_edit', args=[comment.pk]), {'body': 'sửa'}, **XHR)
        self.assertEqual(r.status_code, 404)


# ─── Nhiều ảnh trong một bài ───

class PostImageTests(Upgrade):
    def test_several_images_keep_their_order(self):
        r = self.client.post(reverse('social:feed'), {'body': 'Album', 'visibility': 'public',
                                                      'image': [png((60, 40)), png((40, 60)), png((50, 50))]})
        self.assertRedirects(r, reverse('social:feed'))
        item = Post.objects.get()
        self.assertEqual([i.position for i in item.images.all()], [0, 1, 2])
        page = self.client.get(reverse('social:feed'))
        self.assertContains(page, 'post-images count-3')
        for index in range(3):
            got = self.client.get(reverse('social:post_image_at', args=[item.pk, index]))
            self.assertEqual((got.status_code, got['Content-Type']), (200, 'image/jpeg'))
        self.assertEqual(self.client.get(reverse('social:post_image', args=[item.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('social:post_image_at', args=[item.pk, 3])).status_code, 404)

    def test_too_many_images_or_one_bad_file_saves_nothing(self):
        with self.assertRaises(SocialError):
            posts.create_post(self.an, 'x', 'public', uploads=[png() for _ in range(posts.MAX_POST_IMAGES + 1)])
        with self.assertRaises(SocialError):
            posts.create_post(self.an, 'x', 'public', uploads=[png(), SimpleUploadedFile('a.txt', b'abc')])
        self.assertFalse(Post.objects.exists() or PostImage.objects.exists())

    def test_images_follow_the_posts_audience(self):
        item = posts.create_post(self.binh, 'chỉ bạn bè', 'friends', uploads=[png(), png()])
        url = reverse('social:post_image_at', args=[item.pk, 1])
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.as_user(self.dung).get(url).status_code, 404)

    def test_deleting_the_post_deletes_every_file(self):
        item = posts.create_post(self.an, 'x', 'public', uploads=[png(), png()])
        files = [(i.image.storage, i.image.name) for i in item.images.all()]
        posts.delete_post(self.an, item)
        self.assertEqual([storage.exists(name) for storage, name in files], [False, False])

    def test_shared_post_shows_the_originals_images_and_chat_card_uses_the_first(self):
        original = posts.create_post(self.binh, 'gốc có ảnh', 'public', uploads=[png(), png()])
        posts.share_post(self.an, original, 'xem nè', 'public')
        self.assertContains(self.client.get(reverse('social:feed')), 'post-images count-2', count=2)
        message = posts.send_in_message(self.an, original, 'u:binh')
        card = services.serialize(message, self.an)['post']
        self.assertEqual(card['image'], reverse('social:post_image', args=[original.pk]))

    def test_feed_queries_do_not_grow_with_images(self):
        for i in range(3):
            posts.create_post(self.binh, f'bài {i}', 'public', uploads=[png(), png()])
        with self.assertNumQueries(12):
            rows, _ = posts.feed(self.an)
            self.assertEqual([len(p.image_list) for p in rows], [2, 2, 2])
