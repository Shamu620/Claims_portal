from django.urls import path
from django.views.generic import RedirectView

from . import views


def _to(pattern_name, **kwargs):
    return RedirectView.as_view(pattern_name=pattern_name, permanent=True, query_string=True, **kwargs)


urlpatterns = [
    # ---- Dashboard (landing page) -------------------------------------------
    path('', views.dashboard, name='dashboard'),

    # ---- Claims: one list template for every category -----------------------
    path('claims/legal/', views.legal_claims_page, name='legal_claims_page'),
    path('claims/<slug:slug>/', views.claims_list, name='claims_list'),
    path('claim/new/', views.claim_new, name='claim_new'),
    path('claim/duplicates/', views.claim_duplicates, name='claim_duplicates'),
    path('claim/bulk/', views.claims_bulk, name='claims_bulk'),
    path('claim/<int:pk>/', views.claim_detail, name='claim_detail'),
    path('claim/<int:pk>/edit/', views.claim_edit, name='claim_edit'),
    path('claim/<int:pk>/history/', views.claim_history, name='claim_history'),
    path('claim/<int:pk>/print/', views.claim_print, name='claim_print'),
    path('claim/<int:pk>/delete/', views.claim_delete, name='claim_delete'),
    path('search/', views.global_search, name='global_search'),
    path('export/', views.claims_export, name='claims_export'),
    path('exports/<uuid:job_id>/', views.export_status, name='export_status'),
    path('exports/<uuid:job_id>/download/', views.export_download, name='export_download'),

    # ---- Reports: one page with tabs ------------------------------------------
    path('reports/', _to('reports_underwriters'), name='reports'),
    path('reports/underwriters/', views.reports_underwriters, name='reports_underwriters'),
    path('reports/claims/', views.reports_claims, name='reports_claims'),
    path('reports/trends/', views.reports_trends, name='reports_trends'),
    path('reports/<slug:report>/data.xlsx', views.reports_data, name='reports_data'),

    # ---- Administration -------------------------------------------------------
    path('settings/lists/', views.reference_lists, name='reference_lists'),
    path('settings/lists/<slug:kind>/', views.reference_list, name='reference_list'),
    path('settings/lists/<slug:kind>/<int:pk>/', views.reference_item, name='reference_item'),
    path('import/', views.claims_import, name='claims_import'),
    path('import/template.xlsx', views.import_template, name='import_template'),
    path('import/<int:pk>/', views.import_preview, name='import_preview'),

    # ---- JSON API ---------------------------------------------------------------
    path('api/claims/<int:pk>/', views.claim_detail_api, name='claim_detail_api'),
    path('api/update-claim/<int:pk>/', views.update_claim, name='update_claim'),
    path('api/add-new-claim/', views.add_new_claim, name='add_new_motor_claim'),
    path('create_claim/', views.create_claim, name='create_claim'),
    path('api/view_claims/', views.view_claim_api, name='view_claims'),
    path('api/search_claim/<str:search_value>/', views.search_claim, name='search_claim'),

    # ---- Old URLs: permanent redirects so bookmarks keep working --------------
    path('all-pending-claims/', _to('claims_list', ), {'slug': 'all'}, name='pending_claims_page'),
    path('pending-motor-claims/', _to('claims_list'), {'slug': 'motor'}, name='motor_claims_page'),
    path('pending-non-motor-claims/', _to('claims_list'), {'slug': 'non-motor'}, name='non_motor_claims_page'),
    path('pending-credit-life-claims/', _to('claims_list'), {'slug': 'credit-life'},
         name='credit_life_claims_page'),
    path('legal-claims/', _to('legal_claims_page')),
    path('reports-and-analysis/underwriter-performance/', _to('reports_underwriters'),
         name='reports_underwriter_performance_page'),
    path('reports-and-analysis/claims-data/', _to('reports_claims'), name='reports_claims_data_page'),
    path('reports-and-analysis/trends/', _to('reports_trends'), name='reports_trends_page'),
]
