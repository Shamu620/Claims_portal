import datetime
import io

import openpyxl
from django.contrib.auth.models import User
from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import AuditLog
from user_accounts.models import MoreUserDetails

from .models import (
    Branch,
    Circumstance,
    Claim,
    ClaimHistory,
    Handler,
    ImportBatch,
    MotorClass,
    MotorDetail,
    Underwriter,
)

TODAY = timezone.localdate()
HTMX = {'HTTP_HX_REQUEST': 'true'}


def make_user(username='boss', role='Admin', pf='PF1'):
    user = User.objects.create_user(username=username, password='S3cure-Passw0rd!', first_name='B',
                                    last_name='A', email=f'{username}@example.com')
    MoreUserDetails.objects.create(details=user, role=role, pf=pf)
    return user


def seed_refs():
    return {
        'branch': Branch.objects.create(name='Nairobi'),
        'uw': Underwriter.objects.create(name='UW1'),
        'handler': Handler.objects.create(name='H1'),
        'circ': Circumstance.objects.create(name='Accident', category='Motor'),
        'mc': MotorClass.objects.create(name='Private'),
    }


def make_claim(refs):
    claim = Claim.objects.create(
        category='Motor', intimation_date=TODAY - datetime.timedelta(days=3), name_of_insured='Existing',
        date_of_loss=TODAY - datetime.timedelta(days=4), underwriter=refs['uw'], branch=refs['branch'],
        handler=refs['handler'], status='Pending', sub_status='Pending with underwriter', circumstance=refs['circ'])
    MotorDetail.objects.create(claim=claim, registration_number='KAA111A', motor_class=refs['mc'])
    return claim


HEADERS = ['Category', 'Name of insured', 'Intimation date', 'Date of loss', 'Circumstance', 'Status', 'Sub-status',
           'Handler', 'Branch', 'Underwriter', 'Sum insured', 'Registration number', 'Motor class']


def workbook_bytes(rows, headers=HEADERS):
    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = 'Claims'
    ws.append(headers)
    for row in rows:
        ws.append(row)
    buf = io.BytesIO()
    wb.save(buf)
    return buf.getvalue()


def good_row(name='Jane', reg='KBB222B'):
    return ['Motor', name, TODAY, TODAY - datetime.timedelta(days=1), 'accident', 'Pending',
            'Pending with client', 'H1', 'nairobi', 'UW1', 1500, reg, 'Private']


@override_settings(REQUIRE_ADMIN_2FA=False)
class ReferenceListTests(TestCase):
    def setUp(self):
        self.refs = seed_refs()
        self.admin = make_user()
        self.client.force_login(self.admin)

    def test_index_and_list_render(self):
        self.assertContains(self.client.get(reverse('reference_lists')), 'Branches')
        make_claim(self.refs)
        response = self.client.get(reverse('reference_list', args=['branches']))
        self.assertContains(response, 'Nairobi')

    def test_sub_admin_forbidden(self):
        self.client.force_login(make_user('sub', 'Sub-Admin', 'PF2'))
        self.assertEqual(self.client.get(reverse('reference_lists')).status_code, 403)

    def test_add_value_and_case_insensitive_duplicate(self):
        url = reverse('reference_list', args=['branches'])
        self.client.post(url, {'name': '  Mombasa   Island '})
        self.assertTrue(Branch.objects.filter(name='Mombasa Island').exists())
        response = self.client.post(url, {'name': 'MOMBASA island'})
        self.assertEqual(response.status_code, 422)
        self.assertContains(response, 'already in the list', status_code=422)
        self.assertEqual(Branch.objects.filter(name__iexact='mombasa island').count(), 1)
        self.assertTrue(AuditLog.objects.filter(action='list_value_added').exists())

    def test_circumstance_needs_category(self):
        url = reverse('reference_list', args=['circumstances'])
        self.assertEqual(self.client.post(url, {'name': 'Flood'}).status_code, 422)
        self.client.post(url, {'name': 'Flood', 'category': 'Non_Motor'})
        self.assertTrue(Circumstance.objects.filter(name='Flood', category='Non_Motor').exists())
        # Same name in another category is allowed.
        self.client.post(url, {'name': 'Accident', 'category': 'Non_Motor'})
        self.assertEqual(Circumstance.objects.filter(name='Accident').count(), 2)

    def test_rename_and_deactivate(self):
        b = self.refs['branch']
        url = reverse('reference_item', args=['branches', b.pk])
        self.client.post(url, {'action': 'rename', 'name': 'Nairobi CBD'}, **HTMX)
        b.refresh_from_db()
        self.assertEqual(b.name, 'Nairobi CBD')
        self.client.post(url, {'action': 'deactivate'}, **HTMX)
        b.refresh_from_db()
        self.assertFalse(b.is_active)
        self.client.post(url, {'action': 'activate'}, **HTMX)
        b.refresh_from_db()
        self.assertTrue(b.is_active)

    def test_rename_to_existing_is_refused(self):
        Branch.objects.create(name='Kisumu')
        response = self.client.post(reverse('reference_item', args=['branches', self.refs['branch'].pk]),
                                    {'action': 'rename', 'name': 'kisumu'}, **HTMX)
        self.assertEqual(response.status_code, 422)
        self.refs['branch'].refresh_from_db()
        self.assertEqual(self.refs['branch'].name, 'Nairobi')

    def test_unknown_kind_404(self):
        self.assertEqual(self.client.get('/Home/settings/lists/nope/').status_code, 404)


@override_settings(REQUIRE_ADMIN_2FA=False)
class ImportTests(TestCase):
    def setUp(self):
        self.refs = seed_refs()
        self.admin = make_user()
        self.client.force_login(self.admin)

    def upload(self, content, name='claims.xlsx'):
        return self.client.post(reverse('claims_import'),
                                {'file': SimpleUploadedFile(name, content,
                                                            'application/vnd.openxmlformats-officedocument.'
                                                            'spreadsheetml.sheet')})

    def test_template_download(self):
        response = self.client.get(reverse('import_template'))
        self.assertEqual(response.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(b''.join(response.streaming_content)))
        self.assertIn('Allowed values', wb.sheetnames)
        self.assertEqual(wb['Claims'].cell(1, 1).value, 'Category')

    def test_valid_file_preview_then_confirm(self):
        response = self.upload(workbook_bytes([good_row('Jane', 'KBB222B'), good_row('John', 'KCC333C')]))
        self.assertEqual(response.status_code, 302)
        batch = ImportBatch.objects.get()
        self.assertEqual((batch.valid_count, batch.error_count), (2, 0))
        self.assertEqual(Claim.objects.count(), 0)  # nothing saved before confirming
        self.assertContains(self.client.get(reverse('import_preview', args=[batch.pk])), 'Jane')
        self.client.post(reverse('import_preview', args=[batch.pk]), {'action': 'confirm'})
        self.assertEqual(Claim.objects.count(), 2)
        self.assertEqual(ClaimHistory.objects.filter(action='imported').count(), 2)
        batch.refresh_from_db()
        self.assertEqual(batch.state, 'done')
        # Confirming twice does nothing.
        self.client.post(reverse('import_preview', args=[batch.pk]), {'action': 'confirm'})
        self.assertEqual(Claim.objects.count(), 2)

    def test_rows_with_errors_block_the_whole_import(self):
        bad = good_row('Bad', 'KDD444D')
        bad[8] = 'Unknown branch'
        bad[6] = 'Paid'  # not valid for Pending
        self.upload(workbook_bytes([good_row(), bad]))
        batch = ImportBatch.objects.get()
        self.assertEqual(batch.error_count, 1)
        preview = self.client.get(reverse('import_preview', args=[batch.pk]))
        self.assertContains(preview, 'not in the list')
        self.client.post(reverse('import_preview', args=[batch.pk]), {'action': 'confirm'})
        self.assertEqual(Claim.objects.count(), 0)

    def test_discard(self):
        self.upload(workbook_bytes([good_row()]))
        batch = ImportBatch.objects.get()
        self.client.post(reverse('import_preview', args=[batch.pk]), {'action': 'discard'})
        batch.refresh_from_db()
        self.assertEqual(batch.state, 'discarded')
        self.assertEqual(Claim.objects.count(), 0)

    def test_rejects_non_xlsx_and_bad_headers(self):
        self.assertEqual(self.upload(b'a,b', 'claims.csv').status_code, 422)
        self.assertEqual(self.upload(b'not a zip').status_code, 422)
        self.assertEqual(self.upload(workbook_bytes([['x']], headers=['Foo'])).status_code, 422)

    def test_other_users_batches_are_private(self):
        self.upload(workbook_bytes([good_row()]))
        batch = ImportBatch.objects.get()
        other = make_user('other', 'Admin', 'PF9')
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('import_preview', args=[batch.pk])).status_code, 404)

    def test_sub_admin_cannot_import(self):
        self.client.force_login(make_user('sub', 'Sub-Admin', 'PF2'))
        self.assertEqual(self.client.get(reverse('claims_import')).status_code, 403)


@override_settings(REQUIRE_ADMIN_2FA=False)
class ClaimAdminTests(TestCase):
    def setUp(self):
        self.refs = seed_refs()
        self.superuser = User.objects.create_superuser('root', 'root@example.com', 'S3cure-Passw0rd!')
        self.client.force_login(self.superuser)

    def test_soft_delete_and_restore_actions(self):
        claim = make_claim(self.refs)
        url = reverse('admin:claim_handling_claim_changelist')
        self.client.post(url, {'action': 'soft_delete_selected', '_selected_action': [claim.pk]})
        self.assertFalse(Claim.objects.filter(pk=claim.pk).exists())
        self.assertTrue(Claim.all_objects.filter(pk=claim.pk).exists())
        self.assertContains(self.client.get(url + '?deleted=yes'), 'Existing')
        self.client.post(url, {'action': 'restore_selected', '_selected_action': [claim.pk]})
        self.assertTrue(Claim.objects.filter(pk=claim.pk).exists())

    def test_no_hard_delete_or_add(self):
        claim = make_claim(self.refs)
        self.assertEqual(self.client.get(reverse('admin:claim_handling_claim_delete', args=[claim.pk])).status_code,
                         403)
        self.assertEqual(self.client.get(reverse('admin:claim_handling_claim_add')).status_code, 403)

    def test_audit_log_is_read_only(self):
        self.assertEqual(self.client.get(reverse('admin:core_auditlog_add')).status_code, 403)
