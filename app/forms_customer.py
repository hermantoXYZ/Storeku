from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.password_validation import password_validators_help_text_html, validate_password

from app.models import phone_validator


class CustomerRegisterForm(forms.Form):
    first_name = forms.CharField(label='Nama depan', max_length=150, widget=forms.TextInput(attrs={'autocomplete': 'given-name'}))
    last_name = forms.CharField(label='Nama belakang', max_length=150, required=False, widget=forms.TextInput(attrs={'autocomplete': 'family-name'}))
    email = forms.EmailField(label='Email', max_length=254, widget=forms.EmailInput(attrs={'autocomplete': 'email'}))
    phone = forms.CharField(label='Nomor telepon', max_length=25, required=False, validators=[phone_validator], widget=forms.TextInput(attrs={'type': 'tel', 'autocomplete': 'tel'}))
    password1 = forms.CharField(label='Password', strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}), help_text=password_validators_help_text_html)
    password2 = forms.CharField(label='Konfirmasi password', strip=False, widget=forms.PasswordInput(attrs={'autocomplete': 'new-password'}))

    def clean_email(self):
        return self.cleaned_data['email'].lower()

    def clean(self):
        data = super().clean()
        password = data.get('password1')
        if password and data.get('password2') and password != data['password2']:
            self.add_error('password2', 'Konfirmasi password tidak sesuai.')
        if password:
            user = get_user_model()(first_name=data.get('first_name', ''), last_name=data.get('last_name', ''), email=data.get('email', ''))
            try:
                validate_password(password, user=user)
            except forms.ValidationError as error:
                self.add_error('password1', error)
        return data
