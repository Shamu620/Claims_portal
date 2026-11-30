"""
URL configuration for EBIL_CLAIMS project.

All claim pages and claim APIs live under /Home/ (exactly one URL each).
Old URLs (un-prefixed pages, and the report pages whose paths contained '&')
permanently redirect to their new location so bookmarks keep working.
"""
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from user_accounts import views as account_views


def _legacy(old, pattern_name):
    return path(old, RedirectView.as_view(pattern_name=pattern_name, permanent=True, query_string=True))


legacy_redirects = []
for prefix in ('', 'Home/'):
    legacy_redirects += [
        _legacy(f'{prefix}reports&analysis/underwriter-performance/', 'reports_underwriter_performance_page'),
        _legacy(f'{prefix}report&analysis/claims-data', 'reports_claims_data_page'),
        _legacy(f'{prefix}reports&analysis/trends', 'reports_trends_page'),
    ]
legacy_redirects += [
    _legacy('pending-motor-claims/', 'motor_claims_page'),
    _legacy('pending-non-motor-claims/', 'non_motor_claims_page'),
    _legacy('pending-credit-life-claims/', 'credit_life_claims_page'),
    _legacy('legal-claims/', 'legal_claims_page'),
]

urlpatterns = legacy_redirects + [
    path('admin/', admin.site.urls),
    path('Home/', include('claim_handling.urls')),
    path('login/', account_views.login_page, name='login_page'),
    path('logout/', account_views.logout_view, name='logout'),
    path('', RedirectView.as_view(pattern_name='pending_claims_page', permanent=False), name='root'),
    path('', include('user_accounts.urls')),
]

# Error pages: Django's default handlers render 400.html, 403.html, 404.html and
# 500.html from claim_handling/templates when DEBUG is False.
