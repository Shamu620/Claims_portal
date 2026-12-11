"""Dashboard and Reports & Analysis pages (views/insight.py), end to end over HTTP."""
import io

import openpyxl
from django.urls import reverse

from . import reports
from .tests import TODAY, Base, D, make_claim, make_user
from .views import insight


class ChartHelperTests(Base):
    def test_nice_max_rounds_up_to_a_readable_axis(self):
        self.assertEqual(insight._nice_max(0), 1)
        self.assertEqual(insight._nice_max(-3), 1)
        self.assertEqual(insight._nice_max(7), 10)     # step 5 -> 10
        self.assertEqual(insight._nice_max(20), 20)
        self.assertEqual(insight._nice_max(130), 150)  # first step with 4 x step >= 130 is 50
        self.assertEqual(insight._nice_max(10 ** 6), 10 ** 6)  # beyond the table: unchanged

    def test_line_chart_geometry(self):
        chart = insight._line_chart(['Jan', 'Feb', 'Mar'], [('a', 'A', [0, 5, 10]), ('b', 'B', [None, 2, 4])])
        self.assertEqual(len(chart['series']), 2)
        first = chart['series'][0]
        self.assertEqual(len(first['dots']), 3)
        self.assertEqual(first['dots'][0]['x'], insight.PAD_L)                   # first point on the left edge
        self.assertEqual(first['dots'][-1]['x'], insight.LINE_W - insight.PAD_R)  # last point on the right edge
        self.assertTrue(first['area'].startswith(f'{insight.PAD_L},'))
        self.assertEqual([g['value'] for g in chart['grid']], [0, 2, 5, 7, 10])
        self.assertEqual([x['label'] for x in chart['xlabels']], ['Jan', 'Feb', 'Mar'])

    def test_line_chart_single_point_is_centred(self):
        chart = insight._line_chart(['Jan'], [('a', 'A', [3])])
        plot_w = insight.LINE_W - insight.PAD_L - insight.PAD_R
        self.assertEqual(chart['series'][0]['dots'][0]['x'], round(insight.PAD_L + plot_w / 2, 1))

    def test_sparkline_skips_gaps(self):
        self.assertEqual(insight._sparkline([]), '')
        self.assertEqual(insight._sparkline([None, None]), '')
        points = insight._sparkline([0, None, 100]).split(' ')
        self.assertEqual(len(points), 2)  # the gap is skipped
        self.assertEqual(points[0], '2.0,22.0')   # 0 % sits at the bottom
        self.assertEqual(points[1], '94.0,2.0')   # 100 % at the top, right edge

    def test_tone_thresholds(self):
        self.assertEqual(insight._tone(None), 'neutral')
        self.assertEqual(insight._tone(90), 'success')
        self.assertEqual(insight._tone(60), 'warning')
        self.assertEqual(insight._tone(10), 'danger')
        # Lower is better (e.g. rejection rate)
        self.assertEqual(insight._tone(5, good=20, ok=10, higher_is_better=False), 'success')
        self.assertEqual(insight._tone(15, good=20, ok=10, higher_is_better=False), 'warning')
        self.assertEqual(insight._tone(50, good=20, ok=10, higher_is_better=False), 'danger')


class InsightPageTests(Base):
    def setUp(self):
        super().setUp()
        make_claim(self.refs, reg='P1')
        make_claim(self.refs, reg='P2', category='Motor')
        make_claim(self.refs, category='Non_Motor')
        make_claim(self.refs, reg='C1', status='Closed', date_dv_issued=TODAY - D(days=3))
        make_claim(self.refs, reg='C2', status='Closed', sub_status='Rejected')
        reports.rebuild_summary()
        self.range = {'range': 'custom', 'from': str(TODAY - D(days=40)), 'to': str(TODAY)}

    # ---- Dashboard ----------------------------------------------------------
    def test_dashboard_shows_kpis_chart_and_work(self):
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 200)
        ctx = r.context
        kpis = {k['key']: k['value'] for k in ctx['kpis']}
        self.assertEqual(kpis['pending'], 3)
        self.assertEqual(len(ctx['chart']['series']), 2)
        self.assertIn('claims were lodged and', ctx['chart_summary'])
        # Work-bucket percentages are computed and never divide by zero.
        for bucket in ctx['work']['buckets']:
            self.assertGreaterEqual(bucket['pct'], 0)
        self.assertTrue(ctx['can_create'])

    def test_dashboard_on_an_empty_database(self):
        from .models import Claim
        Claim.objects.all().delete()
        reports.rebuild_summary()
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(all(b['pct'] == 0 for b in r.context['work']['buckets']))

    def test_viewer_cannot_create_from_the_dashboard(self):
        viewer = make_user('viewer', role='Viewer', pf='PF9')
        self.client.force_login(viewer)
        r = self.client.get(reverse('dashboard'))
        self.assertEqual(r.status_code, 200)
        self.assertFalse(r.context['can_create'])

    def test_dashboard_rejects_post(self):
        self.assertEqual(self.client.post(reverse('dashboard')).status_code, 405)

    def test_signed_out_users_are_sent_to_login(self):
        self.client.logout()
        r = self.client.get(reverse('reports_underwriters'))
        self.assertEqual(r.status_code, 302)
        self.assertIn(reverse('login_page'), r['Location'])

    # ---- Underwriter performance -------------------------------------------
    def test_underwriter_report(self):
        r = self.client.get(reverse('reports_underwriters'), self.range)
        self.assertEqual(r.status_code, 200)
        row = r.context['rows'][0]
        self.assertEqual((row['total'], row['closed'], row['pending']), (5, 2, 3))
        self.assertIn('spark_points', row)
        self.assertIn(row['ratio_tone'], ('success', 'warning', 'danger', 'neutral'))
        self.assertIn(row['reject_tone'], ('success', 'warning', 'danger', 'neutral'))
        self.assertIn(r.context['total_tone'], ('success', 'warning', 'danger', 'neutral'))
        self.assertEqual(r.context['tab'], 'reports_underwriters')
        self.assertTrue(r.context['can_export'])

    def test_custom_range_without_dates_shows_the_date_inputs(self):
        r = self.client.get(reverse('reports_underwriters'), {'range': 'custom'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['filters'].preset, 'custom')

    # ---- Trends -------------------------------------------------------------
    def test_trends_report(self):
        r = self.client.get(reverse('reports_trends'), self.range)
        self.assertEqual(r.status_code, 200)
        charts, summaries = r.context['charts'], r.context['summaries']
        self.assertEqual(sum(charts['lodged']), 5)
        self.assertEqual(sum(charts['closed']), 2)
        self.assertLessEqual(len(charts['per_underwriter']), 8)
        self.assertIn('Claims lodged per month', summaries['lodged_closed'])
        self.assertIn('Settlement ratio per month', summaries['settlement'])
        self.assertIn('Average DV turnaround per month', summaries['tat'])
        self.assertTrue(summaries['per_uw'])

    def test_trends_with_no_data_says_so(self):
        far = {'range': 'custom', 'from': '2001-01-01', 'to': '2001-03-31'}
        r = self.client.get(reverse('reports_trends'), far)
        self.assertEqual(r.status_code, 200)
        self.assertIn('No data in this period', r.context['summaries']['settlement'])

    # ---- Claims data --------------------------------------------------------
    def test_claims_data_report(self):
        r = self.client.get(reverse('reports_claims'), self.range)
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'reports/claims.html')
        # The date range comes from the range selector, so no duplicate date chips.
        self.assertFalse([c for c in r.context['chips'] if c['key'] in ('date_from', 'date_to')])
        self.assertIn('date_from=', r.context['export_query'])
        self.assertIn('underwriters', r.context['options'])

    def test_claims_data_table_only_refresh(self):
        r = self.client.get(reverse('reports_claims'), self.range,
                            headers={'HX-Request': 'true', 'HX-Target': 'table-region'})
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'claims/_table.html')
        self.assertTemplateNotUsed(r, 'reports/claims.html')

    def test_claims_data_ignores_a_broken_page_cursor(self):
        r = self.client.get(reverse('reports_claims'), {**self.range, 'after': 'not-a-real-cursor'})
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'reports/claims.html')

    # ---- XLSX downloads -----------------------------------------------------
    def _sheet(self, response):
        self.assertEqual(response.status_code, 200)
        self.assertIn('attachment', response['Content-Disposition'])
        body = b''.join(response.streaming_content)
        return openpyxl.load_workbook(io.BytesIO(body)).active

    def test_underwriter_download(self):
        ws = self._sheet(self.client.get(reverse('reports_data', args=['underwriters']), self.range))
        rows = list(ws.iter_rows(values_only=True))
        self.assertEqual(rows[0][0], 'Underwriter')
        self.assertEqual(rows[1][0], 'UW1')
        self.assertEqual(rows[1][1], 5)

    def test_trend_downloads(self):
        expected_headers = {
            'lodged-closed': ('Month', 'Lodged', 'Closed'),
            'settlement': ('Month', 'Settlement ratio (%)'),
            'tat': ('Month', 'Avg. DV turnaround (days)'),
        }
        for report, headers in expected_headers.items():
            with self.subTest(report=report):
                ws = self._sheet(self.client.get(reverse('reports_data', args=[report]), self.range))
                self.assertEqual(next(ws.iter_rows(values_only=True))[:len(headers)], headers)
        ws = self._sheet(self.client.get(reverse('reports_data', args=['per-underwriter']), self.range))
        rows = list(ws.iter_rows(values_only=True))
        self.assertEqual(rows[0][0], 'Underwriter')
        self.assertEqual(rows[1][0], 'UW1')

    def test_unknown_report_is_404(self):
        self.assertEqual(self.client.get(reverse('reports_data', args=['nope'])).status_code, 404)

    def test_user_without_a_role_cannot_download(self):
        from django.contrib.auth.models import User
        nobody = User.objects.create_user('norole', password='S3cure-Passw0rd!')
        self.client.force_login(nobody)
        r = self.client.get(reverse('reports_data', args=['underwriters']))
        self.assertIn(r.status_code, (302, 403))
