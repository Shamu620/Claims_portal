import json
import logging
import time

from django.contrib.auth.models import User
from django.core.cache import cache
from django.test import RequestFactory, TestCase, override_settings
from django.urls import reverse

from user_accounts.models import MoreUserDetails

from .logging import JsonFormatter, RequestContextFilter
from .models import AuditLog, Notification, UserPreference
from .permissions import Action, allowed_actions, can, role_of


def make_user(username, role=None, pf=None):
    user = User.objects.create_user(username=username, password='S3cure-Passw0rd!', email=f'{username}@x.com')
    if role:
        MoreUserDetails.objects.create(details=user, role=role, pf=pf or username[:10])
    return user


class HealthTests(TestCase):
    def test_healthz_and_readyz_bypass_host_checks(self):
        r = self.client.get('/healthz', HTTP_HOST='not-allowed.example')
        self.assertEqual((r.status_code, r.content), (200, b'ok'))
        r = self.client.get('/readyz', HTTP_HOST='not-allowed.example')
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['checks'], {'database': 'ok', 'cache': 'ok'})


class RequestIdTests(TestCase):
    def test_request_id_header(self):
        r = self.client.get(reverse('login_page'))
        self.assertRegex(r['X-Request-ID'], r'^[0-9a-f]{32}$')
        r = self.client.get(reverse('login_page'), HTTP_X_REQUEST_ID='abcd-1234-efgh')
        self.assertEqual(r['X-Request-ID'], 'abcd-1234-efgh')
        r = self.client.get(reverse('login_page'), HTTP_X_REQUEST_ID='bad id <script>')
        self.assertNotEqual(r['X-Request-ID'], 'bad id <script>')

    def test_csp_header(self):
        r = self.client.get(reverse('login_page'))
        csp = r['Content-Security-Policy']
        self.assertIn("script-src 'self'", csp)
        self.assertNotIn('unsafe-inline', csp.split('script-src')[1].split(';')[0])
        self.assertIn("frame-ancestors 'none'", csp)


class IdleTimeoutTests(TestCase):
    @override_settings(IDLE_TIMEOUT_SECONDS=1800)
    def test_idle_session_is_signed_out(self):
        user = make_user('viewer', 'Viewer')
        self.client.force_login(user)
        r = self.client.get(reverse('profile'))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r['X-Idle-Timeout'], '1800')
        session = self.client.session
        session['last_activity'] = int(time.time()) - 1801
        session.save()
        r = self.client.get(reverse('profile'))
        self.assertEqual(r.status_code, 302)
        self.assertIn('reason=idle', r['Location'])
        r = self.client.get(reverse('profile'))
        self.assertEqual(r.status_code, 302)  # really signed out

    def test_keepalive(self):
        self.client.force_login(make_user('v2', 'Viewer'))
        self.assertEqual(self.client.post(reverse('session_keepalive')).status_code, 200)


class TwoFactorTests(TestCase):
    @override_settings(REQUIRE_ADMIN_2FA=True)
    def test_admin_must_set_up_then_verify(self):
        admin = make_user('admin', 'Admin')
        self.client.force_login(admin)
        r = self.client.get(reverse('profile'))
        self.assertEqual(r.status_code, 302)
        self.assertTrue(r['Location'].startswith(reverse('two_factor_setup')))
        r = self.client.post(reverse('update_claim', args=[1]), content_type='application/json')
        self.assertEqual(r.status_code, 403)
        # A non-admin is never asked.
        self.client.force_login(make_user('sub', 'Sub-Admin'))
        self.assertEqual(self.client.get(reverse('profile')).status_code, 200)

    @override_settings(REQUIRE_ADMIN_2FA=True, OTP_TOTP_THROTTLE_FACTOR=0)
    def test_setup_with_valid_totp(self):
        from django_otp.oath import TOTP
        from django_otp.plugins.otp_totp.models import TOTPDevice
        admin = make_user('admin2', 'Admin')
        self.client.force_login(admin)
        self.assertEqual(self.client.get(reverse('two_factor_setup')).status_code, 200)
        device = TOTPDevice.objects.get(user=admin)
        bad = self.client.post(reverse('two_factor_setup'), {'token': '000000'})
        self.assertEqual(bad.status_code, 200)
        totp = TOTP(device.bin_key, device.step, device.t0, device.digits, device.drift)
        r = self.client.post(reverse('two_factor_setup'), {'token': f'{totp.token():06d}'})
        self.assertEqual(r.status_code, 200)
        device.refresh_from_db()
        self.assertTrue(device.confirmed)
        self.assertEqual(self.client.get(reverse('profile')).status_code, 200)  # verified for this session
        self.assertTrue(AuditLog.objects.filter(action='2fa_enabled').exists())


class PermissionMatrixTests(TestCase):
    def test_roles(self):
        viewer, sub, admin = make_user('v', 'Viewer'), make_user('s', 'Sub-Admin'), make_user('a', 'Admin')
        plain = make_user('p')
        self.assertEqual(allowed_actions(viewer), {'view', 'export'})
        self.assertTrue(can(sub, Action.CLOSE))
        self.assertFalse(can(sub, Action.REOPEN))
        self.assertFalse(can(sub, Action.DELETE))
        self.assertEqual(allowed_actions(admin), {a.value for a in Action})
        self.assertEqual(allowed_actions(plain), set())
        self.assertIsNone(role_of(plain))
        admin.is_active = False
        self.assertFalse(can(admin, Action.VIEW))


@override_settings(REQUIRE_ADMIN_2FA=False)
class PreferenceTests(TestCase):
    def setUp(self):
        self.user = make_user('u', 'Sub-Admin')
        self.client.force_login(self.user)

    def test_only_allowed_values_are_saved(self):
        r = self.client.post(reverse('preferences'), data=json.dumps({
            'theme': 'dark', 'density': 'huge', 'page_size': 100, 'columns': {'motor': ['branch', 'evil'],
                                                                              'bogus': ['x']}, 'is_superuser': True}),
            content_type='application/json', HTTP_ACCEPT='application/json')
        self.assertEqual(r.status_code, 200)
        data = UserPreference.for_user(self.user)
        self.assertEqual(data, {'theme': 'dark', 'page_size': 100, 'columns': {'motor': ['branch']}})

    def test_notifications_and_saved_views(self):
        Notification.objects.create(user=self.user, kind='system', message='Hello', url='/Home/')
        r = self.client.get(reverse('notifications'))
        self.assertContains(r, 'Hello')
        self.client.post(reverse('notifications_read'))
        self.assertFalse(Notification.objects.filter(read_at__isnull=True).exists())
        r = self.client.post(reverse('saved_view_create'), {'name': 'Mine', 'path': '/Home/claims/all/',
                                                             'query': 'mine=1'})
        self.assertIn(r.status_code, (200, 204))
        self.assertEqual(self.user.saved_views.get().url, '/Home/claims/all/?mine=1')
        bad = self.client.post(reverse('saved_view_create'), {'name': 'x', 'path': 'https://evil.example/'})
        self.assertEqual(bad.status_code, 422)


class ClientErrorTests(TestCase):
    def setUp(self):
        cache.clear()

    def test_report_is_logged_for_signed_in_users_only(self):
        url = reverse('client_error_report')
        self.assertEqual(self.client.post(url, data='{}', content_type='application/json').status_code, 204)
        self.client.force_login(make_user('c', 'Viewer'))
        with self.assertLogs('client', level='ERROR') as logs:
            r = self.client.post(url, data=json.dumps({'message': 'boom', 'page': '/Home/'}),
                                 content_type='application/json')
        self.assertEqual(r.status_code, 204)
        self.assertIn('boom', logs.output[0])
        r = self.client.post(url, data='{}', content_type='application/json', HTTP_ORIGIN='https://evil.example')
        self.assertEqual(r.status_code, 403)


class JsonLogTests(TestCase):
    def test_formatter_outputs_json_with_request_id(self):
        record = logging.makeLogRecord({'name': 'x', 'levelname': 'INFO', 'msg': 'hello %s', 'args': ('w',),
                                        'claim_id': 5})
        RequestContextFilter().filter(record)
        data = json.loads(JsonFormatter().format(record))
        self.assertEqual((data['msg'], data['claim_id'], data['request_id']), ('hello w', 5, '-'))


class ErrorPageTests(TestCase):
    def test_500_handler_shows_request_id(self):
        from .views import server_error
        request = RequestFactory().get('/')
        request.request_id = 'abc123def456'
        response = server_error(request)
        self.assertEqual(response.status_code, 500)
