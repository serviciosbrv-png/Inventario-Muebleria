from django import forms
from django.contrib import admin, messages
from django.core.exceptions import ValidationError
from django.db import models
from django.db.models import Q, Sum
from django.urls import reverse_lazy
from django.utils.html import format_html

from .ajustes_venta import con_saldos
from .models import (
    Abono, ConsumoFabricacion, ConteoInventario, Despacho, Insumo, MedioPago, Mueble, Movimiento, MovimientoInsumo,
    OrdenFabricacion, Pedido, Reserva, SolicitudMedida, Ubicacion, Visita,
)


from .roles import es_trabajador, es_vendedor
from .ventas import VentaLocalSelect, muebles_para_venta


admin.site.site_header = "Gestión de la mueblería"
admin.site.site_url = reverse_lazy("catalogo")
admin.site.index_title = "Resumen de operaciones"
admin.site.index_template = "inventario/panel.html"


class MovimientoForm(forms.ModelForm):
    operacion = forms.ChoiceField(
        label="Operación",
        choices=[
            ("entrada", "Entrada de stock"),
            ("salida", "Salida de stock"),
            ("traslado", "Traslado"),
        ],
        initial="entrada",
    )

    class Meta:
        model = Movimiento
        fields = ("mueble", "origen", "destino", "cantidad", "motivo")

    def clean(self):
        datos = super().clean()
        operacion = datos.get("operacion")

        if operacion == "entrada":
            datos["origen"] = ""
        elif operacion in ("salida", "traslado") and not datos.get("origen"):
            self.add_error("origen", "Selecciona la ubicación de origen.")

        if operacion == "salida":
            datos["destino"] = ""
        elif operacion in ("entrada", "traslado") and not datos.get("destino"):
            self.add_error("destino", "Selecciona la ubicación de destino.")

        return datos

    class Media:
        js = ("inventario/movimientos.js",)



def con_stock_por_ubicacion(queryset):
    return queryset.annotate(**{
        ubicacion: Sum(
            "movimientos__cantidad",
            filter=Q(movimientos__destino=ubicacion),
            default=0,
        ) - Sum(
            "movimientos__cantidad",
            filter=Q(movimientos__origen=ubicacion),
            default=0,
        )
        for ubicacion in Ubicacion.values
    })


class StockUbicacionFilter(admin.SimpleListFilter):
    title = "stock físico por ubicación"
    parameter_name = "stock_en"

    def lookups(self, request, model_admin):
        return (*Ubicacion.choices, ("sin_stock", "Sin existencias"))

    def queryset(self, request, queryset):
        ubicacion = self.value()
        if ubicacion in Ubicacion.values:
            return queryset.filter(**{f"{ubicacion}__gt": 0})
        if ubicacion == "sin_stock":
            return queryset.filter(taller__lte=0, local__lte=0)


class StockPorUbicacionAdmin(admin.ModelAdmin):
    def has_add_permission(self, request):
        if es_trabajador(request) and request.GET.get("stock_en") == Ubicacion.LOCAL:
            return False
        return super().has_add_permission(request)

    def get_queryset(self, request):
        return con_stock_por_ubicacion(super().get_queryset(request))

    def has_change_permission(self, request, obj=None):
        if obj and es_trabajador(request) and obj.movimientos.filter(
            Q(origen=Ubicacion.LOCAL) | Q(destino=Ubicacion.LOCAL)
        ).exists():
            return False
        return super().has_change_permission(request, obj)

    def get_list_display(self, request):
        columnas = super().get_list_display(request)
        if es_trabajador(request):
            return tuple(c for c in columnas if c not in ("stock_total", "precio", "publicado"))
        return columnas

    def get_list_filter(self, request):
        if es_trabajador(request):
            return tuple(c for c in self.list_filter if c != "publicado")
        return super().get_list_filter(request)


@admin.register(Mueble)
class MuebleAdmin(StockPorUbicacionAdmin):
    list_display = ("sku", "nombre", "categoria", "precio", "stock_taller", "stock_local", "stock_total", "publicado")
    list_filter = (StockUbicacionFilter, "publicado", "categoria")
    fieldsets = (
        ("Identificación", {"fields": ("sku", "nombre", "categoria")}),
        ("Ficha de catálogo", {"fields": ("publicado", "precio", "descripcion", "material", "medidas", "foto")}),
        ("Mínimos de stock", {"fields": ("minimo_taller", "minimo_local")}),
    )
    search_fields = ("sku", "nombre")

    def get_fieldsets(self, request, obj=None):
        if es_trabajador(request):
            ficha = ("Mueble", {"fields": ("sku", "nombre", "categoria", "material", "medidas")})
            stock = ("Stock por ubicación", {"fields": ("stock_taller", "stock_local")})
            return (ficha, stock) if obj else (ficha,)
        return super().get_fieldsets(request, obj)

    def get_readonly_fields(self, request, obj=None):
        if es_trabajador(request):
            return ("stock_taller", "stock_local")
        return super().get_readonly_fields(request, obj)

    def has_change_permission(self, request, obj=None):
        if obj and es_trabajador(request) and (
            obj.publicado or obj.pedidos.exists() or obj.reservas.exists()
        ):
            return False
        return super().has_change_permission(request, obj)

    def save_model(self, request, obj, form, change):
        if not change and es_trabajador(request):
            obj.publicado = False
        super().save_model(request, obj, form, change)

    @admin.display(description="Taller", ordering="taller")
    def stock_taller(self, mueble):
        return mueble.taller

    @admin.display(description="Local de ventas", ordering="local")
    def stock_local(self, mueble):
        return mueble.local

    @admin.display(description="Total")
    def stock_total(self, mueble):
        return mueble.taller + mueble.local


class EntradaLocalForm(forms.ModelForm):
    class Meta:
        model = Movimiento
        fields = ("mueble", "cantidad", "motivo")

    def clean(self):
        datos = super().clean()
        if (
            self.data.get("origen")
            or self.data.get("destino", "") not in ("", Ubicacion.LOCAL)
            or self.data.get("operacion", "") not in ("", "entrada")
        ):
            raise forms.ValidationError("El vendedor solo puede registrar entradas al local.")
        self.instance.destino = Ubicacion.LOCAL
        self.instance.origen = ""
        return datos


class MovimientoTallerForm(forms.ModelForm):
    operacion = forms.ChoiceField(
        label="Operación en el taller",
        choices=(("entrada", "Entrada al taller"), ("salida", "Salida del taller")),
    )

    class Meta:
        model = Movimiento
        fields = ("mueble", "cantidad", "motivo")

    def clean(self):
        datos = super().clean()
        if self.data.get("origen") or self.data.get("destino"):
            raise forms.ValidationError("El trabajador solo puede registrar entradas y salidas del taller.")
        operacion = datos.get("operacion")
        self.instance.origen = Ubicacion.TALLER if operacion == "salida" else ""
        self.instance.destino = Ubicacion.TALLER if operacion == "entrada" else ""
        return datos


@admin.register(Movimiento)
class MovimientoAdmin(admin.ModelAdmin):
    form = MovimientoForm
    form_taller = MovimientoTallerForm
    list_display = ("fecha", "tipo", "mueble", "origen", "destino", "cantidad")
    list_filter = ("origen", "destino")
    search_fields = ("mueble__sku", "mueble__nombre")
    readonly_fields = ("fecha", "tipo", "destino_local")

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            if es_trabajador(request):
                kwargs["form"] = self.form_taller
            elif es_vendedor(request):
                kwargs["form"] = EntradaLocalForm
        return super().get_form(request, obj, **kwargs)

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if es_trabajador(request):
            return queryset.filter(Q(origen=Ubicacion.TALLER) | Q(destino=Ubicacion.TALLER))
        if es_vendedor(request):
            return queryset.filter(Q(origen=Ubicacion.LOCAL) | Q(destino=Ubicacion.LOCAL))
        return queryset

    def get_list_display(self, request):
        if es_trabajador(request):
            return tuple(c for c in self.list_display if c not in ("origen", "destino"))
        return super().get_list_display(request)

    def get_list_filter(self, request):
        return () if es_trabajador(request) else super().get_list_filter(request)

    @admin.display(description="Destino")
    def destino_local(self, obj):
        return Ubicacion.LOCAL.label

    def get_fields(self, request, obj=None):
        if obj is None:
            if es_trabajador(request):
                return ("operacion", "mueble", "cantidad", "motivo")
            if es_vendedor(request):
                return ("destino_local", "mueble", "cantidad", "motivo")
            return ("operacion", "mueble", "cantidad", "motivo", "origen", "destino")
        if es_trabajador(request):
            return ("tipo", "mueble", "cantidad", "motivo", "fecha")
        return ("tipo", "mueble", "cantidad", "motivo", "origen", "destino", "fecha")

    @admin.display(description="Operación")
    def tipo(self, movimiento):
        if movimiento.origen and movimiento.destino:
            return "Traslado"
        if movimiento.origen:
            return "Salida de stock"
        return "Entrada de stock"

    def has_change_permission(self, request, obj=None):
        return False

    def has_delete_permission(self, request, obj=None):
        return False



class EstadoPedidoFilter(admin.SimpleListFilter):
    title = "estado"
    parameter_name = "estado"

    def lookups(self, request, model_admin):
        return (("pendiente", "Pendiente"), ("confirmado", "Venta vigente"), ("anulado", "Anulado"), ("devuelto", "Devuelto"))

    def queryset(self, request, queryset):
        if self.value() == "pendiente":
            return queryset.filter(anulado__isnull=True, movimiento__isnull=True)
        if self.value() == "confirmado":
            return queryset.filter(anulado__isnull=True, movimiento__isnull=False, descontado__lt=models.F("precio"))
        if self.value() == "anulado":
            return queryset.filter(anulado__isnull=False)
        if self.value() == "devuelto":
            return queryset.filter(anulado__isnull=True, movimiento__isnull=False, descontado__gte=models.F("precio"))


class EstadoReservaFilter(admin.SimpleListFilter):
    title = "estado"
    parameter_name = "estado"

    def lookups(self, request, model_admin):
        return (
            ("pendiente", "Pendiente"), ("apartada", "Apartada"),
            ("cancelada", "Cancelada"), ("vendida", "Vendida"),
        )

    def queryset(self, request, queryset):
        if self.value() == "pendiente":
            return queryset.filter(cancelada=False, ubicacion="", pedido__isnull=True)
        if self.value() == "apartada":
            return queryset.filter(cancelada=False, pedido__isnull=True).exclude(ubicacion="")
        if self.value() == "cancelada":
            return queryset.filter(cancelada=True)
        if self.value() == "vendida":
            return queryset.filter(pedido__isnull=False)


@admin.register(Reserva)
class ReservaAdmin(admin.ModelAdmin):
    list_display = ("fecha", "mueble", "nombre", "estado", "ubicacion")
    list_filter = (EstadoReservaFilter, "ubicacion")
    search_fields = ("mueble__sku", "mueble__nombre", "nombre", "correo")
    fields = ("mueble", "nombre", "correo", "estado", "ubicacion", "cancelada", "fecha", "pedido")

    def get_readonly_fields(self, request, obj=None):
        campos = ("estado", "fecha", "pedido")
        return campos + ("mueble",) if obj else campos

    def has_delete_permission(self, request, obj=None):
        return False


    def get_fields(self, request, obj=None):
        if obj is None and es_vendedor(request):
            return ("mueble", "nombre", "correo")
        return super().get_fields(request, obj)

    actions = ("convertir_en_ventas",)

    def has_change_permission(self, request, obj=None):
        return (obj is None or not obj.pedido_id) and super().has_change_permission(request, obj)

    @admin.action(description="Convertir reservas seleccionadas en ventas")
    def convertir_en_ventas(self, request, queryset):
        for pk in queryset.values_list("pk", flat=True):
            try:
                pedido = Reserva.convertir_en_venta(pk)
            except ValidationError as error:
                self.message_user(request, f"Reserva {pk}: {' '.join(error.messages)}", level=messages.ERROR)
            else:
                self.message_user(request, f"Reserva {pk} vendida en el pedido {pedido.pk}.", level=messages.SUCCESS)


class PedidoAdminForm(forms.ModelForm):
    origen = forms.ChoiceField(
        label="Confirmar y descontar de",
        choices=[("", "---------"), *Ubicacion.choices],
        required=False,
    )

    def clean_origen(self):
        origen = self.cleaned_data["origen"]
        if origen and self.instance.mueble.disponible_en(origen) < 1:
            raise forms.ValidationError("No quedan unidades disponibles en esta ubicación.")
        return origen


class PedidoVendedorForm(PedidoAdminForm):
    origen = forms.ChoiceField(
        label="Confirmar y descontar de",
        choices=[("", "---------"), (Ubicacion.LOCAL, Ubicacion.LOCAL.label)],
        required=False,
    )


class VentaLocalForm(forms.ModelForm):
    class Meta:
        model = Pedido
        fields = ("mueble", "nombre", "correo")
        widgets = {"mueble": VentaLocalSelect(attrs={"aria-describedby": "resumen-venta-local"})}

    class Media:
        js = ("inventario/venta-local.js",)

    def __init__(self, *args, **kwargs):
        super().__init__(*args, **kwargs)
        campo = self.fields["mueble"]
        campo.help_text = format_html(
            '<span class="bravo-resumen-venta" id="resumen-venta-local" aria-live="polite">{}</span>',
            "Consulta el precio y stock del local al seleccionar un mueble.",
        )
        campo.queryset = muebles_para_venta(campo.queryset)

    def clean_mueble(self):
        mueble = self.cleaned_data["mueble"]
        if not mueble.precio:
            raise forms.ValidationError("Este mueble necesita un precio de venta.")
        if mueble.disponible_en(Ubicacion.LOCAL) < 1:
            raise forms.ValidationError("No quedan unidades disponibles en el local.")
        return mueble


def pedidos_del_local(queryset):
    return queryset.filter(Q(movimiento__isnull=True) | Q(movimiento__origen=Ubicacion.LOCAL))


@admin.register(Pedido)
class PedidoAdmin(admin.ModelAdmin):
    change_form_template = "inventario/pedido.html"
    form = PedidoAdminForm
    list_display = ("id", "fecha", "mueble", "nombre", "precio", "estado", "abonado", "saldo")
    list_filter = (EstadoPedidoFilter, "movimiento__origen")
    search_fields = ("mueble__sku", "mueble__nombre", "nombre", "correo")
    readonly_fields = ("mueble", "nombre", "correo", "precio", "estado", "fecha", "movimiento", "abonado", "saldo")

    def get_queryset(self, request):
        queryset = con_saldos(super().get_queryset(request))
        return pedidos_del_local(queryset) if es_vendedor(request) else queryset

    def get_form(self, request, obj=None, **kwargs):
        if obj is None:
            kwargs["form"] = VentaLocalForm
        elif es_vendedor(request):
            kwargs["form"] = PedidoVendedorForm
        return super().get_form(request, obj, **kwargs)

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields if obj else ()

    @admin.display(description="Abonado (CLP)", ordering="pagado")
    def abonado(self, pedido):
        return pedido.pagado

    @admin.display(description="Saldo (CLP)")
    def saldo(self, pedido):
        return max(0, pedido.importe_vigente - pedido.pagado + pedido.total_reembolsado) if pedido.movimiento_id else None

    def get_fields(self, request, obj=None):
        if obj is None:
            return ("mueble", "nombre", "correo")
        return self.readonly_fields + ("origen",) if not obj.movimiento_id and not obj.anulado else self.readonly_fields

    def has_delete_permission(self, request, obj=None):
        return False

    def has_change_permission(self, request, obj=None):
        return (obj is None or (not obj.movimiento_id and not obj.anulado)) and super().has_change_permission(request, obj)

    def save_model(self, request, obj, form, change):
        if change:
            origen = form.cleaned_data.get("origen")
        else:
            origen = Ubicacion.LOCAL
            obj.precio = obj.mueble.precio
        if origen:
            obj.movimiento = Movimiento.objects.create(
                mueble=obj.mueble, origen=origen, cantidad=1, motivo="Venta confirmada"
            )
        super().save_model(request, obj, form, change)



    def render_change_form(self, request, context, add=False, change=False, form_url="", obj=None):
        if obj:
            abono_admin = self.admin_site.get_model_admin(Abono)
            despacho_admin = self.admin_site.get_model_admin(Despacho)
            despacho = getattr(obj, "despacho", None)
            cerrado = obj.anulado or obj.importe_vigente == 0
            context.update({
                "ubicacion_venta": obj.movimiento.get_origen_display() if obj.movimiento_id else None,
                "detalle_venta": obj.detalles.select_related("movimiento__mueble"),
                "historial_abonos": (
                    obj.abonos.all() if obj.movimiento_id and abono_admin.has_view_or_change_permission(request) else None
                ),
                "registrar_abono": not cerrado and obj.movimiento_id and abono_admin.has_add_permission(request),
                "ajustes_venta": obj.ajustes_venta.select_related("responsable") if request.user.is_superuser else None,
                "ajustar_venta": request.user.is_superuser,
                "favor_cliente": max(0, obj.pagado - obj.total_reembolsado - obj.importe_vigente),
                "mostrar_entrega": despacho_admin.has_view_or_change_permission(request),
                "entrega_pedido": despacho,
                "ver_entrega": despacho and despacho_admin.has_view_or_change_permission(request, despacho),
                "registrar_entrega": not cerrado and not despacho and despacho_admin.has_add_permission(request),
            })
        return super().render_change_form(request, context, add, change, form_url, obj)


@admin.register(Visita)
class VisitaAdmin(admin.ModelAdmin):
    list_display = ("nombre", "comuna", "estado", "agendada_para", "responsable", "fecha")
    list_filter = ("estado", "comuna")
    search_fields = ("nombre", "correo", "direccion", "proyecto")
    readonly_fields = ("fecha",)

    def get_fields(self, request, obj=None):
        if obj is None and es_vendedor(request):
            return ("nombre", "correo", "telefono", "comuna", "direccion", "proyecto", "horario_preferido")
        return super().get_fields(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(SolicitudMedida)
class SolicitudMedidaAdmin(admin.ModelAdmin):
    list_display = ("fecha", "nombre", "contacto", "estado", "cotizacion")
    list_filter = ("estado",)
    search_fields = ("nombre", "contacto", "descripcion")
    readonly_fields = ("fecha",)

    def get_fields(self, request, obj=None):
        if obj is None and es_vendedor(request):
            return ("nombre", "contacto", "descripcion", "medidas")
        return super().get_fields(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False


class DespachoAdminForm(forms.ModelForm):
    class Media:
        js = ("inventario/despacho.js",)

    def clean(self):
        datos = super().clean()
        if datos.get("modalidad") == Despacho.Modalidad.RETIRO:
            datos.update(comuna="", direccion="")
        return datos


@admin.register(Despacho)
class DespachoAdmin(admin.ModelAdmin):
    form = DespachoAdminForm
    list_display = ("pedido", "modalidad", "salida_desde", "estado", "programado_para", "responsable")
    list_filter = ("modalidad", "estado")
    list_select_related = ("pedido__mueble", "pedido__movimiento")
    search_fields = ("pedido__nombre", "pedido__mueble__sku", "direccion")
    readonly_fields = ("salida_desde",)

    def get_queryset(self, request):
        queryset = super().get_queryset(request)
        if es_vendedor(request):
            return queryset.filter(
                Q(pedido__movimiento__isnull=True) | Q(pedido__movimiento__origen=Ubicacion.LOCAL)
            )
        return queryset

    def formfield_for_foreignkey(self, db_field, request, **kwargs):
        if db_field.name == "pedido" and es_vendedor(request):
            kwargs["queryset"] = pedidos_del_local(Pedido.objects.all()).filter(despacho__isnull=True)
        return super().formfield_for_foreignkey(db_field, request, **kwargs)

    def get_form(self, request, obj=None, **kwargs):
        formulario = super().get_form(request, obj, **kwargs)
        if es_vendedor(request) and "estado" in formulario.base_fields:
            formulario.base_fields["estado"].choices = [
                (estado, estado.label)
                for estado in (Despacho.Estado.PROGRAMADO, Despacho.Estado.REPROGRAMAR)
            ]
            formulario.base_fields["estado"].initial = Despacho.Estado.PROGRAMADO
        return formulario

    def has_change_permission(self, request, obj=None):
        if obj and es_vendedor(request) and obj.estado in (Despacho.Estado.EN_RUTA, Despacho.Estado.ENTREGADO, Despacho.Estado.CANCELADO):
            return False
        return super().has_change_permission(request, obj)

    @admin.display(description="Origen de venta")
    def salida_desde(self, obj):
        if obj and obj.pedido.movimiento_id:
            return obj.pedido.movimiento.get_origen_display()

    def get_readonly_fields(self, request, obj=None):
        return self.readonly_fields + ("pedido",) if obj else self.readonly_fields

    def has_delete_permission(self, request, obj=None):
        return False


@admin.register(Insumo)
class InsumoAdmin(StockPorUbicacionAdmin):
    list_display = ("sku", "nombre", "unidad", "stock_taller", "stock_local")
    search_fields = ("sku", "nombre")
    list_filter = (StockUbicacionFilter, "unidad")

    def get_fields(self, request, obj=None):
        if es_trabajador(request):
            campos = ("sku", "nombre", "unidad")
            return campos + ("stock_taller", "stock_local") if obj else campos
        return super().get_fields(request, obj)

    def get_readonly_fields(self, request, obj=None):
        campos = ("unidad",) if obj and obj.movimientos.exists() else ()
        return campos + ("stock_taller", "stock_local") if es_trabajador(request) else campos

    @admin.display(description="Taller", ordering="taller")
    def stock_taller(self, insumo):
        return insumo.taller

    @admin.display(description="Local de ventas", ordering="local")
    def stock_local(self, insumo):
        return insumo.local


class MovimientoInsumoForm(MovimientoForm):
    class Meta:
        model = MovimientoInsumo
        fields = ("insumo", "origen", "destino", "cantidad", "motivo")


class MovimientoInsumoTallerForm(MovimientoTallerForm):
    class Meta:
        model = MovimientoInsumo
        fields = ("insumo", "cantidad", "motivo")


@admin.register(MovimientoInsumo)
class MovimientoInsumoAdmin(MovimientoAdmin):
    form = MovimientoInsumoForm
    form_taller = MovimientoInsumoTallerForm
    list_display = ("fecha", "tipo", "insumo", "origen", "destino", "cantidad", "motivo")
    search_fields = ("insumo__sku", "insumo__nombre", "motivo")
    list_select_related = ("insumo",)

    def get_fields(self, request, obj=None):
        campos = ("insumo", "cantidad", "motivo")
        if not es_trabajador(request):
            campos += ("origen", "destino")
        return ("operacion", *campos) if obj is None else ("tipo", *campos, "fecha")


class ConsumoFabricacionInline(admin.TabularInline):
    model = ConsumoFabricacion
    extra = 1


@admin.register(OrdenFabricacion)
class OrdenFabricacionAdmin(admin.ModelAdmin):
    list_display = ("id", "mueble", "cantidad", "estado", "fecha", "terminada")
    list_select_related = ("mueble",)
    search_fields = ("mueble__sku", "mueble__nombre", "notas")
    readonly_fields = ("estado", "fecha", "terminada", "entrada")
    inlines = (ConsumoFabricacionInline,)
    actions = ("finalizar_ordenes",)

    def has_change_permission(self, request, obj=None):
        return (obj is None or not obj.terminada) and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False

    @admin.action(description="Finalizar órdenes seleccionadas")
    def finalizar_ordenes(self, request, queryset):
        for pk in queryset.values_list("pk", flat=True):
            try:
                OrdenFabricacion.finalizar(pk)
            except ValidationError as error:
                self.message_user(request, f"Orden {pk}: {' '.join(error.messages)}", level=messages.ERROR)
            else:
                self.log_change(request, OrdenFabricacion.objects.get(pk=pk), "Orden finalizada e inventario actualizado.")
                self.message_user(request, f"Orden {pk} terminada. Inventario actualizado.", level=messages.SUCCESS)


@admin.register(Abono)
class AbonoAdmin(admin.ModelAdmin):
    list_display = ("pedido", "monto", "medio_pago", "referencia", "registrado")
    list_filter = ("medio_pago",)
    fields = ("pedido", "monto", "medio_pago", "referencia", "registrado")

    def formfield_for_choice_field(self, db_field, request, **kwargs):
        if db_field.name == "medio_pago":
            kwargs["choices"] = [("", "Selecciona el medio de pago"), *MedioPago.registrables()]
            kwargs["initial"] = ""
        return super().formfield_for_choice_field(db_field, request, **kwargs)
    readonly_fields = ("registrado",)
    list_select_related = ("pedido__mueble",)
    search_fields = ("pedido__nombre", "pedido__correo", "referencia")

    def has_change_permission(self, request, obj=None):
        return obj is None and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False



@admin.register(ConteoInventario)
class ConteoInventarioAdmin(admin.ModelAdmin):
    list_display = ("fecha", "articulo", "ubicacion", "cantidad_registrada", "cantidad_contada", "diferencia", "aplicado")
    list_filter = ("ubicacion", "aplicado")
    list_select_related = ("mueble", "insumo")
    search_fields = ("mueble__sku", "mueble__nombre", "insumo__sku", "insumo__nombre")
    readonly_fields = ("cantidad_registrada", "diferencia", "fecha", "aplicado", "movimiento_mueble", "movimiento_insumo")
    actions = ("aplicar_seleccionados",)

    def get_queryset(self, request):
        conteos = super().get_queryset(request)
        return conteos.filter(ubicacion=Ubicacion.TALLER) if es_trabajador(request) else conteos

    def get_list_filter(self, request):
        return ("aplicado",) if es_trabajador(request) else super().get_list_filter(request)

    def get_fields(self, request, obj=None):
        campos = ("mueble", "insumo", "cantidad_contada", "notas")
        if not es_trabajador(request) or obj:
            campos += ("ubicacion",)
        return campos + self.readonly_fields if obj else campos

    def has_change_permission(self, request, obj=None):
        return obj is None and super().has_change_permission(request, obj)

    def has_delete_permission(self, request, obj=None):
        return False

    def save_model(self, request, obj, form, change):
        if es_trabajador(request):
            obj.ubicacion = Ubicacion.TALLER
        obj.tomar_referencia()
        super().save_model(request, obj, form, change)

    @admin.action(permissions=["change"], description="Aplicar ajustes de los conteos seleccionados")
    def aplicar_seleccionados(self, request, queryset):
        ubicacion = Ubicacion.TALLER if es_trabajador(request) else None
        for pk in queryset.values_list("pk", flat=True):
            try:
                conteo = ConteoInventario.aplicar(pk, ubicacion_permitida=ubicacion)
            except ValidationError as error:
                self.message_user(request, f"Conteo {pk}: {' '.join(error.messages)}", level=messages.ERROR)
            else:
                self.log_change(request, conteo, "Conteo aplicado al inventario.")
                self.message_user(request, f"Conteo {pk} aplicado.", level=messages.SUCCESS)
