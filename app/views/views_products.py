from functools import partial

from django.contrib import messages
from django.core.paginator import Paginator
from django.db import transaction
from django.db.models import Prefetch
from django.shortcuts import get_object_or_404, redirect, render

from app.decorators_merchant import merchant_required
from app.forms import ProductFilterForm, ProductForm
from app.models import ProductImage, ProductTag


def _save_product(form):
    product = form.save(commit=False)
    uploaded = []

    try:
        with transaction.atomic():
            product.save()
            form.save_m2m()

            for gambar in form.cleaned_data['gambar']:
                image = ProductImage(product=product)
                image.gambar.save(gambar.name, gambar, save=False)
                uploaded.append(image.gambar)
                image.save()

            for image in form.cleaned_data['hapus_gambar']:
                transaction.on_commit(partial(image.gambar.storage.delete, image.gambar.name), robust=True)
                image.delete()
    except Exception:
        for file in uploaded:
            file.storage.delete(file.name)
        raise

    return product


@merchant_required('products', permission='can_view_products')
def product_list_view(request, context):
    store = context['store']
    search = request.GET.get('q', '').strip()[:150]
    filters = ProductFilterForm(request.GET, store=store)
    products = store.products.select_related('kategori').prefetch_related(
        Prefetch('images', queryset=ProductImage.objects.all()[:1], to_attr='cover_images'),
        Prefetch('tags', queryset=ProductTag.objects.filter(store=store)),
    )
    if search:
        products = products.filter(nama_product__icontains=search)

    if filters.is_valid():
        if filters.cleaned_data['kategori']:
            products = products.filter(kategori=filters.cleaned_data['kategori'])
        if filters.cleaned_data['tag']:
            products = products.filter(tags=filters.cleaned_data['tag'])
    else:
        products = products.none()

    context.update({
        'search': search,
        'filters': filters,
        'page': Paginator(products, 20).get_page(request.GET.get('page')),
    })
    return render(request, 'dashboard/products.html', context)


@merchant_required('products', permission='can_manage_store', methods=('GET', 'POST'))
def product_add_view(request, context):
    store = context['store']
    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES, store=store)
        if form.is_valid():
            product = _save_product(form)
            messages.success(request, f'Produk "{product.nama_product}" berhasil ditambahkan.')
            return redirect('app:product_list', store_slug=store.slug)
    else:
        form = ProductForm(store=store)

    context.update({'heading': 'Tambah produk', 'form': form})
    return render(request, 'dashboard/product_form.html', context)


@merchant_required('products', permission='can_manage_store', methods=('GET', 'POST'))
def product_edit_view(request, context, product_id):
    store = context['store']
    product = get_object_or_404(store.products, pk=product_id)
    if request.method == 'POST':
        form = ProductForm(request.POST, request.FILES, instance=product, store=store)
        if form.is_valid():
            if form.has_changed():
                _save_product(form)
                messages.success(request, f'Produk "{product.nama_product}" berhasil diperbarui.')
            return redirect('app:product_edit', store_slug=store.slug, product_id=product.pk)
    else:
        form = ProductForm(instance=product, store=store)

    context.update({'heading': 'Edit produk', 'product': product, 'form': form})
    return render(request, 'dashboard/product_form.html', context)
