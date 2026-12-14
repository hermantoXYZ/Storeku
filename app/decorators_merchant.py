from functools import wraps

from django.contrib.auth.decorators import login_required
from django.core.exceptions import PermissionDenied
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.http import require_http_methods

from .views.dashboard_context import dashboard_context


def merchant_required(section, *, permission=None, methods=('GET', 'HEAD')):
    def decorator(view):
        @wraps(view)
        def protected_view(request, store_slug=None, **kwargs):
            context = dashboard_context(request.user, store_slug, section)
            if permission is not None and not context[permission]:
                raise PermissionDenied
            return view(request, context, **kwargs)

        return never_cache(csrf_protect(login_required(require_http_methods(methods)(protected_view))))

    return decorator
