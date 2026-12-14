from functools import partial, wraps

from django.core.exceptions import PermissionDenied
from django.http import HttpResponseNotAllowed
from django.shortcuts import redirect
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect


def is_platform_admin(user):
    return user.is_authenticated and user.is_active and user.is_staff and user.is_superuser


def admin_required(view=None, *, methods=('GET', 'HEAD')):
    if view is None:
        return partial(admin_required, methods=methods)

    @wraps(view)
    def protected_view(request, *args, **kwargs):
        if not request.user.is_authenticated:
            return redirect('app:admin_login')
        if not is_platform_admin(request.user):
            raise PermissionDenied
        if request.method not in methods:
            return HttpResponseNotAllowed(methods)
        return view(request, *args, **kwargs)

    return never_cache(csrf_protect(protected_view))
