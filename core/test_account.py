"""Quên mật khẩu qua email và tự xoá tài khoản."""
import re
from io import BytesIO

from django.contrib.auth import get_user_model
from django.core import mail
from django.core.cache import cache
from django.core.files.base import ContentFile
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse

from core.account import delete_account
from core.models import UserProfile, XPEvent

User = get_user_model()
REAL_CACHE = {'default': {'BACKEND': 'django.core.cache.backends.locmem.LocMemCache', 'LOCATION': 'account-tests'}}


def png():
    from PIL import Image

    out = BytesIO()
    Image.new('RGB', (40, 40), 'red').save(out, 'PNG')
    return out.getvalue()


class PasswordResetTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='mai', email='mai@example.com', password='mat-khau-cu-123',
                                             first_name='Mai')
        self.url = reverse('password_reset')

    def reset_link(self):
        match = re.search(r'https?://[^\s]+/accounts/reset/[^\s]+', mail.outbox[-1].body)
        self.assertIsNotNone(match, mail.outbox[-1].body)
        return match.group(0)

    def test_login_page_links_to_reset(self):
        self.assertContains(self.client.get(reverse('login')), self.url)
        with override_settings(PASSWORD_RESET_ENABLED=False):
            self.assertNotContains(self.client.get(reverse('login')), self.url)

    def test_disabled_without_email_setup(self):
        with override_settings(PASSWORD_RESET_ENABLED=False):
            self.assertEqual(self.client.get(self.url).status_code, 404)
            self.assertEqual(self.client.post(self.url, {'email': 'mai@example.com'}).status_code, 404)
            self.assertEqual(self.client.get(reverse('password_reset_done')).status_code, 404)
        self.assertEqual(mail.outbox, [])

    def test_pages_use_the_site_layout(self):
        response = self.client.get(self.url)
        self.assertTemplateUsed(response, 'base.html')
        self.assertContains(response, 'Quên mật khẩu')
        self.assertContains(self.client.get(reverse('password_reset_done')), 'Kiểm tra hộp thư')

    def test_full_flow(self):
        response = self.client.post(self.url, {'email': 'MAI@example.com'})
        self.assertRedirects(response, reverse('password_reset_done'))
        self.assertEqual(len(mail.outbox), 1)
        message = mail.outbox[0]
        self.assertEqual(message.to, ['mai@example.com'])
        self.assertEqual(message.subject, 'Đặt lại mật khẩu Life OS')
        self.assertIn('Tên đăng nhập của bạn: mai', message.body)

        # Link trong email → Django chuyển sang đường dẫn giấu token → form đặt mật khẩu
        response = self.client.get(self.reset_link(), follow=True)
        self.assertContains(response, 'Đặt mật khẩu mới')
        self.assertTrue(response.context['validlink'])
        form_url = response.redirect_chain[-1][0]

        response = self.client.post(form_url, {'new_password1': '123', 'new_password2': '123'})
        self.assertEqual(response.status_code, 200)             # mật khẩu yếu: ở lại form
        self.assertTrue(response.context['form'].errors)

        response = self.client.post(form_url, {'new_password1': 'mat-khau-moi-456', 'new_password2': 'mat-khau-moi-456'})
        self.assertRedirects(response, reverse('password_reset_complete'))
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('mat-khau-moi-456'))
        self.assertNotIn('_auth_user_id', self.client.session)  # không tự đăng nhập

        # Link chỉ dùng một lần
        self.client.cookies.clear()
        response = self.client.get(self.reset_link(), follow=True)
        self.assertFalse(response.context['validlink'])
        self.assertContains(response, 'đã hết hạn hoặc đã được dùng')

    def test_unknown_email_looks_the_same_and_sends_nothing(self):
        response = self.client.post(self.url, {'email': 'khong-co@example.com'})
        self.assertRedirects(response, reverse('password_reset_done'))
        self.assertEqual(mail.outbox, [])

    def test_bad_link(self):
        response = self.client.get(reverse('password_reset_confirm', args=['abc', 'bad-token']))
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.context['validlink'])
        self.assertContains(response, 'Gửi link mới')

    def test_password_change_url_goes_to_settings(self):
        self.client.force_login(self.user)
        response = self.client.get('/accounts/password_change/')
        self.assertEqual(response.status_code, 302)
        self.assertEqual(response['Location'], '/me/settings/#password')

    @override_settings(CACHES=REAL_CACHE)
    def test_same_email_gets_at_most_three_mails_an_hour(self):
        cache.clear()
        self.addCleanup(cache.clear)
        for _ in range(4):
            response = self.client.post(self.url, {'email': 'mai@example.com'}, REMOTE_ADDR='10.0.0.1')
            self.assertRedirects(response, reverse('password_reset_done'))   # lần thứ 4 vẫn trông như cũ
        self.assertEqual(len(mail.outbox), 3)

    @override_settings(CACHES=REAL_CACHE)
    def test_one_address_cannot_spray_requests(self):
        cache.clear()
        self.addCleanup(cache.clear)
        for i in range(5):
            self.client.post(self.url, {'email': f'ai-do-{i}@example.com'}, REMOTE_ADDR='10.0.0.2')
        response = self.client.post(self.url, {'email': 'mai@example.com'}, REMOTE_ADDR='10.0.0.2')
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'nhiều lần quá')
        self.assertEqual(mail.outbox, [])
        # Người ở địa chỉ khác không bị ảnh hưởng
        self.client.post(self.url, {'email': 'mai@example.com'}, REMOTE_ADDR='10.0.0.3')
        self.assertEqual(len(mail.outbox), 1)


class DeleteAccountTest(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='an', email='an@example.com', password='password123')
        self.other = User.objects.create_user(username='binh', password='password123')
        self.client.login(username='an', password='password123')
        self.url = reverse('core:account_delete')

    def test_requires_login(self):
        self.client.logout()
        self.assertEqual(self.client.get(self.url).status_code, 302)
        self.assertTrue(User.objects.filter(username='an').exists())

    def test_settings_links_to_confirm_page(self):
        self.assertContains(self.client.get(reverse('core:settings')), self.url)
        response = self.client.get(self.url)
        self.assertContains(response, 'không hoàn tác được')
        self.assertContains(response, reverse('core:export'))

    def test_get_never_deletes(self):
        self.client.get(self.url)
        self.assertTrue(User.objects.filter(username='an').exists())

    def test_wrong_password_or_username_keeps_the_account(self):
        for data in ({'username': 'an', 'password': 'sai'}, {'username': 'binh', 'password': 'password123'},
                     {'username': '', 'password': ''}):
            response = self.client.post(self.url, data)
            self.assertEqual(response.status_code, 200)
            self.assertTrue(response.context['form'].errors)
        self.assertTrue(User.objects.filter(username='an').exists())

    def test_confirmed_delete_removes_everything_and_logs_out(self):
        from finance.models import Wallet
        from productivity.models import Goal, Task

        Wallet.objects.create(user=self.user, name='Ví')
        Task.objects.create(goal=Goal.objects.create(user=self.user, title='G'), title='T')
        self.user.profile.award_xp_once('test:1', 10, 'thử')
        theirs = Goal.objects.create(user=self.other, title='Của Bình')

        response = self.client.post(self.url, {'username': 'an', 'password': 'password123'}, follow=True)
        self.assertRedirects(response, reverse('login'))
        self.assertContains(response, 'đã được xoá')
        self.assertFalse(User.objects.filter(username='an').exists())
        self.assertFalse(Wallet.objects.exists())
        self.assertFalse(Task.objects.exists())
        self.assertFalse(XPEvent.objects.exists())
        self.assertEqual(UserProfile.objects.count(), 1)
        self.assertTrue(Goal.objects.filter(pk=theirs.pk).exists())          # dữ liệu người khác còn nguyên
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(self.client.get(reverse('core:dashboard')).status_code, 302)

    def test_superuser_cannot_delete_here(self):
        admin = User.objects.create_superuser(username='boss', password='password123')
        self.client.force_login(admin)
        self.assertContains(self.client.get(self.url), 'tài khoản quản trị')
        self.client.post(self.url, {'username': 'boss', 'password': 'password123'})
        self.assertTrue(User.objects.filter(username='boss').exists())

    @override_settings(CACHES=REAL_CACHE)
    def test_guessing_the_password_is_limited(self):
        cache.clear()
        self.addCleanup(cache.clear)
        for _ in range(5):
            self.client.post(self.url, {'username': 'an', 'password': 'sai'})
        response = self.client.post(self.url, {'username': 'an', 'password': 'password123'})
        self.assertContains(response, 'quá nhiều lần')
        self.assertTrue(User.objects.filter(username='an').exists())

    def test_uploaded_files_are_removed(self):
        from library.models import MediaItem

        profile = self.user.profile
        profile.avatar.save('a.jpg', ContentFile(png()), save=True)
        item = MediaItem.objects.create(user=self.user, title='Sách')
        item.cover.save('c.png', ContentFile(png()), save=True)
        avatar, cover = (profile.avatar.storage, profile.avatar.name), (item.cover.storage, item.cover.name)
        self.addCleanup(lambda: [s.delete(n) for s, n in (avatar, cover)])
        self.assertTrue(avatar[0].exists(avatar[1]) and cover[0].exists(cover[1]))

        delete_account(self.user)
        self.assertFalse(avatar[0].exists(avatar[1]))
        self.assertFalse(cover[0].exists(cover[1]))

    def test_owned_community_and_group_pass_to_someone_else(self):
        from social import communities, services
        from social.models import Community, Conversation, Friendship, Message, Post
        from social import posts

        chi = User.objects.create_user(username='chi', password='password123')
        for friend in (self.other, chi):
            Friendship.objects.create(requester=self.user, addressee=friend, status=Friendship.Status.ACCEPTED)
        shared = communities.create(self.user, 'Cộng đồng chung')
        communities.join(self.other, shared)
        alone = communities.create(self.user, 'Chỉ mình tôi')
        group = services.create_group(self.user, 'Nhóm học', [self.other.pk, chi.pk])
        services.send_message(self.user, self.other, 'chào Bình')
        posts.create_post(self.user, 'bài của An', 'public')
        mine = posts.create_post(self.other, 'bài của Bình', 'public')

        delete_account(self.user)

        shared.refresh_from_db()
        self.assertEqual(shared.owner, self.other)
        self.assertFalse(Community.objects.filter(pk=alone.pk).exists())
        group.refresh_from_db()
        self.assertIn(group.owner, (self.other, chi))
        self.assertEqual(group.members.count(), 2)
        self.assertFalse(Conversation.objects.filter(is_group=False).exists())
        self.assertFalse(Message.objects.filter(body='chào Bình').exists())
        self.assertEqual(list(Post.objects.all()), [mine])
        self.assertFalse(Friendship.objects.exists())

    def test_chat_attachment_is_removed_with_the_account(self):
        from social import services
        from social.models import Friendship, Message

        Friendship.objects.create(requester=self.user, addressee=self.other, status=Friendship.Status.ACCEPTED)
        services.send_message(self.user, self.other, '', upload=SimpleUploadedFile('a.png', png(), 'image/png'))
        attachment = Message.objects.exclude(attachment='').get().attachment
        storage, name = attachment.storage, attachment.name
        self.addCleanup(storage.delete, name)
        self.assertTrue(storage.exists(name))
        delete_account(self.user)
        self.assertFalse(storage.exists(name))
