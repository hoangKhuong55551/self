"""Kết bạn, nhắn tin và hồ sơ công khai: ai thấy gì, ai nhắn được cho ai."""
import json
import shutil
import tempfile
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from finance.models import Wallet
from productivity.models import Goal, Task
from social import services
from social.models import Conversation, Friendship, Message
from social.services import SocialError

User = get_user_model()


class Base(TestCase):
    def setUp(self):
        self.an = User.objects.create_user('an', password='password123', first_name='Nguyễn', last_name='An')
        self.binh = User.objects.create_user('binh', password='password123', first_name='Trần', last_name='Bình')
        self.chi = User.objects.create_user('chi', password='password123')
        self.client.force_login(self.an)

    def befriend(self, a, b):
        services.send_request(a, b)
        services.accept_request(b, a)

    def act(self, username, action, **extra):
        return self.client.post(reverse('social:friend_action', args=[username, action]), extra)

    def hide(self, user):
        user.profile.is_discoverable = False
        user.profile.save(update_fields=['is_discoverable'])


class FriendshipTests(Base):
    def test_request_then_accept(self):
        self.act('binh', 'add')
        self.assertEqual(services.relation(self.an, self.binh), services.OUTGOING)
        self.assertEqual(services.relation(self.binh, self.an), services.INCOMING)
        self.assertEqual(services.counts(self.binh), {'requests': 1, 'unread': 0, 'alerts': 0, 'challenges': 0})

        self.client.force_login(self.binh)
        self.act('an', 'accept')
        self.assertTrue(services.are_friends(self.an, self.binh))
        self.assertEqual(list(services.friends_of(self.an)), [self.binh])
        self.assertEqual(list(services.friends_of(self.binh)), [self.an])
        self.assertEqual(services.counts(self.binh)['requests'], 0)

    def test_requesting_someone_who_already_asked_makes_friends(self):
        services.send_request(self.binh, self.an)
        self.act('binh', 'add')
        self.assertTrue(services.are_friends(self.an, self.binh))
        self.assertEqual(Friendship.objects.count(), 1)

    def test_duplicate_self_and_repeat_requests_are_rejected(self):
        services.send_request(self.an, self.binh)
        with self.assertRaises(SocialError):
            services.send_request(self.an, self.binh)
        with self.assertRaises(SocialError):
            services.send_request(self.an, self.an)
        services.accept_request(self.binh, self.an)
        with self.assertRaises(SocialError):
            services.send_request(self.binh, self.an)
        self.assertEqual(Friendship.objects.count(), 1)

    def test_only_the_addressee_can_accept(self):
        services.send_request(self.an, self.binh)
        self.act('binh', 'accept')  # An tự chấp nhận lời mời của chính mình
        self.assertFalse(services.are_friends(self.an, self.binh))
        self.client.force_login(self.chi)
        self.act('an', 'accept')
        self.act('binh', 'accept')
        self.assertEqual(Friendship.objects.filter(status='accepted').count(), 0)

    def test_decline_cancel_and_unfriend(self):
        services.send_request(self.binh, self.an)
        self.act('binh', 'decline')
        self.assertEqual(services.relation(self.an, self.binh), services.NONE)

        self.act('binh', 'add')
        self.act('binh', 'cancel')
        self.assertEqual(Friendship.objects.count(), 0)

        self.befriend(self.an, self.binh)
        self.befriend(self.binh, self.chi)
        self.act('binh', 'remove')
        self.assertFalse(services.are_friends(self.an, self.binh))
        self.assertTrue(services.are_friends(self.binh, self.chi))  # không đụng tới tình bạn của người khác

    def test_actions_need_post_and_a_known_action(self):
        url = reverse('social:friend_action', args=['binh', 'add'])
        self.assertEqual(self.client.get(url).status_code, 405)
        self.assertEqual(self.act('binh', 'explode').status_code, 404)
        self.assertEqual(self.act('nobody', 'add').status_code, 404)
        self.assertEqual(Friendship.objects.count(), 0)

    def test_next_must_stay_on_this_site(self):
        r = self.act('binh', 'add', next='https://evil.example/')
        self.assertRedirects(r, reverse('social:hub'))
        r = self.act('binh', 'cancel', next=reverse('social:profile', args=['binh']))
        self.assertRedirects(r, reverse('social:profile', args=['binh']))


class DiscoveryTests(Base):
    def test_search_by_username_and_name(self):
        r = self.client.get(reverse('social:hub'), {'q': 'bình'})
        self.assertEqual([p.username for p, _ in r.context['results']], ['binh'])
        r = self.client.get(reverse('social:hub'), {'q': '@ch'})
        self.assertEqual([(p.username, rel) for p, rel in r.context['results']], [('chi', services.NONE)])
        self.assertEqual(services.search_people(self.an, 'an'), [])  # không tự tìm ra mình
        self.assertEqual(services.search_people(self.an, 'b'), [])   # quá ngắn

    def test_search_shows_the_relation(self):
        self.befriend(self.an, self.binh)
        services.send_request(self.chi, self.an)
        User.objects.filter(pk=self.chi.pk).update(first_name='Trần')
        found = dict((p.username, rel) for p, rel in services.search_people(self.an, 'Trần'))
        self.assertEqual(found, {'binh': services.FRIENDS, 'chi': services.INCOMING})

    def test_hidden_and_inactive_people_are_not_found(self):
        self.hide(self.binh)
        self.chi.is_active = False
        self.chi.save()
        self.assertEqual(services.search_people(self.an, 'binh'), [])
        self.assertEqual(services.search_people(self.an, 'chi'), [])
        self.assertEqual(self.client.get(reverse('social:profile', args=['binh'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('social:profile', args=['chi'])).status_code, 404)
        self.act('binh', 'add')
        self.assertEqual(Friendship.objects.count(), 0)

    def test_hidden_person_can_still_reach_out_and_keep_friends(self):
        self.hide(self.an)
        self.act('binh', 'add')
        # Bình thấy được người đã mời mình dù người đó ẩn khỏi tìm kiếm
        self.client.force_login(self.binh)
        self.assertEqual(self.client.get(reverse('social:profile', args=['an'])).status_code, 200)
        self.act('an', 'accept')
        self.assertTrue(services.are_friends(self.an, self.binh))

    def test_search_never_leaks_email(self):
        self.binh.email = 'binh-secret@example.com'
        self.binh.save()
        r = self.client.get(reverse('social:hub'), {'q': 'binh'})
        self.assertNotContains(r, 'binh-secret@example.com')
        self.assertEqual(services.search_people(self.an, 'binh-secret'), [])


class ProfileTests(Base):
    def setUp(self):
        super().setUp()
        goal = Goal.objects.create(user=self.binh, title='Mục tiêu kín của Bình')
        Task.objects.create(goal=goal, title='Task kín của Bình', status='done')
        Wallet.objects.create(user=self.binh, name='Ví kín của Bình', balance=987654321)
        self.binh.email = 'binh-secret@example.com'
        self.binh.save()
        self.url = reverse('social:profile', args=['binh']) + '?tab=about'

    def test_stranger_sees_only_the_card(self):
        r = self.client.get(self.url)
        self.assertContains(r, 'Trần Bình')
        self.assertContains(r, 'Hoạt động đang được giữ riêng')
        self.assertFalse(r.context['is_open'])
        self.assertNotIn('stats', r.context)
        self.assertNotContains(r, 'heatmap-grid')

    def test_friend_sees_activity_but_never_private_data(self):
        self.befriend(self.an, self.binh)
        r = self.client.get(self.url)
        self.assertTrue(r.context['is_open'])
        self.assertContains(r, 'heatmap-grid')
        self.assertEqual(r.context['stats'][0]['value'], 1)  # 1 task đã xong: chỉ là con số
        for secret in ('Task kín', 'Mục tiêu kín', 'Ví kín', '987654321', '987.654.321', 'binh-secret@example.com'):
            self.assertNotContains(r, secret)

    def test_viewing_a_profile_does_not_change_it(self):
        self.befriend(self.an, self.binh)
        before = (self.binh.profile.xp, self.binh.achievements.count(), self.binh.xp_events.count())
        self.client.get(self.url)
        self.binh.profile.refresh_from_db()
        self.assertEqual((self.binh.profile.xp, self.binh.achievements.count(), self.binh.xp_events.count()), before)

    def test_own_public_profile(self):
        r = self.client.get(reverse('social:profile', args=['an']) + '?tab=about')
        self.assertEqual(r.context['relation'], services.SELF)
        self.assertContains(r, 'Bạn đang thấy mọi mục của mình')
        self.assertNotContains(r, 'Kết bạn</button>')

    def test_login_required_everywhere(self):
        self.client.logout()
        for name, args in (('hub', []), ('inbox', []), ('counts', []), ('profile', ['binh']),
                           ('thread', ['binh']), ('thread_messages', ['binh'])):
            r = self.client.get(reverse(f'social:{name}', args=args))
            self.assertEqual(r.status_code, 302, name)
            self.assertIn('/accounts/login/', r['Location'])


class MessagingTests(Base):
    def setUp(self):
        super().setUp()
        self.befriend(self.an, self.binh)
        self.send_url = reverse('social:thread_send', args=['binh'])
        self.poll_url = reverse('social:thread_messages', args=['binh'])

    def send(self, body, url=None, **headers):
        return self.client.post(url or self.send_url, {'body': body},
                                headers={'X-Requested-With': 'XMLHttpRequest', **headers})

    def test_send_and_receive(self):
        r = self.send('  Chào Bình!\r\nKhoẻ không?  ')
        data = r.json()
        self.assertTrue(data['ok'])
        self.assertEqual(data['message']['body'], 'Chào Bình!\nKhoẻ không?')
        self.assertTrue(data['message']['mine'])
        self.assertEqual(Conversation.objects.count(), 1)
        self.assertEqual(services.counts(self.binh)['unread'], 1)
        self.assertEqual(services.counts(self.an)['unread'], 0)

        self.client.force_login(self.binh)
        inbox = self.client.get(reverse('social:inbox'))
        self.assertEqual([(c.partner.username, c.unread, c.last_is_mine) for c in inbox.context['conversations']],
                         [('an', 1, False)])
        r = self.client.get(reverse('social:thread_messages', args=['an']), {'after': 0})
        self.assertEqual([(m['body'], m['mine']) for m in r.json()['messages']], [('Chào Bình!\nKhoẻ không?', False)])
        self.assertEqual(services.counts(self.binh)['unread'], 0)  # mở ra là đã đọc

        self.client.force_login(self.an)
        out = self.client.get(self.poll_url, {'after': data['message']['id']}).json()
        self.assertTrue(float(out.pop('stamp')) > 0)   # mốc để lần hỏi sau nhận các tin đã đổi
        self.assertEqual(out, {'messages': [], 'changed': [], 'seen': data['message']['id'], 'has_older': False,
                               'can_send': True, 'call': None, 'typing': [],
                               # Bình vừa mở cuộc trò chuyện nên An (bạn bè) thấy Bình đang hoạt động
                               'presence': {'online': True, 'label': 'Đang hoạt động'}})

    def test_message_body_is_escaped(self):
        self.send('<script>alert(1)</script>')
        r = self.client.get(reverse('social:thread', args=['binh']))
        self.assertContains(r, '&lt;script&gt;alert(1)&lt;/script&gt;')
        self.assertNotContains(r, '<script>alert(1)</script>')
        # Dữ liệu JSON nhúng trong trang cũng không được đóng thẻ script sớm
        self.assertNotIn('</script>alert', r.content.decode())

    def test_empty_and_too_long_are_rejected(self):
        self.assertEqual(self.send('   ').status_code, 400)
        self.assertEqual(self.send('x' * (services.MAX_MESSAGE_LENGTH + 1)).status_code, 400)
        self.assertEqual(self.send('x' * services.MAX_MESSAGE_LENGTH).status_code, 200)
        self.assertEqual(Message.objects.count(), 1)

    def test_strangers_cannot_message_or_read(self):
        chi_send = reverse('social:thread_send', args=['chi'])
        self.assertEqual(self.send('hi', chi_send).status_code, 404)
        self.assertEqual(self.client.get(reverse('social:thread', args=['chi'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('social:thread', args=['an'])).status_code, 404)  # tự nhắn cho mình
        services.send_request(self.an, self.chi)  # mới gửi lời mời thì chưa nhắn được
        self.assertEqual(self.send('hi', chi_send).status_code, 404)
        self.assertEqual(Message.objects.count(), 0)

    def test_third_person_cannot_read_a_conversation(self):
        self.send('Chuyện riêng của An và Bình')
        self.befriend(self.chi, self.an)
        self.befriend(self.chi, self.binh)
        self.client.force_login(self.chi)
        for username in ('an', 'binh'):
            r = self.client.get(reverse('social:thread', args=[username]))
            self.assertNotContains(r, 'Chuyện riêng')
            r = self.client.get(reverse('social:thread_messages', args=[username]), {'after': 0})
            self.assertEqual(r.json()['messages'], [])
        self.assertNotContains(self.client.get(reverse('social:inbox')), 'Chuyện riêng')
        self.assertEqual(services.counts(self.chi)['unread'], 0)
        # Chi mở trang không làm tin của Bình thành "đã đọc"
        self.assertEqual(Message.objects.filter(read_at__isnull=True).count(), 1)

    def test_after_unfriending_history_stays_but_sending_stops(self):
        self.send('Tin cũ')
        services.unfriend(self.binh, self.an)
        r = self.client.get(reverse('social:thread', args=['binh']))
        self.assertContains(r, 'Tin cũ')
        self.assertContains(r, 'không còn là bạn bè')
        self.assertFalse(r.context['can_send'])
        r = self.send('Tin mới')
        self.assertEqual(r.status_code, 400)
        self.assertFalse(self.client.get(self.poll_url).json()['can_send'])
        self.assertEqual(Message.objects.count(), 1)

    def test_rate_limit(self):
        conversation = services.get_conversation(self.an, self.binh, create=True)
        Message.objects.bulk_create([Message(conversation=conversation, sender=self.an, body=str(i))
                                     for i in range(services.MAX_MESSAGES_PER_MINUTE)])
        self.assertEqual(self.send('thêm một tin').status_code, 400)
        self.client.force_login(self.binh)  # giới hạn tính riêng từng người gửi
        self.assertEqual(self.send('trả lời', reverse('social:thread_send', args=['an'])).status_code, 200)

    def test_older_pages(self):
        conversation = services.get_conversation(self.an, self.binh, create=True)
        total = services.PAGE_SIZE + 5
        Message.objects.bulk_create(
            [Message(conversation=conversation, sender=self.binh, body=f'tin {i}') for i in range(total)])
        Conversation.objects.update(last_message_at='2026-01-01T00:00:00Z')
        r = self.client.get(reverse('social:thread', args=['binh']))
        chat = r.context['chat']
        self.assertTrue(chat['has_older'])
        self.assertEqual(len(chat['messages']), services.PAGE_SIZE)
        self.assertEqual(chat['messages'][-1]['body'], f'tin {total - 1}')
        older = self.client.get(self.poll_url, {'before': chat['messages'][0]['id']}).json()
        self.assertEqual([m['body'] for m in older['messages']], [f'tin {i}' for i in range(5)])
        self.assertFalse(older['has_older'])

    def test_form_post_without_javascript(self):
        r = self.client.post(self.send_url, {'body': 'Không có JS'})
        self.assertRedirects(r, reverse('social:thread', args=['binh']))
        self.assertContains(self.client.get(r['Location']), 'Không có JS')

    def test_send_needs_post_and_messages_needs_get(self):
        self.assertEqual(self.client.get(self.send_url).status_code, 405)
        self.assertEqual(self.client.post(self.poll_url).status_code, 405)

    def test_counts_endpoint(self):
        services.send_request(self.chi, self.an)
        services.send_message(self.binh, self.an, 'Alo')
        self.assertEqual(json.loads(self.client.get(reverse('social:counts')).content), {'requests': 1, 'unread': 1, 'alerts': 0, 'challenges': 0, 'call': None})


def png(size=(2400, 1200), mode='RGB'):
    from PIL import Image

    out = BytesIO()
    Image.new(mode, size, '#3366cc' if mode == 'RGB' else (0, 0, 0, 0)).save(out, 'PNG')
    return SimpleUploadedFile('ảnh chụp.png', out.getvalue(), content_type='image/png')


class AttachmentTests(Base):
    def setUp(self):
        super().setUp()
        self.tmp = tempfile.mkdtemp()
        self.override = override_settings(PRIVATE_MEDIA_ROOT=self.tmp)
        self.override.enable()
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        self.addCleanup(self.override.disable)
        self.befriend(self.an, self.binh)
        self.send_url = reverse('social:thread_send', args=['binh'])

    def send(self, upload=None, body=''):
        data = {'body': body}
        if upload:
            data['file'] = upload
        return self.client.post(self.send_url, data, headers={'X-Requested-With': 'XMLHttpRequest'})

    def body_of(self, response):
        return b''.join(response.streaming_content)

    def test_image_is_resized_and_reencoded(self):
        from PIL import Image

        r = self.send(png(), body='Xem nè')
        att = r.json()['message']['attachment']
        self.assertEqual((att['image'], att['name']), (True, 'ảnh chụp.jpg'))
        message = Message.objects.get()
        self.assertEqual((message.body, message.attachment_kind), ('Xem nè', 'image'))
        self.assertTrue(message.attachment.name.endswith('.jpg'))

        served = self.client.get(att['url'])
        self.assertEqual(served['Content-Type'], 'image/jpeg')
        self.assertEqual(served['X-Content-Type-Options'], 'nosniff')
        image = Image.open(BytesIO(self.body_of(served)))
        self.assertEqual((image.format, image.size), ('JPEG', (1600, 800)))

    def test_transparent_image_gets_white_background(self):
        from PIL import Image

        r = self.send(png((40, 40), 'RGBA'))
        image = Image.open(BytesIO(self.body_of(self.client.get(r.json()['message']['attachment']['url']))))
        self.assertGreater(min(image.getpixel((20, 20))), 240)

    def test_file_only_message_downloads_as_attachment(self):
        page = SimpleUploadedFile('../../evil<b>.html', b'<script>alert(1)</script>', content_type='text/html')
        r = self.send(page)
        att = r.json()['message']['attachment']
        self.assertEqual((att['image'], att['name'], att['size']), (False, 'evil<b>.html', '25 B'))
        message = Message.objects.get()
        self.assertEqual(message.body, '')
        self.assertRegex(message.attachment.name, r'^chat/\d+/[0-9a-f]{32}\.bin$')  # tên trên đĩa không theo tên gốc

        served = self.client.get(att['url'])
        self.assertEqual(served['Content-Type'], 'application/octet-stream')  # không bao giờ chạy như một trang HTML
        self.assertTrue(served['Content-Disposition'].startswith('attachment'))
        self.assertEqual(self.body_of(served), b'<script>alert(1)</script>')

        thread = self.client.get(reverse('social:thread', args=['binh']))
        self.assertContains(thread, 'evil&lt;b&gt;.html')
        self.assertNotContains(thread, 'evil<b>')
        inbox = self.client.get(reverse('social:inbox'))
        self.assertEqual(inbox.context['conversations'][0].preview, '📎 evil<b>.html')

    def test_size_limits(self):
        too_big = SimpleUploadedFile('a.zip', b'x' * (services.MAX_FILE_BYTES + 1))
        self.assertEqual(self.send(too_big).status_code, 400)
        self.assertEqual(self.send(SimpleUploadedFile('empty.txt', b'')).status_code, 400)
        self.assertEqual(self.send(SimpleUploadedFile('ok.zip', b'x' * 1024)).status_code, 200)
        self.assertEqual(Message.objects.count(), 1)

    def test_only_the_two_participants_can_download(self):
        url = self.send(png((20, 20))).json()['message']['attachment']['url']
        self.befriend(self.chi, self.an)
        self.befriend(self.chi, self.binh)
        self.client.force_login(self.binh)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.client.force_login(self.chi)
        self.assertEqual(self.client.get(url).status_code, 404)
        self.client.logout()
        self.assertEqual(self.client.get(url).status_code, 302)

    def test_strangers_cannot_upload(self):
        r = self.client.post(reverse('social:thread_send', args=['chi']), {'file': png((20, 20))})
        self.assertEqual(r.status_code, 404)
        self.assertEqual(Message.objects.count(), 0)

    def test_deleting_the_message_or_account_removes_the_file(self):
        self.send(png((20, 20)))
        self.send(SimpleUploadedFile('a.txt', b'abc'))
        first, second = Message.objects.order_by('id')
        storage = first.attachment.storage
        names = [first.attachment.name, second.attachment.name]
        first.delete()
        self.assertEqual([storage.exists(n) for n in names], [False, True])
        self.an.delete()
        self.assertFalse(storage.exists(names[1]))

    def test_text_message_has_no_attachment(self):
        self.assertIsNone(self.send(body='chỉ có chữ').json()['message']['attachment'])
        self.assertEqual(self.client.get(reverse('social:attachment', args=[Message.objects.get().pk])).status_code, 404)


class PagesTests(Base):
    def test_pages_render_with_data(self):
        self.befriend(self.an, self.binh)
        services.send_request(self.chi, self.an)
        services.send_message(self.binh, self.an, 'Tin chưa đọc')
        hub = self.client.get(reverse('social:hub'))
        self.assertContains(hub, 'Trần Bình')
        self.assertContains(hub, 'Chấp nhận')
        self.assertContains(hub, 'data-social-count="requests">1<')
        self.assertContains(hub, 'data-social-count="unread">1<')
        inbox = self.client.get(reverse('social:inbox'))
        self.assertContains(inbox, 'Tin chưa đọc')
        self.assertContains(inbox, 'is-unread')

    def test_settings_toggle_hides_me(self):
        self.client.post(reverse('core:settings'), {'form': 'profile', 'bio': 'xin chào'})
        self.an.profile.refresh_from_db()
        self.assertFalse(self.an.profile.is_discoverable)
        self.client.post(reverse('core:settings'), {'form': 'profile', 'bio': '', 'is_discoverable': 'on'})
        self.an.profile.refresh_from_db()
        self.assertTrue(self.an.profile.is_discoverable)
        self.assertContains(self.client.get(reverse('core:settings')), 'Cho phép người khác tìm thấy tôi')
