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
            user = User._default_manager.get(email__iexact=email)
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
