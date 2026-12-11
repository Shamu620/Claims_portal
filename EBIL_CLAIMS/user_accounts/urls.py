from django.urls import path

from user_accounts import management_views, views

urlpatterns = [
    # ===================PAGES======================
    path('user-management/', management_views.user_management_page, name='user_management_page'),
    path('user-management/new/', management_views.user_new, name='user_new'),
    path('user-management/<int:user_id>/', management_views.user_drawer, name='user_drawer'),
    path('user-management/<int:user_id>/reset-password/', management_views.user_reset_password,
         name='user_reset_password'),
    path('user-management/<int:user_id>/active/', management_views.user_set_active, name='user_set_active'),
    path('user-management/<int:user_id>/delete/', management_views.user_delete, name='user_delete'),
    path('admin-contacts-page/', views.admin_contacts_page, name='admin_contacts_page'),
    path('recover-password/', views.recover_password_send_otp, name='forgot_password_page'),
    path('admin-directory-page/', management_views.admin_directory_page, name='admin_directory_page'),
    path('first-time-password-change/', views.first_time_password_change, name='first_time_password_change'),
    path('change-password/', views.change_password, name='change_password'),
    path('change-password/incorrect/', views.change_password_incorrect, name='change_password_incorrect'),
    path('password-changed/', views.password_change_done, name='password_change_done'),

    # ====================APIs=====================
    path('api/create-user/', management_views.create_user, name='create_user'),
    path('api/update-user/<int:user_id>/', management_views.update_user, name='update_user'),
    path('api/delete-user/<int:user_id>/', management_views.delete_user, name='delete_user'),
    # Old URL kept for compatibility; the PF segment is ignored.
    path('api/delete-user/<int:user_id>/<str:pf>/', management_views.delete_user, name='delete_user_legacy'),
    path('api/fetch-all-users/', management_views.fetch_all_users, name='fetch_all_users'),
    path('api/get-user-name-initials/', views.get_user_name_initials, name='get_user_name_initials'),
    path('api/confirm-otp/', views.recover_password_confirm_otp, name='api_confirm_otp'),
]
