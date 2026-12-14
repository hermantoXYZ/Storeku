
from django import forms
from django.contrib.auth import get_user_model
from django.core.files.uploadedfile import UploadedFile
from app.models import Store, phone_validator
from django.contrib.auth.password_validation import validate_password

User = get_user_model()


def validate_store_logo(logo):
    if isinstance(logo, UploadedFile):
        if logo.size > 2 * 1024 * 1024:
            raise forms.ValidationError('Ukuran logo maksimal 2 MB.')
        if logo.image.format not in ('JPEG', 'PNG', 'WEBP'):
            raise forms.ValidationError('Gunakan format JPG, PNG, atau WebP.')
    return logo


class LoginForm(forms.Form):
    email = forms.EmailField(label='Alamat email', max_length=254, widget=forms.EmailInput(attrs={'placeholder': 'nama@email.com', 'autocomplete': 'username'}))
    password = forms.CharField(label='Password', strip=False, widget=forms.PasswordInput(attrs={'placeholder': 'Masukkan password', 'autocomplete': 'current-password'}))
    remember_me = forms.BooleanField(label='Ingat saya', required=False)


class VerifyEmailForm(forms.Form):
    code = forms.RegexField(regex=r'\A[0-9]{6}\Z', min_length=6, max_length=6, label='Kode OTP', error_messages={'invalid': 'Masukkan kode OTP enam digit.'}, widget=forms.TextInput(attrs={'inputmode': 'numeric', 'autocomplete': 'one-time-code', 'pattern': '[0-9]{6}', 'spellcheck': 'false'}))


class StoreRegisterForm(forms.ModelForm):
    name = forms.CharField(max_length=150, required=True, widget=forms.TextInput(attrs={'placeholder': 'Masukkan nama toko'}))
    slug = forms.SlugField(max_length=63, required=True, widget=forms.TextInput(attrs={'placeholder': 'namatoko', 'autocomplete': 'off'}))
    phone = forms.CharField(max_length=25, required=True, validators=[phone_validator], widget=forms.TextInput(attrs={'placeholder': '+6281234567890', 'type': 'tel'}))
    logo = forms.ImageField(required=False, widget=forms.ClearableFileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}))
    description = forms.CharField(max_length=1000, required=False, widget=forms.Textarea(attrs={'placeholder': 'Ceritakan tentang toko Anda...', 'rows': 3}))
    email = forms.EmailField(required=True, widget=forms.EmailInput(attrs={'placeholder': 'toko@email.com'}))
    password1 = forms.CharField(required=True, strip=False, widget=forms.PasswordInput(attrs={'placeholder': 'Masukkan password', 'autocomplete': 'new-password'}))
    password2 = forms.CharField(required=True, strip=False, widget=forms.PasswordInput(attrs={'placeholder': 'Konfirmasi password', 'autocomplete': 'new-password'}))
    terms = forms.BooleanField(required=True)

    class Meta:
        model = Store
        fields = ('name', 'slug', 'phone', 'logo', 'description', 'email')

    def clean_slug(self):
        slug = self.cleaned_data['slug'].strip().lower()

        if Store.objects.filter(slug__iexact=slug).exists():
            raise forms.ValidationError('Subdomain sudah digunakan.')

        return slug

    def clean_email(self):
        email = self.cleaned_data['email'].strip().lower()

        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError('Email sudah terdaftar. Masuk atau lanjutkan verifikasi email.', code='email_in_use')

        return email

    def clean_logo(self):
        return validate_store_logo(self.cleaned_data.get('logo'))

    def clean_password1(self):
        password = self.cleaned_data['password1']

        user = User(email=self.cleaned_data.get('email', ''))

        validate_password(password, user=user)

        return password

    def clean_password2(self):
        password1 = self.cleaned_data.get('password1')
        password2 = self.cleaned_data.get('password2')

        if password1 and password2 and password1 != password2:
            raise forms.ValidationError('Konfirmasi password tidak sesuai.')

        return password2


class StoreSettingsForm(forms.ModelForm):
    class Meta:
        model = Store
        fields = ('name', 'description', 'email', 'phone', 'logo')
        labels = {
            'name': 'Nama toko',
            'description': 'Deskripsi',
            'email': 'Email toko',
            'phone': 'Telepon atau WhatsApp',
            'logo': 'Logo toko',
        }
        widgets = {
            'description': forms.Textarea(attrs={'rows': 4}),
            'phone': forms.TextInput(attrs={'type': 'tel', 'autocomplete': 'tel'}),
            'email': forms.EmailInput(attrs={'autocomplete': 'email'}),
            'logo': forms.ClearableFileInput(attrs={'accept': 'image/png,image/jpeg,image/webp'}),
        }

    def clean_logo(self):
        return validate_store_logo(self.cleaned_data.get('logo'))


class AccountDetailsForm(forms.ModelForm):
    class Meta:
        model = User
        fields = ('first_name', 'last_name')
        labels = {'first_name': 'Nama depan', 'last_name': 'Nama belakang'}
        widgets = {
            'first_name': forms.TextInput(attrs={'autocomplete': 'given-name'}),
            'last_name': forms.TextInput(attrs={'autocomplete': 'family-name'}),
        }
