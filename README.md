# Inventario Muebles Bravo

Sistema local para gestionar el stock del taller y del local de ventas, el catálogo, pedidos, reservas, abonos, fabricación, proyectos a medida y la agenda de visitas y entregas. Incluye paneles con permisos para administración, ventas y taller.

## Documentación

- [Desarrollo y mantenimiento](docs/desarrollo.md)
- [Operación, respaldos y puesta en marcha](docs/operacion.md)

## Instalar en Windows

Abre PowerShell en el repositorio. Usa Python 3.12 o posterior.

```powershell
py -m venv .venv
$python = ".\.venv\Scripts\python.exe"
& $python -m pip install -r requirements.txt
& $python manage.py migrate
& $python manage.py configurar_roles
& $python manage.py cargar_catalogo
& $python manage.py createsuperuser
& $python manage.py runserver 127.0.0.1:8000
```

Abre el [inicio de sesión](http://127.0.0.1:8000/) o el [catálogo público](http://127.0.0.1:8000/catalogo/). La carga inicial incorpora 35 fichas como borradores, con fotos cuando están disponibles. Registra existencias reales y revisa los precios antes de publicarlas.

Para crear un usuario de ventas o del taller, entra a **Usuarios** desde administración, crea la cuenta, activa **Es staff** y asígnale el grupo **Vendedores** o **Trabajadores del taller**.

## Piloto con existencias simuladas

Desde otra terminal, puedes preparar un piloto en su propia base de datos.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python manage.py migrate --settings=config.piloto
& $python manage.py configurar_roles --settings=config.piloto
& $python manage.py cargar_catalogo --piloto --settings=config.piloto
& $python manage.py createsuperuser --settings=config.piloto
& $python manage.py runserver 127.0.0.1:8001 --settings=config.piloto
```

El [catálogo piloto](http://127.0.0.1:8001/catalogo/) publica cinco muebles de muestra con cantidades simuladas. Los usuarios y registros del piloto tienen su propia base. La carga de catálogo solo incorpora códigos nuevos.

## Pruebas

```powershell
& .\.venv\Scripts\python.exe manage.py test
```

Las bases SQLite, la clave de Django y los archivos subidos desde el panel se guardan en el equipo. El sistema genera una clave local al iniciar o lee la variable de entorno `DJANGO_SECRET_KEY`. Esta configuración está preparada para desarrollo local.


## Respaldar y verificar una recuperación

El respaldo guarda una copia consistente de la base SQLite elegida y las fotos asociadas a sus fichas. Por defecto los archivos quedan en la carpeta local `respaldos`.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python manage.py respaldar
& $python manage.py respaldar --settings=config.piloto
```

Cada archivo indica si corresponde a la base principal o al piloto. Para verificar y recuperar uno, usa el nombre que imprimió el comando anterior y una carpeta nueva.

```powershell
$ultimo = Get-ChildItem .\respaldos\db-*.zip | Sort-Object LastWriteTime -Descending | Select-Object -First 1
& $python manage.py recuperar_respaldo $ultimo.FullName --destino .\respaldos\recuperacion
```

La recuperación valida la integridad de la base, los archivos y sus referencias. Entrega `base.sqlite3` y la carpeta `media` para su revisión por separado del sistema en uso. Los respaldos contienen los datos de la mueblería y se guardan fuera del control de versiones.

## Mínimos de existencias

En administración, abre un mueble y configura sus mínimos de taller y local. El valor inicial es 2 por ubicación y 0 desactiva la alerta correspondiente. El panel de reposición usa el stock disponible, sugiere traslados desde el excedente del taller y muestra cuántas unidades siguen faltando. Las sugerencias no crean movimientos.


## Operaciones del día a día

- En **Punto de venta → Vender varios muebles**, selecciona productos y cantidades. El sistema muestra precio, stock disponible y total antes de confirmar.
- En **Inventario → Ver conteos de inventario**, registra lo contado y aplica el ajuste desde la lista. Si hubo movimientos desde el registro, toma un nuevo conteo.
- En **Inventario → Cargar planilla de inventario**, descarga la plantilla CSV, revisa las filas y confirma. Las fichas nuevas quedan ocultas y las cantidades con historial se corrigen mediante conteos.
- En **Entregas y cobros**, consulta los despachos y retiros de hoy, los atrasados o por reprogramar y las ventas con saldo pendiente.


## Anulaciones y devoluciones

Desde la ficha de un pedido, administración puede seleccionar **Registrar ajuste**. Para anular un pedido que aún no salía a entrega, usa **Anulación**. Para muebles que regresaron, usa **Devolución** e indica qué unidades volvieron. El stock se reintegra a la ubicación de la salida original.

Si queda saldo a favor del cliente, usa **Reembolso registrado** una vez que hayas entregado ese dinero. El sistema conserva los abonos, los ajustes, los movimientos y el responsable de cada operación.


## Cierre diario

En **Cierre diario**, administración puede escoger una fecha y revisar cobros, reembolsos e ingreso neto en efectivo, transferencia y tarjeta. El saldo por cobrar y el saldo a favor de clientes corresponden al final de la fecha seleccionada en la hora local de Chile. Los movimientos anteriores a este cambio aparecen como **Sin medio registrado**.


## Comprobantes internos

Desde un pedido confirmado puedes abrir **Ver comprobante de venta**. En el historial de abonos, administración también puede abrir el comprobante de cada pago. Usa **Imprimir o guardar PDF** en el navegador. El comprobante de venta refleja su estado actual y los ajustes registrados.


## Plan de cierre y puesta en marcha

1. **Validar el software.** Ejecutar las pruebas y recorrer los flujos del piloto en el puerto `8001` con administración, ventas y taller. Confirmar que cada perfil puede realizar su tarea y que los cambios de stock respetan las ubicaciones.
2. **Validar instalación y recuperación.** Instalar desde una copia limpia del código, generar los datos iniciales y abrir una copia recuperada con sus fotos y pedidos. Mantener copia de la base principal y del piloto por separado.
3. **Preparar el puerto 8000.** Elegir cinco fichas, confirmar sus datos, registrar cantidades físicas por ubicación y crear cuentas personales con su rol. Probar el acceso de administración antes de desactivar las cuentas temporales. Consultar el avance con `manage.py verificar_operacion`.
4. **Realizar la primera jornada.** El taller registra una entrada, administración registra un traslado y ventas confirma un pedido y agenda su retiro o despacho. Administración registra el abono, consulta el cierre y compara el stock final con el conteo físico. Cuando el equipo confirme cantidades y saldos, dejar un respaldo verificado de la base principal.

El criterio de cierre es completar el circuito sin diferencias de stock o caja, verificar el respaldo y contar con un usuario personal por cada rol en uso.


## Ensayar una copia recuperada

Después de ejecutar `recuperar_respaldo`, puedes consultar la aplicación con la copia en modo de solo lectura. El ensayo comprueba el catálogo, sus fotos y el acceso a pedidos.

```powershell
$env:MUEBLERIA_COPIA_RECUPERADA = (Resolve-Path .\respaldos\recuperacion).Path
& .\.venv\Scripts\python.exe manage.py ensayar_recuperacion --settings=config.recuperacion
```


## Agenda mensual

En **Agenda** puedes cambiar de mes y abrir visitas, despachos, retiros e instalaciones desde su fecha. En celular se muestran las actividades agrupadas por día. Las entregas por reprogramar están en **Entregas y cobros**.
