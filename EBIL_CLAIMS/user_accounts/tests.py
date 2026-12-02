import json
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.core.cache import cache
from django.test import TestCase, override_settings
from django.urls import reverse

from .models import MoreUserDetails, Otp

GOOD_PASSWORD = 'Blue-Kettle-Orbit-42'


def make_user(username='AB1', role='Sub-Admin', pf='1', password='Old-Passw0rd-xyz', must_change=False,
              email=None):
    user = User.objects.create_user(username=username, password=password, first_name='Alice',
                                    last_name='Brown', email=email or f'{username.lower()}@example.com')
    MoreUserDetails.objects.create(details=user, role=role, pf=pf, must_change_password=must_change)
    return user


class BaseTest(TestCase):
    def setUp(self):
        cache.clear()


class FirstTimePasswordTests(BaseTest):
    def test_requires_temporary_password(self):  # C3
        user = make_user(must_change=True)
        self.client.force_login(user)
        response = self.client.post(reverse('first_time_password_change'), {
            'old_password': 'wrong', 'new_password': GOOD_PASSWORD, 'confirm_password': GOOD_PASSWORD})
        self.assertRedirects(response, reverse('first_time_password_change'))
        user.refresh_from_db()
        self.assertTrue(user.check_password('Old-Passw0rd-xyz'))

    def test_missing_password_does_not_lock_out(self):  # C3
        user = make_user(must_change=True)
        self.client.force_login(user)
        self.client.post(reverse('first_time_password_change'), {'old_password': 'Old-Passw0rd-xyz'})
        user.refresh_from_db()
        self.assertTrue(user.has_usable_password())
        self.assertTrue(user.check_password('Old-Passw0rd-xyz'))

    def test_weak_password_rejected(self):  # H1
        user = make_user(must_change=True)
        self.client.force_login(user)
        self.client.post(reverse('first_time_password_change'), {
            'old_password': 'Old-Passw0rd-xyz', 'new_password': '1', 'confirm_password': '1'})
        user.refresh_from_db()
        self.assertTrue(user.check_password('Old-Passw0rd-xyz'))

    def test_success_clears_flag(self):
        user = make_user(must_change=True)
        self.client.force_login(user)
        response = self.client.post(reverse('first_time_password_change'), {
            'old_password': 'Old-Passw0rd-xyz', 'new_password': GOOD_PASSWORD, 'confirm_password': GOOD_PASSWORD})
        self.assertRedirects(response, reverse('password_change_done'))
        user.refresh_from_db()
        self.assertTrue(user.check_password(GOOD_PASSWORD))
        self.assertFalse(user.more_user_details.must_change_password)

    def test_not_first_time_user_redirected(self):
        user = make_user(must_change=False)
        self.client.force_login(user)
        response = self.client.post(reverse('first_time_password_change'), {
            'old_password': 'x', 'new_password': GOOD_PASSWORD, 'confirm_password': GOOD_PASSWORD})
        self.assertRedirects(response, reverse('change_password'))


class ForcedChangeMiddlewareTests(BaseTest):
    def test_cannot_skip_forced_change(self):  # H2
        user = make_user(must_change=True)
        self.client.force_login(user)
        response = self.client.get(reverse('dashboard'))
        self.assertRedirects(response, reverse('first_time_password_change'))
        response = self.client.get(reverse('claim_detail_api', args=[1]))
        self.assertEqual(response.status_code, 403)


class ChangePasswordTests(BaseTest):
    def test_wrong_current_password(self):
        user = make_user()
        self.client.force_login(user)
        response = self.client.post(reverse('change_password'), {
            'old_password': 'bad', 'new_password': GOOD_PASSWORD, 'confirm_password': GOOD_PASSWORD})
        self.assertRedirects(response, reverse('change_password_incorrect'))

    def test_validators_run(self):  # H1
        user = make_user()
        self.client.force_login(user)
        self.client.post(reverse('change_password'), {
            'old_password': 'Old-Passw0rd-xyz', 'new_password': '12345678', 'confirm_password': '12345678'})
        user.refresh_from_db()
        self.assertTrue(user.check_password('Old-Passw0rd-xyz'))


class LoginTests(BaseTest):
    def test_admin_redirected_with_get(self):  # M12
        make_user(role='Admin')
        response = self.client.post(reverse('login_page'), {'user_input': 'ab1@example.com',
                                                            'password': 'Old-Passw0rd-xyz'})
        self.assertRedirects(response, reverse('dashboard'), fetch_redirect_response=False)

    def test_next_is_honoured(self):
        make_user()
        target = reverse('claims_list', args=['motor'])
        url = reverse('login_page') + '?next=' + target
        response = self.client.post(url, {'user_input': 'AB1', 'password': 'Old-Passw0rd-xyz'})
        self.assertRedirects(response, target, fetch_redirect_response=False)

    def test_open_redirect_blocked(self):
        make_user()
        url = reverse('login_page') + '?next=https://evil.example.com/'
        response = self.client.post(url, {'user_input': 'AB1', 'password': 'Old-Passw0rd-xyz'})
        self.assertRedirects(response, reverse('dashboard'), fetch_redirect_response=False)

    def test_remember_me_controls_session_expiry(self):
        make_user()
        self.client.post(reverse('login_page'), {'user_input': 'AB1', 'password': 'Old-Passw0rd-xyz'})
        self.assertTrue(self.client.session.get_expire_at_browser_close())
        self.client.logout()
        self.client.post(reverse('login_page'), {'user_input': 'AB1', 'password': 'Old-Passw0rd-xyz',
                                                 'remember_me': 'on'})
        self.assertFalse(self.client.session.get_expire_at_browser_close())

    def test_idle_message_and_inline_errors(self):
        response = self.client.get(reverse('login_page') + '?reason=idle')
        self.assertContains(response, '30 minutes of inactivity')
        make_user()
        response = self.client.post(reverse('login_page'), {'user_input': 'AB1', 'password': 'wrong'}, follow=True)
        self.assertContains(response, 'Invalid username or password.')
        self.assertContains(response, 'value="AB1"')  # username kept, password never echoed

    def test_lockout_after_failures(self):
        make_user()
        for _ in range(5):
            self.client.post(reverse('login_page'), {'user_input': 'AB1', 'password': 'bad'})
        response = self.client.post(reverse('login_page'), {'user_input': 'AB1', 'password': 'Old-Passw0rd-xyz'})
        self.assertNotIn('_auth_user_id', self.client.session)
        self.assertEqual(response.status_code, 302)

    def test_admin_directory_requires_admin(self):  # H13
        response = self.client.get(reverse('admin_directory_page'))
        self.assertEqual(response.status_code, 302)
        self.client.force_login(make_user())
        response = self.client.get(reverse('admin_directory_page'))
        self.assertEqual(response.status_code, 403)  # signed in but not an admin: the 403 page


@override_settings(EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class OtpTests(BaseTest):
    def send(self, email):
        # Tasks run immediately in tests (TASKS_BACKEND=immediate).
        return self.client.post(reverse('forgot_password_page'), data=json.dumps({'email': email}),
                                content_type='application/json')

    def confirm(self, email, code):
        body = json.dumps({'email': email, 'verification_code': code})
        return self.client.post(reverse('api_confirm_otp'), data=body,
                                content_type='application/json')

    def test_no_enumeration(self):  # H3
        make_user()
        known = self.send('ab1@example.com')
        unknown = self.send('nobody@example.com')
        self.assertEqual(known.status_code, 200)
        self.assertEqual(known.json(), unknown.json())

    def test_full_flow_and_hashing(self):
        user = make_user()
        self.send('ab1@example.com')
        code = mail.outbox[0].body.split('(OTP) is ')[1][:6]
        self.assertNotEqual(Otp.objects.get().otp, code)  # stored hashed
        response = self.confirm('ab1@example.com', code)
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertTrue(user.more_user_details.must_change_password)
        self.assertIsNotNone(user.more_user_details.temporary_password_expires_at)

    def test_expired_code_rejected(self):
        make_user()
        self.send('ab1@example.com')
        code = mail.outbox[0].body.split('(OTP) is ')[1][:6]
        Otp.objects.update(creation_time=Otp.objects.get().creation_time.replace(year=2000))
        self.assertEqual(self.confirm('ab1@example.com', code).status_code, 400)

    def test_no_code_is_400_not_500(self):
        self.assertEqual(self.confirm('nobody@example.com', '123456').status_code, 400)

    def test_mail_failure_keeps_old_password(self):
        user = make_user()
        self.send('ab1@example.com')
        code = mail.outbox[0].body.split('(OTP) is ')[1][:6]
        with mock.patch('user_accounts.tasks.send_mail', side_effect=OSError('smtp down')):
            response = self.confirm('ab1@example.com', code)
        self.assertEqual(response.status_code, 503)
        user.refresh_from_db()
        self.assertTrue(user.check_password('Old-Passw0rd-xyz'))
        self.assertFalse(user.more_user_details.must_change_password)

    def test_task_arguments_hold_no_secrets(self):
        user = make_user()
        with mock.patch('user_accounts.views.tasks') as fake:
            self.send('ab1@example.com')
        fake.send_otp_email.enqueue.assert_called_once_with(user.pk)  # only the user ID, never the code

    def test_send_rate_limited(self):
        make_user()
        for _ in range(3):
            self.send('ab1@example.com')
        self.assertEqual(self.send('ab1@example.com').status_code, 429)


class UserManagementTests(BaseTest):
    def setUp(self):
        super().setUp()
        self.admin = make_user('ADMIN1', 'Admin', 'A1')
        self.client.force_login(self.admin)

    def create(self, **overrides):
        payload = {'first_name': 'Carl', 'last_name': 'Day', 'email': 'carl@example.com', 'password': GOOD_PASSWORD,
                   'more_user_details': {'role': 'Sub-Admin', 'pf': 'P77'}}
        payload.update(overrides)
        return self.client.post(reverse('create_user'), data=json.dumps(payload), content_type='application/json')

    def test_weak_password_rejected(self):  # H1
        response = self.create(password='1')
        self.assertEqual(response.status_code, 400)
        self.assertIn('password', response.json())

    def test_duplicate_email_rejected(self):  # M14
        self.assertEqual(self.create().status_code, 201)
        response = self.create(more_user_details={'role': 'Sub-Admin', 'pf': 'P78'}, email='CARL@example.com')
        self.assertEqual(response.status_code, 400)

    def test_created_user_must_change_password(self):
        self.create()
        self.assertTrue(MoreUserDetails.objects.get(pf='P77').must_change_password)

    def test_username_stable_on_update(self):  # M13
        self.create()
        user = User.objects.get(email='carl@example.com')
        response = self.client.patch(reverse('update_user', args=[user.id]), data=json.dumps({'first_name': 'Zed'}),
                                     content_type='application/json')
        self.assertEqual(response.status_code, 200)
        user.refresh_from_db()
        self.assertEqual(user.username, 'CDP77')

    def test_cannot_delete_self_or_last_admin(self):  # M15
        response = self.client.delete(reverse('delete_user', args=[self.admin.id]))
        self.assertEqual(response.status_code, 400)
        response = self.client.patch(reverse('update_user', args=[self.admin.id]),
                                     data=json.dumps({'more_user_details': {'role': 'Sub-Admin'}}),
                                     content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_delete_user_without_details(self):  # M15
        orphan = User.objects.create_user(username='root', password='x')
        response = self.client.delete(reverse('delete_user', args=[orphan.id]))
        self.assertEqual(response.status_code, 200)

    def test_fetch_users_403_for_non_admin(self):  # M16
        self.client.force_login(make_user('SUB1', 'Sub-Admin', 'S1'))
        self.assertEqual(self.client.get(reverse('fetch_all_users')).status_code, 403)

    def test_initials_without_details(self):  # M16
        self.client.force_login(User.objects.create_user(username='root2', password='x'))
        self.assertEqual(self.client.post(reverse('get_user_name_initials')).status_code, 200)


class PageRenderTests(BaseTest):
    def test_public_pages(self):
        for name in ['login_page', 'forgot_password_page', 'admin_contacts_page']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    @override_settings(REQUIRE_ADMIN_2FA=False)
    def test_admin_pages(self):
        self.client.force_login(make_user('ADM', 'Admin', 'A9'))
        for name in ['user_management_page', 'admin_directory_page', 'change_password', 'password_change_done',
                     'change_password_incorrect']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)

    def test_first_time_page(self):
        self.client.force_login(make_user(must_change=True))
        self.assertEqual(self.client.get(reverse('first_time_password_change')).status_code, 200)

    def test_password_pages_have_meter(self):
        self.client.force_login(make_user())
        response = self.client.get(reverse('change_password'))
        self.assertContains(response, 'data-password-meter')
        self.assertNotContains(response, 'fonts.googleapis.com')

    def test_profile_page(self):
        self.client.force_login(make_user())
        self.assertEqual(self.client.get(reverse('profile')).status_code, 200)
        response = self.client.post(reverse('preferences'), {'theme': 'dark', 'density': 'compact',
                                                              'page_size': '100', 'digest': 'true'})
        self.assertEqual(response.status_code, 302)
        from core.models import UserPreference
        data = UserPreference.objects.get().data
        self.assertEqual((data['theme'], data['density'], data['page_size'], data['digest']),
                         ('dark', 'compact', 100, True))

    @override_settings(DEBUG=False)
    def test_error_pages(self):
        response = self.client.get('/definitely-not-a-page/')
        self.assertEqual(response.status_code, 404)
        self.assertContains(response, '404', status_code=404)
        from django.template.loader import render_to_string
        for name in ['400.html', '403.html', '500.html']:
            self.assertTrue(render_to_string(name))
        self.assertIn('abc123', render_to_string('500.html', {'request_id': 'abc123'}))
        self.assertIn('Custom reason', render_to_string('403.html', {'message': 'Custom reason'}))
        self.assertTrue(response.has_header('X-Request-ID'))


class TwoFactorTests(BaseTest):
    @override_settings(REQUIRE_ADMIN_2FA=True)
    def test_admin_must_set_up_and_verify(self):
        from django_otp.oath import totp
        from django_otp.plugins.otp_totp.models import TOTPDevice
        admin = make_user('ADM', 'Admin', 'A9')
        self.client.post(reverse('login_page'), {'user_input': 'ADM', 'password': 'Old-Passw0rd-xyz'})
        response = self.client.get(reverse('dashboard'))
        self.assertEqual(response.status_code, 302)
        self.assertTrue(response['Location'].startswith(reverse('two_factor_setup')))
        page = self.client.get(reverse('two_factor_setup'))
        self.assertContains(page, 'data:image/svg+xml')
        device = TOTPDevice.objects.get(user=admin)
        bad = self.client.post(reverse('two_factor_setup'), {'token': '000000'})
        self.assertContains(bad, 'not valid')
        device.refresh_from_db()
        device.throttle_reset()  # django-otp delays retries after a wrong code
        token = totp(device.bin_key, device.step, device.t0, device.digits, device.drift)
        done = self.client.post(reverse('two_factor_setup'), {'token': f'{token:06d}'})
        self.assertContains(done, 'Two-factor login is on')
        self.assertEqual(len(done.context['codes']), 10)
        # A new session must verify again.
        self.client.logout()
        self.client.post(reverse('login_page'), {'user_input': 'ADM', 'password': 'Old-Passw0rd-xyz'})
        response = self.client.get(reverse('dashboard'))
        self.assertTrue(response['Location'].startswith(reverse('two_factor_verify')))
        backup = done.context['codes'][0]
        ok = self.client.post(reverse('two_factor_verify'), {'token': backup, 'next': '/Home/'})
        self.assertEqual(ok.status_code, 302)
        self.assertEqual(self.client.get(reverse('profile')).status_code, 200)
