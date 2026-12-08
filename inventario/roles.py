GRUPO_VENDEDORES = "Vendedores"
GRUPO_TRABAJADORES = "Trabajadores del taller"

PERMISOS_VENDEDOR = {
    "mueble": ("view",),
    "movimiento": ("view", "add"),
    "pedido": ("view", "add", "change"),
    "reserva": ("view", "add"),
    "visita": ("view", "add"),
    "solicitudmedida": ("view", "add"),
    "despacho": ("view", "add", "change"),
}


PERMISOS_TRABAJADOR = {
    "mueble": ("view", "add", "change"),
    "movimiento": ("view", "add"),
    "insumo": ("view", "add", "change"),
    "movimientoinsumo": ("view", "add"),
    "ordenfabricacion": ("view", "add", "change"),
    "consumofabricacion": ("view", "add", "change", "delete"),
    "conteoinventario": ("view", "add", "change"),
}


def es_trabajador(request):
    if not hasattr(request, "_es_trabajador"):
        usuario = request.user
        request._es_trabajador = (
            not usuario.is_superuser and usuario.groups.filter(name=GRUPO_TRABAJADORES).exists()
        )
    return request._es_trabajador


def es_vendedor(request):
    if not hasattr(request, "_es_vendedor"):
        usuario = request.user
        request._es_vendedor = (
            not usuario.is_superuser and usuario.groups.filter(name=GRUPO_VENDEDORES).exists()
        )
    return request._es_vendedor
