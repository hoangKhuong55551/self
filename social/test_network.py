"""Hồ sơ mở rộng và quyền riêng tư, tìm kiếm, gợi ý bạn bè, bảng tin và gọi thoại."""
import shutil
import tempfile
from datetime import date, timedelta
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from social import calls, posts, privacy, services
from social.models import Call, Comment, Message, Post, Reaction, SavedPost
from social.services import SocialError

User = get_user_model()
XHR = {'X-Requested-With': 'XMLHttpRequest'}
SDP = 'v=0\r\no=- 1 2 IN IP4 127.0.0.1\r\n'


def png(size=(60, 40)):
    from PIL import Image

    out = BytesIO()
    Image.new('RGB', size, '#3366cc').save(out, 'PNG')
    return SimpleUploadedFile('a.png', out.getvalue(), content_type='image/png')


class Base(TestCase):
    def setUp(self):
        self.an = User.objects.create_user('an', password='password123', first_name='Nguyễn', last_name='An')
        self.binh = User.objects.create_user('binh', password='password123', first_name='Trần', last_name='Bình')
        self.chi = User.objects.create_user('chi', password='password123', first_name='Lê', last_name='Chi')
        self.dung = User.objects.create_user('dung', password='password123')
        self.befriend(self.an, self.binh)
        self.client.force_login(self.an)

    def befriend(self, a, b):
        services.send_request(a, b)
        services.accept_request(b, a)

    def fill(self, user, **fields):
        vis = fields.pop('privacy', None)
        for name, value in fields.items():
            setattr(user.profile, name, value)
        if vis is not None:
            user.profile.privacy = vis
        user.profile.save()

    def as_user(self, user):
        self.client.force_login(user)
        return self.client


class ProfileInfoTests(Base):
    def setUp(self):
        super().setUp()
        self.fill(self.binh, about='Mê Django và cà phê', location='Đà Nẵng', school='ĐH Kiến trúc',
                  interests='Bóng đá, lập trình', birth_date=date(2005, 3, 28),
                  portfolio_url='https://binh.dev', links={'github': 'https://github.com/binh'})
        self.url = reverse('social:profile', args=['binh']) + '?tab=about'

    def test_defaults_per_relation(self):
        friend = privacy.visible_info(self.binh, services.FRIENDS)
        self.assertEqual(set(friend), {'about', 'location', 'school', 'interests', 'links'})  # ngày sinh mặc định kín
        stranger = privacy.visible_info(self.binh, services.NONE)
        self.assertEqual(set(stranger), {'about', 'school', 'interests', 'links'})  # nơi sống: bạn bè
        me = privacy.visible_info(self.binh, services.SELF)
        self.assertEqual(me['birth_date'], date(2005, 3, 28))
        self.assertEqual([link['label'] for link in me['links']], ['Portfolio', 'GitHub'])

    def test_page_respects_each_setting(self):
        self.fill(self.binh, privacy={'about': 'me', 'location': 'public', 'birthday': 'friends',
                                      'school': 'friends', 'interests': 'me', 'links': 'friends'})
        friend = self.client.get(self.url)
        for shown in ('Đà Nẵng', 'ĐH Kiến trúc', '28/03/2005', 'https://github.com/binh', 'https://binh.dev'):
            self.assertContains(friend, shown)
        for hidden in ('Mê Django', 'Bóng đá'):
            self.assertNotContains(friend, hidden)

        stranger = self.as_user(self.chi).get(self.url)
        self.assertContains(stranger, 'Đà Nẵng')
        for hidden in ('Mê Django', 'Bóng đá', 'ĐH Kiến trúc', '28/03/2005', 'github.com/binh', 'binh.dev'):
            self.assertNotContains(stranger, hidden)

        own = self.as_user(self.binh).get(self.url)
        for shown in ('Mê Django', 'Bóng đá', '28/03/2005'):
            self.assertContains(own, shown)

    def test_activity_follows_its_own_setting(self):
        self.assertTrue(self.client.get(self.url).context['is_open'])
        self.assertFalse(self.as_user(self.chi).get(self.url).context['is_open'])
        self.fill(self.binh, privacy={'activity': 'public'})
        self.assertContains(self.client.get(self.url), 'heatmap-grid')
        self.fill(self.binh, privacy={'activity': 'me'})
        r = self.as_user(self.an).get(self.url)
        self.assertNotContains(r, 'heatmap-grid')
        self.assertNotIn('stats', r.context)

    def test_edit_form_saves_fields_links_and_privacy(self):
        data = {'about': ' Xin chào\r\nmọi người ', 'location': 'Huế', 'school': 'ĐH Huế',
                'interests': 'đọc sách; Chạy bộ, đọc sách', 'birth_date': '2004-01-02',
                'portfolio_url': 'an.dev', 'link_github': 'github.com/an', 'link_facebook': ''}
        data.update({f'vis_{s}': 'friends' for s in privacy.SECTIONS})
        data['vis_birthday'] = 'public'
        r = self.client.post(reverse('social:edit_profile'), data)
        self.assertRedirects(r, reverse('social:profile', args=['an']) + '?tab=about')
        p = self.an.profile
        p.refresh_from_db()
        self.assertEqual((p.about, p.location, p.interests, p.birth_date),
                         ('Xin chào\nmọi người', 'Huế', 'đọc sách, Chạy bộ', date(2004, 1, 2)))
        self.assertEqual((p.portfolio_url, p.links), ('https://an.dev', {'github': 'https://github.com/an'}))
        self.assertEqual((p.privacy['birthday'], p.privacy['saved']), ('public', 'friends'))

    def test_edit_form_rejects_bad_links_and_dates(self):
        base = {f'vis_{s}': 'public' for s in privacy.SECTIONS}
        cases = [
            {'link_facebook': 'https://evil.example/facebook.com'},   # icon Facebook phải dẫn tới Facebook
            {'link_github': 'https://github.com.evil.example/x'},
            {'link_website': 'javascript:alert(1)'},
            {'portfolio_url': 'javascript:alert(1)'},
            {'birth_date': (timezone.localdate() + timedelta(days=1)).isoformat()},
            {'vis_about': 'everyone'},
        ]
        for extra in cases:
            with self.subTest(extra=extra):
                r = self.client.post(reverse('social:edit_profile'), {**base, **extra})
                self.assertEqual(r.status_code, 200)
                self.assertTrue(r.context['form'].errors)
        self.an.profile.refresh_from_db()
        self.assertEqual((self.an.profile.links or {}, self.an.profile.portfolio_url), ({}, ''))

    def test_profile_text_is_escaped(self):
        self.fill(self.binh, about='<script>alert(1)</script>', interests='<b>x</b>')
        r = self.client.get(self.url)
        self.assertNotContains(r, '<script>alert(1)</script>')
        self.assertNotContains(r, '<b>x</b>')
        self.assertContains(r, '&lt;script&gt;')

    def test_age(self):
        self.assertEqual(services.age_of(date(2005, 3, 28), date(2026, 3, 27)), 20)
        self.assertEqual(services.age_of(date(2005, 3, 28), date(2026, 3, 28)), 21)


class SearchAndSuggestionTests(Base):
    def names(self, query, viewer=None):
        return [p.username for p, _ in services.search_people(viewer or self.an, query)]

    def test_search_by_profile_fields(self):
        self.fill(self.chi, location='Hội An', school='ĐH Duy Tân', interests='Guitar, nấu ăn',
                  privacy={'location': 'public'})
        self.assertEqual(self.names('Hội An'), ['chi'])
        self.assertEqual(self.names('Duy Tân'), ['chi'])
        self.assertEqual(self.names('Guitar'), ['chi'])
        person, _ = services.search_people(self.an, 'Duy Tân')[0]
        self.assertEqual(person.match_note, 'Học tại: ĐH Duy Tân')

    def test_search_does_not_reveal_hidden_fields(self):
        self.fill(self.chi, location='Hội An', school='ĐH Duy Tân', birth_date=date(2005, 1, 1),
                  privacy={'school': 'me'})
        self.assertEqual(self.names('Hội An'), [])    # nơi sống mặc định: bạn bè, An là người lạ
        self.assertEqual(self.names('Duy Tân'), [])   # trường: chỉ mình tôi
        self.befriend(self.an, self.chi)
        self.assertEqual(self.names('Hội An'), ['chi'])
        self.assertEqual(self.names('Duy Tân'), [])
        self.assertEqual(self.names('chi'), ['chi'])  # tên thì luôn tìm được

    def test_suggestions_rank_mutual_friends_school_and_interests(self):
        self.fill(self.an, school='ĐH Kiến trúc', location='Đà Nẵng', interests='bóng đá, đọc sách')
        self.befriend(self.binh, self.chi)                                 # Chi: 1 bạn chung
        self.fill(self.dung, school='ĐH Kiến trúc', interests='Bóng đá')   # Dũng: cùng trường + 1 sở thích
        found = services.suggestions(self.an)
        self.assertEqual([p.username for p in found], ['chi', 'dung'])
        self.assertEqual(found[0].reason, '1 bạn chung')
        self.assertEqual(found[1].reason, 'Cùng trường · Cùng thích Bóng đá')

    def test_suggestions_skip_friends_pending_hidden_and_private_fields(self):
        self.fill(self.an, school='ĐH Kiến trúc', location='Đà Nẵng')
        self.fill(self.binh, school='ĐH Kiến trúc')                              # đã là bạn
        self.fill(self.chi, school='ĐH Kiến trúc')
        services.send_request(self.chi, self.an)                                 # đang chờ
        self.fill(self.dung, school='ĐH Kiến trúc', location='Đà Nẵng', privacy={'school': 'friends'})
        self.assertEqual(services.suggestions(self.an), [])  # trường của Dũng kín, nơi sống mặc định kín với người lạ
        self.fill(self.dung, privacy={'school': 'public'})
        self.assertEqual([p.username for p in services.suggestions(self.an)], ['dung'])
        self.dung.profile.is_discoverable = False
        self.dung.profile.save()
        self.assertEqual(services.suggestions(self.an), [])

    def test_hub_shows_suggestions(self):
        self.befriend(self.binh, self.chi)
        r = self.client.get(reverse('social:hub'))
        self.assertContains(r, 'Gợi ý kết bạn')
        self.assertContains(r, '1 bạn chung')


class PostTests(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.override = override_settings(PRIVATE_MEDIA_ROOT=self.tmp)
        self.override.enable()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(self.override.disable)

    def post(self, author, body, visibility='friends'):
        return posts.create_post(author, body, visibility)

    def act(self, post, action, **data):
        return self.client.post(reverse('social:post_action', args=[post.pk, action]), data, headers=XHR)

    def feed_bodies(self, user, tab=posts.HOME):
        return [p.body for p in posts.feed(user, tab=tab)[0]]

    def explore_bodies(self, user):
        return self.feed_bodies(user, posts.EXPLORE)

    def test_create_from_the_feed_page(self):
        r = self.client.post(reverse('social:feed'), {'body': ' Bài đầu tiên ', 'visibility': 'public', 'image': png()})
        self.assertRedirects(r, reverse('social:feed'))
        post = Post.objects.get()
        self.assertEqual((post.body, post.visibility, post.author), ('Bài đầu tiên', 'public', self.an))
        self.assertTrue(post.images.get().image.name.endswith('.jpg'))
        page = self.client.get(reverse('social:feed'))
        self.assertContains(page, 'Bài đầu tiên')
        self.assertEqual(self.client.get(reverse('social:post_image', args=[post.pk]))['Content-Type'], 'image/jpeg')

    def test_empty_bad_visibility_and_non_image(self):
        self.client.post(reverse('social:feed'), {'body': '   '})
        self.client.post(reverse('social:feed'), {'body': '', 'image': SimpleUploadedFile('a.txt', b'abc')})
        self.assertEqual(Post.objects.count(), 0)
        self.client.post(reverse('social:feed'), {'body': 'x', 'visibility': 'everyone'})
        self.assertEqual(Post.objects.get().visibility, 'friends')  # giá trị lạ: về mức an toàn hơn

    def test_feed_visibility_matrix(self):
        self.post(self.binh, 'B-riêng', 'me')
        self.post(self.binh, 'B-bạn', 'friends')
        self.post(self.binh, 'B-công khai', 'public')
        self.post(self.chi, 'C-bạn', 'friends')
        self.post(self.chi, 'C-công khai', 'public')
        # "Dành cho bạn": bài của mình và của bạn bè. "Khám phá": bài công khai của người chưa kết nối.
        self.assertEqual(self.feed_bodies(self.an), ['B-công khai', 'B-bạn'])
        self.assertEqual(self.explore_bodies(self.an), ['C-công khai'])
        self.assertEqual(self.feed_bodies(self.binh), ['B-công khai', 'B-bạn', 'B-riêng'])
        self.assertEqual(self.explore_bodies(self.binh), ['C-công khai'])
        self.assertEqual(self.feed_bodies(self.dung), [])
        self.assertEqual(self.explore_bodies(self.dung), ['C-công khai', 'B-công khai'])

    def test_hidden_or_inactive_authors_public_posts(self):
        self.post(self.chi, 'C-công khai', 'public')
        self.chi.profile.is_discoverable = False
        self.chi.profile.save()
        self.assertEqual(self.feed_bodies(self.an), [])   # người ẩn khỏi tìm kiếm chỉ hiện với bạn bè
        self.befriend(self.chi, self.an)  # người đang ẩn vẫn tự gửi lời mời được
        self.assertEqual(self.feed_bodies(self.an), ['C-công khai'])
        self.chi.is_active = False
        self.chi.save()
        self.assertEqual(self.feed_bodies(self.an), [])

    def test_every_endpoint_hides_posts_i_cannot_see(self):
        secret = posts.create_post(self.chi, 'Chỉ bạn của Chi', 'friends', upload=png())
        mine_only = self.post(self.binh, 'Nhật ký của Bình', 'me')
        for post in (secret, mine_only):
            self.assertEqual(self.client.get(reverse('social:post', args=[post.pk])).status_code, 404)
            self.assertEqual(self.client.get(reverse('social:post_image', args=[post.pk])).status_code, 404)
            for action, data in (('react', {'kind': 'like'}), ('comment', {'body': 'hi'}), ('save', {}),
                                 ('share', {}), ('visibility', {'visibility': 'public'}), ('delete', {}),
                                 ('comments', {})):
                self.assertEqual(self.act(post, action, **data).status_code, 404, action)
        self.assertEqual((Reaction.objects.count(), Comment.objects.count(), SavedPost.objects.count(),
                          Post.objects.count()), (0, 0, 0, 2))
        self.assertNotContains(self.client.get(reverse('social:profile', args=['chi'])), 'Chỉ bạn của Chi')
        self.assertNotContains(self.client.get(reverse('social:profile', args=['binh'])), 'Nhật ký của Bình')

    def test_reactions_set_change_and_remove(self):
        post = self.post(self.binh, 'Bài của Bình')
        self.assertContains(self.act(post, 'react', kind='love'), 'react-love')
        self.act(post, 'react', kind='angry')
        self.assertEqual(list(Reaction.objects.values_list('user__username', 'kind')), [('an', 'angry')])
        self.as_user(self.binh)
        self.act(post, 'react', kind='haha')
        shown = posts.decorate([post], self.binh)[0]
        self.assertEqual((shown.reaction_total, shown.my_reaction, set(shown.reaction_top)), (2, 'haha', {'😡', '😆'}))
        self.act(post, 'react', kind='haha')  # bấm lại: gỡ
        self.assertEqual(Reaction.objects.count(), 1)
        self.assertEqual(self.act(post, 'react', kind='explode').status_code, 400)
        self.assertEqual([k for k, _, _ in posts.REACTIONS], ['like', 'love', 'care', 'haha', 'sad', 'angry'])

    def test_comments_add_escape_and_delete_rules(self):
        post = self.post(self.binh, 'Bài của Bình')
        r = self.act(post, 'comment', body='<img src=x onerror=alert(1)>')
        self.assertContains(r, '&lt;img src=x')
        self.assertNotContains(r, '<img src=x')
        self.assertEqual(self.act(post, 'comment', body='  ').status_code, 400)
        mine = Comment.objects.get()
        other = posts.add_comment(self.binh, post, 'Cảm ơn An')

        self.as_user(self.chi)  # người ngoài: không thấy bài nên không xoá được
        self.assertEqual(self.client.post(reverse('social:comment_delete', args=[mine.pk])).status_code, 404)
        self.as_user(self.an)   # An không xoá được bình luận của Bình trên bài của Bình
        self.assertEqual(self.client.post(reverse('social:comment_delete', args=[other.pk])).status_code, 404)
        self.assertEqual(self.client.post(reverse('social:comment_delete', args=[mine.pk]), headers=XHR).status_code, 200)
        self.as_user(self.binh)  # chủ bài xoá được mọi bình luận
        posts.add_comment(self.an, post, 'Bình luận nữa')
        self.client.post(reverse('social:comment_delete', args=[Comment.objects.get(author=self.an).pk]))
        self.assertEqual(list(Comment.objects.values_list('body', flat=True)), ['Cảm ơn An'])

    def test_save_and_saved_page(self):
        post = self.post(self.binh, 'Đáng đọc lại')
        self.assertContains(self.act(post, 'save'), 'Đã lưu')
        self.assertContains(self.client.get(reverse('social:saved')), 'Đáng đọc lại')
        self.act(post, 'save')
        self.assertEqual(SavedPost.objects.count(), 0)

    def test_saved_list_privacy_and_no_escalation(self):
        friends_only = self.post(self.binh, 'Bài bạn bè của Bình', 'friends')
        public = self.post(self.binh, 'Bài công khai của Bình', 'public')
        posts.toggle_save(self.an, friends_only)
        posts.toggle_save(self.an, public)
        url = reverse('social:profile', args=['an']) + '?tab=saved'
        self.assertContains(self.client.get(url), 'Bài bạn bè của Bình')            # chính chủ
        viewer = self.as_user(self.chi)
        r = viewer.get(url)                                                       # mặc định: chỉ mình tôi
        self.assertEqual(r.context['tab'], 'posts')
        self.assertNotContains(r, 'Bài công khai của Bình')
        self.fill(self.an, privacy={'saved': 'public'})
        r = viewer.get(url)
        self.assertContains(r, 'Bài công khai của Bình')
        self.assertNotContains(r, 'Bài bạn bè của Bình')  # xem danh sách đã lưu của An không mở thêm quyền
        self.fill(self.an, privacy={'saved': 'friends'})
        self.assertEqual(viewer.get(url).context['tab'], 'posts')

    def test_share_keeps_the_originals_audience(self):
        original = self.post(self.binh, 'Bài bạn bè của Bình', 'friends')
        r = self.client.post(reverse('social:post_action', args=[original.pk, 'share']),
                             {'body': 'Hay nè', 'visibility': 'public'})
        self.assertRedirects(r, reverse('social:feed'))
        share = Post.objects.get(is_share=True)
        self.assertEqual((share.shared, share.author, share.visibility), (original, self.an, 'public'))
        mine = posts.feed(self.an)[0][0]
        self.assertEqual((mine.original, mine.share_target), (original, original))
        # Dũng (người lạ) thấy lượt chia sẻ công khai ở tab Khám phá nhưng không thấy bài gốc
        for_dung = posts.feed(self.dung, tab=posts.EXPLORE)[0][0]
        self.assertEqual((for_dung.body, for_dung.original), ('Hay nè', None))
        page = self.as_user(self.dung).get(reverse('social:feed'), {'tab': 'explore'})
        self.assertContains(page, 'Hay nè')
        self.assertNotContains(page, 'Bài bạn bè của Bình')
        self.assertContains(page, 'bạn không có quyền xem')

    def test_share_rules(self):
        private = self.post(self.an, 'Nhật ký', 'me')
        with self.assertRaises(SocialError):
            posts.share_post(self.an, private, '', 'public')
        original = self.post(self.binh, 'Gốc', 'public')
        first = posts.share_post(self.an, original, '', 'public')
        second = posts.share_post(self.chi, first, '', 'public')   # chia sẻ một lượt chia sẻ: trỏ về bài gốc
        self.assertEqual(second.shared, original)
        self.assertEqual(posts.decorate([original], self.an)[0].share_count, 2)
        original.delete()
        first.refresh_from_db()
        self.assertTrue(first.is_share)
        self.assertIsNone(posts.decorate([first], self.an)[0].original)

    def test_author_changes_visibility_after_posting(self):
        post = self.post(self.an, 'Đổi chế độ', 'public')
        r = self.act(post, 'visibility', visibility='me')
        self.assertContains(r, 'bi-lock-fill')
        post.refresh_from_db()
        self.assertEqual(post.visibility, 'me')
        self.assertEqual(self.feed_bodies(self.binh), [])
        self.assertEqual(self.feed_bodies(self.an), ['Đổi chế độ'])
        self.act(post, 'visibility', visibility='friends')
        self.assertEqual(self.feed_bodies(self.binh), ['Đổi chế độ'])
        self.assertEqual(self.explore_bodies(self.dung), [])
        self.assertEqual(self.act(post, 'visibility', visibility='everyone').status_code, 400)
        r = self.client.post(reverse('social:post_action', args=[post.pk, 'visibility']), {'visibility': 'public'})
        self.assertRedirects(r, reverse('social:post', args=[post.pk]))   # không có JS vẫn đổi được
        self.assertEqual(self.explore_bodies(self.dung), ['Đổi chế độ'])
        self.as_user(self.binh)   # người khác không đổi được bài của An
        self.assertEqual(self.act(post, 'visibility', visibility='me').status_code, 400)
        self.assertNotContains(self.client.get(reverse('social:feed')), 'Ai xem được bài này')
        post.refresh_from_db()
        self.assertEqual(post.visibility, 'public')

    def test_narrowing_visibility_drops_stale_notifications(self):
        from social.models import Notification
        self.befriend(self.an, self.chi)
        post = self.post(self.an, 'Bài công khai', 'public')
        comment = posts.add_comment(self.dung, post, 'Dũng bình luận')
        posts.react_comment(self.an, comment, 'like')              # báo cho Dũng (người lạ)
        posts.react_comment(self.an, posts.add_comment(self.chi, post, 'Chi bình luận'), 'like')  # báo cho Chi (bạn)
        posts.set_visibility(self.an, post, 'friends')
        self.assertFalse(Notification.objects.filter(recipient=self.dung, post=post).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.chi, post=post).exists())
        self.assertTrue(Notification.objects.filter(recipient=self.an, post=post).exists())
        posts.set_visibility(self.an, post, 'me')
        self.assertFalse(Notification.objects.filter(post=post).exclude(recipient=self.an).exists())

    def test_only_the_author_deletes_and_files_go_too(self):
        post = posts.create_post(self.binh, 'Có ảnh', 'public', upload=png())
        image = post.images.get().image
        name, storage = image.name, image.storage
        self.assertEqual(self.act(post, 'delete').status_code, 400)
        self.assertTrue(Post.objects.filter(pk=post.pk).exists())
        self.as_user(self.binh)
        self.client.post(reverse('social:post_action', args=[post.pk, 'delete']))
        self.assertFalse(Post.objects.exists())
        self.assertFalse(storage.exists(name))

    def test_paging_rate_limit_and_get_is_refused(self):
        Post.objects.bulk_create([Post(author=self.an, body=f'bài {i}') for i in range(posts.PAGE_SIZE + 3)])
        first, more = posts.feed(self.an)
        self.assertEqual((len(first), first[0].body), (posts.PAGE_SIZE, f'bài {posts.PAGE_SIZE + 2}'))
        second, end = posts.feed(self.an, before=more)
        self.assertEqual(([p.body for p in second], end), (['bài 2', 'bài 1', 'bài 0'], None))
        self.assertContains(self.client.get(reverse('social:feed')), f'before={more}')
        Post.objects.bulk_create([Post(author=self.an, body='x') for _ in range(posts.MAX_POSTS_PER_HOUR)])
        with self.assertRaises(SocialError):
            self.post(self.an, 'quá nhiều')
        self.assertEqual(self.client.get(reverse('social:post_action', args=[first[0].pk, 'react'])).status_code, 405)

    def test_post_body_is_escaped_and_pages_render(self):
        post = self.post(self.binh, '<script>alert(1)</script> https://example.com', 'public')
        posts.add_comment(self.an, post, 'Bình luận 1')
        for url in (reverse('social:feed'), reverse('social:post', args=[post.pk]),
                    reverse('social:profile', args=['binh'])):
            r = self.client.get(url)
            self.assertNotContains(r, '<script>alert(1)</script>')
            self.assertContains(r, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertContains(self.client.get(reverse('social:post', args=[post.pk])), 'Bình luận 1')

    def test_feed_query_count_does_not_grow_with_posts(self):
        # bạn bè (2), người đang theo dõi, chặn (2), trang bài, ảnh của các bài, 5 truy vấn số liệu
        QUERIES = 12
        for i in range(3):
            self.post(self.binh, f'bài {i}', 'public')
        with self.assertNumQueries(QUERIES):
            posts.feed(self.an)
        for i in range(6):
            p = self.post(self.binh, f'thêm {i}', 'public')
            posts.react(self.an, p, 'like')
            posts.add_comment(self.chi, p, 'hay')
        with self.assertNumQueries(QUERIES):
            posts.feed(self.an)


class CallTests(Base):
    def start(self):
        return self.client.post(reverse('social:call_start', args=['binh']), {'offer': SDP})

    def test_full_call_flow(self):
        call_id = self.start().json()['call']['id']
        self.assertEqual(self.client.get(reverse('social:counts')).json()['call'], None)  # người gọi không tự đổ chuông

        binh = self.as_user(self.binh)
        ringing = binh.get(reverse('social:counts')).json()['call']
        self.assertEqual((ringing['id'], ringing['offer'], ringing['from'], ringing['url']),
                         (call_id, SDP, 'Nguyễn An', reverse('social:thread', args=['an'])))
        self.assertEqual(binh.get(reverse('social:thread_messages', args=['an'])).json()['call']['id'], call_id)
        answered = binh.post(reverse('social:call_action', args=[call_id, 'answer']), {'answer': SDP}).json()
        self.assertEqual(answered['call']['status'], 'active')

        state = self.as_user(self.an).get(reverse('social:call_state', args=[call_id])).json()['call']
        self.assertEqual((state['status'], state['answer'], state['offer']), ('active', SDP, ''))
        Call.objects.update(answered_at=timezone.now() - timedelta(seconds=75))
        self.client.post(reverse('social:call_action', args=[call_id, 'end']))
        self.client.post(reverse('social:call_action', args=[call_id, 'end']))  # bấm hai lần: chỉ ghi một dòng
        self.assertEqual(Call.objects.get().status, 'ended')
        self.assertEqual(list(Message.objects.values_list('body', flat=True)), ['📞 Cuộc gọi thoại · 1 phút 15 giây'])

    def test_decline_cancel_and_timeout(self):
        first = self.start().json()['call']['id']
        self.as_user(self.binh).post(reverse('social:call_action', args=[first, 'end']))
        self.assertEqual(Call.objects.get(pk=first).status, 'declined')

        second = self.as_user(self.an).post(reverse('social:call_start', args=['binh']), {'offer': SDP}).json()['call']['id']
        self.client.post(reverse('social:call_action', args=[second, 'end']))      # người gọi huỷ
        self.assertEqual(Call.objects.get(pk=second).status, 'missed')

        third = self.start().json()['call']['id']
        Call.objects.filter(pk=third).update(created_at=timezone.now() - timedelta(seconds=calls.RING_SECONDS + 5))
        self.assertIsNone(calls.incoming(self.binh))
        self.assertEqual(Call.objects.get(pk=third).status, 'missed')
        late = self.as_user(self.binh).post(reverse('social:call_action', args=[third, 'answer']), {'answer': SDP})
        self.assertEqual(late.status_code, 400)
        self.assertEqual(list(Message.objects.order_by('id').values_list('body', flat=True)),
                         ['📞 Cuộc gọi bị từ chối', '📞 Cuộc gọi nhỡ', '📞 Cuộc gọi nhỡ'])

    def test_who_can_call_and_touch_a_call(self):
        self.assertEqual(self.client.post(reverse('social:call_start', args=['chi']), {'offer': SDP}).status_code, 404)
        self.assertEqual(self.client.post(reverse('social:call_start', args=['binh']), {'offer': 'hello'}).status_code, 400)
        call_id = self.start().json()['call']['id']
        self.assertEqual(self.start().status_code, 400)  # đang có cuộc gọi
        self.assertEqual(self.client.post(reverse('social:call_action', args=[call_id, 'answer']),
                                          {'answer': SDP}).status_code, 400)  # người gọi không tự trả lời được
        outsider = self.as_user(self.chi)
        self.assertEqual(outsider.get(reverse('social:call_state', args=[call_id])).status_code, 404)
        for action in ('answer', 'end'):
            self.assertEqual(outsider.post(reverse('social:call_action', args=[call_id, action]),
                                           {'answer': SDP}).status_code, 404)
        self.assertEqual(Call.objects.get().status, 'ringing')
        self.befriend(self.chi, self.binh)
        busy = outsider.post(reverse('social:call_start', args=['binh']), {'offer': SDP})
        self.assertEqual(busy.status_code, 400)
        self.assertIn('đang bận', busy.json()['error'])

    def test_thread_page_has_the_call_button_only_for_friends(self):
        self.assertContains(self.client.get(reverse('social:thread', args=['binh'])), 'id="callBtn"')
        services.send_message(self.an, self.binh, 'hi')
        services.unfriend(self.an, self.binh)
        self.assertNotContains(self.client.get(reverse('social:thread', args=['binh'])), 'id="callBtn"')
        self.assertEqual(self.start().status_code, 400)
