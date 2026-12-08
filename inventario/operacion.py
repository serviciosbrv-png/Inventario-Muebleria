from datetime import timedelta

from django.contrib import admin
from django.contrib.admin.models import LogEntry
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db.models import Count, Q, Sum
from django.db.models.functions import Lower, TruncDate
from django.shortcuts import get_object_or_404, render
from django.urls import reverse
from django.utils import timezone

from .models import Despacho, Mueble, Movimiento, OrdenFabricacion, Pedido, Reserva, SolicitudMedida, Ubicacion, Visita
from .roles import es_trabajador


def consulta(request, modelo):
    modulo = admin.site.get_model_admin(modelo)
    if not modulo.has_view_or_change_permission(request):
        raise PermissionDenied
    return modulo.get_queryset(request)


def pantalla(request, nombre, titulo, **datos):
    datos.update(admin.site.each_context(request), title=titulo)
    return render(request, f"inventario/operacion/{nombre}.html", datos)


def existencias(muebles, trabajador=False):
    muebles = list(muebles)
    ubicaciones = dict(Ubicacion.choices)
    reservas = Reserva.objects.filter(
        mueble_id__in=[mueble.pk for mueble in muebles], cancelada=False,
    ).exclude(ubicacion="").values("mueble_id", "ubicacion").annotate(cantidad=Count("pk"))
    apartadas = {(fila["mueble_id"], fila["ubicacion"]): fila["cantidad"] for fila in reservas}
    retorno = []
    for mueble in muebles:
        stock = []
        for codigo, nombre in ubicaciones.items():
            fisico = getattr(mueble, codigo)
            reservadas = apartadas.get((mueble.pk, codigo), 0)
            ocultar_reservas = trabajador and codigo == Ubicacion.LOCAL
            stock.append({
                "nombre": nombre, "fisico": fisico,
                "reservadas": None if ocultar_reservas else reservadas,
                "disponibles": None if ocultar_reservas else fisico - reservadas,
            })
        retorno.append((mueble, stock))
    return retorno


def inventario(request):
    muebles = consulta(request, Mueble)
    ubicacion = request.GET.get("ubicacion", "")
    busqueda = request.GET.get("q", "").strip()[:120]
    vista = "catalogo" if request.GET.get("vista") == "catalogo" else "tabla"
    if ubicacion in Ubicacion.values:
        muebles = muebles.filter(**{f"{ubicacion}__gt": 0})
    if busqueda:
        muebles = muebles.filter(Q(nombre__icontains=busqueda) | Q(sku__icontains=busqueda))
    pagina = Paginator(muebles.order_by("nombre", "sku", "pk"), 24).get_page(request.GET.get("page"))
    filtros = request.GET.copy()
    filtros.pop("page", None)
    return pantalla(
        request, "inventario", "Inventario", filas=existencias(pagina, es_trabajador(request)),
        vista=vista, ubicacion=ubicacion, busqueda=busqueda, ubicaciones=Ubicacion.choices,
        pagina=pagina, filtros=filtros.urlencode(), trabajador=es_trabajador(request),
    )


def ficha(request, pk):
    mueble = get_object_or_404(consulta(request, Mueble), pk=pk)
    stock = existencias([mueble], es_trabajador(request))[0][1]
    movimientos = ()
    if admin.site.get_model_admin(Movimiento).has_view_permission(request):
        movimientos = consulta(request, Movimiento).filter(mueble=mueble)[:12]
    return pantalla(
        request, "ficha", mueble.nombre, mueble=mueble, stock=stock, movimientos=movimientos,
        editable=admin.site.get_model_admin(Mueble).has_change_permission(request, mueble),
        trabajador=es_trabajador(request),
    )


def ventas_periodo(pedidos, dias):
    hoy = timezone.localdate()
    inicio = hoy - timedelta(days=dias - 1)
    agrupado = pedidos.filter(
        movimiento__fecha__date__range=(inicio, hoy),
    ).order_by().annotate(dia=TruncDate("movimiento__fecha")).values("dia").annotate(
        total=Sum("precio"), cantidad=Count("pk"),
    )
    por_dia = {fila["dia"]: fila for fila in agrupado}
    maximo = max((fila["total"] for fila in por_dia.values()), default=0)
    serie = []
    for desplazamiento in range(dias):
        dia = inicio + timedelta(days=desplazamiento)
        fila = por_dia.get(dia, {"total": 0, "cantidad": 0})
        serie.append({
            "dia": dia, **fila,
            "ancho": round(fila["total"] * 100 / maximo) if maximo else 0,
        })
    return {
        "serie": serie, "total": sum(fila["total"] for fila in serie),
        "cantidad": sum(fila["cantidad"] for fila in serie), "dias": dias,
    }


def reportes(request):
    pedidos = consulta(request, Pedido)
    dias = 30 if request.GET.get("dias") == "30" else 7
    return pantalla(request, "reportes", "Reportes comerciales", ventas=ventas_periodo(pedidos, dias))


def fabricacion(request):
    ordenes = consulta(request, OrdenFabricacion).select_related("mueble")
    columnas = (
        ("Por iniciar", ordenes.filter(terminada__isnull=True, en_proceso=False)[:50]),
        ("En fabricación", ordenes.filter(terminada__isnull=True, en_proceso=True)[:50]),
        ("Terminadas recientes", ordenes.filter(terminada__isnull=False).order_by("-terminada")[:30]),
    )
    return pantalla(request, "fabricacion", "Tablero de fabricación", columnas=columnas)


def agenda(request):
    entregas = ()
    visitas = ()
    permisos = request.user.has_perms
    if permisos(("inventario.view_visita",)):
        visitas = consulta(request, Visita).filter(estado=Visita.Estado.AGENDADA).order_by("agendada_para")[:50]
    if permisos(("inventario.view_despacho",)):
        entregas = consulta(request, Despacho).filter(
            estado__in=(Despacho.Estado.PROGRAMADO, Despacho.Estado.EN_RUTA),
        ).order_by("programado_para")[:50]
    if not permisos(("inventario.view_visita",)) and not permisos(("inventario.view_despacho",)):
        raise PermissionDenied
    return pantalla(request, "agenda", "Agenda de operaciones", visitas=visitas, entregas=entregas)


def clientes(request):
    pedidos = consulta(request, Pedido)
    correo = request.GET.get("correo", "").strip()[:254]
    listado = pedidos.order_by().annotate(email=Lower("correo")).values("email").annotate(
        pedidos=Count("pk"), compras=Count("pk", filter=Q(movimiento__isnull=False)),
    ).order_by("email")
    pagina = Paginator(listado, 30).get_page(request.GET.get("page"))
    historial = pedidos.filter(correo__iexact=correo).select_related("mueble")[:50] if correo else ()
    return pantalla(request, "clientes", "Historial de clientes", pagina=pagina, correo=correo, historial=historial)


def proyectos(request):
    solicitudes = consulta(request, SolicitudMedida)
    visitas = consulta(request, Visita)
    return pantalla(
        request, "proyectos", "Proyectos a medida",
        solicitudes=solicitudes[:30], visitas=visitas.exclude(estado=Visita.Estado.CANCELADA)[:30],
    )


def punto_venta(request):
    if not admin.site.get_model_admin(Pedido).has_add_permission(request):
        raise PermissionDenied
    muebles = consulta(request, Mueble).filter(local__gt=0, precio__isnull=False)
    filas = [(mueble, stock) for mueble, stock in existencias(muebles) if stock[1]["disponibles"] > 0]
    return pantalla(request, "punto_venta", "Punto de venta", filas=filas)


def auditoria(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    entradas = LogEntry.objects.select_related("user").order_by("-action_time", "-pk")[:100]
    return pantalla(request, "auditoria", "Auditoría", entradas=entradas)
