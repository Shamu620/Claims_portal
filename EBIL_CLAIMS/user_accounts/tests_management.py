import json
from unittest import mock

from django.contrib.auth.models import User
from django.core import mail
from django.test import TestCase, override_settings
from django.urls import reverse

from claim_handling.models import Branch, Handler
from core.models import AuditLog
from user_accounts.models import MoreUserDetails

PASSWORD = 'S3cure-Passw0rd!'


def make_user(username, role='Sub-Admin', pf=None, **extra):
    user = User.objects.create_user(username=username, password=PASSWORD, first_name=username.title(),
                                    last_name='Tester', email=f'{username}@example.com', **extra)
    MoreUserDetails.objects.create(details=user, role=role, pf=pf or username[:10].upper())
    return user


HTMX = {'HTTP_HX_REQUEST': 'true'}


@override_settings(REQUIRE_ADMIN_2FA=False, EMAIL_BACKEND='django.core.mail.backends.locmem.EmailBackend')
class UserManagementTests(TestCase):
    def setUp(self):
        self.admin = make_user('boss', 'Admin', 'PF001')
        self.other_admin = make_user('second', 'Admin', 'PF002')
        self.sub = make_user('worker', 'Sub-Admin', 'PF003')
        self.branch = Branch.objects.create(name='Nairobi')
        self.handler = Handler.objects.create(name='Handler One')
        self.client.force_login(self.admin)

    def test_page_lists_users_with_status_chips(self):
        response = self.client.get(reverse('user_management_page'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'worker')
        self.assertContains(response, 'Never logged in')

    def test_filter_partial(self):
        response = self.client.get(reverse('user_management_page') + '?role=Admin',
                                   HTTP_HX_TARGET='users-region', **HTMX)
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'id="users-region"')
        self.assertNotContains(response, 'worker')

    def test_sub_admin_cannot_open(self):
        self.client.force_login(self.sub)
        self.assertEqual(self.client.get(reverse('user_management_page')).status_code, 403)
        self.assertEqual(self.client.get(reverse('fetch_all_users')).status_code, 403)

    def test_drawer_edit_changes_role_branch_handler_and_audits(self):
        url = reverse('user_drawer', args=[self.sub.pk])
        self.assertEqual(self.client.get(url, **HTMX).status_code, 200)
        response = self.client.post(url, {'first_name': 'Worker', 'last_name': 'Tester', 'email': 'w@example.com',
                                          'role': 'Viewer', 'pf': 'PF003', 'branch': 'Nairobi',
                                          'handler': str(self.handler.pk)}, **HTMX)
        self.assertEqual(response.status_code, 200, response.content[:500])
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.more_user_details.role, 'Viewer')
        self.assertEqual(self.sub.more_user_details.branch, self.branch)
        self.handler.refresh_from_db()
        self.assertEqual(self.handler.user, self.sub)
        self.assertTrue(AuditLog.objects.filter(action='role_changed', target_id=str(self.sub.pk)).exists())
        self.assertIn('toast', response['HX-Trigger'])

    def test_drawer_shows_inline_errors(self):
        response = self.client.post(reverse('user_drawer', args=[self.sub.pk]),
                                    {'first_name': '', 'last_name': 'T', 'email': 'not-an-email', 'role': 'Sub-Admin',
                                     'pf': 'PF003', 'branch': '', 'handler': ''}, **HTMX)
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, 'has-error', status_code=422)

    def test_handler_already_linked_is_refused(self):
        self.handler.user = self.other_admin
        self.handler.save()
        response = self.client.post(reverse('user_drawer', args=[self.sub.pk]),
                                    {'first_name': 'W', 'last_name': 'T', 'email': 'worker@example.com',
                                     'role': 'Sub-Admin', 'pf': 'PF003', 'branch': '',
                                     'handler': str(self.handler.pk)}, **HTMX)
        self.assertEqual(response.status_code, 422)
        self.handler.refresh_from_db()
        self.assertEqual(self.handler.user, self.other_admin)

    def test_create_user_generates_and_emails_password(self):
        response = self.client.post(reverse('user_new'), {
            'first_name': 'New', 'last_name': 'Person', 'email': 'new@example.com', 'role': 'Viewer',
            'pf': 'PF010', 'branch': '', 'handler': '', 'generate': 'on'}, **HTMX)
        self.assertEqual(response.status_code, 200, response.content[:800])
        user = User.objects.get(email='new@example.com')
        self.assertEqual(user.more_user_details.created_by, self.admin)
        self.assertTrue(user.more_user_details.must_change_password)
        self.assertEqual(len(mail.outbox), 1)

    def test_reset_password_emails_before_changing(self):
        old_hash = self.sub.password
        with mock.patch('user_accounts.management_views.send_mail', side_effect=OSError('smtp down')):
            self.client.post(reverse('user_reset_password', args=[self.sub.pk]), **HTMX)
        self.sub.refresh_from_db()
        self.assertEqual(self.sub.password, old_hash)  # unchanged when the email failed
        self.client.post(reverse('user_reset_password', args=[self.sub.pk]), **HTMX)
        self.sub.refresh_from_db()
        self.assertNotEqual(self.sub.password, old_hash)
        self.assertTrue(self.sub.more_user_details.must_change_password)
        self.assertIsNotNone(self.sub.more_user_details.temporary_password_expires_at)
        self.assertEqual(len(mail.outbox), 1)

    def test_deactivate_and_reactivate(self):
        url = reverse('user_set_active', args=[self.sub.pk])
        self.client.post(url, {'active': '0'}, **HTMX)
        self.sub.refresh_from_db()
        self.assertFalse(self.sub.is_active)
        self.client.post(url, {'active': '1'}, **HTMX)
        self.sub.refresh_from_db()
        self.assertTrue(self.sub.is_active)

    def test_cannot_deactivate_or_delete_self(self):
        self.client.post(reverse('user_set_active', args=[self.admin.pk]), {'active': '0'}, **HTMX)
        self.client.post(reverse('user_delete', args=[self.admin.pk]), **HTMX)
        self.admin.refresh_from_db()
        self.assertTrue(self.admin.is_active)
        self.assertIsNone(self.admin.more_user_details.deleted_at)

    def test_cannot_remove_last_admin(self):
        self.other_admin.is_active = False
        self.other_admin.save()
        superuser = User.objects.create_superuser('root', 'root@example.com', PASSWORD)
        self.client.force_login(superuser)
        response = self.client.delete(reverse('delete_user', args=[self.admin.pk]))
        self.assertEqual(response.status_code, 400)

    def test_soft_delete_hides_user_and_keeps_row(self):
        response = self.client.post(reverse('user_delete', args=[self.sub.pk]), {'confirm': 'worker'}, **HTMX)
        self.assertEqual(response.status_code, 200)
        self.sub.refresh_from_db()
        self.assertFalse(self.sub.is_active)
        self.assertIsNotNone(self.sub.more_user_details.deleted_at)
        listing = self.client.get(reverse('fetch_all_users')).json()
        self.assertNotIn('worker', [u['username'] for u in listing['data']])
        self.assertNotContains(self.client.get(reverse('user_management_page')), 'worker@example.com')

    def test_delete_with_wrong_typed_username_is_refused(self):
        self.client.post(reverse('user_delete', args=[self.sub.pk]), {'confirm': 'wrong'}, **HTMX)
        self.sub.refresh_from_db()
        self.assertTrue(self.sub.is_active)

    def test_json_delete_api_is_soft(self):
        response = self.client.delete(reverse('delete_user', args=[self.sub.pk]))
        self.assertEqual(response.status_code, 200)
        self.assertTrue(User.objects.filter(pk=self.sub.pk).exists())

    def test_json_create_and_update_api_still_work(self):
        response = self.client.post(reverse('create_user'), data=json.dumps({
            'first_name': 'Api', 'last_name': 'User', 'email': 'api@example.com', 'password': 'An0ther-Str0ng!pw',
            'more_user_details': {'role': 'Viewer', 'pf': 'PF020'}}), content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        user = User.objects.get(email='api@example.com')
        response = self.client.patch(reverse('update_user', args=[user.pk]),
                                     data=json.dumps({'more_user_details': {'role': 'Sub-Admin', 'pf': 'PF020'}}),
                                     content_type='application/json')
        self.assertEqual(response.status_code, 200, response.content)
        self.assertTrue(AuditLog.objects.filter(action='role_changed', target_id=str(user.pk)).exists())

    def test_admin_directory_renders(self):
        response = self.client.get(reverse('admin_directory_page'))
        self.assertEqual(response.status_code, 200)
        self.assertContains(response, 'Reference lists')
