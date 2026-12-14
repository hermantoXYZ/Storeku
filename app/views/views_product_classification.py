from django.contrib import messages
from django.core.paginator import Paginator
from django.db import IntegrityError, transaction
from django.http import Http404
from django.shortcuts import get_object_or_404, redirect, render

from app.decorators_merchant import merchant_required
from app.forms import ProductCategoryForm, ProductTagForm


@merchant_required('product_classification', permission='can_manage_store', methods=('GET', 'POST'))
def product_classification_view(request, context, kind, entry_id=None):
    store = context['store']
    if kind == 'category':
        entries = store.product_categories.all()
        form_class = ProductCategoryForm
        label = 'Kategori'
    elif kind == 'tag':
        entries = store.product_tags.all()
        form_class = ProductTagForm
        label = 'Tag'
    else:
        raise Http404

    entry = get_object_or_404(entries, pk=entry_id) if entry_id else None
    instance = entry if entry else entries.model(store=store)
    if request.method == 'POST':
        if entry and request.POST.get('action') == 'delete':
            entry.delete()
            messages.success(request, f'{label} berhasil dihapus.')
            return redirect('app:product_classification', store_slug=store.slug, kind=kind)

        form = form_class(request.POST, instance=instance)
        if form.is_valid():
            try:
                with transaction.atomic():
                    form.save()
            except IntegrityError:
                if not entries.filter(name__iexact=form.cleaned_data['name']).exclude(pk=instance.pk).exists():
                    raise
                form.add_error('name', 'Nama ini sudah digunakan di toko ini.')
            else:
                messages.success(request, f'{label} berhasil disimpan.')
                return redirect('app:product_classification', store_slug=store.slug, kind=kind)
    else:
        form = form_class(instance=instance)

    context.update({
        'kind': kind,
        'label': label,
        'entry': entry,
        'form': form,
        'page': Paginator(entries, 25).get_page(request.GET.get('page')),
    })
    return render(request, 'dashboard/product_classification.html', context)
