import csv
from datetime import timedelta
from secrets import token_urlsafe

from django import forms
from django.contrib import admin, messages
from django.contrib.admin.models import LogEntry
from django.core.exceptions import PermissionDenied, ValidationError
from django.core.paginator import Paginator
from django.db.models import Count, Exists, F, OuterRef, Q, Sum
from django.db.models.functions import Lower, TruncDate
from django.http import Http404, HttpResponse
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from .ajustes_venta import con_saldos, lineas_ajustables, registrar_ajuste
from .calendario import agenda_mensual
from .caja import cierre_diario
from .catalogo_base import STOCK_PILOTO
from .importacion import COLUMNAS, aplicar_importacion, leer_planilla, preparar_importacion
from .models import AjusteVenta, Despacho, MedioPago, Mueble, Movimiento, OrdenFabricacion, Pedido, Reserva, SolicitudMedida, Ubicacion, Visita
from .roles import es_trabajador
from .ventas import VentaLocalSelect, confirmar_venta_local, muebles_para_venta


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
                "minimo": None if ocultar_reservas else getattr(mueble, f"minimo_{codigo}"),
            })
        retorno.append((mueble, stock))
    return retorno


def alertas_stock(muebles):
    considerados = muebles.filter(
        Q(publicado=True) | Exists(Movimiento.objects.filter(mueble_id=OuterRef("pk"))),
        Q(minimo_taller__gt=0) | Q(minimo_local__gt=0),
    )
    alertas = []
    for mueble, (taller, local) in existencias(considerados):
        falta_taller = max(0, taller["minimo"] - taller["disponibles"]) if taller["minimo"] else 0
        falta_local = max(0, local["minimo"] - local["disponibles"]) if local["minimo"] else 0
        if not falta_taller and not falta_local:
            continue
        excedente_taller = max(0, taller["disponibles"] - taller["minimo"])
        trasladar = min(falta_local, excedente_taller)
        alertas.append({
            "mueble": mueble, "taller": taller, "local": local, "trasladar": trasladar,
            "reponer": falta_taller + falta_local - trasladar,
        })
    return sorted(alertas, key=lambda alerta: (-alerta["reponer"], -alerta["trasladar"], alerta["mueble"].nombre))


def reposicion(request):
    if es_trabajador(request):
        raise PermissionDenied
    alertas = alertas_stock(consulta(request, Mueble))
    return pantalla(
        request, "reposicion", "Reposición de stock",
        pagina=Paginator(alertas, 25).get_page(request.GET.get("page")),
    )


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
    agrupado = con_saldos(pedidos).filter(
        movimiento__fecha__date__range=(inicio, hoy), anulado__isnull=True, descontado__lt=F("precio"),
    ).order_by().annotate(dia=TruncDate("movimiento__fecha")).values("dia").annotate(
        total=Sum(F("precio") - F("descontado")), cantidad=Count("pk"),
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
    visitas = entregas = None
    if request.user.has_perm("inventario.view_visita"):
        visitas = consulta(request, Visita).filter(estado__in=(Visita.Estado.AGENDADA, Visita.Estado.REALIZADA))
    if request.user.has_perm("inventario.view_despacho"):
        entregas = consulta(request, Despacho).filter(
            estado__in=(Despacho.Estado.PROGRAMADO, Despacho.Estado.EN_RUTA, Despacho.Estado.ENTREGADO),
        )
    if visitas is None and entregas is None:
        raise PermissionDenied
    calendario = agenda_mensual(request.GET.get("mes"), visitas, entregas)
    return pantalla(request, "agenda", "Agenda de operaciones", calendario=calendario)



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


class ClienteVentaForm(forms.Form):
    nombre = forms.CharField(label="Nombre del cliente", max_length=120)
    correo = forms.EmailField(label="Correo electrónico")


class LineaVentaForm(forms.Form):
    mueble = forms.ModelChoiceField(queryset=Mueble.objects.none(), widget=VentaLocalSelect)
    cantidad = forms.IntegerField(min_value=1, max_value=999)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        self.fields["mueble"].queryset = muebles_para_venta(Mueble.objects.filter(precio__isnull=False))


LineasVenta = forms.formset_factory(
    LineaVentaForm, extra=1, can_delete=True, min_num=1, validate_min=True,
    max_num=20, validate_max=True, absolute_max=20,
)


def venta_multiple(request):
    modulo = admin.site.get_model_admin(Pedido)
    if not modulo.has_add_permission(request):
        raise PermissionDenied
    datos = request.POST if request.method == "POST" else None
    cliente = ClienteVentaForm(datos)
    lineas = LineasVenta(datos, prefix="lineas")
    if request.method == "POST" and cliente.is_valid() and lineas.is_valid():
        articulos = [
            (fila.cleaned_data["mueble"].pk, fila.cleaned_data["cantidad"])
            for fila in lineas
            if fila.cleaned_data and not fila.cleaned_data.get("DELETE")
        ]
        try:
            pedido = confirmar_venta_local(**cliente.cleaned_data, articulos=articulos)
        except ValidationError as error:
            cliente.add_error(None, error)
        else:
            modulo.log_addition(request, pedido, "Venta de varios muebles registrada en el local.")
            messages.success(request, f"Venta {pedido.pk} registrada en el local.")
            return redirect("admin:inventario_pedido_change", pedido.pk)
    return pantalla(request, "venta_multiple", "Venta de varios muebles", cliente=cliente, lineas=lineas)


def seguimiento(request):
    pedidos = consulta(request, Pedido)
    pendientes = pedidos.filter(movimiento__isnull=False, anulado__isnull=True).annotate(
        por_cobrar=F("precio") - F("descontado") - F("pagado") + F("reembolsado"),
    ).filter(por_cobrar__gt=0).order_by("-movimiento__fecha", "-pk")[:30]
    hoy = timezone.localdate()
    dias = ()
    reprogramar = ()
    if admin.site.get_model_admin(Despacho).has_view_permission(request):
        entregas = consulta(request, Despacho)
        activas = entregas.filter(estado__in=(Despacho.Estado.PROGRAMADO, Despacho.Estado.EN_RUTA))
        dias = activas.filter(programado_para__date=hoy).order_by("programado_para", "pk")[:30]
        reprogramar = entregas.filter(
            Q(estado=Despacho.Estado.REPROGRAMAR)
            | Q(estado=Despacho.Estado.PROGRAMADO, programado_para__date__lt=hoy)
        ).order_by("programado_para", "pk")[:30]
    return pantalla(
        request, "seguimiento", "Seguimiento de entregas y cobros", hoy=hoy,
        entregas=dias, reprogramar=reprogramar, pendientes=pendientes,
    )


def plantilla_inventario(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    con_fichas = request.GET.get("lote") == "puesta-en-marcha"
    nombre = "stock-inicial-cinco-muebles.csv" if con_fichas else "plantilla-inventario.csv"
    respuesta = HttpResponse(content_type="text/csv; charset=utf-8", headers={
        "Content-Disposition": f'attachment; filename="{nombre}"',
    })
    if not con_fichas:
        respuesta.write(",".join(COLUMNAS) + "\n")
        return respuesta

    muebles = Mueble.objects.in_bulk(STOCK_PILOTO, field_name="sku")
    if len(muebles) != len(STOCK_PILOTO):
        raise Http404("Faltan fichas del catálogo inicial.")
    respuesta.write("\ufeff")
    escritor = csv.writer(respuesta, delimiter=";")
    escritor.writerow(COLUMNAS)
    for sku in STOCK_PILOTO:
        mueble = muebles[sku]
        escritor.writerow((sku, mueble.nombre, mueble.precio, "", ""))
    return respuesta


class PlanillaInventarioForm(forms.Form):
    archivo = forms.FileField(label="Planilla CSV", widget=forms.ClearableFileInput(attrs={"accept": ".csv,text/csv"}))


def importar_inventario(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    formulario = PlanillaInventarioForm()
    revision = None
    token = None
    errores_confirmacion = []
    if request.method == "POST":
        if request.POST.get("accion") == "confirmar":
            pendiente = request.session.pop("importacion_inventario", None)
            if not pendiente or pendiente["token"] != request.POST.get("token"):
                errores_confirmacion = ["La revisión ya no está disponible. Vuelve a cargar la planilla."]
            else:
                try:
                    lote = aplicar_importacion(pendiente["filas"], pendiente["revision"])
                except ValidationError as error:
                    errores_confirmacion = error.messages
                else:
                    modulo = admin.site.get_model_admin(Mueble)
                    catalogo = Mueble.objects.in_bulk([fila["sku"] for fila in lote if not fila["referencia"]], field_name="sku")
                    existentes = Mueble.objects.in_bulk([fila["referencia"][0] for fila in lote if fila["referencia"]])
                    for fila in lote:
                        if fila["referencia"]:
                            modulo.log_change(request, existentes[fila["referencia"][0]], "Ficha actualizada mediante planilla.")
                        else:
                            modulo.log_addition(request, catalogo[fila["sku"]], "Ficha creada mediante planilla.")
                    messages.success(request, f"Planilla aplicada a {len(lote)} fichas.")
                    return redirect("inventario_operativo")
        else:
            request.session.pop("importacion_inventario", None)
            formulario = PlanillaInventarioForm(request.POST, request.FILES)
            if formulario.is_valid():
                try:
                    filas = leer_planilla(formulario.cleaned_data["archivo"])
                    revision = preparar_importacion(filas)
                except ValidationError as error:
                    formulario.add_error("archivo", error)
                else:
                    token = token_urlsafe(20)
                    request.session["importacion_inventario"] = {"token": token, "filas": filas, "revision": revision}
    return pantalla(
        request, "importar_inventario", "Carga inicial de inventario",
        formulario=formulario, revision=revision, token=token, errores_confirmacion=errores_confirmacion,
    )


class AjusteVentaForm(forms.Form):
    tipo = forms.ChoiceField(label="Operación", choices=AjusteVenta.Tipo.choices)
    motivo = forms.CharField(max_length=200)
    reembolso = forms.IntegerField(
        label="Monto reembolsado (CLP)", min_value=0, max_value=2_147_483_647, required=False,
        help_text="Registra aquí un monto que ya entregaste al cliente.",
    )

    medio_reembolso = forms.ChoiceField(
        label="Medio del reembolso", required=False, choices=[("", "Seleccionar"), *MedioPago.registrables()],
    )

    def __init__(self, *args, lineas, **kwargs):
        super().__init__(*args, **kwargs)
        self.nombres_lineas = {}
        for linea in lineas:
            if linea.pendiente:
                nombre = f"unidades_{linea.salida.pk}"
                self.nombres_lineas[nombre] = linea.salida.pk
                self.fields[nombre] = forms.IntegerField(
                    label=f"{linea.salida.mueble.nombre} · {linea.salida.get_origen_display()}",
                    min_value=0, max_value=linea.pendiente, required=False,
                    help_text=f"Unidades por devolver: {linea.pendiente}",
                )


def ajustar_venta(request, pk):
    if not request.user.is_superuser:
        raise PermissionDenied
    pedido = get_object_or_404(consulta(request, Pedido), pk=pk)
    formulario = AjusteVentaForm(
        request.POST if request.method == "POST" else None, lineas=lineas_ajustables(pedido),
    )
    if request.method == "POST" and formulario.is_valid():
        datos = formulario.cleaned_data
        cantidades = [
            (salida, datos[nombre])
            for nombre, salida in formulario.nombres_lineas.items() if datos[nombre]
        ]
        if cantidades and datos["tipo"] != AjusteVenta.Tipo.DEVOLUCION:
            formulario.add_error("tipo", "Para indicar unidades concretas, selecciona Devolución.")
        else:
            try:
                ajuste = registrar_ajuste(
                    pedido.pk, datos["tipo"], datos["motivo"], request.user,
                    cantidades=cantidades, reembolso=datos["reembolso"] or 0, medio_reembolso=datos["medio_reembolso"],
                )
            except ValidationError as error:
                formulario.add_error(None, error)
            else:
                modulo = admin.site.get_model_admin(Pedido)
                modulo.log_change(request, pedido, f"{ajuste.get_tipo_display()} registrada.")
                messages.success(request, f"{ajuste.get_tipo_display()} registrada en el pedido {pedido.pk}.")
                return redirect("admin:inventario_pedido_change", pedido.pk)
    return pantalla(request, "ajustar_venta", f"Ajustar pedido {pedido.pk}", pedido=pedido, formulario=formulario)


class FechaCajaForm(forms.Form):
    fecha = forms.DateField(
        label="Fecha del cierre", input_formats=["%Y-%m-%d"],
        widget=forms.DateInput(format="%Y-%m-%d", attrs={"type": "date"}),
    )

    def clean_fecha(self):
        fecha = self.cleaned_data["fecha"]
        if fecha > timezone.localdate():
            raise ValidationError("La fecha debe ser hoy o anterior.")
        return fecha


def caja_diaria(request):
    if not request.user.is_superuser:
        raise PermissionDenied
    hoy = timezone.localdate()
    formulario = FechaCajaForm(request.GET if "fecha" in request.GET else {"fecha": hoy.isoformat()})
    fecha = formulario.cleaned_data["fecha"] if formulario.is_valid() else None
    caja = cierre_diario(fecha) if fecha else None
    return pantalla(request, "caja_diaria", "Cierre diario", formulario=formulario, caja=caja, fecha=fecha)
