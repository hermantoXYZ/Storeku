from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend
from django.views.decorators.debug import sensitive_variables

class EmailBackend(ModelBackend):
    @sensitive_variables('password')
    def authenticate(self, request, email=None, password=None, **kwargs):
        if email is None or password is None:
            return None

        email = email.strip().lower()
        if not email:
            return None

        User = get_user_model()

        try:
            user = User._default_manager.get(email__iexact=email, customer__isnull=True)
        except (User.DoesNotExist, User.MultipleObjectsReturned):
            user = None

        # Database collations can consider different email addresses equal.
        if user is None or user.email.lower() != email:
            # Perform the usual password-hashing work even without a matching account.
            User().set_password(password)
            return None

        if user.check_password(password) and self.user_can_authenticate(user):
            return user

        return None


class CustomerEmailBackend(ModelBackend):
    @sensitive_variables('password')
    def authenticate(self, request, customer_email=None, password=None):
        store = getattr(request, 'store', None)
        if store is None or customer_email is None or password is None:
            return None

        email = customer_email.strip().lower()
        customer = store.customers.select_related('user').filter(
            email=email,
            status='active',
            user__profile__email_verified_at__isnull=False,
        ).first()
        if customer is None or customer.email != email:
            get_user_model()().set_password(password)
            return None

        user = customer.user
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
