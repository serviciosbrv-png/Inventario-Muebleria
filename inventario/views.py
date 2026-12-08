from django import forms
from django.contrib import messages
from django.db.models import Count, Q, Sum
from django.shortcuts import get_object_or_404, redirect, render
from django.views.decorators.http import require_http_methods

from .models import Mueble, Pedido, Reserva, Ubicacion, Visita


class SolicitudReservaForm(forms.ModelForm):
    class Meta:
        model = Reserva
        fields = ("nombre", "correo")


def catalogo(request):
    busqueda = request.GET.get("q", "").strip()[:120]
    categoria = request.GET.get("categoria", "")
    if categoria not in Mueble.Categoria.values:
        categoria = ""
    muebles = Mueble.objects.filter(publicado=True)
    if busqueda:
        muebles = muebles.filter(
            Q(nombre__icontains=busqueda) | Q(sku__icontains=busqueda) | Q(descripcion__icontains=busqueda)
        )
    if categoria:
        muebles = muebles.filter(categoria=categoria)
    muebles = muebles.annotate(
        unidades=Sum(
            "movimientos__cantidad",
            filter=Q(movimientos__origen=""),
            default=0,
        ) - Sum(
            "movimientos__cantidad",
            filter=Q(movimientos__destino=""),
            default=0,
        ),
    )
    apartadas = dict(
        Reserva.objects.filter(cancelada=False).exclude(ubicacion="")
        .values("mueble_id").annotate(cantidad=Count("pk"))
        .values_list("mueble_id", "cantidad")
    )
    productos = [
        (mueble, mueble.unidades > apartadas.get(mueble.pk, 0))
        for mueble in muebles
    ]
    return render(request, "inventario/catalogo.html", {
        "productos": productos, "busqueda": busqueda, "categoria": categoria,
        "categorias": Mueble.Categoria.choices,
    })

def detalle_mueble(request, pk):
    mueble = get_object_or_404(Mueble, pk=pk, publicado=True)
    disponible = any(mueble.disponible_en(ubicacion) > 0 for ubicacion in Ubicacion.values)
    return render(
        request, "inventario/detalle.html", {"mueble": mueble, "disponible": disponible}
    )



@require_http_methods(["GET", "POST"])
def solicitar_reserva(request, pk):
    mueble = get_object_or_404(Mueble, pk=pk, publicado=True)
    form = SolicitudReservaForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        reserva = form.save(commit=False)
        reserva.mueble = mueble
        reserva.save()
        messages.success(request, "Recibimos tu solicitud. Te contactaremos por correo para confirmar la disponibilidad.")
        return redirect("catalogo")
    return render(
        request, "inventario/solicitar_reserva.html", {"mueble": mueble, "form": form}
    )


class SolicitudPedidoForm(forms.ModelForm):
    class Meta:
        model = Pedido
        fields = ("nombre", "correo")


@require_http_methods(["GET", "POST"])
def solicitar_compra(request, pk):
    mueble = get_object_or_404(Mueble, pk=pk, publicado=True, precio__isnull=False)
    if not any(
        mueble.disponible_en(ubicacion) > 0 for ubicacion in Ubicacion.values
    ):
        messages.error(request, "Se agotó el stock. Puedes solicitar una reserva.")
        return redirect("solicitar_reserva", pk=mueble.pk)

    form = SolicitudPedidoForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        pedido = form.save(commit=False)
        pedido.mueble = mueble
        pedido.precio = mueble.precio
        pedido.save()
        messages.success(
            request, f"Recibimos el pedido {pedido.pk}. La mueblería confirmará la compra por correo."
        )
        return redirect("catalogo")
    return render(
        request, "inventario/solicitar_compra.html", {"mueble": mueble, "form": form}
    )


class SolicitudVisitaForm(forms.ModelForm):
    class Meta:
        model = Visita
        fields = ("nombre", "correo", "telefono", "comuna", "direccion", "proyecto", "horario_preferido")


@require_http_methods(["GET", "POST"])
def solicitar_visita(request):
    form = SolicitudVisitaForm(request.POST if request.method == "POST" else None)
    if form.is_valid():
        form.save()
        messages.success(request, "Recibimos tu solicitud de visita. Te contactaremos para coordinarla.")
        return redirect("catalogo")
    return render(request, "inventario/solicitar_visita.html", {"form": form})
