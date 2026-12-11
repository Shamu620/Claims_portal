"""Claims list and claim drawer views (views/claims.py): options, sorting, chips, drawer tabs."""
from django.urls import reverse

from core.models import UserPreference

from . import queries, services
from .tests import TODAY, Base, make_claim


class ClaimsListViewTests(Base):
    def setUp(self):
        super().setUp()
        self.pending = make_claim(self.refs, reg='P1')
        self.closed = make_claim(self.refs, reg='C1', status='Closed')

    def _list(self, slug='motor', **params):
        r = self.client.get(reverse('claims_list', args=[slug]), params)
        self.assertEqual(r.status_code, 200)
        return r.context

    def test_unknown_list_is_404(self):
        self.assertEqual(self.client.get(reverse('claims_list', args=['nope'])).status_code, 404)

    def test_remembered_columns_are_used_and_unknown_ones_dropped(self):
        UserPreference.objects.create(
            user=self.user, data={'columns': {'motor': ['name_of_insured', 'status', 'bogus']}})
        self.assertEqual(self._list()['columns'], ('name_of_insured', 'status'))

    def test_remembered_columns_that_are_all_invalid_fall_back_to_the_defaults(self):
        UserPreference.objects.create(user=self.user, data={'columns': {'motor': ['bogus']}})
        self.assertEqual(self._list()['columns'], queries.LISTS['motor'].columns)

    def test_sort_links_toggle_direction(self):
        def link_for(ctx, key):
            return next(link for link in ctx['sort_links'] if link['col'].key == key)

        col_sort = queries.COLUMNS['name_of_insured'].sort
        ascending = link_for(self._list(sort=col_sort), 'name_of_insured')
        self.assertEqual((ascending['sort'], ascending['aria']), (f'-{col_sort}', 'ascending'))
        descending = link_for(self._list(sort=f'-{col_sort}'), 'name_of_insured')
        self.assertEqual((descending['sort'], descending['aria']), (col_sort, 'descending'))
        # Unsortable columns get no link at all.
        unsortable = [link for link in self._list()['sort_links'] if not link['col'].sort]
        self.assertTrue(all(link['sort'] is None for link in unsortable))

    def test_sub_status_choices_follow_the_status_filter(self):
        self.assertEqual(self._list(status='Pending')['options']['sub_statuses'],
                         ['Pending with underwriter', 'Pending with client'])
        self.assertEqual(self._list(status='Closed')['options']['sub_statuses'], ['Paid', 'Rejected'])
        self.assertEqual(len(self._list(status='all')['options']['sub_statuses']), 4)

    def test_filtering_by_an_inactive_value_keeps_it_selectable(self):
        self.refs['branch2'].is_active = False
        self.refs['branch2'].save()
        options = self._list(branch='Mombasa')['options']
        self.assertIn('Mombasa', options['branches'])

    def test_filter_chips_have_readable_labels_and_remove_links(self):
        ctx = self._list('all', status='all', age='over', category='Motor', mine='1')
        chips = {c['key']: c for c in ctx['chips']}
        self.assertEqual(chips['status']['value'], 'All statuses')
        self.assertEqual(chips['age']['value'], 'Over 15 days')
        self.assertEqual(chips['mine']['value'], 'To me')
        self.assertEqual(chips['category']['value'], 'Motor')
        # Removing the status chip goes back to the default (Pending), not to "all".
        self.assertIn('status=Pending', chips['status']['remove_qs'])
        self.assertNotIn('age=', chips['age']['remove_qs'])

    def test_category_lists_do_not_show_a_category_chip(self):
        ctx = self._list('motor', category='Motor')
        self.assertFalse([c for c in ctx['chips'] if c['key'] == 'category'])

    def test_broken_page_cursor_redirects_to_the_first_page(self):
        r = self.client.get(reverse('claims_list', args=['motor']), {'after': '%%%', 'status': 'Pending'})
        self.assertEqual(r.status_code, 302)
        self.assertNotIn('after=', r['Location'])
        self.assertIn('status=Pending', r['Location'])

    def test_table_only_refresh(self):
        r = self.client.get(reverse('claims_list', args=['motor']),
                            headers={'HX-Request': 'true', 'HX-Target': 'table-region'})
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'claims/_table.html')
        self.assertTemplateNotUsed(r, 'claims/list.html')

    def test_open_param_opens_the_claim_drawer(self):
        ctx = self._list(open=str(self.pending.pk))
        self.assertTrue(ctx['drawer_autoopen'])
        self.assertEqual(ctx['claim'].pk, self.pending.pk)

    def test_open_param_for_a_missing_claim_is_ignored(self):
        ctx = self._list(open='999999')
        self.assertNotIn('drawer_autoopen', ctx)


class ClaimDrawerViewTests(Base):
    def setUp(self):
        super().setUp()
        self.claim = make_claim(self.refs, reg='D1')
        with self.captureOnCommitCallbacks(execute=True):
            services.update_claim(self.claim.pk, {'name_of_insured': 'Jane Roe'}, self.user)
            services.update_claim(self.claim.pk, {'status': 'Closed', 'sub_status': 'Paid',
                                                  'closure_date': str(TODAY)}, self.user)

    def test_missing_claim_is_404_everywhere(self):
        for name in ('claim_detail', 'claim_history', 'claim_print', 'claim_edit'):
            with self.subTest(view=name):
                self.assertEqual(self.client.get(reverse(name, args=[999999])).status_code, 404)

    def test_history_tab_groups_changes_per_save(self):
        r = self.client.get(reverse('claim_detail', args=[self.claim.pk]), {'tab': 'history'})
        self.assertEqual(r.status_code, 200)
        self.assertEqual(r.context['tab'], 'history')
        groups = r.context['history']
        self.assertEqual(len(groups), 2)  # one group per save (the helper creates without history)
        changed = {entry.field for group in groups for entry in group['changes']}
        self.assertIn('name_of_insured', changed)
        self.assertTrue(all(group['user'] for group in groups))

    def test_unknown_tab_falls_back_to_details(self):
        r = self.client.get(reverse('claim_detail', args=[self.claim.pk]), {'tab': 'nonsense'})
        self.assertEqual(r.context['tab'], 'details')

    def test_history_view_and_print_view(self):
        r = self.client.get(reverse('claim_history', args=[self.claim.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTrue(r.context['history'])
        r = self.client.get(reverse('claim_print', args=[self.claim.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertTemplateUsed(r, 'claims/print.html')
        self.assertLessEqual(len(r.context['history']), 10)
