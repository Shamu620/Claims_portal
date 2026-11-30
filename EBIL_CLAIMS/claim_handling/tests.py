import datetime
import io
import json

import openpyxl
from django.contrib.auth.models import User
from django.core.cache import cache
from django.core.management import call_command
from django.db import IntegrityError, transaction
from django.test import TestCase, override_settings
from django.urls import reverse
from django.utils import timezone

from core.models import JobRun, Notification
from user_accounts.models import MoreUserDetails

from . import queries, reports, services
from .models import (
    Assessor,
    Branch,
    Circumstance,
    Claim,
    ClaimHistory,
    ClaimMonthlySummary,
    ClaimTrigger,
    CoverType,
    Credit_LifeDetail,
    ExportJob,
    Handler,
    MotorClass,
    MotorDetail,
    Non_MotorDetail,
    Underwriter,
)
from .validations import validate_time

TODAY = timezone.localdate()
D = datetime.timedelta


def make_user(username='subadmin', role='Sub-Admin', pf='PF1', password='S3cure-Passw0rd!'):
    user = User.objects.create_user(username=username, password=password, first_name='Sub',
                                    last_name='Admin', email=f'{username}@example.com')
    MoreUserDetails.objects.create(details=user, role=role, pf=pf)
    return user


def make_refs():
    refs = {
        'branch': Branch.objects.create(name='Nairobi'),
        'branch2': Branch.objects.create(name='Mombasa'),
        'underwriter': Underwriter.objects.create(name='UW1'),
        'handler': Handler.objects.create(name='H1'),
        'handler2': Handler.objects.create(name='H2'),
        'motor_class': MotorClass.objects.create(name='Private'),
        'assessor': Assessor.objects.create(name='AA Kenya'),
        'cover_type': CoverType.objects.create(name='Fire'),
        'cover_type2': CoverType.objects.create(name='Theft'),
        'trigger': ClaimTrigger.objects.create(name='Death'),
    }
    for cat in ('Motor', 'Non_Motor', 'Credit_Life'):
        refs[f'circ_{cat}'] = Circumstance.objects.create(name='Accident', category=cat)
    return refs


def make_claim(refs, category='Motor', status='Pending', reg='KAA123A', **overrides):
    data = dict(category=category, intimation_date=TODAY - D(days=5), name_of_insured='John Doe',
                date_of_loss=TODAY - D(days=6), underwriter=refs['underwriter'], branch=refs['branch'],
                handler=refs['handler'], status=status,
                sub_status='Pending with underwriter' if status == 'Pending' else 'Paid',
                circumstance=refs[f'circ_{category}'], sum_insured=1000)
    if status == 'Closed':
        data['closure_date'] = TODAY - D(days=1)
    data.update(overrides)
    claim = Claim.objects.create(**data)
    if category == 'Motor':
        MotorDetail.objects.create(claim=claim, registration_number=reg, motor_class=refs['motor_class'])
    elif category == 'Non_Motor':
        Non_MotorDetail.objects.create(claim=claim, cover_type=refs['cover_type'])
    else:
        Credit_LifeDetail.objects.create(claim=claim, claim_trigger=refs['trigger'])
    return claim


def motor_payload(**overrides):
    payload = {
        "category": "Motor", "intimation_date": str(TODAY), "name_of_insured": "Jane",
        "date_of_loss": str(TODAY), "documented": False, "underwriter": "uw1", "branch": "Nairobi",
        "handler": "H1", "status": "Pending", "sub_status": "Pending with client", "circumstance": "Accident",
        "sum_insured": "1000.00",
        "motor_details": {"registration_number": "kbb 456b", "motor_class": "Private", "assessor": ""},
    }
    payload.update(overrides)
    return payload


class Base(TestCase):
    role = 'Sub-Admin'

    def setUp(self):
        cache.clear()
        self.refs = make_refs()
        self.user = make_user(role=self.role)
        self.client.force_login(self.user)

    def patch(self, claim_id, payload):
        return self.client.patch(reverse('update_claim', args=[claim_id]), data=json.dumps(payload),
                                 content_type='application/json')

    def post_json(self, name, payload):
        return self.client.post(reverse(name), data=json.dumps(payload), content_type='application/json')


# ============================================================================
# Model / database rules
# ============================================================================
class ConstraintTests(Base):
    def assert_blocked(self, claim, **kwargs):
        with self.assertRaises(IntegrityError):
            with transaction.atomic():
                Claim.objects.filter(pk=claim.pk).update(**kwargs)

    def test_database_refuses_bad_data(self):
        claim = make_claim(self.refs)
        self.assert_blocked(claim, sub_status='Paid')                       # pending + closed sub-status
        self.assert_blocked(claim, status='Closed', sub_status='Paid')      # closed without closure date
        self.assert_blocked(claim, date_of_loss=claim.intimation_date + D(days=1))
        self.assert_blocked(claim, amount_paid=-1)
        self.assert_blocked(claim, closure_date=claim.intimation_date - D(days=1))
        self.assert_blocked(claim, category='Legal')

    def test_reference_rows_are_protected(self):
        make_claim(self.refs)
        from django.db.models import ProtectedError
        with self.assertRaises(ProtectedError):
            self.refs['branch'].delete()

    def test_generated_tats(self):
        claim = make_claim(self.refs, status='Closed', closure_date=TODAY - D(days=2),
                           date_dv_issued=TODAY - D(days=3))
        claim.refresh_from_db()
        self.assertEqual(claim.tat_cl, 3)
        self.assertEqual(claim.tat_dv, 2)
        Claim.objects.filter(pk=claim.pk).update(closure_date=TODAY)  # never stale, even after update()
        claim.refresh_from_db()
        self.assertEqual(claim.tat_cl, 5)

    def test_soft_deleted_claims_are_hidden(self):
        claim = make_claim(self.refs)
        services.soft_delete_claim(claim.pk, make_user('adm', 'Admin', 'PF9'), reason='dup')
        self.assertFalse(Claim.objects.filter(pk=claim.pk).exists())
        self.assertTrue(Claim.all_objects.filter(pk=claim.pk).exists())

    def test_validate_time_rejects_future(self):
        from django.core.exceptions import ValidationError
        with self.assertRaises(ValidationError):
            validate_time(TODAY + D(days=1))
        self.assertEqual(validate_time(TODAY), TODAY)


# ============================================================================
# Services: create / update / state machine / history
# ============================================================================
class CreateTests(Base):
    def test_create_resolves_names_case_insensitively(self):
        r = self.post_json('add_new_motor_claim', motor_payload())
        self.assertEqual(r.status_code, 201, r.content)
        claim = Claim.objects.get()
        self.assertEqual(claim.underwriter, self.refs['underwriter'])
        self.assertEqual(claim.motor_details.registration_number, 'KBB456B')
        self.assertEqual(r.json()['branch'], 'Nairobi')
        self.assertTrue(claim.history.filter(action='created').exists())
        self.assertEqual(claim.created_by, self.user)

    def test_unknown_reference_value_is_rejected(self):
        r = self.post_json('add_new_motor_claim', motor_payload(branch='Atlantis'))
        self.assertEqual(r.status_code, 400)
        self.assertIn('branch', r.json())

    def test_inactive_value_rejected_for_new_claims(self):
        Branch.objects.filter(name='Nairobi').update(is_active=False)
        r = self.post_json('add_new_motor_claim', motor_payload())
        self.assertEqual(r.status_code, 400)

    def test_circumstance_scoped_to_category(self):
        Circumstance.objects.create(name='Only credit', category='Credit_Life')
        r = self.post_json('add_new_motor_claim', motor_payload(circumstance='Only credit'))
        self.assertEqual(r.status_code, 400)

    def test_missing_detail_creates_nothing(self):
        payload = motor_payload()
        payload['motor_details'] = {"registration_number": "X"}
        r = self.post_json('add_new_motor_claim', payload)
        self.assertEqual(r.status_code, 400)
        self.assertEqual(Claim.objects.count(), 0)

    def test_sub_status_must_match_status(self):
        r = self.post_json('add_new_motor_claim', motor_payload(sub_status='Paid'))
        self.assertEqual(r.status_code, 400)
        self.assertIn('sub_status', r.json())

    def test_cross_field_validation(self):
        r = self.post_json('add_new_motor_claim', motor_payload(
            date_of_loss=str(TODAY), intimation_date=str(TODAY - D(days=1))))
        self.assertEqual(r.status_code, 400)
        self.assertIn('date_of_loss', r.json())

    def test_negative_amount_rejected(self):
        r = self.post_json('add_new_motor_claim', motor_payload(sum_insured='-5'))
        self.assertEqual(r.status_code, 400)

    def test_viewer_and_roleless_users_cannot_create(self):
        for user in (make_user('viewer', 'Viewer', 'PF7'), User.objects.create_user('plain', password='x')):
            self.client.force_login(user)
            self.assertEqual(self.post_json('add_new_motor_claim', motor_payload()).status_code, 403)

    @override_settings(DEBUG=False)
    def test_api_works_without_debug(self):
        self.assertEqual(self.post_json('create_claim', motor_payload()).status_code, 201)


class UpdateTests(Base):
    def test_partial_update_records_history(self):
        claim = make_claim(self.refs, 'Non_Motor')
        r = self.patch(claim.id, {"non_motor_details": {"cover_type": "Theft"}, "notes": "called"})
        self.assertEqual(r.status_code, 200, r.content)
        claim.refresh_from_db()
        self.assertEqual(claim.non_motor_details.cover_type.name, 'Theft')
        fields = set(claim.history.values_list('field', flat=True))
        self.assertTrue({'cover_type', 'notes'} <= fields)
        self.assertEqual(claim.updated_by, self.user)

    def test_no_change_no_save(self):
        claim = make_claim(self.refs)
        before = claim.updated_at
        self.patch(claim.id, {"name_of_insured": "John Doe"})
        claim.refresh_from_db()
        self.assertEqual(claim.updated_at, before)
        self.assertFalse(claim.history.exists())

    def test_category_cannot_change(self):
        claim = make_claim(self.refs)
        self.assertEqual(self.patch(claim.id, {"category": "Non_Motor"}).status_code, 400)

    def test_cleared_date_clears_tat(self):
        claim = make_claim(self.refs, date_dv_issued=TODAY - D(days=2))
        r = self.patch(claim.id, {"date_dv_issued": ""})
        self.assertEqual(r.status_code, 200, r.content)
        claim.refresh_from_db()
        self.assertIsNone(claim.tat_dv)

    def test_concurrency_conflict(self):
        claim = make_claim(self.refs)
        stale = (claim.updated_at - D(seconds=5)).isoformat()
        r = self.patch(claim.id, {"notes": "x", "expected_updated_at": stale})
        self.assertEqual(r.status_code, 409)
        ok = self.patch(claim.id, {"notes": "x", "expected_updated_at": claim.updated_at.isoformat()})
        self.assertEqual(ok.status_code, 200, ok.content)

    def test_not_found(self):
        self.assertEqual(self.patch(999999, {"notes": "x"}).status_code, 404)

    def test_close_requires_closure_date(self):
        claim = make_claim(self.refs)
        r = self.patch(claim.id, {"status": "Closed", "sub_status": "Paid"})
        self.assertEqual(r.status_code, 400)
        r = self.patch(claim.id, {"status": "Closed", "sub_status": "Paid", "closure_date": str(TODAY)})
        self.assertEqual(r.status_code, 200, r.content)
        self.assertTrue(ClaimHistory.objects.filter(claim=claim, action='closed').exists())

    @override_settings(REQUIRE_ADMIN_2FA=False)
    def test_reopen_admin_only_with_reason(self):
        claim = make_claim(self.refs, status='Closed')
        payload = {"status": "Pending", "sub_status": "Pending with client"}
        self.assertEqual(self.patch(claim.id, payload).status_code, 403)  # sub-admin
        admin = make_user('admin', 'Admin', 'PF2')
        self.client.force_login(admin)
        r = self.patch(claim.id, payload)
        self.assertEqual(r.status_code, 400)
        self.assertIn('reason', r.json())
        r = self.patch(claim.id, {**payload, "reason": "Client appealed"})
        self.assertEqual(r.status_code, 200, r.content)
        claim.refresh_from_db()
        self.assertEqual(claim.status, 'Pending')
        self.assertIsNone(claim.closure_date)
        self.assertTrue(ClaimHistory.objects.filter(claim=claim, action='reopened', reason='Client appealed').exists())

    def test_handler_assignment_notifies_linked_user(self):
        claim = make_claim(self.refs)
        other = make_user('handler2', 'Sub-Admin', 'PF3')
        Handler.objects.filter(name='H2').update(user=other)
        self.assertEqual(self.patch(claim.id, {"handler": "H2"}).status_code, 200)
        self.assertTrue(Notification.objects.filter(user=other, kind='assigned', claim_id=claim.id).exists())


@override_settings(REQUIRE_ADMIN_2FA=False)
class BulkAndDeleteTests(Base):
    role = 'Admin'

    def test_bulk_assign_is_all_or_nothing(self):
        a, b = make_claim(self.refs, reg='A1'), make_claim(self.refs, reg='B1')
        updated, failed = services.bulk_assign_handler([a.id, b.id], 'H2', self.user)
        self.assertEqual((updated, failed), (2, []))
        updated, failed = services.bulk_change_sub_status([a.id, b.id], 'Paid', self.user)  # invalid for pending
        self.assertEqual(updated, 0)
        self.assertTrue(failed)
        self.assertEqual(Claim.objects.filter(sub_status='Paid').count(), 0)

    def test_bulk_requires_admin(self):
        sub = make_user('sub2', 'Sub-Admin', 'PF5')
        with self.assertRaises(services.NotAllowed):
            services.bulk_assign_handler([1], 'H2', sub)

    def test_bulk_view_endpoint(self):
        a = make_claim(self.refs)
        r = self.client.post(reverse('claims_bulk'), {'action': 'assign', 'value': 'H2', 'ids': [a.id]})
        self.assertEqual(r.status_code, 204)
        a.refresh_from_db()
        self.assertEqual(a.handler.name, 'H2')
        r = self.client.post(reverse('claims_bulk'), {'action': 'export', 'ids': [a.id]})
        self.assertEqual(r.status_code, 200)

    def test_delete_and_restore(self):
        claim = make_claim(self.refs)
        r = self.client.post(reverse('claim_delete', args=[claim.id]), {'reason': 'duplicate'},
                             HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 200)
        self.assertFalse(Claim.objects.filter(pk=claim.id).exists())
        services.restore_claim(claim.id, self.user)
        self.assertTrue(Claim.objects.filter(pk=claim.id).exists())
        self.assertEqual(set(ClaimHistory.objects.filter(claim_id=claim.id).values_list('action', flat=True)),
                         {'deleted', 'restored'})

    def test_sub_admin_cannot_delete(self):
        claim = make_claim(self.refs)
        self.client.force_login(make_user('s3', 'Sub-Admin', 'PF6'))
        self.assertEqual(self.client.post(reverse('claim_delete', args=[claim.id])).status_code, 403)


class DuplicateTests(Base):
    def test_possible_duplicates(self):
        claim = make_claim(self.refs, reg='KDA111A')
        self.assertEqual(services.possible_duplicates(registration_number='kda 111a'), [claim])
        self.assertEqual(services.possible_duplicates(name_of_insured='john  doe',
                                                      date_of_loss=claim.date_of_loss), [claim])
        self.assertEqual(services.possible_duplicates(registration_number='KDA111A', exclude_id=claim.id), [])
        r = self.client.get(reverse('claim_duplicates'), {'registration_number': 'KDA111A'})
        self.assertContains(r, 'Possible duplicate')


# ============================================================================
# Lists, pagination, search
# ============================================================================
class ListTests(Base):
    def test_filters_and_keyset_pagination(self):
        for i in range(30):
            make_claim(self.refs, reg=f'R{i}', name_of_insured=f'Client {i:02d}',
                       intimation_date=TODAY - D(days=i + 1), date_of_loss=TODAY - D(days=i + 2))
        make_claim(self.refs, 'Non_Motor', name_of_insured='Other')
        params = queries.ListParams.from_request({'page_size': '25'}, queries.LISTS['motor'])
        qs = queries.filtered_queryset(params)
        page1 = queries.paginate(params, qs, queries.values_for(queries.LISTS['motor'].columns))
        self.assertEqual(page1.total, 30)
        self.assertEqual(len(page1.rows), 25)
        self.assertIsNotNone(page1.next_cursor)
        params2 = queries.ListParams.from_request({'page_size': '25', 'after': page1.next_cursor, 'offset': '25'},
                                                  queries.LISTS['motor'])
        page2 = queries.paginate(params2, qs, queries.values_for(queries.LISTS['motor'].columns))
        self.assertEqual(len(page2.rows), 5)
        ids1 = {r['id'] for r in page1.rows}
        self.assertFalse(ids1 & {r['id'] for r in page2.rows})
        # oldest first by default (days pending desc)
        self.assertEqual(page1.rows[0]['name_of_insured'], 'Client 29')
        back = queries.paginate(queries.ListParams.from_request(
            {'page_size': '25', 'before': page2.prev_cursor}, queries.LISTS['motor']), qs,
            queries.values_for(queries.LISTS['motor'].columns))
        self.assertEqual([r['id'] for r in back.rows], [r['id'] for r in page1.rows])

    def test_age_and_search_filters(self):
        make_claim(self.refs, reg='OLD1', intimation_date=TODAY - D(days=20), date_of_loss=TODAY - D(days=21))
        make_claim(self.refs, reg='NEW1', name_of_insured='Fresh', intimation_date=TODAY, date_of_loss=TODAY)
        over = queries.filtered_queryset(queries.ListParams.from_request({'age': 'over'}))
        self.assertEqual(over.count(), 1)
        found = queries.filtered_queryset(queries.ListParams.from_request({'q': 'new1', 'status': 'all'}))
        self.assertEqual(found.get().name_of_insured, 'Fresh')

    def test_invalid_params_fall_back(self):
        p = queries.ListParams.from_request({'status': 'bogus', 'sort': 'password', 'page_size': '9999'})
        self.assertEqual((p.status, p.sort, p.page_size), ('Pending', '-days_pending', queries.DEFAULT_PAGE_SIZE))

    @override_settings(REQUIRE_ADMIN_2FA=False)
    def test_pages_render(self):
        claim = make_claim(self.refs)
        for url in [reverse('claims_list', args=['all']), reverse('claims_list', args=['motor']) + '?sort=-sum_insured',
                    reverse('claim_detail', args=[claim.id]), reverse('claim_edit', args=[claim.id]),
                    reverse('claim_history', args=[claim.id]), reverse('claim_print', args=[claim.id]),
                    reverse('claim_new') + '?category=Motor', reverse('global_search') + '?q=john',
                    reverse('legal_claims_page')]:
            self.assertEqual(self.client.get(url).status_code, 200, url)
        r = self.client.get(reverse('claims_list', args=['motor']), HTTP_HX_REQUEST='true',
                            HTTP_HX_TARGET='table-region')
        self.assertContains(r, 'id="table-region"')
        self.assertNotContains(r, 'class="sidebar"')
        self.assertEqual(self.client.get(reverse('claims_list', args=['nope'])).status_code, 404)
        self.assertEqual(self.client.get(reverse('claims_list', args=['all']) + '?after=garbage').status_code, 302)

    @override_settings(REQUIRE_ADMIN_2FA=False)
    def test_html_edit_flow(self):
        claim = make_claim(self.refs)
        url = reverse('claim_edit', args=[claim.id])
        bad = self.client.post(url, {'name_of_insured': '', 'expected_updated_at': claim.updated_at.isoformat()},
                               HTTP_HX_REQUEST='true')
        self.assertEqual(bad.status_code, 422)
        good = self.client.post(url, {'notes': 'Called client', 'expected_updated_at': claim.updated_at.isoformat()},
                                HTTP_HX_REQUEST='true')
        self.assertEqual(good.status_code, 200)
        self.assertIn('claimSaved', good['HX-Trigger'])
        stale = self.client.post(url, {'notes': 'x', 'expected_updated_at': claim.updated_at.isoformat()},
                                 HTTP_HX_REQUEST='true')
        self.assertEqual(stale.status_code, 409)

    @override_settings(REQUIRE_ADMIN_2FA=False)
    def test_html_new_claim(self):
        data = {'category': 'Motor', 'name_of_insured': 'New Person', 'circumstance': 'Accident',
                'status': 'Pending', 'sub_status': 'Pending with client', 'handler': 'H1', 'branch': 'Nairobi',
                'underwriter': 'UW1', 'intimation_date': str(TODAY), 'date_of_loss': str(TODAY),
                'registration_number': 'kcc 1', 'motor_class': 'Private', 'sum_insured': '1,000.50'}
        r = self.client.post(reverse('claim_new'), data, HTTP_HX_REQUEST='true')
        self.assertEqual(r.status_code, 200, r.content[:500])
        claim = Claim.objects.get(name_of_insured='New Person')
        self.assertEqual(str(claim.sum_insured), '1000.50')


# ============================================================================
# Exports
# ============================================================================
class ExportTests(Base):
    def test_sync_export_writes_real_types_and_no_formulas(self):
        make_claim(self.refs, name_of_insured='=HYPERLINK("http://x","y")')
        r = self.client.get(reverse('claims_export'), {'list': 'motor'})
        self.assertEqual(r.status_code, 200)
        wb = openpyxl.load_workbook(io.BytesIO(b''.join(r.streaming_content)))
        ws = wb.active
        headers = [c.value for c in ws[1]]
        row = {h: c for h, c in zip(headers, ws[2])}
        self.assertEqual(row['Client'].data_type, 's')
        self.assertEqual(row['Branch'].value, 'Nairobi')
        self.assertIsInstance(row['Intimation Date'].value, datetime.datetime)

    def test_export_uses_list_filters(self):
        make_claim(self.refs, reg='A', branch=self.refs['branch2'])
        make_claim(self.refs, reg='B')
        probe = self.client.get(reverse('claims_export'), {'list': 'motor', 'branch': 'Mombasa', 'probe': 1})
        self.assertEqual(probe.json(), {'count': 1, 'async': False})

    @override_settings(SYNC_EXPORT_MAX_ROWS=0)
    def test_large_export_becomes_background_job(self):
        make_claim(self.refs)
        r = self.client.post(reverse('claims_export'), {'list': 'all'})
        self.assertEqual(r.status_code, 202)
        job = ExportJob.objects.get(pk=r.json()['job'])
        self.assertEqual(job.state, 'done')  # ImmediateBackend in tests
        self.assertEqual(job.row_count, 1)
        status = self.client.get(reverse('export_status', args=[job.pk]), HTTP_ACCEPT='application/json')
        self.assertEqual(status.json()['state'], 'done')
        self.assertEqual(self.client.get(reverse('export_download', args=[job.pk])).status_code, 200)
        self.assertTrue(Notification.objects.filter(user=self.user, kind='export').exists())
        other = make_user('other', 'Sub-Admin', 'PF8')
        self.client.force_login(other)
        self.assertEqual(self.client.get(reverse('export_download', args=[job.pk])).status_code, 404)


# ============================================================================
# Reports
# ============================================================================
class ReportTests(Base):
    def test_summary_and_report_functions(self):
        make_claim(self.refs, reg='P1')
        make_claim(self.refs, reg='C1', status='Closed', date_dv_issued=TODAY - D(days=3))
        make_claim(self.refs, reg='C2', status='Closed', sub_status='Rejected')
        reports.rebuild_summary()
        self.assertTrue(ClaimMonthlySummary.objects.exists())
        f = reports.ReportFilters.from_request({'range': 'custom', 'from': str(TODAY - D(days=40)),
                                                'to': str(TODAY)})
        uw = reports.underwriter_report(f)
        row = uw['rows'][0]
        self.assertEqual((row['total'], row['closed'], row['pending']), (3, 2, 1))
        self.assertEqual(row['settlement_ratio'], 50.0)
        trends = reports.trends_report(f)
        self.assertEqual(sum(trends['lodged']), 3)
        self.assertEqual(sum(trends['closed']), 2)
        kpis = {k['key']: k for k in reports.dashboard_kpis()}
        self.assertEqual(kpis['pending']['value'], 1)

    def test_summary_refreshes_after_save(self):
        claim = make_claim(self.refs)
        reports.rebuild_summary()
        with self.captureOnCommitCallbacks(execute=True):
            services.update_claim(claim.pk, {'status': 'Closed', 'sub_status': 'Paid',
                                             'closure_date': str(TODAY)}, self.user)
        self.assertEqual(sum(ClaimMonthlySummary.objects.values_list('closed', flat=True)), 1)

    def test_filters_parse_safely(self):
        f = reports.ReportFilters.from_request({'range': 'custom', 'from': 'bad', 'category': 'Nope'})
        self.assertEqual(f.preset, 'year')
        self.assertEqual(f.category, '')


# ============================================================================
# Management commands
# ============================================================================
class CommandTests(Base):
    def test_rebuild_report_summary(self):
        make_claim(self.refs)
        call_command('rebuild_report_summary', verbosity=0)
        self.assertTrue(ClaimMonthlySummary.objects.exists())

    def test_scheduled_jobs_are_idempotent(self):
        handler_user = make_user('h', 'Sub-Admin', 'PF4')
        Handler.objects.filter(name='H1').update(user=handler_user)
        make_claim(self.refs, intimation_date=TODAY - D(days=20), date_of_loss=TODAY - D(days=21))
        call_command('run_scheduled_jobs', verbosity=0)
        call_command('run_scheduled_jobs', verbosity=0)
        self.assertEqual(Notification.objects.filter(user=handler_user, kind='overdue').count(), 1)
        self.assertTrue(JobRun.objects.filter(name='nightly').exists())


# ============================================================================
# JSON API compatibility
# ============================================================================
class ApiTests(Base):
    def test_detail_view_and_search(self):
        claim = make_claim(self.refs)
        r = self.client.get(reverse('claim_detail_api', args=[claim.id]))
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.json()['handler'], 'H1')
        self.assertEqual(self.client.get(reverse('view_claims')).json()['count'], 1)
        self.assertEqual(self.client.get(reverse('search_claim', args=['john'])).status_code, 200)
        self.assertEqual(self.client.get(reverse('search_claim', args=['zzz'])).status_code, 404)

    def test_legacy_urls_redirect(self):
        r = self.client.get('/pending-motor-claims/')
        self.assertEqual(r.status_code, 301)
        self.assertEqual(r['Location'], reverse('claims_list', args=['motor']))
