"""
URL configuration for EBIL_CLAIMS project.

All claim pages and claim APIs live under /Home/. Old URLs (un-prefixed pages,
the report pages whose paths contained '&', and the per-category pages)
permanently redirect to their new location so bookmarks keep working.
"""
from django.contrib import admin
from django.urls import include, path
from django.views.generic import RedirectView

from user_accounts import views as account_views


def _legacy(old, pattern_name, **kwargs):
    return path(old, RedirectView.as_view(pattern_name=pattern_name, permanent=True, query_string=True), kwargs)


legacy_redirects = []
for prefix in ('', 'Home/'):
    legacy_redirects += [
        _legacy(f'{prefix}reports&analysis/underwriter-performance/', 'reports_underwriters'),
        _legacy(f'{prefix}report&analysis/claims-data', 'reports_claims'),
        _legacy(f'{prefix}reports&analysis/trends', 'reports_trends'),
    ]
legacy_redirects += [
    _legacy('pending-motor-claims/', 'claims_list', slug='motor'),
    _legacy('pending-non-motor-claims/', 'claims_list', slug='non-motor'),
    _legacy('pending-credit-life-claims/', 'claims_list', slug='credit-life'),
    _legacy('legal-claims/', 'legal_claims_page'),
]

urlpatterns = legacy_redirects + [
    path('admin/', admin.site.urls),
    path('Home/', include('claim_handling.urls')),
    path('login/', account_views.login_page, name='login_page'),
    path('logout/', account_views.logout_view, name='logout'),
    path('', RedirectView.as_view(pattern_name='dashboard', permanent=False), name='root'),
    path('', include('core.urls')),
    path('', include('user_accounts.urls')),
]

# Error pages: Django renders 400.html, 403.html and 404.html; 500 uses a view
# so the page can show the request ID for support.
handler500 = 'core.views.server_error'
