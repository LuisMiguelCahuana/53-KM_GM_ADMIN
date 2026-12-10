# KM_GLOBALMICHA — Panel administrativo (Streamlit)

Aplicación web independiente para administrar los datos de KM_GLOBALMICHA en Supabase.
No modifica el APK Android ni despliega cambios en la Edge Function móvil.

## Módulos incluidos

- Dashboard de recorridos y vehículos.
- Consulta y filtros de recorridos.
- Edición de datos operativos del recorrido.
- Visualización de fotos almacenadas como URL.
- Reemplazo de fotos en Cloudinary (si se configuran sus secretos).
- Exportación a Excel.
- Consulta de vehículos y asignaciones.
- Auditoría de cambios mediante trigger PostgreSQL.

## Requisitos en Supabase

Este panel está preparado para el esquema de `esquema_inicial_supabase_kilometraje.sql` incluido en el proyecto KM_GLOBALMICHA y sus columnas actuales:
`recorridos`, `vehiculos_activos`, `asignaciones_vehiculos`, `perfiles`.

### 1. Crear un usuario administrador

1. En Supabase Dashboard > Authentication > Users, crea o invita el usuario administrador.
2. En SQL Editor, consulta el ID del usuario:
   ```sql
   select id, email from auth.users where email = 'admin@empresa.com';
   ```
3. Asigna su rol:
   ```sql
   update public.perfiles
   set rol = 'administrador', activo = true
   where id = 'UUID_DEL_USUARIO';
   ```
4. Asegúrate de que el usuario pueda iniciar sesión con correo y contraseña.

No pongas el rol administrador en los metadatos editables del usuario. El panel consulta `public.perfiles.rol`.

### 2. Crear tabla de auditoría

Ejecuta una sola vez `sql/001_auditoria_admin.sql` en Supabase SQL Editor.

El trigger registra el estado anterior y posterior de cada actualización realizada sobre `public.recorridos`. En esta primera versión registra el cambio de base de datos, pero no identifica todavía el correo del administrador en cada fila. No se debe borrar la tabla de auditoría en producción.

## Publicación en Streamlit Community Cloud

1. Crea un repositorio privado en GitHub y sube el contenido de esta carpeta.
2. En https://share.streamlit.io/ selecciona **New app**.
3. Selecciona el repositorio, rama y archivo principal `app.py`.
4. En App settings > Secrets pega:
   ```toml
   SUPABASE_URL = "https://TU-PROYECTO.supabase.co"
   SUPABASE_ANON_KEY = "TU_ANON_O_PUBLISHABLE_KEY"
   SUPABASE_SERVICE_ROLE_KEY = "TU_SERVICE_ROLE_KEY"
   ```
5. Para habilitar reemplazo de fotografías agrega también:
   ```toml
   CLOUDINARY_CLOUD_NAME = "..."
   CLOUDINARY_API_KEY = "..."
   CLOUDINARY_API_SECRET = "..."
   ```
6. Guarda y espera el despliegue.

## Seguridad importante

- La service_role nunca se incluye en el repositorio ni en el navegador.
- El inicio de sesión se valida primero contra Supabase Auth.
- Solo los usuarios con `perfiles.rol = 'administrador'` y `activo = true` reciben acceso al panel.
- El panel usa service_role únicamente en el servidor Streamlit, después de validar el rol.
- Mantén el repositorio privado y limita los administradores de GitHub y Streamlit.
- No compartas capturas de Secrets ni pegues claves privadas en el chat.
- Revisa y rota cualquier secreto que haya sido expuesto previamente.

## Límites de esta primera versión

- No modifica la aplicación Android, Cloudflare Worker ni Edge Function.
- No sincroniza cambios hacia una hoja Google Sheets / ControlPerdidas.
- La edición de kilometraje final recalcula `total_recorrido` y `estado` mediante columnas generadas en PostgreSQL.
- La sustitución de fotografías carga un nuevo archivo a Cloudinary y actualiza la URL del recorrido; el archivo anterior no se elimina.
- Antes de habilitar cambios en datos reales, prueba con un registro de prueba y verifica el trigger de auditoría.
- La exportación a Excel refleja los registros de Supabase, no los datos que aún no se hayan sincronizado desde un dispositivo.

## Esquema de la aplicación

- `app.py`: interfaz y módulos.
- `sql/001_auditoria_admin.sql`: tabla y trigger de auditoría.
- `.streamlit/secrets.toml.example`: plantilla de configuración sin secretos.
