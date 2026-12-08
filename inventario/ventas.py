from collections import Counter

from django import forms
from django.core.exceptions import ValidationError
from django.db import transaction
from django.db.models import Count, OuterRef, Q, Subquery, Sum
from django.db.models.functions import Coalesce

from .models import DetalleVenta, Mueble, Movimiento, Pedido, Reserva, Ubicacion


def muebles_para_venta(queryset):
    apartadas = Reserva.objects.filter(
        mueble_id=OuterRef("pk"), ubicacion=Ubicacion.LOCAL, cancelada=False,
    ).order_by().values("mueble_id").annotate(cantidad=Count("pk")).values("cantidad")
    return queryset.annotate(
        local=Sum("movimientos__cantidad", filter=Q(movimientos__destino=Ubicacion.LOCAL), default=0)
        - Sum("movimientos__cantidad", filter=Q(movimientos__origen=Ubicacion.LOCAL), default=0),
        apartadas_local=Coalesce(Subquery(apartadas), 0),
    )


class VentaLocalSelect(forms.Select):
    def create_option(self, name, value, label, selected, index, subindex=None, attrs=None):
        opcion = super().create_option(name, value, label, selected, index, subindex, attrs)
        mueble = getattr(value, "instance", None)
        if mueble is not None:
            opcion["attrs"]["data-precio"] = mueble.precio or ""
            opcion["attrs"]["data-disponible"] = max(0, mueble.local - mueble.apartadas_local)
        return opcion


@transaction.atomic
def confirmar_venta_local(nombre, correo, articulos):
    cantidades = Counter()
    for mueble_id, cantidad in articulos:
        if cantidad < 1:
            raise ValidationError("Cada producto debe tener una cantidad positiva.")
        cantidades[mueble_id] += cantidad
    if not cantidades:
        raise ValidationError("Agrega al menos un mueble a la venta.")

    muebles = Mueble.objects.select_for_update().order_by("pk").in_bulk(cantidades)
    if muebles.keys() != cantidades.keys():
        raise ValidationError("Uno de los muebles ya no está disponible en el inventario.")

    total = 0
    lineas = []
    for mueble_id, cantidad in cantidades.items():
        mueble = muebles[mueble_id]
        if not mueble.precio:
            raise ValidationError(f"{mueble.nombre} necesita un precio de venta.")
        disponible = mueble.disponible_en(Ubicacion.LOCAL)
        if cantidad > disponible:
            raise ValidationError(f"{mueble.nombre}: quedan {disponible} unidades disponibles en el local.")
        total += cantidad * mueble.precio
        movimiento = Movimiento(
            mueble=mueble, cantidad=cantidad, origen=Ubicacion.LOCAL, motivo="Venta confirmada",
        )
        movimiento.full_clean()
        lineas.append((movimiento, mueble.precio))

    principal = lineas[0][0]
    pedido = Pedido(mueble=principal.mueble, nombre=nombre, correo=correo, precio=total)
    pedido.full_clean()
    for movimiento, _ in lineas:
        movimiento.save()
    pedido.movimiento = principal
    pedido.save()
    DetalleVenta.objects.bulk_create([
        DetalleVenta(pedido=pedido, movimiento=movimiento, precio_unitario=precio)
        for movimiento, precio in lineas
    ])
    return pedido
