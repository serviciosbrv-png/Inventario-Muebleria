from django.contrib import admin
from django.contrib.auth.views import LogoutView
from django.conf import settings
from django.conf.urls.static import static
from django.urls import path

from inventario import acceso, operacion, views

urlpatterns = [
    path("", views.catalogo, name="catalogo"),
    path("muebles/<int:pk>/", views.detalle_mueble, name="detalle_mueble"),
    path("muebles/<int:pk>/reserva/", views.solicitar_reserva, name="solicitar_reserva"),
    path("muebles/<int:pk>/compra/", views.solicitar_compra, name="solicitar_compra"),
    path("visitas/solicitar/", views.solicitar_visita, name="solicitar_visita"),
    path("ingresar/", acceso.AccesoInternoView.as_view(), name="ingresar"),
    path("salir/", LogoutView.as_view(next_page="ingresar"), name="salir"),
    path("operacion/ventas/", acceso.panel_ventas, name="panel_ventas"),
    path("operacion/taller/", acceso.panel_taller, name="panel_taller"),
    path("operacion/punto-de-venta/", admin.site.admin_view(operacion.punto_venta), name="punto_venta"),
    path("operacion/inventario/", admin.site.admin_view(operacion.inventario), name="inventario_operativo"),
    path("operacion/inventario/<int:pk>/", admin.site.admin_view(operacion.ficha), name="ficha_operativa"),
    path("operacion/fabricacion/", admin.site.admin_view(operacion.fabricacion), name="fabricacion_tablero"),
    path("operacion/agenda/", admin.site.admin_view(operacion.agenda), name="agenda_operativa"),
    path("operacion/clientes/", admin.site.admin_view(operacion.clientes), name="clientes_operativo"),
    path("operacion/proyectos/", admin.site.admin_view(operacion.proyectos), name="proyectos_operativo"),
    path("operacion/reportes/", admin.site.admin_view(operacion.reportes), name="reportes_operativo"),
    path("operacion/auditoria/", admin.site.admin_view(operacion.auditoria), name="auditoria_operativa"),
    path("admin/", admin.site.urls),
]

if settings.DEBUG:
    urlpatterns += static(settings.MEDIA_URL, document_root=settings.MEDIA_ROOT)
