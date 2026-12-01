from django.contrib.auth import get_user_model
from django.contrib.auth.backends import ModelBackend


class EmailBackend(ModelBackend):
    """Autentica por e-mail sem diferenciar maiúsculas de minúsculas."""

    def authenticate(self, request, username=None, password=None, **kwargs):
        User = get_user_model()
        username = username or kwargs.get("email")
        if not username or password is None:
            return None
        try:
            user = User.objects.get(email__iexact=username)
        except User.DoesNotExist:
            User().set_password(password)  # iguala o tempo de resposta
            return None
        if user.check_password(password) and self.user_can_authenticate(user):
            return user
        return None
