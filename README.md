# Inventario Muebles Bravo

Sistema local para gestionar el stock del taller y del local de ventas, el catálogo, pedidos, reservas, abonos, fabricación, proyectos a medida y la agenda de visitas y entregas. Incluye paneles con permisos para administración, ventas y taller.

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

Abre el [catálogo](http://127.0.0.1:8000/) o el [inicio de sesión interno](http://127.0.0.1:8000/ingresar/). La carga inicial incorpora 35 fichas como borradores, con fotos cuando están disponibles. Registra existencias reales y revisa los precios antes de publicarlas.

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

El [piloto](http://127.0.0.1:8001/) publica cinco muebles de muestra con cantidades simuladas. Los usuarios y registros del piloto tienen su propia base. La carga de catálogo solo incorpora códigos nuevos.

## Pruebas

```powershell
& .\.venv\Scripts\python.exe manage.py test
```

Las bases SQLite, la clave de Django y los archivos subidos desde el panel se guardan en el equipo. El sistema genera una clave local al iniciar o lee la variable de entorno `DJANGO_SECRET_KEY`. Esta configuración está preparada para desarrollo local.
