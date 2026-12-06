"""Login and password-reset screens for business users (standalone auth layout, no site menu)."""

from django.contrib.auth import views as auth_views
from django.core.cache import cache
from django.urls import reverse_lazy

from booking.forms import EmailAuthenticationForm, TemplatedPasswordResetForm
from booking.utils import client_ip
from core.models import Worker

RESET_LIMIT_PER_HOUR = 5


class LoginView(auth_views.LoginView):
    template_name = "panel/login.html"
    authentication_form = EmailAuthenticationForm
    redirect_authenticated_user = True


class PasswordResetView(auth_views.PasswordResetView):
    template_name = "panel/password_reset.html"
    form_class = TemplatedPasswordResetForm
    success_url = reverse_lazy("panel:password_reset_done")

    def form_valid(self, form):
        email = form.cleaned_data["email"].lower()
        keys = [f"pwreset:ip:{client_ip(self.request)}", f"pwreset:email:{email}"]
        counts = [cache.get(k, 0) for k in keys]
        for key, count in zip(keys, counts, strict=True):
            cache.set(key, count + 1, 3600)
        if max(counts) >= RESET_LIMIT_PER_HOUR:
            # Same response as success: never reveal whether the account exists or is throttled.
            return super(auth_views.PasswordResetView, self).form_valid(form)
        return super().form_valid(form)


class PasswordResetDoneView(auth_views.PasswordResetDoneView):
    template_name = "panel/password_reset_done.html"


class PasswordResetConfirmView(auth_views.PasswordResetConfirmView):
    template_name = "panel/password_reset_confirm.html"
    success_url = reverse_lazy("panel:password_reset_complete")

    def form_valid(self, form):
        from booking.views_panel import notify_password_changed

        response = super().form_valid(form)
        worker = Worker.objects.select_related("company").filter(user=form.user, is_active=True).first()
        notify_password_changed(form.user, worker.company if worker else None)
        return response


class PasswordResetCompleteView(auth_views.PasswordResetCompleteView):
    template_name = "panel/password_reset_complete.html"
