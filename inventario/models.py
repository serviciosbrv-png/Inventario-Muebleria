from decimal import Decimal

from django.core.exceptions import ValidationError
from django.core.validators import FileExtensionValidator, MinValueValidator
from django.db import models, transaction
from django.db.models import Q, Sum
from django.utils import timezone


class Ubicacion(models.TextChoices):
    TALLER = "taller", "Taller / fábrica"
    LOCAL = "local", "Local de ventas"


class Mueble(models.Model):
    class Categoria(models.TextChoices):
        COCINA = "cocina", "Cocina"
        BANO = "bano", "Baño"
        ACCESORIOS = "accesorios", "Accesorios"
        LIVING = "living", "Living"
        COMEDOR = "comedor", "Comedor"
        DORMITORIO = "dormitorio", "Dormitorio"
        ORGANIZACION = "organizacion", "Organización"
        OFICINA = "oficina", "Oficina"
        OTROS = "otros", "Otros"

    categoria = models.CharField(max_length=20, choices=Categoria.choices, blank=True)
    descripcion = models.TextField("Descripción", max_length=1500, blank=True)
    material = models.CharField(max_length=150, blank=True)
    medidas = models.CharField(max_length=150, blank=True, help_text="Ejemplo: ancho × alto × fondo.")
    foto = models.ImageField(
        "Fotografía", upload_to="muebles/%Y/%m/", blank=True,
        validators=[FileExtensionValidator(["jpg", "jpeg", "png", "webp"])],
    )
    publicado = models.BooleanField("Mostrar en el catálogo", default=True)

    sku = models.CharField("Código", max_length=40, unique=True)
    nombre = models.CharField(max_length=160)
    precio = models.PositiveIntegerField(
        "Precio de venta (CLP)", null=True, blank=True, validators=[MinValueValidator(1)]
    )

    class Meta:
        ordering = ["nombre", "sku"]

    def __str__(self):
        return f"{self.sku} · {self.nombre}"

    def disponible_en(self, ubicacion):
        return self.stock_en(ubicacion) - self.reservas.filter(
            ubicacion=ubicacion, cancelada=False
        ).count()

    def stock_en(self, ubicacion):
        totales = self.movimientos.aggregate(
            entradas=Sum("cantidad", filter=Q(destino=ubicacion), default=0),
            salidas=Sum("cantidad", filter=Q(origen=ubicacion), default=0),
        )
        return totales["entradas"] - totales["salidas"]


class Movimiento(models.Model):
    mueble = models.ForeignKey(
        Mueble, on_delete=models.PROTECT, related_name="movimientos"
    )
    origen = models.CharField(max_length=10, choices=Ubicacion.choices, blank=True)
    destino = models.CharField(max_length=10, choices=Ubicacion.choices, blank=True)
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    motivo = models.CharField("Motivo o referencia", max_length=200, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-pk"]

    def __str__(self):
        return f"{self.mueble} · {self.cantidad} unidades"

    def clean(self):
        super().clean()
        if self.origen == self.destino:
            raise ValidationError(
                "Indica al menos una ubicación. Si indicas ambas, deben ser distintas."
            )
        if self.mueble_id and self.origen and self.cantidad:
            disponible = self.mueble.disponible_en(self.origen)
            if self.cantidad > disponible:
                raise ValidationError(
                    {"cantidad": f"Hay {disponible} unidades disponibles en el origen."}
                )


class Reserva(models.Model):
    mueble = models.ForeignKey(
        Mueble, on_delete=models.PROTECT, related_name="reservas"
    )
    nombre = models.CharField("Nombre del cliente", max_length=120)
    correo = models.EmailField("Correo electrónico")
    ubicacion = models.CharField(
        "Apartar en", max_length=10, choices=Ubicacion.choices, blank=True
    )
    cancelada = models.BooleanField(default=False)
    pedido = models.OneToOneField(
        "Pedido", on_delete=models.PROTECT, null=True, editable=False, related_name="reserva"
    )
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-pk"]
        verbose_name = "reserva"
        verbose_name_plural = "reservas"

    def __str__(self):
        return f"{self.mueble} · {self.nombre}"

    @property
    def estado(self):
        if self.pedido_id:
            return "Vendida"
        if self.cancelada:
            return "Cancelada"
        return "Apartada" if self.ubicacion else "Pendiente"

    def clean(self):
        super().clean()
        if self.cancelada:
            self.ubicacion = ""
        if self.mueble_id and self.ubicacion:
            apartadas = self.mueble.reservas.filter(
                ubicacion=self.ubicacion, cancelada=False
            ).exclude(pk=self.pk).count()
            if self.mueble.stock_en(self.ubicacion) <= apartadas:
                raise ValidationError(
                    {"ubicacion": "No quedan unidades disponibles en esta ubicación."}
                )


    @classmethod
    @transaction.atomic
    def convertir_en_venta(cls, pk):
        reserva = cls.objects.select_for_update().select_related("mueble").get(pk=pk)
        if reserva.pedido_id or reserva.cancelada or not reserva.ubicacion:
            raise ValidationError("La reserva debe estar apartada y pendiente de venta.")
        if not reserva.mueble.precio:
            raise ValidationError("Define el precio de venta del mueble antes de confirmar.")
        if reserva.mueble.stock_en(reserva.ubicacion) < 1:
            raise ValidationError("Ya no hay stock físico en la ubicación apartada.")

        origen = reserva.ubicacion
        reserva.ubicacion = ""
        reserva.save(update_fields=["ubicacion"])
        salida = Movimiento(mueble=reserva.mueble, origen=origen, cantidad=1)
        salida.full_clean()
        salida.save()
        reserva.pedido = Pedido.objects.create(
            mueble=reserva.mueble,
            nombre=reserva.nombre,
            correo=reserva.correo,
            precio=reserva.mueble.precio,
            movimiento=salida,
        )
        reserva.save(update_fields=["pedido"])
        return reserva.pedido


class Pedido(models.Model):
    mueble = models.ForeignKey(Mueble, on_delete=models.PROTECT, related_name="pedidos")
    nombre = models.CharField("Nombre del cliente", max_length=120)
    correo = models.EmailField("Correo electrónico")
    precio = models.PositiveIntegerField("Precio acordado (CLP)", validators=[MinValueValidator(1)])
    movimiento = models.OneToOneField(
        Movimiento, on_delete=models.PROTECT, null=True, blank=True, editable=False
    )
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-pk"]

    def __str__(self):
        return f"Pedido {self.pk} · {self.mueble}"

    @property
    def estado(self):
        return "Confirmado" if self.movimiento_id else "Pendiente"


class Visita(models.Model):
    class Estado(models.TextChoices):
        SOLICITADA = "solicitada", "Solicitada"
        AGENDADA = "agendada", "Agendada"
        REALIZADA = "realizada", "Realizada"
        CANCELADA = "cancelada", "Cancelada"

    nombre = models.CharField("Nombre del cliente", max_length=120)
    correo = models.EmailField("Correo electrónico")
    telefono = models.CharField("Teléfono", max_length=30, blank=True)
    comuna = models.CharField(max_length=100)
    direccion = models.CharField("Dirección", max_length=200)
    proyecto = models.TextField("Descripción del proyecto", max_length=3000)
    horario_preferido = models.CharField("Horario preferido", max_length=200, blank=True)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.SOLICITADA)
    agendada_para = models.DateTimeField("Fecha y hora acordadas", null=True, blank=True)
    responsable = models.CharField(max_length=120, blank=True)
    observaciones = models.TextField(blank=True)
    cotizacion = models.PositiveIntegerField("Cotización (CLP)", null=True, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-pk"]

    def __str__(self):
        return f"{self.nombre} · {self.comuna}"

    def clean(self):
        super().clean()
        if self.estado in (self.Estado.AGENDADA, self.Estado.REALIZADA) and not self.agendada_para:
            raise ValidationError({"agendada_para": "Indica la fecha y hora acordadas."})


class Despacho(models.Model):
    class Modalidad(models.TextChoices):
        ENVIO = "envio", "Despacho a domicilio"
        RETIRO = "retiro", "Retiro en la ubicación de venta"
        INSTALAR = "instalar", "Instalación a domicilio"

    class Estado(models.TextChoices):
        PENDIENTE = "pendiente", "Pendiente"
        PROGRAMADO = "programado", "Programado"
        EN_RUTA = "en_ruta", "En ruta"
        ENTREGADO = "entregado", "Entregado o retirado"
        REPROGRAMAR = "reprogramar", "Por reprogramar"

    pedido = models.OneToOneField(
        Pedido, on_delete=models.PROTECT, related_name="despacho",
    )
    modalidad = models.CharField(max_length=10, choices=Modalidad.choices)
    estado = models.CharField(max_length=12, choices=Estado.choices, default=Estado.PENDIENTE)
    comuna = models.CharField(max_length=100, blank=True)
    direccion = models.CharField("Dirección", max_length=200, blank=True)
    programado_para = models.DateTimeField("Fecha y hora acordadas", null=True, blank=True)
    responsable = models.CharField(max_length=120, blank=True)
    observaciones = models.TextField(blank=True)

    class Meta:
        ordering = ["-pk"]

    def __str__(self):
        return str(self.pedido)

    def clean(self):
        super().clean()
        errores = {}
        if (
            self.pedido_id and not self.pedido.movimiento_id
            and self.estado not in (self.Estado.PROGRAMADO, self.Estado.REPROGRAMAR)
        ):
            errores["estado"] = "Antes de confirmar la venta puedes programar o reprogramar la entrega."
        if self.modalidad in (self.Modalidad.ENVIO, self.Modalidad.INSTALAR):
            if not self.comuna:
                errores["comuna"] = "Indica la comuna de entrega."
            if not self.direccion:
                errores["direccion"] = "Indica la dirección de entrega."
        if self.modalidad == self.Modalidad.RETIRO and self.estado == self.Estado.EN_RUTA:
            errores["estado"] = "Usa un estado de retiro para esta modalidad."
        if self.estado == self.Estado.PROGRAMADO and not self.programado_para:
            errores["programado_para"] = "Indica la fecha y hora acordadas."
        if errores:
            raise ValidationError(errores)


class Insumo(models.Model):
    class Unidad(models.TextChoices):
        UNIDAD = "un", "Unidades"
        METRO = "m", "Metros"
        METRO_CUADRADO = "m2", "Metros cuadrados"
        LITRO = "l", "Litros"
        KILO = "kg", "Kilogramos"

    sku = models.CharField("Código", max_length=40, unique=True)
    nombre = models.CharField(max_length=160)
    unidad = models.CharField("Unidad de medida", max_length=5, choices=Unidad.choices)

    class Meta:
        ordering = ["nombre", "sku"]

    def __str__(self):
        return f"{self.sku} · {self.nombre}"

    def stock_en(self, ubicacion):
        totales = self.movimientos.aggregate(
            entradas=Sum("cantidad", filter=Q(destino=ubicacion), default=0),
            salidas=Sum("cantidad", filter=Q(origen=ubicacion), default=0),
        )
        return (totales["entradas"] - totales["salidas"]).quantize(Decimal("0.001"))


class MovimientoInsumo(models.Model):
    insumo = models.ForeignKey(
        Insumo, on_delete=models.PROTECT, related_name="movimientos"
    )
    origen = models.CharField(max_length=10, choices=Ubicacion.choices, blank=True)
    destino = models.CharField(max_length=10, choices=Ubicacion.choices, blank=True)
    cantidad = models.DecimalField(
        max_digits=12, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))],
    )
    motivo = models.CharField(max_length=200)
    orden = models.ForeignKey(
        "OrdenFabricacion", on_delete=models.PROTECT, null=True, editable=False,
        related_name="salidas",
    )
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-pk"]
        verbose_name = "movimiento de insumo"
        verbose_name_plural = "movimientos de insumos"
        constraints = [
            models.CheckConstraint(condition=Q(cantidad__gt=0), name="insumo_cantidad_positiva"),
            models.CheckConstraint(condition=~Q(origen=models.F("destino")), name="insumo_distinta_ubicacion"),
        ]

    def __str__(self):
        return f"{self.insumo} · {self.cantidad} {self.insumo.unidad}"

    def clean(self):
        super().clean()
        if self.origen == self.destino:
            raise ValidationError("Indica al menos una ubicación. Si indicas ambas, deben ser distintas.")
        if self.insumo_id and self.cantidad is not None:
            if self.insumo.unidad == Insumo.Unidad.UNIDAD and self.cantidad % 1:
                raise ValidationError({"cantidad": "Ingresa una cantidad entera para este insumo."})
            if self.origen and self.cantidad > self.insumo.stock_en(self.origen):
                raise ValidationError({"cantidad": "La cantidad supera el stock del origen."})


class OrdenFabricacion(models.Model):
    mueble = models.ForeignKey(Mueble, on_delete=models.PROTECT)
    cantidad = models.PositiveIntegerField(validators=[MinValueValidator(1)])
    notas = models.TextField(blank=True)
    fecha = models.DateTimeField(auto_now_add=True)
    en_proceso = models.BooleanField("Fabricación iniciada", default=False)
    terminada = models.DateTimeField("Fecha de finalización", null=True, editable=False)
    entrada = models.OneToOneField(
        Movimiento, on_delete=models.PROTECT, null=True, editable=False
    )

    class Meta:
        ordering = ["-fecha", "-pk"]
        verbose_name = "orden de fabricación"
        verbose_name_plural = "órdenes de fabricación"

    def __str__(self):
        return f"Orden {self.pk} · {self.mueble}"

    @property
    def estado(self):
        if self.terminada:
            return "Terminada"
        return "En fabricación" if self.en_proceso else "Por iniciar"

    @classmethod
    @transaction.atomic
    def finalizar(cls, pk):
        orden = cls.objects.select_for_update().get(pk=pk)
        if orden.terminada:
            raise ValidationError("La orden ya está terminada.")
        if not orden.consumos.exists():
            raise ValidationError("Registra al menos un insumo consumido antes de finalizar.")
        for consumo in orden.consumos.select_related("insumo"):
            salida = MovimientoInsumo(
                insumo=consumo.insumo,
                origen=Ubicacion.TALLER,
                cantidad=consumo.cantidad,
                motivo=f"Fabricación · orden {orden.pk}",
                orden=orden,
            )
            try:
                salida.full_clean()
            except ValidationError as error:
                raise ValidationError([f"{consumo.insumo}: {mensaje}" for mensaje in error.messages]) from error
            salida.save()

        entrada = Movimiento(
            mueble=orden.mueble, destino=Ubicacion.TALLER, cantidad=orden.cantidad,
            motivo=f"Fabricación · orden {orden.pk}"
        )
        entrada.full_clean()
        entrada.save()
        orden.entrada = entrada
        orden.terminada = timezone.now()
        orden.save(update_fields=["entrada", "terminada"])


class ConsumoFabricacion(models.Model):
    orden = models.ForeignKey(OrdenFabricacion, on_delete=models.CASCADE, related_name="consumos")
    insumo = models.ForeignKey(Insumo, on_delete=models.PROTECT)
    cantidad = models.DecimalField(
        max_digits=12, decimal_places=3, validators=[MinValueValidator(Decimal("0.001"))],
    )

    class Meta:
        verbose_name = "consumo de fabricación"
        verbose_name_plural = "consumos de fabricación"
        constraints = [
            models.UniqueConstraint(fields=["orden", "insumo"], name="uso_insumo_unico_por_orden"),
        ]

    def clean(self):
        super().clean()
        if self.insumo_id and self.insumo.unidad == Insumo.Unidad.UNIDAD and self.cantidad and self.cantidad % 1:
            raise ValidationError({"cantidad": "Ingresa una cantidad entera para este insumo."})


class Abono(models.Model):
    pedido = models.ForeignKey(
        Pedido, on_delete=models.PROTECT, related_name="abonos",
        limit_choices_to={"movimiento__isnull": False},
    )
    monto = models.PositiveIntegerField("Monto (CLP)", validators=[MinValueValidator(1)])
    referencia = models.CharField(max_length=160, blank=True)
    registrado = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-registrado", "-pk"]
        constraints = [
            models.CheckConstraint(condition=Q(monto__gt=0), name="abono_monto_positivo"),
        ]

    def __str__(self):
        return f"Abono de {self.monto} CLP · pedido {self.pedido_id}"

    def clean(self):
        super().clean()
        if self.pedido_id and not self.pedido.movimiento_id:
            raise ValidationError({"pedido": "Selecciona un pedido confirmado."})
        if self.pedido_id and self.monto:
            abonado = self.pedido.abonos.exclude(pk=self.pk).aggregate(
                total=Sum("monto", default=0)
            )["total"]
            if self.monto > self.pedido.precio - abonado:
                raise ValidationError({"monto": "El abono supera el saldo del pedido."})



class SolicitudMedida(models.Model):
    class Estado(models.TextChoices):
        RECIBIDA = "recibida", "Recibida"
        COTIZADA = "cotizada", "Cotizada"
        TRABAJO = "trabajo", "En trabajo"
        TERMINADA = "terminada", "Terminada"
        CANCELADA = "cancelada", "Cancelada"

    nombre = models.CharField("Nombre del cliente", max_length=120)
    contacto = models.CharField("Teléfono o correo", max_length=160)
    descripcion = models.TextField("Descripción del mueble", max_length=3000)
    medidas = models.CharField("Medidas aproximadas", max_length=150, blank=True)
    estado = models.CharField(max_length=10, choices=Estado.choices, default=Estado.RECIBIDA)
    cotizacion = models.PositiveIntegerField("Cotización (CLP)", null=True, blank=True)
    avances = models.TextField("Avances del proyecto", blank=True)
    visita = models.ForeignKey(Visita, on_delete=models.SET_NULL, null=True, blank=True)
    fecha = models.DateTimeField(auto_now_add=True)

    class Meta:
        ordering = ["-fecha", "-pk"]
        verbose_name = "solicitud a medida"
        verbose_name_plural = "solicitudes a medida"

    def __str__(self):
        return self.nombre
