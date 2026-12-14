
from django.shortcuts import render, redirect
from django.contrib import messages
from django.views.decorators.http import require_http_methods

from app.forms import MerchantRegisterForm
from app.services.authentication import register_merchant

@require_http_methods(['GET', 'POST'])
def register_view(request):

    if request.method == 'POST':
        form = MerchantRegisterForm(request.POST)

        if form.is_valid():
            register_merchant(form)

            messages.success(
                request,
                'Registrasi berhasil. Akun Anda telah dibuat.'
            )

            return redirect('app:register')

    else:
        form = MerchantRegisterForm()

    context = {
        'form': form,
        'page_title': 'Buat Akun',
    }

    return render(
        request,
        'authentication/register.html',
        context
    )
