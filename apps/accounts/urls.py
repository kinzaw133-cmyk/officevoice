from django.contrib.auth import views as auth_views
from django.urls import path

from . import views

urlpatterns = [
    path("", views.dashboard, name="dashboard"),
    path("login/", auth_views.LoginView.as_view(template_name="login.html", redirect_authenticated_user=True), name="login"),
    path("logout/", auth_views.LogoutView.as_view(), name="logout"),
    path("register/", views.register, name="register"),
    path("settings/", views.settings_page, name="settings_page"),
    path("api/accounts/me/", views.MeView.as_view(), name="api-me"),
] + [path(f"{n}/", views.section, {"name": n}, name=f"{n}_page") for n in views.SECTIONS]
