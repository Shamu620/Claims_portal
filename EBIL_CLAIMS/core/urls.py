from django.urls import path

from . import views

urlpatterns = [
    path('profile/', views.profile, name='profile'),
    path('preferences/', views.preferences, name='preferences'),
    path('saved-views/', views.saved_view_create, name='saved_view_create'),
    path('saved-views/<int:pk>/delete/', views.saved_view_delete, name='saved_view_delete'),
    path('notifications/', views.notifications, name='notifications'),
    path('notifications/read/', views.notifications_read, name='notifications_read'),
    path('notifications/<int:pk>/', views.notification_open, name='notification_open'),
    path('session/keepalive/', views.session_keepalive, name='session_keepalive'),
    path('api/client-errors/', views.client_error_report, name='client_error_report'),
    path('2fa/setup/', views.two_factor_setup, name='two_factor_setup'),
    path('2fa/verify/', views.two_factor_verify, name='two_factor_verify'),
]
