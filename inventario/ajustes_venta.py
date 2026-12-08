from collections import Counter
from dataclasses import dataclass

from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import IntegerField, OuterRef, Subquery, Sum
from django.db.models.functions import Coalesce
from django.utils import timezone

from .models import Abono, AjusteVenta, Despacho, LineaDevuelta, MedioPago, Movimiento, Pedido, Ubicacion


def con_saldos(pedidos, hasta=None):
    ajustes = AjusteVenta.objects.filter(pedido_id=OuterRef("pk")).order_by().values("pedido_id")
    abonos = Abono.objects.filter(pedido_id=OuterRef("pk")).order_by().values("pedido_id")
    if hasta is not None:
        ajustes = ajustes.filter(fecha__lt=hasta)
        abonos = abonos.filter(registrado__lt=hasta)
    return pedidos.annotate(
        pagado=Coalesce(Subquery(abonos.annotate(total=Sum("monto")).values("total"), output_field=IntegerField()), 0),
        descontado=Coalesce(Subquery(ajustes.annotate(total=Sum("descuento")).values("total"), output_field=IntegerField()), 0),
        reembolsado=Coalesce(Subquery(ajustes.annotate(total=Sum("reembolso")).values("total"), output_field=IntegerField()), 0),
    )


@dataclass(frozen=True)
class LineaVenta:
    salida: Movimiento
    precio_unitario: int
    pendiente: int


def lineas_ajustables(pedido):
    detalles = list(pedido.detalles.select_related("movimiento__mueble"))
    lineas = [(detalle.movimiento, detalle.precio_unitario) for detalle in detalles]
    if not lineas and pedido.movimiento_id:
        lineas = [(pedido.movimiento, pedido.precio)]
    historial = LineaDevuelta.objects.filter(venta_id__in=[salida.pk for salida, _ in lineas]).order_by()
    cantidades = {
        fila["venta_id"]: fila["cantidad"]
        for fila in historial.values("venta_id").annotate(cantidad=Sum("entrada__cantidad"))
    }
    return [
        LineaVenta(salida, precio, salida.cantidad - cantidades.get(salida.pk, 0))
        for salida, precio in lineas
    ]


def cancelar_entrega(entrega):
    if entrega and entrega.estado not in (Despacho.Estado.CANCELADO, Despacho.Estado.ENTREGADO):
        if entrega.estado == Despacho.Estado.EN_RUTA:
            raise ValidationError("Actualiza la entrega en ruta antes de cerrar toda la venta.")
        entrega.estado = Despacho.Estado.CANCELADO
        entrega.save(update_fields=["estado"])


@transaction.atomic
def registrar_ajuste(pedido_id, tipo, motivo, usuario, cantidades=(), reembolso=0, medio_reembolso=None):
    if not usuario.is_superuser:
        raise ValidationError("Solo administración puede ajustar una venta.")
    pedido = con_saldos(Pedido.objects.select_for_update()).get(pk=pedido_id)
    entrega = getattr(pedido, "despacho", None)
    lineas = {linea.salida.pk: linea for linea in lineas_ajustables(pedido)}
    devoluciones = Counter()
    descuento = 0
    if tipo == AjusteVenta.Tipo.ANULACION:
        if pedido.anulado or pedido.descontado:
            raise ValidationError("El pedido ya tiene una anulación o devolución. Usa el historial del pedido.")
        if entrega and entrega.estado in (Despacho.Estado.ENTREGADO, Despacho.Estado.EN_RUTA):
            raise ValidationError("El pedido salió a entrega. Registra una devolución cuando regresen los muebles.")
        devoluciones.update({pk: linea.pendiente for pk, linea in lineas.items()})
        descuento = pedido.precio
    elif tipo == AjusteVenta.Tipo.DEVOLUCION:
        if pedido.anulado or not pedido.movimiento_id:
            raise ValidationError("Solo puedes devolver unidades de una venta confirmada.")
        for movimiento_id, cantidad in cantidades:
            if cantidad < 1:
                raise ValidationError("Las unidades devueltas deben ser positivas.")
            devoluciones[movimiento_id] += cantidad
        if not devoluciones:
            raise ValidationError("Indica al menos una unidad devuelta.")
        for movimiento_id, cantidad in devoluciones.items():
            linea = lineas.get(movimiento_id)
            if not linea or cantidad > linea.pendiente:
                raise ValidationError("La cantidad supera lo que falta devolver de esa venta.")
            descuento += cantidad * linea.precio_unitario
    elif tipo == AjusteVenta.Tipo.REEMBOLSO:
        if reembolso <= 0:
            raise ValidationError("Indica el monto que se reembolsó.")
    else:
        raise ValidationError("Elige una operación válida.")

    nuevo_importe = pedido.precio - pedido.descontado - descuento
    if nuevo_importe < 0:
        raise ValidationError("El ajuste supera el total de la venta.")
    if reembolso < 0 or reembolso > max(0, pedido.pagado - pedido.reembolsado - nuevo_importe):
        raise ValidationError("El reembolso supera el saldo a favor del cliente.")

    if reembolso and medio_reembolso not in dict(MedioPago.registrables()):
        raise ValidationError("Selecciona el medio utilizado para reembolsar.")

    if tipo == AjusteVenta.Tipo.ANULACION or (descuento and nuevo_importe == 0):
        cancelar_entrega(entrega)
    if tipo == AjusteVenta.Tipo.ANULACION:
        pedido.anulado = timezone.now()
        pedido.save(update_fields=["anulado"])

    ajuste = AjusteVenta(
        pedido=pedido, tipo=tipo, motivo=motivo, descuento=descuento, reembolso=reembolso,
        medio_reembolso=medio_reembolso if reembolso else MedioPago.SIN_REGISTRO, responsable=usuario,
    )
    ajuste.full_clean()
    ajuste.save()
    for movimiento_id, cantidad in devoluciones.items():
        salida = lineas[movimiento_id].salida
        if salida.origen not in Ubicacion.values:
            raise ValidationError("La salida original no tiene una ubicación válida.")
        entrada = Movimiento(
            mueble=salida.mueble, destino=salida.origen, cantidad=cantidad,
            motivo=f"{ajuste.get_tipo_display()} del pedido {pedido.pk}",
        )
        entrada.full_clean()
        entrada.save()
        LineaDevuelta.objects.create(ajuste=ajuste, venta=salida, entrada=entrada)
    return ajuste
