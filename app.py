import io
import re
import html
import math
from datetime import date, datetime
from decimal import Decimal, InvalidOperation

import pandas as pd
import streamlit as st
import streamlit.components.v1 as components
from supabase import create_client, Client
from postgrest.exceptions import APIError

st.set_page_config(
    page_title="KM_GLOBALMICHA | Administración",
    page_icon="🚙",
    layout="wide",
    initial_sidebar_state="expanded",
)

# ---------------------------------------------------------------------
# Configuración y seguridad
# ---------------------------------------------------------------------
REQUIRED_SECRETS = ["SUPABASE_URL", "SUPABASE_ANON_KEY", "SUPABASE_SERVICE_ROLE_KEY"]

def get_secret(name: str, default=None):
    try:
        return st.secrets.get(name, default)
    except Exception:
        return default

def make_client(url: str, key: str) -> Client:
    return create_client(url, key)

def admin_client() -> Client:
    return make_client(get_secret("SUPABASE_URL"), get_secret("SUPABASE_SERVICE_ROLE_KEY"))

def login_client() -> Client:
    return make_client(get_secret("SUPABASE_URL"), get_secret("SUPABASE_ANON_KEY"))

def clear_session():
    for key in ["authenticated", "user_id", "email", "profile", "admin_db"]:
        st.session_state.pop(key, None)

def login():
    st.markdown("<div style='text-align:center;font-size:42px'>🚙</div>", unsafe_allow_html=True)
    st.title("KM_GLOBALMICHA")
    st.caption("Panel administrativo · Control de kilometraje")
    with st.form("login_form"):
        email = st.text_input("Correo electrónico", placeholder="administrador@empresa.com")
        password = st.text_input("Contraseña", type="password")
        submitted = st.form_submit_button("Ingresar", use_container_width=True)
    if submitted:
        if not email.strip() or not password:
            st.error("Ingresa tu correo y contraseña.")
            return
        try:
            auth = login_client()
            result = auth.auth.sign_in_with_password({"email": email.strip(), "password": password})
            user = result.user
            if not user:
                st.error("No se pudo validar el usuario.")
                return
            # La consulta se realiza con el JWT del usuario; RLS permite consultar su propio perfil.
            profile_result = auth.table("perfiles").select("id,nombres_apellidos,rol,activo").eq("id", user.id).maybe_single().execute()
            profile = profile_result.data
            if not profile or not profile.get("activo") or profile.get("rol") != "administrador":
                auth.auth.sign_out()
                st.error("Tu cuenta no tiene permisos de administrador activos.")
                return
            st.session_state["authenticated"] = True
            st.session_state["user_id"] = user.id
            st.session_state["email"] = user.email or email.strip()
            st.session_state["profile"] = profile
            st.session_state["admin_db"] = admin_client()
            st.rerun()
        except Exception as exc:
            st.error(f"No se pudo iniciar sesión. Verifica tus credenciales y la configuración. Detalle: {exc}")

for secret in REQUIRED_SECRETS:
    if not get_secret(secret):
        st.error(f"Falta configurar `{secret}` en Streamlit Cloud → Settings → Secrets.")
        st.stop()

if not st.session_state.get("authenticated"):
    login()
    st.stop()

db: Client = st.session_state["admin_db"]
profile = st.session_state.get("profile", {})
admin_name = profile.get("nombres_apellidos") or st.session_state.get("email", "Administrador")

# ---------------------------------------------------------------------
# Utilidades
# ---------------------------------------------------------------------
RECORRIDO_FIELDS = [
    "id", "clave_idempotencia", "fecha", "placa", "km_inicial", "km_final",
    "total_recorrido", "estado", "nom_personal", "celular", "cuadrilla", "item",
    "unidad_negocio", "servicio_electrico", "ceco", "foto_km_inicial_url",
    "foto_km_final_url", "ubicacion_inicial", "ubicacion_final", "observacion",
    "marcador_sincronizacion", "comb_gln", "lubr_gl_ns", "descripcion_actividad",
    "contrato", "exportado_controlperdidas", "exportado_at", "created_at", "updated_at",
]
EDITABLE_FIELDS = [
    "fecha", "placa", "km_inicial", "km_final", "nom_personal", "celular",
    "cuadrilla", "item", "unidad_negocio", "servicio_electrico", "ceco",
    "observacion", "comb_gln", "lubr_gl_ns", "descripcion_actividad", "contrato",
    "foto_km_inicial_url", "foto_km_final_url",
]
FIELD_LABELS = {
    "fecha": "Fecha", "placa": "Placa", "km_inicial": "KM inicial",
    "km_final": "KM final", "nom_personal": "Técnico", "celular": "Celular",
    "cuadrilla": "Cuadrilla", "item": "Ítem", "unidad_negocio": "UUNN",
    "servicio_electrico": "Servicio eléctrico", "ceco": "Centro de costos",
    "observacion": "Observaciones", "comb_gln": "Combustible (GLN)",
    "lubr_gl_ns": "Lubricante", "descripcion_actividad": "Actividad",
    "contrato": "Contrato", "foto_km_inicial_url": "URL foto KM inicial",
    "foto_km_final_url": "URL foto KM final",
}

def fetch_all(table: str, columns: str = "*", filters=None, order="created_at", desc=True, page_size=1000):
    rows = []
    start = 0
    while True:
        q = db.table(table).select(columns)
        for method, args in (filters or []):
            q = getattr(q, method)(*args)
        q = q.order(order, desc=desc).range(start, start + page_size - 1)
        response = q.execute()
        batch = response.data or []
        rows.extend(batch)
        if len(batch) < page_size:
            break
        start += page_size
    return rows

def finite_float(value, default=0.0):
    """Convierte valores numéricos y evita NaN/Infinity en formularios y JSON."""
    try:
        number = float(value)
        return number if math.isfinite(number) else default
    except (TypeError, ValueError):
        return default

def optional_float(value):
    """Devuelve None para campos numéricos opcionales vacíos o no finitos."""
    if value is None or str(value).strip() == "":
        return None
    try:
        number = float(value)
        return number if math.isfinite(number) else None
    except (TypeError, ValueError):
        return None

def clean_json_value(value):
    """Limpia recursivamente NaN/Infinity antes de enviar datos a PostgREST."""
    if isinstance(value, dict):
        return {k: clean_json_value(v) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [clean_json_value(v) for v in value]
    if isinstance(value, float) and not math.isfinite(value):
        return None
    return value

def fmt_num(v):
    if v is None or v == "":
        return "—"
    try:
        return f"{float(v):,.2f}".rstrip("0").rstrip(".")
    except Exception:
        return str(v)

def normalize_plate(value):
    return re.sub(r"[^A-Z0-9]", "", str(value or "").upper())

def validate_record(payload):
    if not payload.get("fecha") or not payload.get("placa"):
        return "La fecha y la placa son obligatorias."
    try:
        ki = Decimal(str(payload["km_inicial"]))
        if ki < 0:
            return "El KM inicial no puede ser negativo."
        kf_raw = payload.get("km_final")
        if kf_raw not in (None, ""):
            kf = Decimal(str(kf_raw))
            # Cero representa KM_FINAL pendiente; solo validar cuando se registra un final real.
            if kf > 0 and kf < ki:
                return "El KM final no puede ser menor que el KM inicial."
    except (InvalidOperation, TypeError):
        return "Los kilometrajes deben ser valores numéricos válidos."
    return None

def cloudinary_upload(uploaded_file, plate, kind, record_date=None):
    # Acepta secretos planos o el bloque [CLOUDINARY] de Streamlit.
    cloud_cfg = get_secret("CLOUDINARY", {})
    cloud = get_secret("CLOUDINARY_CLOUD_NAME") or cloud_cfg.get("CLOUD_NAME")
    api_key = get_secret("CLOUDINARY_API_KEY") or cloud_cfg.get("API_KEY")
    api_secret = get_secret("CLOUDINARY_API_SECRET") or cloud_cfg.get("API_SECRET")
    if not all([cloud, api_key, api_secret]):
        raise RuntimeError(
            "Configura [CLOUDINARY] con CLOUD_NAME, API_KEY y API_SECRET "
            "en Streamlit Cloud → App settings → Secrets."
        )

    import hashlib
    import requests

    # Conservar el guion de la placa: BBX-917 (no BBX917).
    safe_plate = re.sub(r"[^A-Z0-9-]", "", str(plate or "").upper()) or "SIN-PLACA"

    # Fecha de la fila que se está editando.
    try:
        if isinstance(record_date, (date, datetime)):
            photo_date = record_date
        else:
            photo_date = datetime.strptime(str(record_date)[:10], "%Y-%m-%d")
    except (TypeError, ValueError):
        photo_date = datetime.utcnow()

    # La carpeta se envía SOLO en el parámetro folder.
    folder = (
        f"KM_GLOBALMICHA/{photo_date:%Y}/{photo_date:%m}/"
        f"{kind}/{safe_plate}"
    )

    # public_id debe ser únicamente el nombre del archivo, no repetir la ruta.
    prefix = "Inicial" if kind == "KM_INICIAL" else "Final"
    filename = f"{prefix}_{photo_date:%d%m%Y}"
    timestamp = int(datetime.utcnow().timestamp())
    api_params = {
        "folder": folder,
        "public_id": filename,
        "timestamp": timestamp,
    }
    signature_base = "&".join(f"{key}={api_params[key]}" for key in sorted(api_params))
    signature = hashlib.sha1((signature_base + api_secret).encode("utf-8")).hexdigest()

    response = requests.post(
        f"https://api.cloudinary.com/v1_1/{cloud}/image/upload",
        data={
            **api_params,
            "api_key": api_key,
            "signature": signature,
        },
        files={
            "file": (
                uploaded_file.name,
                uploaded_file.getvalue(),
                uploaded_file.type or "image/jpeg",
            )
        },
        timeout=60,
    )
    response.raise_for_status()
    return response.json()["secure_url"]

def show_photo(label, url):
    if url and str(url).startswith("https://"):
        st.markdown(f"**{label}**")
        st.image(url, use_container_width=True)
        st.link_button("Abrir fotografía original", url)
    else:
        st.caption(f"{label}: sin fotografía registrada.")

# ---------------------------------------------------------------------
# Navegación
# ---------------------------------------------------------------------
with st.sidebar:
    st.markdown("## 🚙 KM_GLOBALMICHA")
    st.caption("Administración")
    st.write(f"**{admin_name}**")
    st.caption(st.session_state.get("email", ""))
    page = st.radio(
        "Módulos",
        ["Dashboard", "Recorridos", "Vehículos sin reporte", "Vehículos", "Asignaciones", "Auditoría", "Importar / Exportar"],
        label_visibility="collapsed",
    )
    st.divider()
    if st.button("Cerrar sesión", use_container_width=True):
        clear_session()
        st.rerun()

st.title(page)

# ---------------------------------------------------------------------
# Dashboard
# ---------------------------------------------------------------------
if page == "Dashboard":
    try:
        all_rows = fetch_all("recorridos", "id,estado,fecha,placa,km_inicial,km_final,total_recorrido,exportado_controlperdidas")
        vehicles = fetch_all("vehiculos_activos", "id,activo")
        pending = [r for r in all_rows if r.get("estado") == "pendiente"]
        completed = [r for r in all_rows if r.get("estado") == "completado"]
        not_exported = [r for r in completed if not r.get("exportado_controlperdidas")]
        c1, c2, c3, c4 = st.columns(4)
        c1.metric("Total recorridos", f"{len(all_rows):,}")
        c2.metric("Pendientes", f"{len(pending):,}")
        c3.metric("Completados", f"{len(completed):,}")
        c4.metric("Vehículos activos", f"{sum(1 for v in vehicles if v.get('activo')):,}")
        st.subheader("Actividad reciente")
        recent = sorted(all_rows, key=lambda x: str(x.get("created_at") or ""), reverse=True)[:12]
        if recent:
            df = pd.DataFrame([{
                "Fecha": r.get("fecha"), "Placa": r.get("placa"),
                "Técnico": r.get("nom_personal"), "KM inicial": r.get("km_inicial"),
                "KM final": r.get("km_final"), "Recorrido": r.get("total_recorrido"),
                "Estado": r.get("estado"), "Exportado": "Sí" if r.get("exportado_controlperdidas") else "No",
            } for r in recent])
            st.dataframe(df, use_container_width=True, hide_index=True)
        else:
            st.info("Todavía no hay recorridos registrados.")
        st.caption(f"Completados pendientes de exportación a ControlPerdidas: {len(not_exported)}")
    except Exception as exc:
        st.error(f"No se pudo cargar el dashboard: {exc}")

# ---------------------------------------------------------------------
# Recorridos
# ---------------------------------------------------------------------
elif page == "Recorridos":
    try:
        rows = fetch_all("recorridos", "*", order="fecha")
        if not rows:
            st.info("No hay recorridos registrados.")
            st.stop()

        # Para mostrar Técnico y Celular vigentes, se leen desde asignaciones_vehiculos.
        # Esta combinación es solo de lectura: no duplica ni modifica esos campos en recorridos.
        assignment_cache = fetch_all("asignaciones_vehiculos", "*", order="fecha_inicio", desc=True)
        for row in rows:
            try:
                row_date = date.fromisoformat(str(row.get("fecha"))[:10])
            except Exception:
                row_date = None
            candidates = []
            for assignment_row in assignment_cache:
                if normalize_plate(assignment_row.get("placa")) != normalize_plate(row.get("placa")):
                    continue
                try:
                    a_start = date.fromisoformat(str(assignment_row.get("fecha_inicio"))[:10]) if assignment_row.get("fecha_inicio") else None
                except Exception:
                    a_start = None
                try:
                    a_end = date.fromisoformat(str(assignment_row.get("fecha_fin"))[:10]) if assignment_row.get("fecha_fin") else None
                except Exception:
                    a_end = None
                if row_date and (a_start is None or a_start <= row_date) and (a_end is None or a_end >= row_date):
                    candidates.append(assignment_row)
            if not candidates:
                candidates = [a for a in assignment_cache if normalize_plate(a.get("placa")) == normalize_plate(row.get("placa"))]
            if candidates:
                candidates.sort(key=lambda x: str(x.get("fecha_inicio") or "0001-01-01"), reverse=True)
                row["nom_personal"] = candidates[0].get("tecnico_calificado") or row.get("nom_personal")
                row["celular"] = candidates[0].get("celular_empresa_tecnico") or row.get("celular")

        df0 = pd.DataFrame(rows)

        # Los filtros se ubican inmediatamente encima de la tabla y solo
        # determinan qué recorridos aparecen para selección/edición.
        st.subheader("Seleccionar recorrido para editar")
        st.caption("Filtra los recorridos por contrato, unidad de negocio, placa y periodo.")

        # Normalizar columnas de filtro para admitir registros antiguos o nulos.
        contratos_col = (
            df0["contrato"].fillna("").astype(str).str.strip()
            if "contrato" in df0.columns else pd.Series("", index=df0.index)
        )
        uunn_col = (
            df0["unidad_negocio"].fillna("").astype(str).str.strip()
            if "unidad_negocio" in df0.columns else pd.Series("", index=df0.index)
        )
        placas_col = (
            df0["placa"].fillna("").astype(str).str.strip()
            if "placa" in df0.columns else pd.Series("", index=df0.index)
        )

        f_contrato, f_uunn, f_placa, f_desde, f_hasta = st.columns([1.25, 1.35, 1.0, 1.0, 1.0])
        contratos = ["Todos"] + sorted(v for v in contratos_col.unique().tolist() if v)
        contrato_filter = f_contrato.selectbox(
            "Contrato", contratos, key="recorridos_filtro_contrato"
        )

        base_filtros = df0.copy()
        if contrato_filter != "Todos":
            base_filtros = base_filtros[contratos_col == contrato_filter]

        uunn_base = (
            base_filtros["unidad_negocio"].fillna("").astype(str).str.strip()
            if "unidad_negocio" in base_filtros.columns
            else pd.Series("", index=base_filtros.index)
        )
        uunn_options = ["Todas"] + sorted(v for v in uunn_base.unique().tolist() if v)
        uunn_filter = f_uunn.selectbox(
            "Unidad de negocio", uunn_options, key="recorridos_filtro_uunn"
        )
        if uunn_filter != "Todas":
            base_filtros = base_filtros[uunn_base == uunn_filter]

        placas_base = (
            base_filtros["placa"].fillna("").astype(str).str.strip()
            if "placa" in base_filtros.columns
            else pd.Series("", index=base_filtros.index)
        )
        placas_options = ["Todas"] + sorted(v for v in placas_base.unique().tolist() if v)
        placa_filter = f_placa.selectbox(
            "Placa", placas_options, key="recorridos_filtro_placa"
        )

        valid_dates = pd.to_datetime(df0.get("fecha", pd.Series(dtype=object)), errors="coerce").dropna()
        min_date = valid_dates.min().date() if not valid_dates.empty else date.today()
        max_date = valid_dates.max().date() if not valid_dates.empty else date.today()
        date_from = f_desde.date_input("Desde", value=min_date, key="recorridos_filtro_desde")
        date_to = f_hasta.date_input("Hasta", value=max_date, key="recorridos_filtro_hasta")

        filtered = df0.copy()
        parsed_dates = pd.to_datetime(filtered["fecha"], errors="coerce").dt.date
        if date_from <= date_to:
            filtered = filtered[(parsed_dates >= date_from) & (parsed_dates <= date_to)]
        else:
            st.warning("La fecha 'Desde' no puede ser posterior a la fecha 'Hasta'.")
            filtered = filtered.iloc[0:0]

        if contrato_filter != "Todos":
            filtered = filtered[
                filtered["contrato"].fillna("").astype(str).str.strip() == contrato_filter
            ] if "contrato" in filtered.columns else filtered.iloc[0:0]
        if uunn_filter != "Todas":
            filtered = filtered[
                filtered["unidad_negocio"].fillna("").astype(str).str.strip() == uunn_filter
            ] if "unidad_negocio" in filtered.columns else filtered.iloc[0:0]
        if placa_filter != "Todas":
            filtered = filtered[
                filtered["placa"].fillna("").astype(str).str.strip() == placa_filter
            ]

        # -------------------------------------------------------------
        # Ranking de placas: responde a los filtros de Contrato y Unidad
        # de negocio. Los filtros Placa/Desde/Hasta siguen siendo exclusivos
        # de la tabla de edición.
        # -------------------------------------------------------------
        st.subheader("🏆 Placas con más kilómetros")
        chart_data = df0.copy()
        chart_data["_km_inicial_num"] = pd.to_numeric(chart_data.get("km_inicial"), errors="coerce")
        chart_data["_km_final_num"] = pd.to_numeric(chart_data.get("km_final"), errors="coerce")
        chart_data["_km_total_num"] = pd.to_numeric(chart_data.get("total_recorrido"), errors="coerce")

        missing_total = (
            chart_data["_km_total_num"].isna()
            & chart_data["_km_inicial_num"].notna()
            & chart_data["_km_final_num"].notna()
        )
        chart_data.loc[missing_total, "_km_total_num"] = (
            chart_data.loc[missing_total, "_km_final_num"]
            - chart_data.loc[missing_total, "_km_inicial_num"]
        )

        chart_data = chart_data[
            chart_data["estado"].astype(str).str.lower().eq("completado")
            & chart_data["placa"].notna()
            & chart_data["_km_total_num"].notna()
            & (chart_data["_km_total_num"] >= 0)
        ].copy()

        # Aplicar únicamente Contrato y Unidad de negocio al ranking.
        if contrato_filter != "Todos":
            chart_data = chart_data[
                chart_data["contrato"].fillna("").astype(str).str.strip() == contrato_filter
            ] if "contrato" in chart_data.columns else chart_data.iloc[0:0]
        if uunn_filter != "Todas":
            chart_data = chart_data[
                chart_data["unidad_negocio"].fillna("").astype(str).str.strip() == uunn_filter
            ] if "unidad_negocio" in chart_data.columns else chart_data.iloc[0:0]

        if not chart_data.empty:
            chart_data["_fecha_chart"] = pd.to_datetime(chart_data["fecha"], errors="coerce")
            ranking = chart_data.groupby("placa", as_index=False).agg(
                Kilometros=("_km_total_num", "sum"),
                Registros=("_km_total_num", "count"),
                Dias_trabajados=("_fecha_chart", lambda values: values.dt.date.nunique()),
            ).sort_values("Kilometros", ascending=False)

            top_n = st.selectbox(
                "Cantidad de placas en el gráfico",
                options=[10, 15, 20, 30, 50],
                index=2,
                key="top_placas_km_supabase",
            )
            grafico_ranking = ranking.head(top_n).sort_values("Kilometros", ascending=True)
            max_km_grafico = float(grafico_ranking["Kilometros"].max()) if not grafico_ranking.empty else 0.0
            barras_html = []
            for _, fila in grafico_ranking.sort_values("Kilometros", ascending=False).iterrows():
                placa = html.escape(str(fila["placa"]))
                kilometros = float(fila["Kilometros"])
                registros = int(fila["Registros"])
                dias = int(fila["Dias_trabajados"])
                porcentaje = (kilometros / max_km_grafico * 100) if max_km_grafico > 0 else 0
                barras_html.append(
                    f"""<div class=\"km-rank-row\" title=\"Placa: {placa} | Registros: {registros} | Días trabajados: {dias}\">
                        <div class=\"km-rank-plate\">{placa}</div>
                        <div class=\"km-rank-track\"><div class=\"km-rank-bar\" style=\"width:{porcentaje:.2f}%\"></div></div>
                        <div class=\"km-rank-value\">{kilometros:,.0f} km</div>
                    </div>"""
                )

            altura_grafico = max(300, 31 * len(barras_html) + 60)
            documento_grafico = f"""<!doctype html>
            <html lang=\"es\">
              <head>
                <meta charset=\"utf-8\">
                <meta name=\"viewport\" content=\"width=device-width, initial-scale=1\">
                <style>
                  * {{ box-sizing: border-box; }}
                  html, body {{ margin: 0; padding: 0; background: transparent; font-family: Arial, sans-serif; }}
                  .km-rank-chart {{ width: 100%; padding: 8px 8px 12px 0; }}
                  .km-rank-title {{ font-size: 14px; font-weight: 600; margin: 0 0 16px; color: #f2f2f2; }}
                  .km-rank-row {{ display: grid; grid-template-columns: 82px minmax(80px, 1fr) 92px; align-items: center; gap: 9px; margin: 0 0 8px; min-height: 22px; }}
                  .km-rank-plate {{ color: #e8e8e8; font-size: 12px; text-align: right; white-space: nowrap; overflow: hidden; text-overflow: ellipsis; }}
                  .km-rank-track {{ width: 100%; height: 18px; background: rgba(160,160,160,.18); border-radius: 2px; overflow: hidden; }}
                  .km-rank-bar {{ height: 100%; background: #79bef0; border-radius: 2px; min-width: 2px; }}
                  .km-rank-value {{ color: #e8e8e8; font-size: 12px; white-space: nowrap; }}
                  @media (max-width: 520px) {{ .km-rank-row {{ grid-template-columns: 62px minmax(50px, 1fr) 78px; gap: 6px; }} .km-rank-value {{ font-size: 11px; }} }}
                </style>
              </head>
              <body>
                <div class=\"km-rank-chart\">
                  <div class=\"km-rank-title\">Top {top_n} placas con más kilómetros recorridos</div>
                  {''.join(barras_html)}
                </div>
              </body>
            </html>"""
            components.html(documento_grafico, height=altura_grafico, scrolling=False)
        else:
            st.info("No hay recorridos completados con kilometraje válido para el contrato y unidad de negocio seleccionados.")

        st.caption(f"{len(filtered):,} registros encontrados para edición.")
        st.caption("Marca la casilla de un solo registro. Las fotografías se muestran únicamente en el formulario de edición.")
        options = filtered.sort_values(["fecha", "created_at"], ascending=[False, False], na_position="last").to_dict("records")
        if options:
            table_rows = []
            for r in options:
                table_rows.append({
                    "Editar": False,
                    "Fecha": str(r.get("fecha") or ""),
                    "Placa": str(r.get("placa") or ""),
                    "Técnico": str(r.get("nom_personal") or "Sin técnico"),
                    "UUNN": str(r.get("unidad_negocio") or ""),
                    "KM inicial": fmt_num(r.get("km_inicial")),
                    "KM final": "Pendiente" if r.get("km_final") is None else fmt_num(r.get("km_final")),
                    "Estado": str(r.get("estado") or ""),
                    "ID": str(r.get("id") or "")[:8],
                })
            selection_df = pd.DataFrame(table_rows)
            edited_selection = st.data_editor(
                selection_df,
                hide_index=True,
                use_container_width=True,
                height=min(360, 38 + 35 * min(len(selection_df), 9)),
                num_rows="fixed",
                key="recorrido_checkbox_selection",
                column_config={
                    "Editar": st.column_config.CheckboxColumn("Editar", help="Marca este recorrido para abrir su formulario."),
                    "Fecha": st.column_config.TextColumn(disabled=True),
                    "Placa": st.column_config.TextColumn(disabled=True),
                    "Técnico": st.column_config.TextColumn(disabled=True),
                    "UUNN": st.column_config.TextColumn(disabled=True),
                    "KM inicial": st.column_config.TextColumn(disabled=True),
                    "KM final": st.column_config.TextColumn(disabled=True),
                    "Estado": st.column_config.TextColumn(disabled=True),
                    "ID": st.column_config.TextColumn(disabled=True),
                },
                disabled=["Fecha", "Placa", "Técnico", "UUNN", "KM inicial", "KM final", "Estado", "ID"],
            )
            csv_buffer = io.BytesIO()
            filtered.to_excel(csv_buffer, index=False, engine="openpyxl")
            st.download_button(
                "⬇️ Exportar resultados a Excel",
                csv_buffer.getvalue(),
                file_name=f"KM_GLOBALMICHA_recorridos_{date.today().isoformat()}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
            )
            selected_positions = [i for i, checked in enumerate(edited_selection["Editar"].tolist()) if bool(checked)]
            if len(selected_positions) > 1:
                st.warning("Selecciona solamente un recorrido para editar.")
            if len(selected_positions) == 1:
                record = options[selected_positions[0]]
                with st.expander(f"Editar recorrido · {record.get('fecha')} · {record.get('placa')} · {str(record.get('id'))[:8]}", expanded=True):
                    st.info("Solo se actualizarán los campos autorizados. Los demás datos del recorrido permanecerán intactos.")
    
                    # La asignación se identifica por placa y vigencia en la fecha del recorrido.
                    assignment_rows = fetch_all(
                        "asignaciones_vehiculos", "*",
                        filters=[("eq", ("placa", record.get("placa")))],
                        order="fecha_inicio", desc=True,
                    )
                    rec_date = date.fromisoformat(str(record.get("fecha"))[:10])
                    valid_assignments = []
                    for item in assignment_rows:
                        try:
                            start_date = date.fromisoformat(str(item.get("fecha_inicio"))[:10]) if item.get("fecha_inicio") else None
                        except Exception:
                            start_date = None
                        try:
                            end_date = date.fromisoformat(str(item.get("fecha_fin"))[:10]) if item.get("fecha_fin") else None
                        except Exception:
                            end_date = None
                        if (start_date is None or start_date <= rec_date) and (end_date is None or end_date >= rec_date):
                            valid_assignments.append(item)
                    if not valid_assignments:
                        valid_assignments = assignment_rows
                    assignment = None
                    if valid_assignments:
                        valid_assignments.sort(key=lambda x: str(x.get("fecha_inicio") or "0001-01-01"), reverse=True)
                        assignment = valid_assignments[0]
                        st.caption(
                            "Asignación vinculada: "
                            f"{assignment.get('placa', '')} · "
                            f"{assignment.get('origen_hoja', '')} · "
                            f"{assignment.get('contrato', '')}"
                        )
                    else:
                        st.error("No se encontró una asignación en asignaciones_vehiculos para esta placa. No se podrá guardar Técnico ni Celular hasta que exista la asignación.")
    
                    with st.form(f"edit_{record['id']}"):
                        st.markdown("#### Datos que puedes modificar")
                        # Fila 1: fecha y valores numéricos enteros.
                        c_fecha, c_ki, c_kf, c_fuel = st.columns(4)
                        with c_fecha:
                            try:
                                current_date = date.fromisoformat(str(record.get("fecha"))[:10])
                            except Exception:
                                current_date = date.today()
                            new_date = st.date_input("Fecha *", value=current_date, key=f"fecha_{record['id']}")
                        with c_ki:
                            new_ki = st.number_input(
                                "KM inicial *", min_value=0, value=int(round(finite_float(record.get("km_inicial")))),
                                step=1, format="%d", key=f"ki_{record['id']}"
                            )
                        with c_kf:
                            current_kf = finite_float(record.get("km_final"))
                            new_kf = st.number_input(
                                "KM final * (0 = todavía pendiente)", min_value=0, value=int(round(current_kf)),
                                step=1, format="%d", key=f"kf_{record['id']}"
                            )
                        with c_fuel:
                            new_fuel = st.number_input(
                                "Combustible (GLN)", min_value=0,
                                value=int(round(finite_float(record.get("comb_gln")))),
                                step=1, format="%d", key=f"fuel_{record['id']}"
                            )

                        # Fila 2: actividad, técnico, celular y observaciones.
                        c_activity, c_tech, c_phone, c_obs = st.columns([2, 1.35, 1, 2])
                        with c_activity:
                            new_activity = st.text_area(
                                "Descripción de actividad *", value=record.get("descripcion_actividad") or "",
                                height=95, key=f"activity_{record['id']}"
                            )
                        with c_tech:
                            # Campo de texto libre: permite modificar el nombre del técnico
                            # sin limitarlo a los técnicos existentes en un combo box.
                            current_tech = (
                                assignment.get("tecnico_calificado")
                                if assignment and assignment.get("tecnico_calificado")
                                else record.get("nom_personal")
                            ) or ""
                            new_name = st.text_input(
                                "Técnico *",
                                value=str(current_tech),
                                placeholder="Ingrese el nombre del técnico",
                                key=f"tech_{record['id']}"
                            )
                        with c_phone:
                            new_phone = st.text_input(
                                "Celular *",
                                value=(assignment.get("celular_empresa_tecnico") if assignment else record.get("celular")) or "",
                                key=f"phone_{record['id']}"
                            )
                        with c_obs:
                            new_obs = st.text_area(
                                "Observaciones", value=record.get("observacion") or "",
                                height=95, key=f"obs_{record['id']}"
                            )

                        st.markdown("#### Fotografías del odómetro")
                        st.caption("Cada kilometraje registrado debe contar con su fotografía. Las fotos existentes se conservan; solo adjunta otra si necesitas reemplazarla o completar una que falte.")
                        photo_col1, photo_col2 = st.columns(2)
                        with photo_col1:
                            st.markdown("**Foto KM inicial * **")
                            url1 = record.get("foto_km_inicial_url")
                            if url1 and str(url1).startswith("https://"):
                                st.image(url1, width=150)
                                st.markdown(f"[Abrir foto original]({url1})")
                                st.caption("Foto registrada. No necesitas volver a adjuntarla.")
                            else:
                                st.warning("Falta la fotografía del KM inicial. Debes adjuntarla para guardar.")
                            photo1 = st.file_uploader(
                                "Reemplazar / adjuntar foto inicial", type=["jpg", "jpeg", "png", "webp"],
                                key=f"p1_{record['id']}"
                            )
                        with photo_col2:
                            st.markdown("**Foto KM final * **")
                            url2 = record.get("foto_km_final_url")
                            if url2 and str(url2).startswith("https://"):
                                st.image(url2, width=150)
                                st.markdown(f"[Abrir foto original]({url2})")
                                st.caption("Foto registrada. No necesitas volver a adjuntarla.")
                            elif int(new_kf) > 0:
                                st.warning("Al registrar KM final debes adjuntar la fotografía del odómetro.")
                            else:
                                st.caption("Todavía no se registra KM final. Puedes guardar el recorrido como pendiente.")
                            photo2 = st.file_uploader(
                                "Reemplazar / adjuntar foto final", type=["jpg", "jpeg", "png", "webp"],
                                key=f"p2_{record['id']}"
                            )
    
                        save = st.form_submit_button("Guardar modificaciones", type="primary", use_container_width=True)
    
                    if save:
                        payload = {
                            "fecha": new_date.isoformat(),
                            "km_inicial": int(new_ki),
                            "km_final": int(new_kf),
                            "comb_gln": int(new_fuel) if int(new_fuel) > 0 else None,
                            "descripcion_actividad": new_activity.strip(),
                            "observacion": new_obs.strip(),
                        }
                        required_missing = []
                        if not payload["fecha"]: required_missing.append("Fecha")
                        if int(new_ki) <= 0: required_missing.append("KM inicial (debe ser mayor que cero)")
                        if not new_name or not str(new_name).strip(): required_missing.append("Técnico")
                        if not new_phone or not new_phone.strip(): required_missing.append("Celular")
                        if not payload["descripcion_actividad"]: required_missing.append("Descripción de actividad")
                        # KM final = 0 significa que el recorrido sigue abierto/pendiente.
                        err = validate_record({**payload, "placa": record.get("placa")})
                        missing_photos = []
                        if not (record.get("foto_km_inicial_url") or photo1):
                            missing_photos.append("fotografía del KM inicial")
                        if int(new_kf) > 0 and not (record.get("foto_km_final_url") or photo2):
                            missing_photos.append("fotografía del KM final")
                        if required_missing:
                            st.error("Completa los campos obligatorios: " + ", ".join(required_missing) + ".")
                        elif err:
                            st.error(err)
                        elif missing_photos:
                            st.error("No se puede guardar. Adjunta la " + " y la ".join(missing_photos) + ".")
                        elif assignment is None:
                            st.error("No se guardaron los cambios: falta una asignación vinculada en asignaciones_vehiculos.")
                        else:
                            old_assignment = {
                                "tecnico_calificado": assignment.get("tecnico_calificado"),
                                "celular_empresa_tecnico": assignment.get("celular_empresa_tecnico"),
                            }
                            assignment_update = {
                                "tecnico_calificado": new_name.strip(),
                                "celular_empresa_tecnico": new_phone.strip(),
                                "updated_at": datetime.utcnow().isoformat(),
                            }
                            try:
                                if photo1:
                                    payload["foto_km_inicial_url"] = cloudinary_upload(photo1, record.get("placa"), "KM_INICIAL", payload.get("fecha") or record.get("fecha"))
                                if photo2:
                                    payload["foto_km_final_url"] = cloudinary_upload(photo2, record.get("placa"), "KM_FINAL", payload.get("fecha") or record.get("fecha"))
    
                                # Técnico y celular se actualizan en la asignación vinculada.
                                db.table("asignaciones_vehiculos").update(
                                    clean_json_value(assignment_update)
                                ).eq("id", assignment["id"]).execute()
    
                                # Los campos restantes se actualizan únicamente en recorridos.
                                update_data = clean_json_value(payload)
                                update_data["updated_at"] = datetime.utcnow().isoformat()
                                db.table("recorridos").update(update_data).eq("id", record["id"]).execute()
                                st.success("Recorrido y asignación actualizados correctamente.")
                                st.rerun()
                            except Exception as exc:
                                try:
                                    db.table("asignaciones_vehiculos").update(
                                        clean_json_value({**old_assignment, "updated_at": datetime.utcnow().isoformat()})
                                    ).eq("id", assignment["id"]).execute()
                                except Exception:
                                    st.error("No se pudo completar la actualización y tampoco se pudo restaurar la asignación. Verifica ambas tablas en Supabase.")
                                st.error(f"No se pudo guardar el recorrido: {exc}")
    except Exception as exc:
        st.error(f"Error al consultar recorridos: {exc}")

# ---------------------------------------------------------------------
# Vehículos sin reporte (exclusivo KM_GLOBALMICHA / Supabase)
# ---------------------------------------------------------------------
elif page == "Vehículos sin reporte":
    try:
        st.caption(
            "Compara el padrón activo de vehiculos_activos con recorridos "
            "registrados en Supabase para la fecha seleccionada. "
            "Un KM inicial o un KM final ya cuenta como reporte."
        )

        # Padrón maestro de vehículos de Global Micha.
        vehicles = fetch_all("vehiculos_activos", "*", order="placa", desc=False)
        active_vehicles = [v for v in vehicles if v.get("activo") is True]

        all_recorridos = fetch_all(
            "recorridos",
            "id,fecha,placa,km_inicial,km_final,estado,nom_personal,unidad_negocio",
            order="fecha",
            desc=True,
        )
        valid_dates = []
        for row in all_recorridos:
            try:
                valid_dates.append(date.fromisoformat(str(row.get("fecha"))[:10]))
            except (TypeError, ValueError):
                continue
        default_date = max(valid_dates) if valid_dates else date.today()

        c_date, c_uunn, c_search = st.columns([1, 1, 1.5])
        with c_date:
            report_date = st.date_input(
                "Fecha de consulta", value=default_date,
                key="veh_sin_reporte_fecha",
            )

        def vehicle_uunn(vehicle):
            return str(vehicle.get("uunn") or vehicle.get("unidad_negocio") or "").strip()

        uunn_values = sorted({vehicle_uunn(v) for v in active_vehicles if vehicle_uunn(v)})
        with c_uunn:
            selected_uunn = st.selectbox(
                "UUNN", ["Todas"] + uunn_values,
                key="veh_sin_reporte_uunn",
            )
        with c_search:
            plate_search = st.text_input(
                "Buscar placa", placeholder="Escribe la placa",
                key="veh_sin_reporte_buscar",
            )

        # Igual que ReportePlacasFusionado: basta con KM inicial O KM final.
        # Un valor 0 se considera registrado; solo None/vacío se descarta.
        reported_plates = set()
        for row in all_recorridos:
            try:
                row_date = date.fromisoformat(str(row.get("fecha"))[:10])
            except (TypeError, ValueError):
                continue
            if row_date != report_date:
                continue
            has_initial = row.get("km_inicial") is not None and str(row.get("km_inicial")).strip() != ""
            has_final = row.get("km_final") is not None and str(row.get("km_final")).strip() != ""
            if has_initial or has_final:
                key = normalize_plate(row.get("placa"))
                if key:
                    reported_plates.add(key)

        # Deduplicar el padrón por placa normalizada.
        catalog_by_plate = {}
        for vehicle in active_vehicles:
            key = normalize_plate(vehicle.get("placa"))
            if key and key not in catalog_by_plate:
                catalog_by_plate[key] = vehicle
        catalog = list(catalog_by_plate.values())

        total_active = len(catalog)
        reported_count = sum(
            1 for vehicle in catalog
            if normalize_plate(vehicle.get("placa")) in reported_plates
        )
        no_report_count = total_active - reported_count

        missing = [
            vehicle for vehicle in catalog
            if normalize_plate(vehicle.get("placa")) not in reported_plates
        ]
        if selected_uunn != "Todas":
            missing = [v for v in missing if vehicle_uunn(v) == selected_uunn]
        if plate_search.strip():
            term = normalize_plate(plate_search)
            missing = [v for v in missing if term in normalize_plate(v.get("placa"))]

        st.subheader(f"Vehículos sin reporte · {report_date.strftime('%d/%m/%Y')}")
        m1, m2, m3 = st.columns(3)
        m1.metric("Vehículos activos", f"{total_active:,}")
        m2.metric("Con reporte", f"{reported_count:,}")
        m3.metric("Sin reporte", f"{no_report_count:,}")

        if missing:
            # Datos operativos (SSEE, técnico, supervisor y observación) provienen
            # de asignaciones_vehiculos. Se busca la asignación vigente para la
            # fecha consultada; si no existe, se utiliza la más reciente de esa placa.
            assignment_rows = fetch_all(
                "asignaciones_vehiculos", "*", order="fecha_inicio", desc=True
            )

            assignments_by_plate = {}
            for assignment_row in assignment_rows:
                assignment_plate = normalize_plate(assignment_row.get("placa"))
                if assignment_plate:
                    assignments_by_plate.setdefault(assignment_plate, []).append(assignment_row)

            def assignment_for_vehicle(vehicle):
                plate_key = normalize_plate(vehicle.get("placa"))
                candidates = assignments_by_plate.get(plate_key, [])
                if not candidates:
                    return {}

                current_candidates = []
                for candidate in candidates:
                    try:
                        start = date.fromisoformat(str(candidate.get("fecha_inicio"))[:10]) if candidate.get("fecha_inicio") else None
                    except (TypeError, ValueError):
                        start = None
                    try:
                        end = date.fromisoformat(str(candidate.get("fecha_fin"))[:10]) if candidate.get("fecha_fin") else None
                    except (TypeError, ValueError):
                        end = None
                    if (start is None or start <= report_date) and (end is None or end >= report_date):
                        current_candidates.append(candidate)

                selected = current_candidates or candidates
                selected.sort(
                    key=lambda item: str(item.get("fecha_inicio") or "0001-01-01"),
                    reverse=True,
                )
                return selected[0]

            result_rows = []
            for vehicle in missing:
                assignment = assignment_for_vehicle(vehicle)
                result_rows.append({
                    "Placa": vehicle.get("placa") or "",
                    "UUNN": vehicle_uunn(vehicle) or assignment.get("unidad_negocio") or "",
                    "SSEE": vehicle.get("ssee") or "",
                    "tecnico_calificado": assignment.get("tecnico_calificado") or "",
                    "supervisor_cuadrilla": assignment.get("supervisor_cuadrilla") or "",
                    "Contrato": vehicle.get("contrato") or assignment.get("contrato") or "",
                    "Estado": "🔴 NO REPORTÓ KILOMETRAJE",
                    "Observación": assignment.get("observacion") or "",
                })
            missing_df = pd.DataFrame(result_rows, columns=[
                "Placa", "UUNN", "SSEE", "tecnico_calificado",
                "supervisor_cuadrilla", "Contrato", "Estado", "Observación",
            ])
            st.dataframe(missing_df, use_container_width=True, hide_index=True)
            excel_buffer = io.BytesIO()
            with pd.ExcelWriter(excel_buffer, engine="openpyxl") as writer:
                missing_df.to_excel(writer, index=False, sheet_name="Vehículos sin reporte")
                worksheet = writer.sheets["Vehículos sin reporte"]
                worksheet.freeze_panes = "A2"
                worksheet.auto_filter.ref = worksheet.dimensions
                # Ajustar anchos para facilitar la lectura del reporte.
                for column_cells in worksheet.columns:
                    max_length = max(
                        (len(str(cell.value)) if cell.value is not None else 0)
                        for cell in column_cells
                    )
                    worksheet.column_dimensions[column_cells[0].column_letter].width = min(max(max_length + 2, 12), 42)
            st.download_button(
                "📥 Descargar vehículos sin reporte",
                data=excel_buffer.getvalue(),
                file_name=f"KM_GLOBALMICHA_sin_reporte_{report_date.isoformat()}.xlsx",
                mime="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
                key="descargar_vehiculos_sin_reporte",
            )
        else:
            st.success("No hay vehículos sin reporte para los filtros seleccionados.")

        st.caption(
            "Fuente: public.vehiculos_activos y public.recorridos. "
            "Solo se consideran vehículos activos de KM_GLOBALMICHA; "
            "no se consulta AYJ ni Distribución."
        )
        if st.button("🔄 Actualizar consulta", key="actualizar_vehiculos_sin_reporte"):
            st.rerun()

    except Exception as exc:
        st.error(f"No se pudo generar el reporte de vehículos sin reporte: {exc}")

# ---------------------------------------------------------------------
# Vehículos
# ---------------------------------------------------------------------
elif page == "Vehículos":
    try:
        vehicles = fetch_all("vehiculos_activos", "*", order="placa", desc=False)
        if not vehicles:
            st.info("No hay vehículos en el catálogo.")
        else:
            df = pd.DataFrame(vehicles)
            c1, c2 = st.columns([1, 2])
            with c1:
                active = st.selectbox("Estado", ["Todos", "Activos", "Inactivos"])
            with c2:
                term = st.text_input("Buscar placa, UUNN, contrato o centro de costos")
            if active == "Activos": df = df[df["activo"] == True]
            if active == "Inactivos": df = df[df["activo"] == False]
            if term:
                mask = pd.Series(False, index=df.index)
                for col in ["placa","uunn","contrato","centro_costos"]:
                    if col in df: mask |= df[col].fillna("").astype(str).str.contains(term, case=False, regex=False)
                df = df[mask]
            st.dataframe(df, use_container_width=True, hide_index=True)
            buff = io.BytesIO()
            df.to_excel(buff, index=False, engine="openpyxl")
            st.download_button("Exportar vehículos", buff.getvalue(), "KM_GLOBALMICHA_vehiculos.xlsx")
    except Exception as exc:
        st.error(f"No se pudieron consultar los vehículos: {exc}")

# ---------------------------------------------------------------------
# Asignaciones
# ---------------------------------------------------------------------
elif page == "Asignaciones":
    try:
        assignments = fetch_all("asignaciones_vehiculos", "*", order="fecha_inicio")
        if not assignments:
            st.info("No hay asignaciones importadas.")
        else:
            df = pd.DataFrame(assignments)
            c1, c2 = st.columns(2)
            source = c1.selectbox("Hoja de origen", ["Todas"] + sorted(df["origen_hoja"].dropna().unique().tolist()))
            term = c2.text_input("Buscar placa o técnico")
            if source != "Todas": df = df[df["origen_hoja"] == source]
            if term:
                mask = df["placa"].fillna("").astype(str).str.contains(term, case=False, regex=False)
                mask |= df["tecnico_calificado"].fillna("").astype(str).str.contains(term, case=False, regex=False)
                mask |= df["tecnico_apoyo"].fillna("").astype(str).str.contains(term, case=False, regex=False)
                df = df[mask]
            st.dataframe(df, use_container_width=True, hide_index=True)
            buff = io.BytesIO()
            df.to_excel(buff, index=False, engine="openpyxl")
            st.download_button("Exportar asignaciones", buff.getvalue(), "KM_GLOBALMICHA_asignaciones.xlsx")
    except Exception as exc:
        st.error(f"No se pudieron consultar las asignaciones: {exc}")

# ---------------------------------------------------------------------
# Auditoría
# ---------------------------------------------------------------------
elif page == "Auditoría":
    st.caption("Historial de modificaciones administrativas. Requiere aplicar la migración SQL incluida en /sql.")
    try:
        logs = fetch_all("auditoria_recorridos", "*", order="created_at")
        if not logs:
            st.info("Todavía no hay modificaciones registradas.")
        else:
            df = pd.DataFrame(logs)
            st.dataframe(df, use_container_width=True, hide_index=True)
            buff = io.BytesIO()
            df.to_excel(buff, index=False, engine="openpyxl")
            st.download_button("Exportar auditoría", buff.getvalue(), "KM_GLOBALMICHA_auditoria.xlsx")
    except Exception:
        st.warning("La tabla de auditoría todavía no está creada. Aplica `sql/001_auditoria_admin.sql` en Supabase SQL Editor.")

# ---------------------------------------------------------------------
# Importar / Exportar — Historial_KM
# ---------------------------------------------------------------------
elif page == "Importar / Exportar":
    st.subheader("Exportación de kilometrajes")
    st.caption("Destino: Google Sheets · Historial_KM. Solo recorridos completados.")
    st.link_button("Abrir Historial_KM", "https://docs.google.com/spreadsheets/d/1xhimNssLjBwgaT77gS0edeHA4QJntY-ueYcQs0UVBU0/edit?gid=271876701#gid=271876701")
    headers = ["Fecha", "Placa", "Km Inicial", "Km Final", "Tot Recorrido", "Nom Personal", "Celular", "Cuadrilla", "Item", "Contrato", "Unidad Negocio", "Servicio Electrico", "CECO", "Foto KM Inicial", "Foto KM Final", "Ubicacion Inicial", "Ubicacion Final", "Observacion", "COMB. GLN", "LUBR. GLNS", "Descripcion Actividad"]
    fields = ["fecha", "placa", "km_inicial", "km_final", "total_recorrido", "nom_personal", "celular", "cuadrilla", "item", "contrato", "unidad_negocio", "servicio_electrico", "ceco", "foto_km_inicial_url", "foto_km_final_url", "ubicacion_inicial", "ubicacion_final", "observacion", "comb_gln", "lubr_gl_ns", "descripcion_actividad"]
    try:
        records = fetch_all("recorridos", ",".join(["id", "exportado_controlperdidas"] + fields), filters=[("eq", ("estado", "completado"))], order="id", desc=False)
        st.metric("Recorridos completados", len(records))
        st.caption("Se usa una columna técnica V (ID Supabase) para identificar cada recorrido y evitar duplicados al repetir la exportación. No se modifica el indicador de exportación a ControlPerdidas, que corresponde a otro destino.")
        if st.button("Exportar KM completados", type="primary", disabled=not records):
            import json
            import unicodedata
            import gspread
            from google.oauth2.service_account import Credentials
            def norm_header(v):
                return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", str(v)).encode("ascii", "ignore").decode().lower())
            def sheet_value(v):
                if v is None:
                    return ""
                if isinstance(v, (dict, list)):
                    return json.dumps(v, ensure_ascii=False, sort_keys=True)
                return v if isinstance(v, (str, int, float, bool)) else str(v)
            with st.spinner("Exportando a Historial_KM..."):
                creds = Credentials.from_service_account_info(dict(st.secrets["gcp_service_account"]), scopes=["https://www.googleapis.com/auth/spreadsheets"])
                ws = gspread.authorize(creds).open_by_key("1xhimNssLjBwgaT77gS0edeHA4QJntY-ueYcQs0UVBU0").worksheet("Historial_KM")
                if ws.id != 271876701:
                    raise RuntimeError("El identificador de la hoja no coincide con Historial_KM.")
                existing = ws.get_all_values()
                # Aceptar variantes conocidas, sin permitir columnas intercambiadas.
                aliases = {
                    "kminicial": {"kmincial", "kilometrajeinicial", "kilometroinicial"},
                    "kmfinal": {"kilometrajefinal", "kilometrofinal"},
                    "totrecorrido": {"totalrecorrido", "kmrecorridos"},
                    "nompersonal": {"nombrepersonal", "nombrespersonal", "nombredelpersonal"},
                    "unidadnegocio": {"unidaddenegocio", "uunn"},
                    "servicioelectrico": {"servicioelectricidad"},
                    "observacion": {"observaciones"},
                    "combgln": {"combglns", "combustiblegln", "combustibleglns"},
                    "lubrglns": {"lubrgln", "lubricanteglns", "lubricantegln"},
                    "descripcionactividad": {"descripciondelaactividad", "descripciondeactividad"},
                }
                actual = existing[0] if existing else []
                differences = []
                for i, expected in enumerate(headers):
                    found = actual[i] if i < len(actual) else ""
                    key = norm_header(expected)
                    if norm_header(found) not in ({key} | aliases.get(key, set())):
                        differences.append(f"{chr(65+i)}: esperado {expected!r}, encontrado {found!r}")
                if differences:
                    raise RuntimeError("Encabezados incompatibles; no se escribió ningún registro. " + " | ".join(differences))
                if any(any(str(x).strip() for x in row[22:]) for row in existing):
                    raise RuntimeError("Hay datos después de la columna V. Revisa la estructura antes de exportar.")
                if any(len(row) > 21 and row[21] for row in existing) and (len(existing[0]) < 22 or existing[0][21] != "ID Supabase"):
                    raise RuntimeError("La columna V ya está ocupada.")
                if any(any(row[:21]) and (len(row) < 22 or not row[21]) for row in existing[1:]):
                    raise RuntimeError("Existen filas históricas sin ID Supabase. No se exportó para evitar duplicados; primero deben conciliarse.")
                if ws.col_count < 22:
                    ws.add_cols(22 - ws.col_count)
                ws.update_acell("V1", "ID Supabase")
                by_id = {}
                for i, row in enumerate(existing[1:], 2):
                    if len(row) > 21 and row[21]:
                        if row[21] in by_id:
                            raise RuntimeError("Existen IDs duplicados en Historial_KM.")
                        by_id[row[21]] = i
                new_rows = []
                updates = []
                for record in records:
                    rid = str(record["id"])
                    values = [sheet_value(record.get(f)) for f in fields] + [rid]
                    if rid in by_id:
                        i = by_id[rid]
                        updates.append({"range": f"A{i}:V{i}", "values": [values]})
                    else:
                        new_rows.append(values)
                for start in range(0, len(updates), 200):
                    ws.batch_update(updates[start:start+200], value_input_option="RAW")
                for start in range(0, len(new_rows), 200):
                    ws.append_rows(new_rows[start:start+200], value_input_option="RAW", table_range="A1:V1")
                confirmed = set(ws.col_values(22)[1:])
                if not all(str(r["id"]) in confirmed for r in records):
                    raise RuntimeError("No se pudo confirmar la presencia de todos los IDs. Revisa la hoja y vuelve a intentar.")
            st.success(f"Exportación confirmada: {len(new_rows)} nuevos y {len(updates)} actualizados.")
    except ImportError:
        st.error("Agrega gspread y google-auth al requirements.txt y vuelve a desplegar.")
    except Exception as exc:
        st.error(f"No se completó la exportación: {exc}")

    st.divider()
    st.subheader("Importación de kilometrajes")
    st.caption("Origen: Google Sheets · ControlPerdidas → Supabase · recorridos. Solo se insertan registros nuevos; no se sobrescriben recorridos existentes.")
    st.link_button("Abrir ControlPerdidas", "https://docs.google.com/spreadsheets/d/1xhimNssLjBwgaT77gS0edeHA4QJntY-ueYcQs0UVBU0/edit")
    c1, c2 = st.columns(2)
    year = c1.number_input("Año", min_value=2000, max_value=2100, value=date.today().year, step=1)
    month = c2.selectbox("Mes", list(range(1, 13)), index=date.today().month-1, format_func=lambda m: ["Enero","Febrero","Marzo","Abril","Mayo","Junio","Julio","Agosto","Septiembre","Octubre","Noviembre","Diciembre"][m-1])
    selection = f"{year:04d}-{month:02d}"
    if st.button("Preparar CSV del mes", type="primary"):
        st.session_state.pop("monthly_km_csv", None)
        import unicodedata
        import uuid
        from urllib.parse import urlparse
        from datetime import timezone, timedelta
        try:
            import gspread
            from google.oauth2.service_account import Credentials
            def import_norm(v):
                return re.sub(r"[^a-z0-9]", "", unicodedata.normalize("NFKD", str(v or "")).encode("ascii", "ignore").decode().lower())
            def cell_text(cell):
                return str(cell.get("formattedValue", "")).strip()
            def cell_link(cell):
                link = cell.get("hyperlink")
                if not link:
                    links = {r.get("format", {}).get("link", {}).get("uri") for r in cell.get("textFormatRuns", [])}
                    links.discard(None)
                    if len(links) == 1:
                        link = links.pop()
                if not link:
                    formula = cell.get("userEnteredValue", {}).get("formulaValue", "")
                    match = re.match(r'^=HYPERLINK\(\s*"([^"]+)"', formula, re.I)
                    link = match.group(1) if match else cell_text(cell)
                if not link:
                    return None
                if urlparse(link).scheme not in ("http", "https") or not urlparse(link).netloc:
                    raise ValueError("Enlace de foto o ubicación no recuperable")
                return link
            def cell_number(cell, integer=False):
                raw = cell.get("effectiveValue", {}).get("numberValue")
                if raw is None:
                    raw = cell_text(cell)
                    if not raw:
                        return None
                n = Decimal(str(raw))
                if not n.is_finite() or n < 0 or (integer and n != n.to_integral_value()):
                    raise ValueError("Valor numérico inválido")
                return int(n) if integer else float(n)
            def cell_date(cell):
                raw = cell.get("effectiveValue", {}).get("numberValue")
                if raw is not None:
                    return (date(1899, 12, 30) + timedelta(days=int(raw))).isoformat()
                for fmt in ("%Y-%m-%d", "%d/%m/%Y", "%Y/%m/%d"):
                    try:
                        return datetime.strptime(cell_text(cell), fmt).date().isoformat()
                    except ValueError:
                        pass
                raise ValueError("Fecha inválida")
            with st.spinner("Preparando registros del mes seleccionado..."):
                credentials = Credentials.from_service_account_info(dict(st.secrets["gcp_service_account"]), scopes=["https://www.googleapis.com/auth/spreadsheets.readonly"])
                book = gspread.authorize(credentials).open_by_key("1xhimNssLjBwgaT77gS0edeHA4QJntY-ueYcQs0UVBU0")
                source = book.worksheet("ControlPerdidas")
                dates = source.col_values(1, value_render_option="UNFORMATTED_VALUE")
                selected_rows = []
                for rn, value in enumerate(dates[1:], 2):
                    try:
                        if cell_date({"effectiveValue": {"numberValue": value}} if isinstance(value, (int, float)) else {"formattedValue": value}).startswith(selection):
                            selected_rows.append(rn)
                    except ValueError:
                        continue
                ranges = [(1, 1)]
                for rn in selected_rows:
                    if len(ranges) > 1 and rn == ranges[-1][1] + 1:
                        ranges[-1] = (ranges[-1][0], rn)
                    else:
                        ranges.append((rn, rn))
                grid = []
                row_numbers = []
                for offset in range(0, len(ranges), 50):
                    meta = book.fetch_sheet_metadata(params={"ranges": [f"'ControlPerdidas'!A{x}:V{y}" for x,y in ranges[offset:offset+50]], "includeGridData": "true", "fields": "sheets(data(startRow,rowData(values(formattedValue,effectiveValue,userEnteredValue,hyperlink,textFormatRuns))))"})
                    for block in meta["sheets"][0].get("data", []):
                        for j, row in enumerate(block.get("rowData", [])):
                            grid.append(row)
                            row_numbers.append(block.get("startRow", 0)+j+1)
                if not grid:
                    raise ValueError("La hoja está vacía")
                expected = ["Fecha", "Placa", "Km Inicial", "Km Final", "Tot Recorrido", "Nom Personal", "Celular", "Cuadrilla", "Item", "Unidad Negocio", "Servicio Electrico", "CECO", "Foto KM Inicial", "Foto KM Final", "Ubicacion Inicial", "Ubicacion Final", "Observacion", "Marcador interno de sincronización", "COMB. GLN", "LUBR. GLNS", "Descripcion Actividad", "Contrato"]
                head = grid[0].get("values", [])
                for i, name in enumerate(expected):
                    found = cell_text(head[i]) if i < len(head) else ""
                    accepted = {import_norm(name)}
                    if i == 2: accepted.add("kmincial")
                    if import_norm(found) not in accepted:
                        raise ValueError(f"Columna {chr(65+i)}: esperado {name}, encontrado {found}. No se importó ningún registro.")
                marker_pattern = r"\[KMOP:([0-9a-fA-F-]{36}):(start|finish)\]"
                def marker_ids(value):
                    return {str(uuid.UUID(m[0])) for m in re.findall(marker_pattern, str(value or ""))}
                payloads = []
                errors = []
                existing = fetch_all("recorridos", "id,clave_idempotencia", order="id", desc=False)
                known = {str(r[k]).strip().lower() for r in existing for k in ("id", "clave_idempotencia") if r.get(k)}
                skipped = 0
                csv_fields = ["id", "clave_idempotencia", "fecha", "placa", "km_inicial", "km_final", "nom_personal", "celular", "cuadrilla", "item", "unidad_negocio", "servicio_electrico", "ceco", "foto_km_inicial_url", "foto_km_final_url", "ubicacion_inicial", "ubicacion_final", "observacion", "marcador_sincronizacion", "comb_gln", "lubr_gl_ns", "descripcion_actividad", "contrato", "exportado_controlperdidas"]
                for rownum, row in zip(row_numbers[1:], grid[1:]):
                    cells = row.get("values", [])
                    cells = (cells + [{}] * 22)[:22]
                    if not any(cell_text(c) for c in cells):
                        continue
                    try:
                        marker = cell_text(cells[17])
                        ids = marker_ids(marker)
                        if len(ids) != 1:
                            raise ValueError("Marcador KMOP ausente o ambiguo")
                        rid = next(iter(ids))
                        ki, kf = cell_number(cells[2]), cell_number(cells[3])
                        if ki is None or (kf is not None and kf < ki):
                            raise ValueError("Kilometrajes inválidos")
                        completed = kf is not None
                        payload = {"id": rid, "clave_idempotencia": rid, "fecha": cell_date(cells[0]), "placa": cell_text(cells[1]).upper(), "km_inicial": ki, "km_final": kf, "marcador_sincronizacion": marker, "exportado_controlperdidas": True}
                        if not payload["placa"]:
                            raise ValueError("Placa vacía")
                        if rid in known:
                            skipped += 1
                            continue
                        for idx, field in {5:"nom_personal",6:"celular",7:"cuadrilla",8:"item",9:"unidad_negocio",10:"servicio_electrico",11:"ceco",16:"observacion",20:"descripcion_actividad",21:"contrato"}.items():
                            payload[field] = cell_text(cells[idx])
                        for idx, field in {12:"foto_km_inicial_url",13:"foto_km_final_url",14:"ubicacion_inicial",15:"ubicacion_final"}.items():
                            payload[field] = cell_link(cells[idx])
                        payload["comb_gln"] = cell_number(cells[18])
                        payload["lubr_gl_ns"] = cell_number(cells[19])
                        total = cell_number(cells[4])
                        if completed and total is not None and abs(total - (kf - ki)) > 0.000001:
                            raise ValueError("Total recorrido no coincide con KM final menos KM inicial")
                        # No enviar total_recorrido: puede ser una columna generada en Supabase.
                        if not payload["fecha"].startswith(selection):
                            continue
                        payloads.append(clean_json_value(payload))
                        known.add(rid)
                    except Exception as exc:
                        errors.append({"Fila": rownum, "Motivo": str(exc)[:500]})
                st.session_state["monthly_km_csv"] = (selection, pd.DataFrame(payloads, columns=csv_fields, dtype=object).to_csv(index=False, na_rep="").encode("utf-8"), len(payloads))
                st.success(f"CSV preparado: {len(payloads)} registros; {len(errors)} filas con errores; {skipped} duplicados omitidos.")
                if errors:
                    st.dataframe(pd.DataFrame(errors), use_container_width=True)
        except ImportError:
            st.error("Agrega gspread y google-auth al requirements.txt.")
        except Exception as exc:
            st.error(f"No se pudo preparar el CSV: {exc}")

    prepared = st.session_state.get("monthly_km_csv")
    if prepared and prepared[0] == selection and prepared[2]:
        st.download_button("Descargar CSV para Supabase", prepared[1], file_name=f"recorridos_{selection}.csv", mime="text/csv")
        st.caption("CSV con nombres de columnas de recorridos. No incluye total_recorrido ni estado (generados en el esquema inicial). La descarga no modifica la base de datos.")
    st.info("Se excluyen IDs y claves de idempotencia existentes al preparar el CSV. Verifica que el esquema activo genere estado y total_recorrido y que no se hayan añadido registros coincidentes después de la descarga.")
