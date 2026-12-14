
from django import forms
from django.contrib.auth import get_user_model
from django.contrib.auth.forms import UserCreationForm

from app.models import phone_validator


User = get_user_model()



class MerchantRegisterForm(UserCreationForm):
    first_name = forms.CharField(max_length=150, required=True, widget=forms.TextInput(attrs={'placeholder': 'Nama depan', 'autocomplete': 'given-name'}))
    last_name = forms.CharField(max_length=150, required=False, widget=forms.TextInput(attrs={'placeholder': 'Nama belakang', 'autocomplete': 'family-name'}))
    email = forms.EmailField(required=True, widget=forms.EmailInput(attrs={'placeholder': 'nama@email.com', 'autocomplete': 'email'}))
    phone = forms.CharField(max_length=25, required=True, validators=[phone_validator], widget=forms.TextInput(attrs={'placeholder': '+6281234567890', 'autocomplete': 'tel', 'type': 'tel'}))
    password1 = forms.CharField(required=True, strip=False, widget=forms.PasswordInput(attrs={'placeholder': 'Masukkan password', 'autocomplete': 'new-password'}))
    password2 = forms.CharField(required=True, strip=False, widget=forms.PasswordInput(attrs={'placeholder': 'Konfirmasi password', 'autocomplete': 'new-password'}))
    terms = forms.BooleanField(required=True)

    class Meta:
        model = User
        fields = ('first_name', 'last_name', 'email')

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Email sudah terdaftar.')

        return email
