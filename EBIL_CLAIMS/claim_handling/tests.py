import datetime
import io
import json
from unittest import mock

import openpyxl
from django.contrib.auth.models import User
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from user_accounts.models import MoreUserDetails

from .models import Claim, Credit_LifeDetail, MotorDetail, Non_MotorDetail
from .validations import validate_time

TODAY = timezone.localdate()


def make_user(username='subadmin', role='Sub-Admin', pf='PF1', password='S3cure-Passw0rd!'):
    user = User.objects.create_user(username=username, password=password, first_name='Sub',
                                    last_name='Admin', email=f'{username}@example.com')
    MoreUserDetails.objects.create(details=user, role=role, pf=pf)
    return user


def make_claim(category='Motor', status='Pending', **overrides):
    data = dict(category=category, intimation_date=TODAY - datetime.timedelta(days=5),
                name_of_insured='John Doe', date_of_loss=TODAY - datetime.timedelta(days=6),
                underwriter='UW1', branch='Nairobi', handler='H1', status=status,
                circumstance='Accident', sum_insured=1000)
    data.update(overrides)
    claim = Claim.objects.create(**data)
    if category == 'Motor':
        MotorDetail.objects.create(claim=claim, registration_number='kaa123a', motor_class='Private')
    elif category == 'Non_Motor':
        Non_MotorDetail.objects.create(claim=claim, cover_type='Fire')
    elif category == 'Credit_Life':
        Credit_LifeDetail.objects.create(claim=claim, claim_trigger='Death')
    return claim


def motor_payload(**overrides):
    payload = {
        "category": "Motor", "intimation_date": str(TODAY), "name_of_insured": "Jane",
        "date_of_loss": str(TODAY), "documented": False, "underwriter": "UW1", "branch": "Nairobi",
        "handler": "H1", "status": "Pending", "sub_status": "", "circumstance": "Accident",
        "sum_insured": "1000.00",
        "motor_details": {"registration_number": "kbb456b", "motor_class": "Private", "assessor": ""},
    }
    payload.update(overrides)
    return payload


class ClaimTestCase(TestCase):
    def setUp(self):
        self.user = make_user()
        self.client.force_login(self.user)

    def patch(self, claim_id, payload):
        return self.client.patch(reverse('update_claim', args=[claim_id]), data=json.dumps(payload),
                                 content_type='application/json')


class SettingsTests(TestCase):
    def test_renderer_classes_is_a_list(self):
        from django.conf import settings
        self.assertIsInstance(settings.REST_FRAMEWORK['DEFAULT_RENDERER_CLASSES'], (list, tuple))
        self.assertNotIn('*', settings.ALLOWED_HOSTS)


@override_settings(DEBUG=False)
class DrfWorksWithoutDebugTests(ClaimTestCase):
    def test_api_view_works(self):  # C2
        response = self.client.post(reverse('add_new_motor_claim'), data=json.dumps(motor_payload()),
                                    content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)


class CreateClaimTests(ClaimTestCase):
    def test_create_uppercases_registration(self):
        response = self.client.post(reverse('add_new_motor_claim'), data=json.dumps(motor_payload()),
                                    content_type='application/json')
        self.assertEqual(response.status_code, 201, response.content)
        self.assertEqual(MotorDetail.objects.get().registration_number, 'KBB456B')

    def test_missing_detail_creates_nothing(self):  # M8
        payload = motor_payload()
        payload['motor_details'] = {"registration_number": "X"}  # motor_class missing
        response = self.client.post(reverse('add_new_motor_claim'), data=json.dumps(payload),
                                    content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Claim.objects.count(), 0)

    def test_circumstance_required(self):
        payload = motor_payload()
        del payload['circumstance']
        response = self.client.post(reverse('add_new_motor_claim'), data=json.dumps(payload),
                                    content_type='application/json')
        self.assertEqual(response.status_code, 400)

    def test_cross_field_validation(self):  # M7
        payload = motor_payload(date_of_loss=str(TODAY), intimation_date=str(TODAY - datetime.timedelta(days=1)))
        response = self.client.post(reverse('add_new_motor_claim'), data=json.dumps(payload),
                                    content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertIn('date_of_loss', response.json())

    def test_user_without_role_cannot_create(self):
        plain = User.objects.create_user(username='plain', password='x')
        self.client.force_login(plain)
        response = self.client.post(reverse('add_new_motor_claim'), data=json.dumps(motor_payload()),
                                    content_type='application/json')
        self.assertEqual(response.status_code, 403)


class UpdateClaimTests(ClaimTestCase):
    def test_non_motor_detail_is_saved(self):  # H5
        claim = make_claim('Non_Motor')
        response = self.patch(claim.id, {"category": "Non_Motor", "non_motor_details": {"cover_type": "Theft"}})
        self.assertEqual(response.status_code, 200, response.content)
        self.assertEqual(Non_MotorDetail.objects.get(claim=claim).cover_type, 'Theft')

    def test_category_cannot_be_changed(self):  # H6
        claim = make_claim('Credit_Life')
        response = self.patch(claim.id, {"category": "Motor", "notes": "x"})
        self.assertEqual(response.status_code, 400)
        claim.refresh_from_db()
        self.assertEqual(claim.category, 'Credit_Life')
        self.assertFalse(MotorDetail.objects.filter(claim=claim).exists())

    def test_tat_is_read_only_and_recomputed(self):  # H6 / M7
        claim = make_claim(closure_date=TODAY, status='Closed')
        self.assertEqual(claim.tat_cl, 5)
        response = self.patch(claim.id, {"tat_cl": 999, "status": "Pending", "closure_date": ""})
        self.assertEqual(response.status_code, 200, response.content)
        claim.refresh_from_db()
        self.assertIsNone(claim.closure_date)  # H7: "" clears the date
        self.assertIsNone(claim.tat_cl)        # M7: TAT cleared with the date

    def test_closed_requires_closure_date(self):
        claim = make_claim()
        response = self.patch(claim.id, {"status": "Closed"})
        self.assertEqual(response.status_code, 400)

    def test_optimistic_concurrency(self):
        claim = make_claim()
        details = self.client.get(reverse('motor_claim_details_one', args=[claim.id])).json()
        token = details['last_updated_at']
        self.assertEqual(self.patch(claim.id, {"notes": "first", "expected_updated_at": token}).status_code, 200)
        response = self.patch(claim.id, {"notes": "second", "expected_updated_at": token})
        self.assertEqual(response.status_code, 409)

    def test_not_found_is_404(self):
        self.assertEqual(self.patch(99999, {"notes": "x"}).status_code, 404)


class ListAndDetailTests(ClaimTestCase):
    def test_sort_by_sub_status(self):  # H12
        make_claim()
        response = self.client.post(reverse('api_pending_motor_claims'), {'order[0][column]': 12,
                                                                          'order[0][dir]': 'asc'})
        self.assertEqual(response.status_code, 200)

    def test_day_zero_is_zero(self):  # M1
        make_claim('Non_Motor', intimation_date=TODAY, date_of_loss=TODAY)
        rows = self.client.post(reverse('api_pending_non_motor_claims')).json()['data']
        self.assertEqual(rows[0]['days_pending'], 0)

    def test_length_minus_one(self):
        for _ in range(3):
            make_claim()
        data = self.client.post(reverse('api_pending_claims'), {'length': -1}).json()
        self.assertEqual(len(data['data']), 3)

    def test_details_return_all_fields(self):  # M23
        claim = make_claim('Credit_Life', amount_paid=50, dv_amount=40)
        data = self.client.get(reverse('credit_life_claim_details_one', args=[claim.id])).json()
        self.assertEqual(data['claim_trigger'], 'Death')
        self.assertEqual(data['amount_paid'], '50.00')
        self.assertEqual(data['dv_amount'], '40.00')

    def test_report_details_wrong_category_404(self):  # H11
        claim = make_claim('Non_Motor')
        url = reverse('total_claims_details_one', args=[claim.id, 'Motor'])
        self.assertEqual(self.client.get(url).status_code, 404)
        url = reverse('pending_claims_details_one', args=[99999, 'Motor'])
        self.assertEqual(self.client.get(url).status_code, 404)


class ExportTests(ClaimTestCase):
    def test_export_no_formula_and_missing_detail(self):  # H4, M9
        make_claim(notes='=HYPERLINK("http://evil","x")')
        Claim.objects.create(category='Motor', intimation_date=TODAY, name_of_insured='Orphan',
                             date_of_loss=TODAY, underwriter='U', branch='B', handler='H',
                             status='Pending', circumstance='C')  # no detail row
        response = self.client.post(reverse('download_pending_claims_api'),
                                    data=json.dumps({'categoryFilter': 'Motor'}), content_type='application/json')
        self.assertEqual(response.status_code, 200)
        workbook = openpyxl.load_workbook(io.BytesIO(b''.join(response.streaming_content)))
        sheet = workbook.active
        values = [cell.value for row in sheet.iter_rows() for cell in row]
        self.assertIn('=HYPERLINK("http://evil","x")', values)
        notes_cell = next(c for row in sheet.iter_rows() for c in row if c.value == '=HYPERLINK("http://evil","x")')
        self.assertEqual(notes_cell.data_type, 's')  # stored as text, not a formula
        self.assertEqual(sheet.max_row, 3)


class DebugEndpointTests(ClaimTestCase):
    def test_bulk_insert_requires_admin(self):  # H9
        with override_settings(DEBUG=True):
            response = self.client.post(reverse('create_bulk_instances'), data=json.dumps([motor_payload()]),
                                        content_type='application/json')
        self.assertEqual(response.status_code, 403)

    def test_bulk_insert_all_or_nothing(self):
        admin = make_user('admin1', 'Admin', 'PF9')
        self.client.force_login(admin)
        with override_settings(DEBUG=True):
            response = self.client.post(reverse('create_bulk_instances'),
                                        data=json.dumps([motor_payload(), {"category": "Nope"}]),
                                        content_type='application/json')
        self.assertEqual(response.status_code, 400)
        self.assertEqual(Claim.objects.count(), 0)


class PageTests(ClaimTestCase):
    def test_report_pages_redirect_anonymous_to_login(self):  # M4
        self.client.logout()
        response = self.client.get(reverse('reports_trends_page'))
        self.assertEqual(response.status_code, 302)
        self.assertIn(reverse('login_page'), response['Location'])

    def test_trends_by_month(self):  # H8
        make_claim(intimation_date=datetime.date(TODAY.year, 3, 1), date_of_loss=datetime.date(TODAY.year, 3, 1))
        response = self.client.get(reverse('reports_trends_page'))
        trends = response.context['lodged_closed_trends']
        self.assertEqual(len(trends), 12)
        self.assertEqual(trends[2], {'month': 'Mar', 'lodged': 1, 'closed': 0})
        self.assertEqual(trends[0]['lodged'], 0)

    def test_category_counts(self):  # M11
        make_claim('Motor')
        make_claim('Non_Motor')
        response = self.client.get(reverse('pending_claims_page'))
        self.assertEqual(response.context['total_pending_motor_claims'], 1)
        self.assertEqual(response.context['total_pending_non_motor_claims'], 1)

    def test_legacy_url_redirects(self):
        response = self.client.get('/pending-motor-claims/')
        self.assertEqual(response.status_code, 301)
        self.assertEqual(response['Location'], reverse('motor_claims_page'))

    def test_all_pages_render(self):
        for name in ['pending_claims_page', 'motor_claims_page', 'non_motor_claims_page',
                     'credit_life_claims_page', 'legal_claims_page', 'reports_underwriter_performance_page',
                     'reports_claims_data_page', 'reports_trends_page']:
            self.assertEqual(self.client.get(reverse(name)).status_code, 200, name)


class TimezoneTests(TestCase):
    def test_validate_time_uses_local_date(self):  # M2
        # 01:00 EAT on Jan 2 is still Jan 1 in UTC; Jan 2 must be valid.
        fake_now = datetime.datetime(2026, 1, 1, 22, 0, tzinfo=datetime.timezone.utc)
        with mock.patch('django.utils.timezone.now', return_value=fake_now):
            self.assertEqual(validate_time(datetime.date(2026, 1, 2)), datetime.date(2026, 1, 2))
            self.assertEqual(validate_time(fake_now), fake_now)  # datetimes don't raise TypeError
