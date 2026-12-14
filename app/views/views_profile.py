from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.contrib.auth.forms import PasswordChangeForm
from django.shortcuts import redirect, render
from django.views.decorators.cache import never_cache
from django.views.decorators.csrf import csrf_protect
from django.views.decorators.debug import sensitive_post_parameters
from django.views.decorators.http import require_http_methods

from app.forms import AccountDetailsForm
from .dashboard_context import dashboard_context


@sensitive_post_parameters('old_password', 'new_password1', 'new_password2')
@never_cache
@login_required
@csrf_protect
@require_http_methods(['GET', 'POST'])
def profile_view(request):
    action = request.POST.get('action') if request.method == 'POST' else None
    details_form = AccountDetailsForm(request.POST if action == 'details' else None, instance=request.user)
    password_form = None

    if action == 'details' and details_form.is_valid():
        if details_form.has_changed():
            details_form.save(commit=False).save(update_fields=details_form.changed_data)
            messages.success(request, 'Nama akun berhasil disimpan.')
        return redirect('app:profile')

    if request.user.has_usable_password():
        password_form = PasswordChangeForm(request.user, request.POST if action == 'password' else None)
        if action == 'password' and password_form.is_valid():
            user = password_form.save()
            update_session_auth_hash(request, user)
            messages.success(request, 'Password berhasil diperbarui.')
            return redirect('app:profile')

    context = dashboard_context(request.user, None, 'profile', require_store=False)
    context.update(details_form=details_form, password_form=password_form)
    return render(request, 'dashboard/profile.html', context)
