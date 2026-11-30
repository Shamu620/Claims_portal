from django.contrib.auth import logout
from django.contrib import messages
from django.core.exceptions import ObjectDoesNotExist
from django.http import JsonResponse
from django.shortcuts import redirect
from django.urls import reverse
from django.utils import timezone


class ForcePasswordChangeMiddleware:
    """Users holding a temporary password must change it before doing anything else.

    The flag lives in the database (MoreUserDetails.must_change_password), so
    closing the tab or navigating away does not skip the forced change.
    Expired temporary passwords log the user out.
    """

    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        user = getattr(request, 'user', None)
        if user is not None and user.is_authenticated:
            try:
                details = user.more_user_details
            except (ObjectDoesNotExist, AttributeError):
                details = None

            if details is not None and details.must_change_password:
                expires = details.temporary_password_expires_at
                if expires and timezone.now() > expires:
                    logout(request)
                    messages.error(request, "Your temporary password has expired. "
                                            "Please request a new one with 'Forgot password'.")
                    return redirect('login_page')

                allowed = {
                    reverse('first_time_password_change'),
                    reverse('logout'),
                    reverse('login_page'),
                }
                path = request.path
                if path not in allowed and not path.startswith('/static/'):
                    if path.startswith('/api/') or '/api/' in path:
                        return JsonResponse({"error": "You must change your temporary password first."}, status=403)
                    return redirect('first_time_password_change')

        return self.get_response(request)
