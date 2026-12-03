import logging
import smtplib

from django import forms
from django.contrib.auth import authenticate, get_user_model
from django.contrib.auth.forms import PasswordResetForm
from django.contrib.auth.password_validation import validate_password

User = get_user_model()
logger = logging.getLogger(__name__)


class SignUpForm(forms.Form):
    display_name = forms.CharField(label="Nome de exibição", min_length=2, max_length=30)
    email = forms.EmailField(label="E-mail")
    password1 = forms.CharField(label="Senha", widget=forms.PasswordInput, strip=False)
    password2 = forms.CharField(label="Confirmar senha", widget=forms.PasswordInput, strip=False)

    def clean_display_name(self):
        return self.cleaned_data["display_name"].strip()

    def clean_email(self):
        email = self.cleaned_data["email"].strip().lower()
        if User.objects.filter(email__iexact=email).exists():
            raise forms.ValidationError("Já existe uma conta com este e-mail.")
        return email

    def clean(self):
        data = super().clean()
        p1, p2 = data.get("password1"), data.get("password2")
        if p1 and p2 and p1 != p2:
            self.add_error("password2", "As senhas não coincidem.")
        elif p1:
            candidate = User(email=data.get("email", ""), display_name=data.get("display_name", ""))
            try:
                validate_password(p1, candidate)
            except forms.ValidationError as exc:
                self.add_error("password1", exc)
        return data

    def save(self) -> "User":
        return User.objects.create_user(
            email=self.cleaned_data["email"],
            password=self.cleaned_data["password1"],
            display_name=self.cleaned_data["display_name"],
        )


class EmailLoginForm(forms.Form):
    """Login por e-mail e senha. A mensagem de erro é genérica (não revela se o e-mail existe)."""

    email = forms.EmailField(label="E-mail")
    password = forms.CharField(label="Senha", widget=forms.PasswordInput, strip=False)

    def __init__(self, request=None, *args, **kwargs):
        self.request = request
        self.user = None
        super().__init__(*args, **kwargs)

    def clean(self):
        data = super().clean()
        email, password = data.get("email"), data.get("password")
        if email and password:
            self.user = authenticate(
                self.request, username=email.strip().lower(), password=password
            )
            if self.user is None:
                raise forms.ValidationError("E-mail ou senha incorretos.")
        return data

    def get_user(self):
        return self.user


class SafePasswordResetForm(PasswordResetForm):
    """Falha de SMTP é registrada no log, mas a resposta continua a mesma (sem 500 e sem
    revelar se o e-mail existe)."""

    def send_mail(self, *args, **kwargs):
        try:
            super().send_mail(*args, **kwargs)
        except (OSError, smtplib.SMTPException):
            logger.exception("Falha ao enviar o e-mail de redefinição de senha")


class ProfileForm(forms.Form):
    """Nome de exibição (RF-006)."""

    display_name = forms.CharField(label="Nome de exibição", min_length=2, max_length=30)

    def clean_display_name(self):
        return self.cleaned_data["display_name"].strip()
