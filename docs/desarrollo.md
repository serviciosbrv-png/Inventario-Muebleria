# Desarrollo y mantenimiento

## Entorno local

El sistema está desarrollado con Python, Django y SQLite. Usa plantillas HTML de Django, estilos CSS y JavaScript sin compilación de frontend. En Windows, sigue la [instalación del README](../README.md#instalar-en-windows) y usa la versión de las dependencias fijada en [requirements.txt](../requirements.txt).

| Configuración | Uso |
|---|---|
| `config.settings` | Instancia principal en `127.0.0.1:8000`, con `db.sqlite3`. |
| `config.piloto` | Demostración en `127.0.0.1:8001`, con `piloto.sqlite3` y cookies de sesión propias. |
| `config.recuperacion` | Ensayo en modo de solo lectura sobre una carpeta recuperada, indicada en `MUEBLERIA_COPIA_RECUPERADA`. |

El catálogo de arranque viene del directorio `inventario/catalogo_base/`. Los entornos locales leen sus fotografías desde `media/`. La clave local se genera en `.django-secret-key` o se lee de `DJANGO_SECRET_KEY`. Mantén las bases, credenciales, archivos de operación y respaldos fuera de Git.

## Mapa del código

| Componente | Responsabilidad |
|---|---|
| `config/urls.py`, `inventario/acceso.py` y `roles.py` | Rutas, inicio de sesión y acceso por perfil. |
| `inventario/models.py` y `admin.py` | Datos, movimientos y formularios de administración. |
| `inventario/views.py` y `operacion.py` | Catálogo público y pantallas de trabajo. |
| `inventario/ventas.py`, `ajustes_venta.py` y `caja.py` | Confirmación de ventas, anulaciones, devoluciones y cierre diario. |
| `inventario/importacion.py`, `calendario.py` y `comprobantes.py` | Carga desde CSV, agenda mensual y comprobantes imprimibles. |
| `inventario/respaldos.py` y `management/commands/` | Catálogo inicial, roles, comprobación operativa y recuperación. |
| `inventario/templates/` y `inventario/static/` | Pantallas, componentes visuales y paleta compartida para modo claro y oscuro. |

## Reglas que deben conservar los cambios

- El stock físico se calcula a partir de movimientos por ubicación. El disponible descuenta las unidades apartadas. Una corrección debe quedar trazada como movimiento.
- Una venta múltiple debe confirmar todas sus líneas en la misma transacción. El taller gestiona sus existencias y consulta las del local. Ventas registra entradas y ventas del local. Las mutaciones y consultas deben respetar los permisos del servidor.
- Los registros de abonos y ajustes conservan su fecha y monto. Las devoluciones reintegran las unidades al origen de la salida. El cierre y la agenda usan el huso horario de Santiago.
- El calendario usa los registros de visitas y despachos. Los eventos cancelados se omiten y las entregas por reprogramar se consultan en Seguimiento.
- Las rutas deben ser relativas al servidor en uso para que los roles y el cierre de sesión respeten el puerto y la sesión correspondientes.

## Verificación de cambios

Desde la raíz del repositorio, activa el entorno o usa su ejecutable directamente.

```powershell
$python = ".\.venv\Scripts\python.exe"
& $python manage.py check
& $python manage.py test
& $python manage.py makemigrations --check --dry-run
& $python manage.py migrate --check
& $python manage.py migrate --check --settings=config.piloto
git diff --check
```

Cuando cambies modelos, genera y versiona la migración. Pruébala en una base limpia y en una copia de la instalación existente antes de actualizar ambos entornos. Para cambios visuales, revisa el piloto con los roles afectados, en escritorio y celular, y comprueba el contraste en ambos temas.

Los puertos 8000 y 8001 corresponden a desarrollo local. La futura conexión entre local, taller, oficina y casa usa el mismo modelo de permisos, pero el despliegue en un servidor propio y el acceso remoto se definirán si el cliente aprueba esa etapa. Consulta el [plan de puesta en marcha](operacion.md#puesta-en-marcha).
