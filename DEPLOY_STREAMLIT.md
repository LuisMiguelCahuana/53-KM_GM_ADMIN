# Despliegue paso a paso

## A. GitHub

Sube únicamente los archivos del proyecto Streamlit. No subas `secrets.toml` ni las claves del proyecto.

## B. Supabase

1. Confirma que la aplicación Android apunta al mismo proyecto Supabase que usarás en Streamlit.
2. Crea el usuario administrador en Authentication.
3. Cambia su rol en `public.perfiles` a `administrador` y confirma `activo = true`.
4. Ejecuta `sql/001_auditoria_admin.sql`.
5. Comprueba que la tabla `recorridos` tiene las columnas que aparecen en el esquema SQL del proyecto.

## C. Streamlit Cloud

1. Conecta GitHub.
2. Selecciona `app.py`.
3. Configura los Secrets.
4. Publica.
5. Prueba inicio de sesión con el administrador.
6. Comprueba el Dashboard, la búsqueda y exportación.
7. Edita únicamente un recorrido de prueba y comprueba la tabla `auditoria_recorridos`.

## D. No hacer todavía

- No cambies `android/src/deployment-config.js`.
- No despliegues de nuevo el APK.
- No cambies la Edge Function `km-api`.
- No desactives Cloudflare ni el backend anterior como parte de este panel.
