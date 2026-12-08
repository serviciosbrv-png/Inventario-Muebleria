from django.contrib.admin.forms import AdminAuthenticationForm
from django.contrib.auth.decorators import login_required
from django.contrib.auth.views import LoginView, LogoutView
from django.core.exceptions import PermissionDenied
from django.shortcuts import redirect
from django.urls import reverse
from django.views.decorators.cache import never_cache

from .operacion import pantalla
from .roles import es_trabajador, es_vendedor


class AccesoInternoView(LoginView):
    template_name = "inventario/acceso.html"
    authentication_form = AdminAuthenticationForm
    redirect_authenticated_user = True

    def get_success_url(self):
        if es_trabajador(self.request):
            return reverse("panel_taller")
        if es_vendedor(self.request):
            return reverse("panel_ventas")
        if self.request.user.is_staff:
            return reverse("admin:index")
        return reverse("catalogo")


class AccesoAdminView(AccesoInternoView):
    def get(self, request, *args, **kwargs):
        return redirect("inicio")


class CerrarSesionView(LogoutView):
    def get_success_url(self):
        return reverse("inicio")


@login_required(login_url="inicio")
@never_cache
def panel_ventas(request):
    if not request.user.is_staff or not es_vendedor(request):
        raise PermissionDenied
    return pantalla(request, "panel_ventas", "Panel de ventas")


@login_required(login_url="inicio")
@never_cache
def panel_taller(request):
    if not request.user.is_staff or not es_trabajador(request):
        raise PermissionDenied
    return pantalla(request, "panel_taller", "Panel de taller")
