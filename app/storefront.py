from django.conf import settings
from django.http import HttpResponseNotFound
from django.http.request import split_domain_port

from app.models import Store


def public_stores():
    return Store.objects.filter(status='active', merchant__status='active', merchant__user__is_active=True)


def storefront_url(request, store, path='/'):
    _, port = split_domain_port(request.get_host().lower())
    local_port = f':{port}' if settings.DEBUG and port else ''
    scheme = request.scheme if settings.DEBUG else 'https'
    return f'{scheme}://{store.slug}.{settings.STOREFRONT_DOMAIN}{local_port}{path}'


class StorefrontMiddleware:
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        request.store = None
        hostname, _ = split_domain_port(request.get_host().lower())
        suffix = f'.{settings.STOREFRONT_DOMAIN}'
        if hostname.endswith(suffix):
            slug = hostname.removesuffix(suffix)
            if slug not in {'app', 'admin', 'www'}:
                request.store = public_stores().filter(slug=slug).first() if '.' not in slug else None
                if request.store is None:
                    return HttpResponseNotFound('Toko tidak ditemukan atau belum dipublikasikan.')
                request.urlconf = 'app.urls_storefront'
        return self.get_response(request)
