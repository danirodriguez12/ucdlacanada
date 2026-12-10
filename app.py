from __future__ import annotations

import os
import html
import math
import unicodedata
import base64
import hmac
import hashlib
import secrets as pysecrets
from collections import defaultdict
from uuid import uuid4
from pathlib import Path
from datetime import datetime, date, timedelta
from typing import Any

import pandas as pd
import plotly.express as px
import plotly.graph_objects as go
import requests
import streamlit as st

# -------------------------------------------------------------------
# LA CAÑADA | CONTROL DE CARGA
# Configuración segura: define WEBHOOK_URL, USERS y STAFF_USERS en
# .streamlit/secrets.toml (plantilla incluida en secrets.toml.example).
# -------------------------------------------------------------------
st.set_page_config(
    page_title="UCD La Cañada | Control de carga",
    page_icon="🔴",
    layout="wide",
    initial_sidebar_state="expanded",
)

CLUB = "UCD La Cañada Atlético"
APP_VERSION = "8.3 · Navegación de dirección deportiva"
CSV_TQR_URL = (
    "https://docs.google.com/spreadsheets/d/e/2PACX-1vTNC-xJmcfT39bVMWEjqGAbfTUv1kRRudtLWwTQvsoCDy_gb5ggcCyZaHkqAT9CkoQhQ2v8eB0jTPjc/pub?gid=0&single=true&output=csv"
)
CSV_RPE_URL = (
    "https://docs.google.com/spreadsheets/d/e/2PACX-1vTNC-xJmcfT39bVMWEjqGAbfTUv1kRRudtLWwTQvsoCDy_gb5ggcCyZaHkqAT9CkoQhQ2v8eB0jTPjc/pub?gid=1&single=true&output=csv"
)
CSV_CMJ_URL = (
    "https://docs.google.com/spreadsheets/d/e/2PACX-1vTNC-xJmcfT39bVMWEjqGAbfTUv1kRRudtLWwTQvsoCDy_gb5ggcCyZaHkqAT9CkoQhQ2v8eB0jTPjc/pub?gid=339819547&single=true&output=csv"
)
# Lectura de la pestaña Planificacion_Sesiones, publicada como CSV.
# Los datos se guardan mediante el webhook configurado en Streamlit Secrets.
CSV_SESSIONS_URL = (
    "https://docs.google.com/spreadsheets/d/e/"
    "2PACX-1vTNC-xJmcfT39bVMWEjqGAbfTUv1kRRudtLWwTQvsoCDy_gb5ggcCyZaHkqAT9CkoQhQ2v8eB0jTPjc/"
    "pub?gid=616643810&single=true&output=csv"
)

ROSTER = [
    "Nico", "Cotul", "Alex Rubio", "Iván", "Héctor", "Antonio Jesús",
    "Jorge", "Diego Peña", "Aliaga", "Caye", "Luis", "Jesus",
    "Alex Moya", "Iker", "Pato", "Rouzki", "Pablo Céspedes", "Ettibary",
    "Iker Soriano", "Alberto",
]
# Nunca borrar respuestas de los exjugadores: solo quedan fuera de la
# plantilla activa, análisis y accesos de jugador.
REMOVED_PLAYERS = {"Akram", "Enrique", "Juanfe", "Miguel Prado", "Ortega", "Pita", "Samu"}


def canonical_player(value: Any) -> str:
    raw = str(value).strip()
    return "Jesus" if raw == "Jesús" else raw


def normalized_name(value: Any) -> str:
    raw = canonical_player(value).casefold()
    return "".join(c for c in unicodedata.normalize("NFKD", raw) if not unicodedata.combining(c))


ACTIVE_KEYS = {normalized_name(name) for name in ROSTER}
REMOVED_KEYS = {normalized_name(name) for name in REMOVED_PLAYERS}


def is_active_player(value: Any) -> bool:
    return normalized_name(value) in ACTIVE_KEYS

# Fichas opcionales: completar jugadores.csv en el repositorio, sin cambiar
# usuarios, contraseñas ni datos históricos de Google Sheets.
PLAYER_PROFILE_FILE = Path(__file__).with_name("jugadores.csv")

@st.cache_data(ttl=90, show_spinner=False)
def load_profiles() -> pd.DataFrame:
    columns = ["Usuario", "Nombre", "Apellidos", "Fecha_nacimiento", "Posicion", "Dorsal"]
    if not PLAYER_PROFILE_FILE.exists():
        return pd.DataFrame(columns=columns)
    df = pd.read_csv(PLAYER_PROFILE_FILE, dtype=str, keep_default_na=False, encoding="utf-8-sig")
    df.columns = [str(c).strip() for c in df.columns]
    for col in columns:
        if col not in df.columns:
            df[col] = ""
    df["Usuario"] = df["Usuario"].astype(str).str.strip().map(canonical_player)
    df = df[df["Usuario"].map(is_active_player)].drop_duplicates("Usuario", keep="last")
    return df[columns]


def player_profile(username: str, profiles: pd.DataFrame) -> dict[str, str]:
    matches = profiles[profiles["Usuario"].str.casefold() == username.casefold()]
    if matches.empty:
        return {"Usuario": username, "Nombre": username, "Apellidos": "", "Fecha_nacimiento": "", "Posicion": "", "Dorsal": ""}
    return matches.iloc[0].to_dict()


def age_from_birthdate(value: str) -> str:
    birth = pd.to_datetime(value, errors="coerce", dayfirst=True)
    if pd.isna(birth):
        return "Sin completar"
    today = date.today()
    return str(today.year - birth.year - ((today.month, today.day) < (birth.month, birth.day)))


DEFAULT_STAFF = ["Manuelcarminati", "Danirodriguez", "Nicorodriguez", "Danimoreno"]
# Acceso de lectura para dirección deportiva; NO requiere modificar los Secrets actuales.
DEFAULT_DIRECTORS = ["Nicorodriguez"]

# Identidad visual: interfaz compacta de rendimiento, sin alterar autenticación.
st.markdown("""
<style>
@import url('https://fonts.googleapis.com/css2?family=DM+Sans:wght@400;500;600;700;800&family=Space+Grotesk:wght@500;600;700&display=swap');
:root{--navy:#2a1a1d;--red:#c81f32;--muted:#70656a;--line:#f0e2e5;--surface:#ffffff}
.stApp{background:#fcf8f9;color:#2a1a1d;font-family:'DM Sans',sans-serif}
.block-container{max-width:1540px;padding-top:1.4rem;padding-bottom:3rem}
h1,h2,h3{color:#361d23;font-family:'Space Grotesk',sans-serif;letter-spacing:-.025em}
[data-testid="stSidebar"]{background:linear-gradient(180deg,#8f1225 0%,#ba1c30 58%,#6f1120 100%)}
[data-testid="stSidebar"] *{color:#e8edf6!important}
[data-testid="stSidebar"] [data-baseweb="select"] *{color:#2a1a1d!important}
/* Los textos del menú siguen claros; los valores dentro de los campos, negros.
   Se incluyen selectores de fecha, desplegables y botones para ambas variantes
   habituales de Streamlit/BaseWeb. */
[data-testid="stSidebar"] [data-testid="stDateInput"] input,
[data-testid="stSidebar"] [data-testid="stTextInput"] input,
[data-testid="stSidebar"] [data-testid="stNumberInput"] input,
[data-testid="stSidebar"] [data-testid="stSelectbox"] [role="combobox"],
[data-testid="stSidebar"] [data-testid="stSelectbox"] [role="combobox"] *,
[data-testid="stSidebar"] [data-baseweb="select"] [role="combobox"],
[data-testid="stSidebar"] [data-baseweb="select"] [role="combobox"] *,
[data-testid="stSidebar"] [data-testid="stButton"] button,
[data-testid="stSidebar"] [data-testid="stButton"] button * {
  color:#181818!important;
  -webkit-text-fill-color:#181818!important;
}
/* V8.1: date input legible en cualquier estado, antes o después de seleccionar fecha. */
[data-testid="stSidebar"] [data-testid="stDateInput"] input,
[data-testid="stSidebar"] [data-testid="stDateInput"] input[readonly],
[data-testid="stSidebar"] [data-testid="stDateInput"] input:disabled,
[data-testid="stSidebar"] [data-testid="stDateInput"] [data-baseweb="input"] input,
[data-testid="stSidebar"] [data-testid="stDateInput"] input::placeholder,
[data-testid="stSidebar"] [data-testid="stDateInput"] [data-baseweb="input"] input::placeholder {
    color: #141414 !important;
    -webkit-text-fill-color: #141414 !important;
    font-weight: 800 !important;
    opacity: 1 !important;
}
[data-testid="stSidebar"] [data-testid="stDateInput"] svg {
    color: #202020 !important;
    stroke: #202020 !important;
}
[data-testid="stSidebar"] [data-testid="stDateInput"] [data-baseweb="input"] {
    background: #f9f8f8 !important;
}
[data-testid="stSidebar"] input::placeholder {
  color:#666!important;
  -webkit-text-fill-color:#666!important;
  opacity:1!important;
}
/* El texto de las opciones de los menús desplegables, también legible. */
[data-baseweb="popover"] [role="option"],
[data-baseweb="popover"] [role="option"] *,
[data-baseweb="menu"] [role="option"],
[data-baseweb="menu"] [role="option"] * {
  color:#181818!important;
  -webkit-text-fill-color:#181818!important;
}
.hero{background:linear-gradient(112deg,#8c1022 0%,#c81f32 68%,#e25462 125%);padding:1.7rem 2rem;border-radius:18px;color:#fff;margin-bottom:1.3rem;box-shadow:0 12px 32px #9d1b2f21}
.hero h1{color:#fff;margin:0;font-size:2rem}
.hero p{color:#dbe5f3;margin:.45rem 0 0}
.kpi{border:1px solid var(--line);border-radius:15px;padding:1rem 1.15rem;background:#fff;min-height:108px}
.kpi-label{font-size:.8rem;color:var(--muted)}
.kpi-value{font-size:1.8rem;font-weight:800;color:var(--navy)}
.kpi-note{font-size:.78rem;color:var(--muted)}
div[data-testid="stMetric"]{background:#fff;border:1px solid var(--line);padding:14px 16px;border-radius:14px;box-shadow:0 3px 14px #9d1b2f10}
[data-testid="stMetricLabel"]{font-weight:650}
[data-testid="stTabs"] button{font-weight:650}
[data-testid="stDataFrame"]{border-radius:12px;overflow:hidden}
.section-kicker{font-size:.78rem;letter-spacing:.11em;font-weight:800;color:#b51c30;text-transform:uppercase;margin-bottom:.25rem}
</style>
""", unsafe_allow_html=True)

NAVY, RED, TEAL, LIGHT = "#351d23", "#c81f32", "#a64a58", "#f5e7ea"

def chart_style(fig, height=360):
    fig.update_layout(template="plotly_white", height=height, margin=dict(l=14,r=18,t=32,b=18),
                      font=dict(family="DM Sans, Arial",color=NAVY,size=12),
                      paper_bgcolor="rgba(0,0,0,0)",plot_bgcolor="rgba(0,0,0,0)",
                      hoverlabel=dict(bgcolor=NAVY,font_color="white"),
                      legend=dict(orientation="h",y=1.13,x=0),
                      xaxis=dict(showgrid=False,zeroline=False),
                      yaxis=dict(gridcolor=LIGHT,zeroline=False))
    return fig


def plot_daily(data, title="Carga diaria", show_mean=True):
    fig=go.Figure()
    if not data.empty:
        fig.add_bar(x=data["Día"],y=data["Carga"],name="Carga (UA)",marker_color=RED,
                    hovertemplate="%{x|%d/%m/%Y}<br>%{y:,.0f} UA<extra></extra>")
        if show_mean:
            avg=data["Carga"].mean()
            fig.add_hline(y=avg,line_color="#7a3744",line_dash="dot",
                          annotation_text=f"Media {avg:,.0f} UA",annotation_position="top left")
    fig.update_layout(title=dict(text=title,font_size=17),bargap=.32,yaxis_title="UA")
    return chart_style(fig)


def plot_wellness(df):
    fig=go.Figure()
    for col,color in [("TQR",TEAL),("Sueño","#8b6278"),("DOMS",RED),("Estrés","#b88c52")]:
        if col in df:
            fig.add_trace(go.Scatter(x=df["Fecha"],y=df[col],mode="lines+markers",name=col,
                                     line=dict(color=color,width=2),marker=dict(size=6)))
    fig.update_layout(title="Evolución del bienestar",yaxis_title="Escala de respuesta")
    return chart_style(fig)


def secret(name: str, default: Any = None) -> Any:
    """Lee primero Streamlit Secrets y después variables de entorno."""
    try:
        value = st.secrets.get(name, default)
        if value is not None:
            return value
    except Exception:
        pass
    return os.getenv(name, default)


def get_users() -> dict[str, str]:
    """Credenciales en secrets.toml: [users], una clave por usuario."""
    try:
        raw = st.secrets.get("users", {})
        return {str(k): str(v) for k, v in raw.items()}
    except Exception:
        return {}


def get_staff() -> set[str]:
    try:
        values = st.secrets.get("staff_users", DEFAULT_STAFF)
        return {str(x) for x in values}
    except Exception:
        return set(DEFAULT_STAFF)


def get_directors() -> set[str]:
    """Usuarios autorizados a ver solo el resumen de dirección deportiva.

    La lista opcional `director_users` en Secrets permite reutilizar la app
    en otros clubes. Por defecto, Nico mantiene su contraseña actual.
    """
    try:
        users = st.secrets.get("director_users", DEFAULT_DIRECTORS)
    except Exception:
        users = DEFAULT_DIRECTORS
    if isinstance(users, str):
        users = [users]
    return {str(user).strip().casefold() for user in users if str(user).strip()}


def init_state() -> None:
    st.session_state.setdefault("user", None)
    st.session_state.setdefault("role", None)


def logout() -> None:
    st.session_state["user"] = None
    st.session_state["role"] = None
    st.rerun()


def fetch_csv(url: str) -> pd.DataFrame:
    """Lee CSV publicado con timeout; el resultado se cachea brevemente."""
    response = requests.get(url, timeout=20)
    response.raise_for_status()
    if response.text.lstrip().lower().startswith(("<!doctype html", "<html")):
        raise ValueError("La URL publicada devuelve HTML en lugar de CSV. Revisa el gid y la publicación de Google Sheets.")
    response.encoding = response.apparent_encoding or "utf-8"
    from io import StringIO
    return pd.read_csv(StringIO(response.text), engine="python", on_bad_lines="warn")


@st.cache_data(ttl=90, show_spinner=False)
def load_data(url: str) -> pd.DataFrame:
    df = fetch_csv(url)
    df.columns = [str(c).strip() for c in df.columns]
    return df


def find_col(df: pd.DataFrame, starts: str) -> str | None:
    starts = starts.casefold()
    return next((c for c in df.columns if c.casefold().startswith(starts)), None)


def extract_scale(value: Any) -> float | None:
    """Convierte valores como '9 - Bien recuperado...' en 9."""
    if pd.isna(value):
        return None
    import re
    match = re.search(r"-?\d+(?:[.,]\d+)?", str(value))
    if not match:
        return None
    try:
        return float(match.group().replace(",", "."))
    except ValueError:
        return None


def normalize_tqr(df: pd.DataFrame) -> pd.DataFrame:
    if df.empty:
        return pd.DataFrame(columns=["Fecha","Jugador","TQR","Sueño","DOMS","Estrés","Zona","ID_Sesion"])
    out = df.copy()
    time_col = find_col(out, "marca temporal")
    name_col = find_col(out, "nombre")
    if not time_col or not name_col:
        return pd.DataFrame(columns=["Fecha","Jugador","TQR","Sueño","DOMS","Estrés","Zona","ID_Sesion"])
    raw_dates = out[time_col].astype(str).str.strip()
    iso = pd.to_datetime(raw_dates, format="%Y-%m-%d %H:%M:%S", errors="coerce")
    local = pd.to_datetime(raw_dates, format="mixed", errors="coerce", dayfirst=True)
    out["Fecha"] = iso.fillna(local)
    out["Jugador"] = out[name_col].astype(str).str.strip().map(canonical_player)
    id_col = find_col(out, "id_sesion") or find_col(out, "id sesión")
    out["ID_Sesion"] = out[id_col].fillna("").astype(str).str.strip() if id_col else ""
    mapping = {
        "TQR": "¿Cómo te sientes de recuperado",
        "Sueño": "Calidad de sueño",
        "DOMS": "Dolor Muscular DOMS",
        "Estrés": "Nivel de Estrés",
    }
    for target, prefix in mapping.items():
        col = find_col(out, prefix.casefold())
        out[target] = out[col].map(extract_scale) if col else pd.NA
    zone = find_col(out, "zona corporal")
    out["Zona"] = out[zone].fillna("").astype(str).str.strip() if zone else ""
    for target in ["Temporada_ID", "Equipo_ID", "Jugador_ID"]:
        src = find_col(out, target)
        out[target] = out[src].fillna("").astype(str).str.strip() if src else ""
    return out.dropna(subset=["Fecha", "Jugador"]).sort_values("Fecha")


def normalize_rpe(df: pd.DataFrame) -> pd.DataFrame:
    """Interpreta tanto las cabeceras del formulario como las del envío web.

    No crea ni altera filas en Google Sheets. Solo transforma datos para lectura.
    """
    expected = ["Fecha", "Jugador", "RPE", "Minutos", "Carga", "Tipo", "Observaciones", "ID_Sesion"]
    if df.empty:
        return pd.DataFrame(columns=expected)
    out = df.copy()
    time_col = find_col(out, "marca temporal") or find_col(out, "fecha")
    name_col = find_col(out, "nombre") or find_col(out, "jugador") or find_col(out, "usuario")
    rpe_col = find_col(out, "percepción del esfuerzo") or find_col(out, "rpe") or find_col(out, "esfuerzo")
    mins_col = find_col(out, "duración") or find_col(out, "minutos")
    type_col = find_col(out, "tipo de sesión") or find_col(out, "tipo")
    obs_col = find_col(out, "observaciones")
    # Cuando la pestaña usa títulos genéricos, se respeta el orden exacto del
    # payload actual: fecha, jugador, RPE, tipo, minutos, observaciones.
    if len(out.columns) >= 6 and (not time_col or not name_col or not rpe_col or not mins_col):
        cols = list(out.columns)
        time_col = time_col or cols[0]
        name_col = name_col or cols[1]
        rpe_col = rpe_col or cols[2]
        type_col = type_col or cols[3]
        mins_col = mins_col or cols[4]
        obs_col = obs_col or cols[5]
    if not all([time_col, name_col, rpe_col, mins_col]):
        return pd.DataFrame(columns=expected)
    # Los nuevos envíos usan formato ISO; los antiguos pueden ser dd/mm/aaaa.
    raw_dates = out[time_col].astype(str).str.strip()
    dates_iso = pd.to_datetime(raw_dates, format="%Y-%m-%d %H:%M:%S", errors="coerce")
    dates_local = pd.to_datetime(raw_dates, dayfirst=True, errors="coerce", format="mixed")
    out["Fecha"] = dates_iso.fillna(dates_local)
    out["Jugador"] = out[name_col].fillna("").astype(str).str.strip().map(canonical_player)
    id_col = find_col(out, "id_sesion") or find_col(out, "id sesión")
    # Si hay una columna sin encabezado para ID_Sesion, también se reconoce.
    if not id_col and len(out.columns) >= 7:
        id_col = list(out.columns)[6]
    out["ID_Sesion"] = out[id_col].fillna("").astype(str).str.strip() if id_col else ""
    out["RPE"] = pd.to_numeric(out[rpe_col].map(extract_scale), errors="coerce")
    out["Minutos"] = pd.to_numeric(out[mins_col], errors="coerce")
    out["Carga"] = out["RPE"] * out["Minutos"]
    out["Tipo"] = out[type_col].fillna("Sin especificar").astype(str) if type_col else "Sin especificar"
    out["Observaciones"] = out[obs_col].fillna("").astype(str) if obs_col else ""
    out = out.dropna(subset=["Fecha", "RPE", "Minutos"])
    out = out[out["Jugador"].ne("")]
    for target in ["Temporada_ID", "Equipo_ID", "Jugador_ID"]:
        src = find_col(out, target)
        out[target] = out[src].fillna("").astype(str).str.strip() if src else ""
    return out.sort_values("Fecha")


def submit_to_sheet(sheet_name: str, row: list[Any]) -> tuple[bool, str]:
    webhook = secret("WEBHOOK_URL", "")
    if not webhook:
        return False, "Falta configurar WEBHOOK_URL en los Secrets de Streamlit."
    try:
        response = requests.post(
            str(webhook),
            json={"sheet": sheet_name, "row": row},
            timeout=20,
        )
        response.raise_for_status()
        # Apps Script puede devolver texto o JSON según su implementación.
        try:
            body = response.json()
            if isinstance(body, dict):
                if body.get("status") == "error" or body.get("success") is False:
                    return False, str(body.get("message", "El servidor rechazó el registro."))
                if body.get("status") != "success" and body.get("success") is not True:
                    return False, "Respuesta inesperada del servidor. Comprueba la hoja antes de repetir."
        except ValueError:
            return False, "El servidor no devolvió una confirmación JSON. Comprueba la hoja antes de repetir."
        return True, "Registro confirmado por el servidor."
    except requests.RequestException as exc:
        return False, f"No se pudo confirmar el envío: {exc}. No vuelvas a enviarlo sin comprobar la hoja."


def show_brand(compact: bool = False) -> None:
    # Logo opcional; la app no falla si no se despliega el archivo.
    try:
        st.image("logo.png", width=90 if compact else 125)
    except Exception:
        st.markdown("⚽")
    if not compact:
        st.markdown(
            f'<div class="hero"><h1>Control de carga</h1>'
            f'<p>{CLUB} · Bienestar, esfuerzo y planificación</p></div>',
            unsafe_allow_html=True,
        )


def login() -> None:
    _, center, _ = st.columns([1, 1.2, 1])
    with center:
        show_brand()
        st.subheader("Acceso al portal")
        users = get_users()
        if not users:
            st.warning(
                "La aplicación está preparada, pero falta configurar las credenciales "
                "en `.streamlit/secrets.toml`. Consulta `secrets.toml.example`."
            )
        with st.form("login_form"):
            username = st.text_input("Usuario", placeholder="Tu usuario")
            password = st.text_input("Contraseña", type="password")
            submitted = st.form_submit_button("Entrar", type="primary", use_container_width=True)
        if submitted:
            # Transición del usuario antiguo «Jesús» al nombre «Jesus».
            lookup = username
            if username == "Jesus" and username not in users and "Jesús" in users:
                lookup = "Jesús"
            director = lookup.casefold() in get_directors()
            staff = lookup in get_staff()
            valid = lookup in users and users[lookup] == password
            active = director or staff or is_active_player(lookup) or club_login_active(lookup)
            if normalized_name(lookup) in REMOVED_KEYS and not (director or staff):
                active = False
            if valid and active:
                st.session_state["user"] = lookup if (director or staff) else canonical_player(lookup)
                # El perfil director tiene prioridad, aunque esté en staff_users.
                st.session_state["role"] = "director" if director else ("staff" if staff else "jugador")
                st.rerun()
            else:
                st.error("Usuario o contraseña incorrectos, o acceso de jugador inactivo.")


def already_registered_for_session(kind: str, player: str, session_id: str) -> bool:
    """Comprobación de lectura y sesión local; no es una transacción en Sheets."""
    # TQR es un cuestionario matinal: sin sesión asignada se limita a uno
    # por futbolista y fecha. RPE puede repetirse si hay dos entrenamientos.
    token = session_id or (date.today().isoformat() if kind == "TQR" else "")
    if not token:
        return False
    if (kind, normalized_name(player), token) in st.session_state.get("form_submitted", set()):
        return True
    url = CSV_TQR_URL if kind == "TQR" else CSV_RPE_URL
    try:
        df = normalize_tqr(load_data(url)) if kind == "TQR" else normalize_rpe(load_data(url))
        if df.empty: return False
        who = df["Jugador"].map(normalized_name) == normalized_name(player)
        if session_id:
            return bool((who & df["ID_Sesion"].fillna("").astype(str).eq(session_id)).any())
        return bool((who & df["Fecha"].dt.date.eq(date.today())).any())
    except Exception:
        # Si la lectura falla, no afirmar que el registro no exista.
        raise ValueError(f"No se ha podido comprobar si este {kind} ya estaba registrado. Revisa Google Sheets antes de enviar.")


def note_form_submission(kind: str, player: str, session_id: str) -> None:
    token = session_id or (date.today().isoformat() if kind == "TQR" else "")
    if token:
        keys = st.session_state.setdefault("form_submitted", set())
        keys.add((kind, normalized_name(player), token))


def player_portal() -> None:
    player = st.session_state["user"]
    show_brand(compact=True)
    st.title(f"Hola, {player}")
    st.caption(f"Fecha de hoy: {date.today().strftime('%d/%m/%Y')}")
    st.info("Responde con sinceridad. Si tienes dolor importante o una molestia que empeora, comunícalo directamente al cuerpo técnico o al servicio sanitario.")
    sessions, sessions_ready, _ = get_planned_sessions()
    tqr_tab, rpe_tab, history_tab = st.tabs(
        ["🌤️ Control de mañana", "🏃 Post-entrenamiento", "📈 Mi seguimiento"]
    )

    with tqr_tab:
        st.subheader("Cuestionario de bienestar")
        with st.form("tqr_form", clear_on_submit=False):
            selected_tqr, tqr_ambiguous = session_input(sessions, "tqr")
            recovery = st.select_slider(
                "¿Cómo te sientes de recuperado?",
                options=[1, 3, 5, 7, 9], value=7,
                format_func=lambda x: {
                    1: "1 · Nada recuperado", 3: "3 · Poco recuperado",
                    5: "5 · Adecuadamente", 7: "7 · Bastante recuperado",
                    9: "9 · Muy recuperado",
                }[x],
            )
            sleep = st.select_slider("Calidad del sueño (1 = muy mala, 5 = excelente)", options=[1,2,3,4,5], value=3)
            doms = st.select_slider("Dolor muscular / agujetas (1 = ninguno, 5 = muy alto)", options=[1,2,3,4,5], value=1)
            stress = st.select_slider("Estrés general (1 = muy bajo, 5 = muy alto)", options=[1,2,3,4,5], value=2)
            zone = st.text_input("Zona corporal con molestias (opcional)", placeholder="Ej. aductor derecho")
            tqr_ok = st.form_submit_button("Enviar bienestar", type="primary", use_container_width=True)
        if tqr_ok:
            if tqr_ambiguous and not selected_tqr:
                st.error("Hay varias sesiones previstas: selecciona una para relacionar correctamente este TQR.")
            else:
                try:
                    duplicate = already_registered_for_session("TQR", player, selected_tqr)
                except ValueError as exc:
                    st.error(str(exc))
                    duplicate = True
                if duplicate:
                    st.warning("No se envía de nuevo: ya existe un TQR para este jugador y sesión, o no se ha podido confirmar su ausencia.")
                else:
                    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    payload = [now, player, f"{recovery} - Escala de recuperación", f"{sleep} - Sueño",
                               f"{doms} - DOMS", f"{stress} - Estrés", zone.strip()] + ([selected_tqr] if selected_tqr else [])
                    with st.spinner("Enviando respuesta…"):
                        ok, message = submit_to_sheet("Import_TQR", payload)
                    (st.success if ok else st.error)(message)
                    if ok:
                        note_form_submission("TQR", player, selected_tqr)
                        load_data.clear()

    with rpe_tab:
        st.subheader("Carga de la sesión")
        with st.form("rpe_form", clear_on_submit=False):
            selected_rpe, rpe_ambiguous = session_input(sessions, "rpe")
            effort = st.select_slider(
                "¿Cómo de exigente ha sido la sesión?",
                options=list(range(1,11)), value=3,
                format_func=lambda x: {
                    1:"1 · Muy ligero", 2:"2 · Ligero", 3:"3 · Moderado", 4:"4 · Moderado +",
                    5:"5 · Duro", 6:"6 · Duro +", 7:"7 · Muy duro", 8:"8 · Muy duro +",
                    9:"9 · Muy muy duro", 10:"10 · Máximo",
                }[x],
            )
            session_type = st.selectbox("Tipo de sesión", [
                "Campo", "Gimnasio", "Sesión de gimnasio + sesión de campo",
                "Entrenamiento porteros + sesión de campo", "Partido", "Otro"
            ])
            minutes = st.number_input("Duración total (minutos)", min_value=0, max_value=240, value=90, step=5)
            observations = st.text_area("Observaciones o molestias (opcional)", placeholder="Cuéntanos cómo te has encontrado…")
            rpe_ok = st.form_submit_button("Registrar carga", type="primary", use_container_width=True)
        if rpe_ok:
            if rpe_ambiguous and not selected_rpe:
                st.error("Hay varias sesiones previstas: selecciona a cuál corresponde este RPE.")
            else:
                try:
                    duplicate = already_registered_for_session("RPE", player, selected_rpe)
                except ValueError as exc:
                    st.error(str(exc))
                    duplicate = True
                if duplicate:
                    st.warning("No se envía de nuevo: ya existe un RPE para este jugador y sesión, o no se ha podido confirmar su ausencia.")
                else:
                    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
                    payload = [now, player, f"{effort} - Escala RPE", session_type, int(minutes), observations.strip()] + ([selected_rpe] if selected_rpe else [])
                    with st.spinner("Registrando sesión…"):
                        ok, message = submit_to_sheet("Import_RPE", payload)
                    (st.success if ok else st.error)(message)
                    if ok:
                        note_form_submission("RPE", player, selected_rpe)
                        load_data.clear()
                        st.caption(f"Carga interna estimada: {effort * int(minutes)} unidades (RPE × minutos).")

    with history_tab:
        st.subheader("Tu seguimiento")
        try:
            tqr = normalize_tqr(load_data(CSV_TQR_URL))
            rpe = normalize_rpe(load_data(CSV_RPE_URL))
            tqr = tqr[tqr["Jugador"].map(normalized_name) == normalized_name(player)]
            rpe = rpe[rpe["Jugador"].map(normalized_name) == normalized_name(player)]
            a, b = st.columns(2)
            a.metric("Respuestas de bienestar", len(tqr))
            b.metric("Sesiones registradas", len(rpe))
            if not tqr.empty:
                st.markdown("**Bienestar reciente**")
                st.line_chart(tqr.set_index("Fecha")[["TQR", "Sueño", "DOMS", "Estrés"]].tail(21))
            if not rpe.empty:
                st.markdown("**Carga interna por sesión**")
                st.bar_chart(rpe.set_index("Fecha")[["Carga"]].tail(21))
            if tqr.empty and rpe.empty:
                st.info("Todavía no hay datos tuyos disponibles.")
        except Exception:
            st.warning("No se ha podido cargar el histórico ahora mismo.")
    st.divider()
    st.button("Cerrar sesión", on_click=logout)

def semaforo(row: pd.Series) -> str:
    """Regla solicitada por el PF: rojo SOLO cuando DOMS >= 3."""
    doms = pd.to_numeric(row.get("DOMS"), errors="coerce")
    if pd.isna(doms): return "⚪ Sin DOMS"
    if doms >= 3: return "🔴 Revisar DOMS"
    if doms == 2: return "🟡 Atención DOMS"
    return "🟢 DOMS bajo"


# Persistencia exclusiva en Google Sheets. Una fila por cambio en la pestaña
# Planificacion_Sesiones: se mantiene historial y la última versión de cada
# ID_Sesion es la vigente (Estado = Activa / Archivada).
SESSION_COLS = ["ID_Sesion", "Fecha", "Tipo", "Etiqueta", "Rival", "Notas",
                "Esperados", "Estado", "Actualizado_en"]
SESSION_TYPES = ["Campo", "Gimnasio", "Sesión de gimnasio + sesión de campo",
                 "Entrenamiento porteros + sesión de campo", "Partido", "Otro"]


def session_csv_url() -> str:
    return str(secret("CSV_SESSIONS_URL", CSV_SESSIONS_URL) or CSV_SESSIONS_URL).strip()


def normalize_session_events(raw: pd.DataFrame) -> pd.DataFrame:
    raw = raw.copy()
    raw.columns = [str(c).strip() for c in raw.columns]
    missing = [c for c in SESSION_COLS if c not in raw.columns]
    if missing:
        raise ValueError("Faltan encabezados de Planificacion_Sesiones: " + ", ".join(missing))
    if raw.empty:
        return pd.DataFrame(columns=SESSION_COLS)
    raw = raw[SESSION_COLS].fillna("").astype(str)
    raw = raw[raw["ID_Sesion"].str.strip().ne("")].copy()
    raw = raw.drop_duplicates("ID_Sesion", keep="last")
    raw = raw[raw["Estado"].str.casefold().str.strip().ne("archivada")]
    # Sheets puede mostrar fechas en formato ES (DD/MM/AAAA) aunque se
    # enviaran en ISO. Mantenerlas internamente en AAAA-MM-DD.
    raw_dates = raw["Fecha"].str.strip()
    iso_dates = pd.to_datetime(raw_dates, format="%Y-%m-%d", errors="coerce")
    local_dates = pd.to_datetime(raw_dates, format="mixed", dayfirst=True, errors="coerce")
    raw["Fecha_dt"] = iso_dates.fillna(local_dates)
    raw = raw.dropna(subset=["Fecha_dt"])
    raw["Fecha"] = raw["Fecha_dt"].dt.strftime("%Y-%m-%d")
    return raw[SESSION_COLS].sort_values(["Fecha", "ID_Sesion"]).reset_index(drop=True)


def get_planned_sessions() -> tuple[pd.DataFrame, bool, str | None]:
    url = session_csv_url()
    empty = pd.DataFrame(columns=SESSION_COLS)
    if not url:
        return empty, False, ("Falta la URL CSV publicada de Planificacion_Sesiones en el código.")
    try:
        return normalize_session_events(load_data(url)), True, None
    except Exception as exc:
        return empty, False, f"No se puede leer Planificacion_Sesiones: {exc}"


def planned_for_day(sessions: pd.DataFrame, day: date, include_yesterday=False) -> pd.DataFrame:
    if sessions.empty: return sessions.copy()
    dates = {day.isoformat()}
    if include_yesterday: dates.add((day - timedelta(days=1)).isoformat())
    return sessions[sessions["Fecha"].isin(dates)].copy()


def session_label(s: pd.Series) -> str:
    return (f"{s['Fecha']} · {s['Tipo']} · {s['Etiqueta'] or s['ID_Sesion'][:8]}")


def session_input(sessions: pd.DataFrame, kind: str) -> tuple[str, bool]:
    """Asociación explícita: si hay dos sesiones en el día, obligar a elegir."""
    day = date.today()
    choices = planned_for_day(sessions, day, include_yesterday=(kind == "rpe"))
    opts = [""] + choices["ID_Sesion"].tolist()
    labels = {row["ID_Sesion"]: session_label(row) for _, row in choices.iterrows()}
    chosen = st.selectbox(
        "Sesión planificada" + (" (hoy o ayer)" if kind == "rpe" else " (hoy)"),
        opts, index=1 if len(opts) == 2 else 0,
        format_func=lambda val: labels.get(val, "Sin sesión planificada / no asociar"),
        key=f"{kind}_id_sesion",
    )
    if len(opts) > 2:
        st.caption("Hay varias sesiones: selecciona la correcta antes del envío.")
    return chosen, len(opts) > 2


def session_expected(row: pd.Series, players: list[str]) -> list[str]:
    raw = str(row.get("Esperados", "")).strip()
    if not raw: return list(players)
    wanted = {normalized_name(x) for x in raw.split("|") if x.strip()}
    return [p for p in players if normalized_name(p) in wanted]


def session_records(df: pd.DataFrame, sessions: pd.DataFrame, selected: pd.Series) -> pd.DataFrame:
    """Exactos por ID; legados por día SOLO si hay una única sesión ese día."""
    if df.empty: return df.copy()
    id_sesion = selected["ID_Sesion"]
    session_day = selected["Fecha"]
    out = df.copy()
    if "ID_Sesion" not in out.columns: out["ID_Sesion"] = ""
    id_values = out["ID_Sesion"].fillna("").astype(str).str.strip()
    exact = out[id_values.eq(id_sesion)].copy()
    exact["Vinculación"] = "ID de sesión"
    same_day_count = int((sessions["Fecha"] == session_day).sum())
    if same_day_count == 1:
        legacy = out[id_values.eq("") & out["Fecha"].dt.date.eq(pd.Timestamp(session_day).date())].copy()
        legacy["Vinculación"] = "Fecha (histórico, aproximado)"
        return pd.concat([exact, legacy], ignore_index=True).sort_values("Fecha")
    return exact.sort_values("Fecha")


def append_planned_session(row: dict) -> tuple[bool, str]:
    return submit_to_sheet("Planificacion_Sesiones", [str(row.get(c, "")) for c in SESSION_COLS])

def player_key(value):
    return normalized_name(value)


def valid_rpe(df):
    if df.empty or "Fecha" not in df: return pd.DataFrame(columns=["Fecha","Jugador","Carga","RPE","Minutos"])
    out=df.copy()
    out["Carga"]=pd.to_numeric(out["Carga"],errors="coerce")
    out=out.dropna(subset=["Fecha","Carga"])
    return out[out["Carga"]>=0].copy()


def daily_loads(df, player, end_date, days=7):
    dates=pd.date_range(end=pd.Timestamp(end_date).normalize(),periods=days,freq="D")
    d=df[df["Jugador"].map(player_key)==player_key(player)].copy() if not df.empty else df.copy()
    if d.empty: return pd.Series(0.0,index=dates)
    d["Día"]=d["Fecha"].dt.normalize()
    return d.groupby("Día")["Carga"].sum().reindex(dates,fill_value=0.0).astype(float)


def weekly_metrics(df, player, end_date):
    daily=daily_loads(df,player,end_date,7)
    total=float(daily.sum()); mean=float(daily.mean()); sd=float(daily.std(ddof=0))
    monotony=mean/sd if sd>0 else None
    strain=total*monotony if monotony is not None else None
    return daily,total,monotony,strain


# ACWR: mismo cálculo y mismos cortes que el Dashboard_Semanal del Excel
# facilitado por el preparador físico: 7 días frente a (28 días / 4).
# Se trata del modelo acoplado: los últimos 7 días también están en los 28.
def acwr_metrics(df, player: str, end_date):
    daily28 = daily_loads(df, player, end_date, 28)
    acute = float(daily28.tail(7).sum())
    chronic = float(daily28.sum()) / 4.0
    if chronic <= 0 or acute <= 0:
        return acute, chronic, None, "SIN HISTÓRICO"
    ratio = round(acute / chronic, 2)
    if ratio < 0.80:
        status = "CARGA BAJA"
    elif ratio <= 1.30:
        status = "PUNTO DULCE"
    elif ratio <= 1.50:
        status = "PRECAUCIÓN"
    else:
        status = "PICO DE CARGA"
    return acute, chronic, ratio, status


def acwr_label_color(status: str) -> tuple[str, str]:
    return {
        "SIN HISTÓRICO": ("#f3f4f6", "#374151"),
        "CARGA BAJA": ("#dbf3fd", "#075985"),
        "PUNTO DULCE": ("#dcfce7", "#166534"),
        "PRECAUCIÓN": ("#fef3c7", "#92400e"),
        "PICO DE CARGA": ("#ffe0e4", "#991b1b"),
    }.get(status, ("#f3f4f6", "#374151"))


def show_acwr_status(status: str):
    bg, fg = acwr_label_color(status)
    st.markdown(
        f'<span style="display:inline-block;padding:7px 12px;border-radius:9px;'
        f'background:{bg};color:{fg};font-weight:750;font-size:.87rem">{status}</span>',
        unsafe_allow_html=True,
    )


# CMJ: mediciones introducidas exclusivamente por el staff.
# Persistencia: Google Sheets (pestaña Import_CMJ) por el webhook existente.
# Lectura: CSV_CMJ_URL definida en este archivo (gid real de Import_CMJ).
# NO se utiliza un CSV local ni se guarda en GitHub.
# Encabezados reales de la hoja del club (también se aceptan nombres
# alternativos de versiones anteriores):
#   Marca temporal | Nombre | Altura_cm | Observaciones / Molestias
CMJ_COLS = ["Fecha", "Jugador", "Altura_cm", "Observaciones"]


def normalize_cmj(df: pd.DataFrame) -> pd.DataFrame:
    """Interpreta la hoja del club sin modificarla; fecha de prueba = columna A.

    Admite tanto la estructura real 'Marca temporal / Nombre' como la
    alternativa antigua 'Fecha / Jugador'. Las fechas se normalizan a día
    para evitar que una nueva medición a distintas horas duplique la prueba.
    """
    out = df.copy()
    out.columns = [str(c).strip() for c in out.columns]

    time_col = find_col(out, "marca temporal") or find_col(out, "fecha")
    name_col = find_col(out, "nombre") or find_col(out, "jugador")
    height_col = find_col(out, "altura_cm") or find_col(out, "altura cm")
    obs_col = find_col(out, "observaciones")
    missing = [label for label, col in [
        ("Marca temporal", time_col), ("Nombre", name_col),
        ("Altura_cm", height_col),
    ] if col is None]
    if missing:
        raise ValueError(
            "La pestaña Import_CMJ no tiene las columnas esperadas: "
            + ", ".join(missing)
            + ". Debe contener: Marca temporal | Nombre | Altura_cm | Observaciones / Molestias."
        )
    if out.empty:
        return pd.DataFrame(columns=CMJ_COLS)

    raw = out[time_col].fillna("").astype(str).str.strip()
    date_iso_seconds = pd.to_datetime(raw, format="%Y-%m-%d %H:%M:%S", errors="coerce")
    date_iso_only = pd.to_datetime(raw, format="%Y-%m-%d", errors="coerce")
    date_other = pd.to_datetime(raw, format="mixed", dayfirst=True, errors="coerce")
    out["Fecha"] = date_iso_seconds.fillna(date_iso_only).fillna(date_other)
    out["Jugador"] = out[name_col].fillna("").astype(str).str.strip().map(canonical_player)
    out["Altura_cm"] = pd.to_numeric(
        out[height_col].fillna("").astype(str).str.replace(",", ".", regex=False),
        errors="coerce",
    )
    out["Observaciones"] = (
        out[obs_col].fillna("").astype(str).str.strip() if obs_col else ""
    )
    out = out.dropna(subset=["Fecha", "Altura_cm"])
    out = out[out["Jugador"].ne("") & out["Altura_cm"].between(1, 100)].copy()
    # La hoja original es la fuente de verdad: si existen varias filas para
    # un futbolista en un día, solo se representa la última en el dashboard.
    out["_dia"] = out["Fecha"].dt.normalize()
    out["_jugador"] = out["Jugador"].map(player_key)
    out = out.drop_duplicates(subset=["_dia", "_jugador"], keep="last")
    return out.sort_values("Fecha")[CMJ_COLS].reset_index(drop=True)


def get_cmj_records() -> tuple[pd.DataFrame, bool, str | None]:
    """Nunca se pasa a guardado local si falla Google Sheets."""
    url = CSV_CMJ_URL.strip()
    empty = pd.DataFrame(columns=CMJ_COLS)
    if not url:
        return empty, False, (
            "No se ha configurado CSV_CMJ_URL en el código. "
            "No se guardará nada hasta que la conexión esté configurada."
        )
    try:
        data = normalize_cmj(load_data(url))
        return data, True, None
    except Exception as exc:
        return empty, False, (
            "No se puede leer Import_CMJ desde Google Sheets: "
            f"{exc}. El formulario queda bloqueado para evitar registros "
            "no comprobables o duplicados."
        )


def cmj_chart(measurements: pd.DataFrame, player: str):
    sel = measurements[measurements["Jugador"].map(player_key) == player_key(player)].copy()
    sel = sel.sort_values("Fecha")
    if sel.empty:
        st.info("Aún no hay mediciones CMJ registradas para este jugador.")
        return
    a, b, c = st.columns(3)
    a.metric("Último CMJ", f"{sel.iloc[-1]['Altura_cm']:.1f} cm")
    b.metric("Mediciones", len(sel))
    if len(sel) >= 2:
        delta = float(sel.iloc[-1]["Altura_cm"] - sel.iloc[-2]["Altura_cm"])
        c.metric("Cambio frente a la anterior", f"{delta:+.1f} cm")
    else:
        c.metric("Cambio frente a la anterior", "Sin comparación")
    fig = go.Figure()
    fig.add_trace(go.Scatter(
        x=sel["Fecha"], y=sel["Altura_cm"], mode="lines+markers",
        name="Altura de salto", line=dict(color=RED, width=3),
        marker=dict(size=9, color=RED, line=dict(color="white", width=2)),
        hovertemplate="%{x|%d/%m/%Y}<br>%{y:.1f} cm<extra></extra>",
    ))
    fig.update_layout(title="Evolución del salto CMJ", yaxis_title="Altura (cm)",
                      xaxis_title="Fecha de medición")
    st.plotly_chart(chart_style(fig, 310), use_container_width=True)
    show = sel.copy()
    show["Fecha"] = show["Fecha"].dt.strftime("%d/%m/%Y")
    show = show.rename(columns={"Altura_cm": "Altura (cm)"})
    st.dataframe(show[["Fecha", "Altura (cm)", "Observaciones"]].iloc[::-1],
                 hide_index=True, use_container_width=True)
    st.caption("Comparar mediciones hechas con un protocolo similar. El preparador físico interpreta las variaciones; el sistema no establece diagnósticos.")


def cmj_staff_entry(measurements: pd.DataFrame, player: str, remote: bool):
    st.markdown("#### Registro de salto CMJ · solo cuerpo técnico")
    if not remote:
        st.info("El registro de CMJ estará disponible cuando la conexión con Import_CMJ funcione correctamente.")
        return
    st.caption("Selecciona el día de la prueba y anota la altura del salto. Se guardará en Google Sheets sin descargar archivos.")
    # Evita que el responsable necesite esperar a que expire la caché.
    if st.button("Actualizar mediciones CMJ", key="cmj_update_remote", use_container_width=False):
        load_data.clear()
        st.rerun()

    with st.form("cmj_entry", clear_on_submit=True):
        a, b = st.columns(2)
        with a:
            measure_date = st.date_input("Fecha de medición CMJ", value=date.today(),
                                         key="cmj_measure_date")
        with b:
            height = st.number_input("Altura CMJ (cm)", min_value=1.0,
                                     max_value=100.0, value=35.0, step=0.1, format="%.1f")
        notes = st.text_input("Observaciones del preparador físico (opcional)",
                              placeholder="Condiciones del test, incidencias…")
        save = st.form_submit_button("Guardar medición en Google Sheets", type="primary")

    if save:
        day = pd.Timestamp(measure_date).normalize()
        exists = (not measurements.empty and
                  ((measurements["Jugador"].map(player_key) == player_key(player)) &
                   (measurements["Fecha"].dt.normalize() == day)).any())
        submission_key = (player_key(player), measure_date.isoformat())
        already_submitted = submission_key in st.session_state.get("cmj_submitted_keys", set())
        if exists or already_submitted:
            st.warning("Ya figura una medición de este jugador para ese día (o se ha enviado en esta sesión). No se ha creado otro registro. Para corregirla, edita la fila original de Import_CMJ.")
            return

        # La columna A del Sheet es 'Marca temporal'. Para pruebas realizadas
        # HOY enviamos la hora real del registro; para pruebas anteriores, solo
        # la fecha indicada (sin inventar una hora histórica).
        now = datetime.now()
        stamp = now.strftime("%Y-%m-%d %H:%M:%S") if measure_date == now.date() else measure_date.isoformat()
        payload = [stamp, player, round(float(height), 1), notes.strip()]
        ok, message = submit_to_sheet("Import_CMJ", payload)
        if ok:
            sent = st.session_state.get("cmj_submitted_keys", set())
            sent.add(submission_key)
            st.session_state["cmj_submitted_keys"] = sent
            load_data.clear()
            st.success("Medición enviada a Import_CMJ. Los gráficos se actualizarán cuando Google Sheets publique el dato; si no aparece de inmediato, pulsa ‘Actualizar mediciones CMJ’.")
        else:
            st.error(message)
            st.warning("Comprueba Import_CMJ antes de volver a pulsar Guardar; el servidor podría haber escrito la fila aunque no haya confirmado la respuesta.")


def microcycle_table(sessions, match_day):
    base = ["Fecha", "Día relativo", "Tipo", "Etiqueta", "Rival", "Notas", "Esperados"]
    if sessions.empty: return pd.DataFrame(columns=base)
    out = sessions.copy()
    out["Fecha_dt"] = pd.to_datetime(out["Fecha"], format="%Y-%m-%d", errors="coerce")
    out = out.dropna(subset=["Fecha_dt"])
    delta = (out["Fecha_dt"].dt.normalize() - pd.Timestamp(match_day).normalize()).dt.days
    out["Día relativo"] = delta.map(lambda n: "MD" if n==0 else f"MD{n:+d}")
    out = out[delta.between(-7,0)].sort_values("Fecha_dt")
    return out[base]


def participation_panel(df, players, sessions, kind):
    st.markdown('<div class="section-kicker">Seguimiento operativo</div>', unsafe_allow_html=True)
    st.subheader(f"Control de participación · registros {kind}")
    st.caption("Se comprueba quién ha contestado; no se presupone asistencia física. La lista de esperados se guarda con la sesión.")
    if sessions.empty:
        st.info("No hay sesiones en la planificación. Créala en «Microciclos» y guárdala en Google Sheets.")
        return
    options = sessions.sort_values("Fecha", ascending=False)["ID_Sesion"].tolist()
    labels = {row["ID_Sesion"]: session_label(row) for _, row in sessions.iterrows()}
    selected_id = st.selectbox("Sesión planificada", options, format_func=lambda sid: labels[sid], key=f"participation_{kind}")
    selected = sessions[sessions["ID_Sesion"] == selected_id].iloc[0]
    expected = session_expected(selected, players)
    if not str(selected.get("Esperados", "")).strip():
        st.caption("Esta sesión no tiene esperados definidos: se utiliza toda la plantilla activa. Edítala en Microciclos para fijarlos.")
    if (sessions["Fecha"] == selected["Fecha"]).sum() > 1:
        st.caption("Hay varias sesiones el mismo día: los registros históricos sin ID no pueden atribuirse a una sesión concreta.")
    matched = session_records(df, sessions, selected)
    matched = matched[matched["Jugador"].map(is_active_player)] if not matched.empty else matched
    keys = {normalized_name(x) for x in matched.get("Jugador", pd.Series(dtype=str))}
    done = [p for p in expected if normalized_name(p) in keys]
    pending = [p for p in expected if normalized_name(p) not in keys]
    a,b,c = st.columns(3)
    a.metric("Esperados",len(expected)); b.metric(f"{kind} recibidos",len(done)); c.metric("Pendientes",len(pending))
    if expected:
        st.progress(len(done)/len(expected), text=f"Cumplimiento de registro: {len(done)}/{len(expected)}")
    left,right=st.columns(2)
    with left:
        st.markdown("**Registrados**")
        st.dataframe(pd.DataFrame({"Jugador":done}), hide_index=True,use_container_width=True)
    with right:
        st.markdown("**Pendientes de registrar**")
        st.dataframe(pd.DataFrame({"Jugador":pending}), hide_index=True,use_container_width=True)
        st.download_button("Descargar pendientes CSV", pd.DataFrame({"Jugador":pending}).to_csv(index=False).encode("utf-8-sig"),
                           file_name=f"{kind.lower()}_pendientes_{selected['Fecha']}_{selected_id[:8]}.csv", mime="text/csv")
    if not matched.empty:
        st.markdown(f"**Respuestas {kind} correspondientes a la sesión**")
        fields = (["Fecha", "Jugador", "RPE", "Minutos", "Carga", "Tipo", "Observaciones", "Vinculación"]
                  if kind == "RPE" else ["Fecha", "Jugador", "TQR", "Sueño", "DOMS", "Estrés", "Zona", "Vinculación"])
        st.dataframe(matched[[c for c in fields if c in matched]].sort_values("Fecha", ascending=False),
                     hide_index=True,use_container_width=True)


def microcycles_panel(sessions, players, rpe, tqr, remote_ok, remote_error):
    st.markdown('<div class="section-kicker">Planificación deportiva</div>', unsafe_allow_html=True)
    st.subheader("Calendario de microciclos")
    st.caption("Sesiones compartidas y guardadas en Google Sheets. Ya no es necesario descargar sesiones.csv ni actualizar GitHub.")
    if not remote_ok:
        st.error(remote_error or "No se puede conectar con Planificacion_Sesiones.")
        st.info("Hasta configurar la nueva pestaña no es posible guardar sesiones; no se harán guardados solo en memoria.")
        return
    if st.button("Actualizar planificación", key="refresh_sessions"):
        load_data.clear(); st.rerun()
    with st.form("new_session",clear_on_submit=True):
        a,b,c = st.columns([1,2,1])
        with a: session_date=st.date_input("Fecha",value=date.today(),key="new_session_date")
        with b: kind=st.selectbox("Tipo",SESSION_TYPES)
        with c: label=st.text_input("Etiqueta",placeholder="MD-2, técnica…")
        rival=st.text_input("Rival (si corresponde)")
        notes=st.text_input("Notas")
        expected=st.multiselect("Jugadores esperados", players, default=players,
                                help="La convocatoria es editable en cada sesión y se conserva en Google Sheets.")
        add=st.form_submit_button("Guardar sesión en Google Sheets",type="primary")
    if add:
        pending_id = st.session_state.setdefault("pending_new_session_id",uuid4().hex[:12])
        row={"ID_Sesion":pending_id, "Fecha":session_date.isoformat(), "Tipo":kind,
             "Etiqueta":label.strip(), "Rival":rival.strip(),"Notas":notes.strip(),
             "Esperados":" | ".join(expected),"Estado":"Activa",
             "Actualizado_en":datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
        ok,msg=append_planned_session(row)
        if ok:
            st.session_state.pop("pending_new_session_id",None)
            load_data.clear()
            st.success("Sesión guardada en Google Sheets. Puede tardar unos instantes en verse en el calendario publicado.")
        else:
            st.error(msg)
            st.warning(f"Antes de repetir, comprueba el ID {pending_id} en Planificacion_Sesiones; la fila podría existir pese al error.")
    if not sessions.empty:
        st.markdown("#### Consultar o modificar una sesión")
        options=sessions.sort_values("Fecha",ascending=False)["ID_Sesion"].tolist()
        labels={row["ID_Sesion"]:session_label(row) for _,row in sessions.iterrows()}
        chosen_id=st.selectbox("Selecciona la sesión", options,format_func=lambda x:labels[x],key="edit_session_id")
        selected=sessions[sessions["ID_Sesion"]==chosen_id].iloc[0]
        st.caption(f"Identificador de sesión: {chosen_id}")
        with st.form(f"session_update_{chosen_id}"):
            a,b,c=st.columns([1,2,1])
            with a: edate=st.date_input("Fecha planificada", value=pd.Timestamp(selected["Fecha"]).date())
            with b: etype=st.selectbox("Tipo de sesión",SESSION_TYPES,index=SESSION_TYPES.index(selected["Tipo"]) if selected["Tipo"] in SESSION_TYPES else 0)
            with c: etag=st.text_input("Etiqueta de sesión",value=selected["Etiqueta"])
            erival=st.text_input("Rival",value=selected["Rival"])
            enotes=st.text_input("Notas del entrenamiento",value=selected["Notas"])
            eexpected=st.multiselect("Jugadores esperados en esta sesión",players,
                                     default=session_expected(selected,players))
            update=st.form_submit_button("Guardar cambios de sesión")
        if update:
            row={"ID_Sesion":chosen_id,"Fecha":edate.isoformat(),"Tipo":etype,
                 "Etiqueta":etag.strip(),"Rival":erival.strip(),"Notas":enotes.strip(),
                 "Esperados":" | ".join(eexpected),"Estado":"Activa",
                 "Actualizado_en":datetime.now().strftime("%Y-%m-%d %H:%M:%S")}
            same = all(row[c]==str(selected[c]) for c in SESSION_COLS if c!="Actualizado_en")
            guard = (chosen_id,tuple(row[c] for c in SESSION_COLS if c != "Actualizado_en"))
            if same or st.session_state.get("last_session_saved") == guard:
                st.info("No hay cambios nuevos para guardar.")
            else:
                ok,msg=append_planned_session(row)
                if ok:
                    st.session_state["last_session_saved"]=guard
                    load_data.clear()
                    st.success("Cambios guardados. Se verán cuando se actualice la publicación CSV.")
                else:
                    st.error(msg)
                    st.warning("Comprueba la hoja antes de reintentar, para evitar filas repetidas.")
        with st.expander("Archivar sesión (sin borrar su histórico)"):
            st.caption("La sesión dejará de mostrarse como activa, pero quedará en el historial de Google Sheets.")
            if st.button("Confirmar archivo de sesión",key="archive_session"):
                row={c:str(selected.get(c,"")) for c in SESSION_COLS}
                row.update({"Estado":"Archivada","Actualizado_en":datetime.now().strftime("%Y-%m-%d %H:%M:%S")})
                ok,msg=append_planned_session(row)
                if ok:
                    load_data.clear(); st.success("Sesión archivada en Google Sheets.")
                else:
                    st.error(msg);st.warning("Comprueba Google Sheets antes de repetir.")
        st.markdown("#### Respuestas vinculadas a la sesión")
        linked_rpe=session_records(rpe,sessions,selected)
        linked_tqr=session_records(tqr,sessions,selected)
        a,b=st.columns(2)
        a.metric("Respuestas RPE",len(linked_rpe))
        b.metric("Respuestas TQR",len(linked_tqr))
        tabs=st.tabs(["RPE y observaciones", "TQR y bienestar"])
        with tabs[0]:
            if linked_rpe.empty: st.info("No hay RPE vinculados a esta sesión.")
            else:
                st.dataframe(linked_rpe[[c for c in ["Fecha","Jugador","RPE","Minutos","Carga","Observaciones","Vinculación"] if c in linked_rpe]],
                             hide_index=True,use_container_width=True)
        with tabs[1]:
            if linked_tqr.empty: st.info("No hay TQR vinculados a esta sesión.")
            else:
                st.dataframe(linked_tqr[[c for c in ["Fecha","Jugador","TQR","DOMS","Sueño","Estrés","Zona","Vinculación"] if c in linked_tqr]],
                             hide_index=True,use_container_width=True)
    st.divider()
    match_day=st.date_input("Fecha de partido (MD)",value=date.today(),key="md_day")
    micro=microcycle_table(sessions,match_day)
    if micro.empty:
        st.info("Sin sesiones planificadas entre MD-7 y MD para la fecha seleccionada.")
    else:
        st.dataframe(micro,hide_index=True,use_container_width=True)
        counts=micro.groupby("Día relativo").size().reset_index(name="Sesiones")
        fig=px.bar(counts,x="Día relativo",y="Sesiones",color_discrete_sequence=[RED],text="Sesiones")
        fig.update_layout(title="Distribución del microciclo")
        st.plotly_chart(chart_style(fig,310),use_container_width=True)

def analytics_panel(rpe, tqr, players):
    st.markdown('<div class="section-kicker">Ciencia del deporte</div>',unsafe_allow_html=True)
    st.subheader("Análisis de carga semanal")
    st.caption("Los cálculos utilizan las cargas registradas. Un día sin registro se representa como 0 UA, pero puede ser un dato pendiente.")
    end_date=st.date_input("Fecha final de la semana",value=date.today(),key="analysis_date")
    if not players:
        st.info("No hay futbolistas en plantilla.")
        return
    player=st.selectbox("Futbolista",players,key="analysis_player")
    daily,total,monotony,strain=weekly_metrics(rpe,player,end_date)
    acute, chronic, ratio, status = acwr_metrics(rpe, player, end_date)
    cols=st.columns(4)
    cols[0].metric("Carga 7 días",f"{total:,.0f} UA")
    cols[1].metric("Media diaria",f"{daily.mean():,.0f} UA")
    cols[2].metric("Monotonía",f"{monotony:.2f}" if monotony is not None else "N/D")
    cols[3].metric("Strain",f"{strain:,.0f}" if strain is not None else "N/D")
    fig=plot_daily(pd.DataFrame({"Día":daily.index,"Carga":daily.values}),"Distribución diaria · últimos 7 días")
    st.plotly_chart(fig,use_container_width=True)
    st.markdown("#### Ratio agudo/crónico (ACWR)")
    acols = st.columns(3)
    acols[0].metric("Carga aguda · 7 días", f"{acute:,.0f} UA")
    acols[1].metric("Carga crónica · 28 días / 4", f"{chronic:,.0f} UA")
    acols[2].metric("Ratio ACWR", f"{ratio:.2f}" if ratio is not None else "N/D")
    show_acwr_status(status)
    st.caption("Criterio del Excel del PF: ACWR = carga de 7 días / (carga de 28 días ÷ 4). "
               "Modelo de ventanas acopladas. Cortes descriptivos: <0,80 baja; 0,80–1,30 punto dulce; "
               "1,31–1,50 precaución; >1,50 pico. Si el ratio es 0 o no se puede calcular, "
               "se muestra 'Sin histórico', como en el Excel; no implica necesariamente ausencia de datos previos. "
               "Requiere registros completos y no es diagnóstico ni predicción de lesiones.")
    st.caption("Monotonía = media diaria / desviación estándar poblacional. Strain = carga de 7 días × monotonía. "
               "No se calcula monotonía si la desviación es cero; no se utilizan umbrales de riesgo clínico.")
    with st.expander("Comparativa de plantilla · misma semana"):
        rows=[]
        for name in players:
            d,t,m,stn=weekly_metrics(rpe,name,end_date)
            a7, c28, acwr, level = acwr_metrics(rpe, name, end_date)
            rows.append({"Jugador":name,"Carga 7d":round(t),"Media diaria":round(d.mean()),
                         "Monotonía":round(m,2) if m is not None else None,
                         "Strain":round(stn) if stn is not None else None,
                         "Crónica 28d (UA/sem)":round(c28),
                         "ACWR":acwr,"Interpretación ACWR":level})
        comp=pd.DataFrame(rows).sort_values("Carga 7d",ascending=False)
        def style_acwr(value):
            bg, fg = acwr_label_color(str(value))
            return f"background-color: {bg}; color: {fg}; font-weight: 700;"
        styled = comp.style.apply(
            lambda col: col.map(style_acwr), subset=["Interpretación ACWR"]
        )
        st.dataframe(styled, use_container_width=True, hide_index=True)
        fig=px.bar(comp.head(15).sort_values("Carga 7d"),x="Carga 7d",y="Jugador",orientation="h",
                   color_discrete_sequence=[RED],text="Carga 7d")
        fig.update_layout(title="Carga semanal · 15 primeras cargas registradas")
        st.plotly_chart(chart_style(fig,480),use_container_width=True)




# ============================================================================
# DIRECCIÓN DEPORTIVA (solo lectura). El staff mantiene TODOS sus módulos.
# ============================================================================
def build_director_summary(tqr: pd.DataFrame, rpe: pd.DataFrame,
                           sessions: pd.DataFrame, cmj: pd.DataFrame,
                           players: list[str], end_date: date, days: int,
                           sessions_available: bool, cmj_available: bool) -> dict:
    """Construye un resumen agregado; nunca expone registros individuales.

    El porcentaje de respuesta utiliza la convocatoria planificada, NO la
    asistencia real. Los RPE/TQR sin ID se vinculan por fecha únicamente cuando
    hay una sola sesión planificada en ese día, como en la V6.1.
    """
    start = end_date - timedelta(days=days - 1)
    beginning = pd.Timestamp(start)
    ending = pd.Timestamp(end_date) + pd.Timedelta(days=1)
    active = {normalized_name(p) for p in players}

    def in_window(df: pd.DataFrame, begin, finish) -> pd.DataFrame:
        if df.empty or "Fecha" not in df:
            return df.copy()
        return df[(df["Fecha"] >= begin) & (df["Fecha"] < finish)].copy()

    tqr = tqr[tqr["Jugador"].map(normalized_name).isin(active)].copy() if not tqr.empty else tqr.copy()
    rpe = valid_rpe(rpe)
    rpe = rpe[rpe["Jugador"].map(normalized_name).isin(active)].copy() if not rpe.empty else rpe.copy()
    tqr_current = in_window(tqr, beginning, ending)
    rpe_current = in_window(rpe, beginning, ending)
    rpe_previous = in_window(rpe, beginning - pd.Timedelta(days=days), beginning)
    total_load = float(rpe_current["Carga"].sum()) if not rpe_current.empty else 0.0
    old_load = float(rpe_previous["Carga"].sum()) if not rpe_previous.empty else 0.0
    change_pct = (100.0 * (total_load - old_load) / old_load) if old_load > 0 else None
    tqr_avg = (float(pd.to_numeric(tqr_current["TQR"], errors="coerce").mean())
               if not tqr_current.empty else float("nan"))
    latest_tqr = (tqr_current.sort_values("Fecha").drop_duplicates("Jugador", keep="last")
                  if not tqr_current.empty else tqr_current.copy())
    doms_alerts = (int((pd.to_numeric(latest_tqr["DOMS"], errors="coerce") >= 3).sum())
                   if not latest_tqr.empty else None)

    daily_dates = pd.date_range(start, end_date, freq="D")
    if rpe_current.empty:
        daily_values = pd.Series(0.0, index=daily_dates)
    else:
        per_day = rpe_current.groupby(rpe_current["Fecha"].dt.normalize())["Carga"].sum()
        daily_values = per_day.reindex(daily_dates, fill_value=0.0).astype(float)
    daily = pd.DataFrame({"Día": daily_dates, "Carga": daily_values.values})

    planned = (sessions[(sessions["Fecha"] >= start.isoformat()) &
                        (sessions["Fecha"] <= end_date.isoformat())].sort_values("Fecha")
               if sessions_available and not sessions.empty else sessions.iloc[0:0].copy())
    expected_rpe = sent_rpe = expected_tqr = sent_tqr = 0
    events = []
    for _, session in planned.iterrows():
        expected = session_expected(session, players)
        wanted = {normalized_name(name) for name in expected}
        rpe_matches = session_records(rpe, sessions, session)
        tqr_matches = session_records(tqr, sessions, session)
        rpe_names = ({normalized_name(name) for name in rpe_matches["Jugador"]} & wanted
                     if not rpe_matches.empty else set())
        tqr_names = ({normalized_name(name) for name in tqr_matches["Jugador"]} & wanted
                     if not tqr_matches.empty else set())
        expected_rpe += len(expected)
        expected_tqr += len(expected)
        sent_rpe += len(rpe_names)
        sent_tqr += len(tqr_names)
        events.append({
            "Fecha": session["Fecha"],
            "Sesión": str(session["Etiqueta"] or session["Tipo"] or "Entrenamiento"),
            "Tipo": str(session["Tipo"]),
            "Esperados": len(expected),
            "RPE": f"{len(rpe_names)}/{len(expected)}",
            "TQR": f"{len(tqr_names)}/{len(expected)}",
        })
    cmj_current = in_window(cmj, beginning, ending) if cmj_available else cmj.iloc[0:0].copy()
    if not cmj_current.empty:
        cmj_current = cmj_current[cmj_current["Jugador"].map(normalized_name).isin(active)].copy()

    return {
        "start": start, "end": end_date, "days": days,
        "players_total": len(players), "rpe_count": len(rpe_current),
        "rpe_players": int(rpe_current["Jugador"].map(normalized_name).nunique()) if not rpe_current.empty else 0,
        "tqr_count": len(tqr_current),
        "tqr_players": int(tqr_current["Jugador"].map(normalized_name).nunique()) if not tqr_current.empty else 0,
        "load": total_load, "load_previous": old_load, "load_change_pct": change_pct,
        "mean_tqr": tqr_avg, "doms_alerts": doms_alerts,
        "sessions_available": sessions_available,
        "sessions_count": len(planned), "events": events,
        "rpe_expected": expected_rpe, "rpe_sent": sent_rpe,
        "tqr_expected": expected_tqr, "tqr_sent": sent_tqr,
        "rpe_coverage": (sent_rpe / expected_rpe * 100.0) if expected_rpe else None,
        "tqr_coverage": (sent_tqr / expected_tqr * 100.0) if expected_tqr else None,
        "cmj_available": cmj_available,
        "cmj_count": len(cmj_current),
        "cmj_players": (int(cmj_current["Jugador"].map(normalized_name).nunique())
                        if not cmj_current.empty else 0),
        "daily": daily,
    }


def create_director_pdf(summary: dict) -> bytes:
    """PDF de seguimiento agregado, exclusivo para dirección deportiva.

    No incluye nombres de futbolistas, comentarios de salud ni exportaciones
    individuales. Se genera en memoria; no se guarda en el servidor.
    """
    from io import BytesIO
    from xml.sax.saxutils import escape
    from reportlab.lib import colors
    from reportlab.lib.enums import TA_CENTER, TA_LEFT, TA_RIGHT
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.lib.units import mm
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Spacer, Table, TableStyle, KeepTogether, Flowable

    buf = BytesIO()
    red = colors.HexColor("#a71930")
    ink = colors.HexColor("#352127")
    muted = colors.HexColor("#786d72")
    pale = colors.HexColor("#f9f0f2")
    line = colors.HexColor("#eadde0")
    styles = getSampleStyleSheet()
    styles.add(ParagraphStyle(name="DirectorTitle", fontName="Helvetica-Bold", fontSize=20,
                              leading=25, textColor=ink, spaceAfter=8))
    styles.add(ParagraphStyle(name="DirectorSub", fontName="Helvetica", fontSize=10,
                              leading=15, textColor=muted, spaceAfter=10))
    styles.add(ParagraphStyle(name="DirectorHead", fontName="Helvetica-Bold", fontSize=11,
                              leading=15, textColor=red, spaceBefore=13, spaceAfter=7, keepWithNext=1))
    styles.add(ParagraphStyle(name="DirectorBody", fontName="Helvetica", fontSize=9.0,
                              leading=13, textColor=ink, spaceAfter=7))
    styles.add(ParagraphStyle(name="DirectorCell", fontName="Helvetica", fontSize=8.2,
                              leading=11, textColor=ink))
    styles.add(ParagraphStyle(name="DirectorCellHead", fontName="Helvetica-Bold", fontSize=8,
                              leading=10, textColor=colors.white))
    styles.add(ParagraphStyle(name="DirectorValue", fontName="Helvetica-Bold", fontSize=14,
                              leading=18, textColor=ink, alignment=TA_CENTER))
    styles.add(ParagraphStyle(name="DirectorLabel", fontName="Helvetica", fontSize=8,
                              leading=12, textColor=muted, alignment=TA_CENTER))
    doc = SimpleDocTemplate(buf, pagesize=A4, topMargin=24*mm,
                            bottomMargin=19*mm, leftMargin=19*mm, rightMargin=19*mm,
                            title=f"Resumen de dirección deportiva - {CLUB}",
                            author="UCD La Cañada Atlético")
    width = A4[0] - 38*mm
    def p(value, style="DirectorCell"):
        return Paragraph(escape(str(value)), styles[style])
    def fmt_pct(val):
        return f"{val:.0f}%" if val is not None else "N/D"
    def fmt_delta(val):
        return f"{val:+.1f}%" if val is not None else "N/D"
    def fmt_tqr(val):
        return f"{val:.1f}/9" if pd.notna(val) else "N/D"
    def footer(canvas, document):
        canvas.saveState()
        canvas.setFillColor(red)
        canvas.rect(0, A4[1] - 8*mm, A4[0], 8*mm, stroke=0, fill=1)
        canvas.setStrokeColor(line)
        canvas.line(19*mm, 16*mm, A4[0] - 19*mm, 16*mm)
        canvas.setFont("Helvetica", 8)
        canvas.setFillColor(muted)
        canvas.drawString(19*mm, 11*mm, "Dirección deportiva | Resumen agregado de seguimiento")
        canvas.drawRightString(A4[0]-19*mm, 11*mm, f"Página {document.page}")
        canvas.restoreState()

    story = [
        p(CLUB.upper(), "DirectorHead"),
        Paragraph("Resumen de dirección deportiva", styles["DirectorTitle"]),
        Paragraph(f"Período: {summary['start']:%d/%m/%Y} a {summary['end']:%d/%m/%Y}"
                  f"  |  {summary['days']} días  |  Fecha de generación: {date.today():%d/%m/%Y}",
                  styles["DirectorSub"]),
        Paragraph(escape(summary.get("scope_label", "Plantilla general")),styles["DirectorSub"]),
    ]

    def stat_card(value, label):
        return [p(value,"DirectorValue"),p(label,"DirectorLabel")]
    cards = Table([[
        stat_card(summary["players_total"], "Plantilla activa"),
        stat_card(summary["sessions_count"] if summary["sessions_available"] else "N/D", "Sesiones planificadas"),
        stat_card(f"{summary['load']:,.0f}", "Carga RPE registrada (UA)"),
        stat_card(summary["rpe_players"], "Jugadores con RPE"),
    ]], colWidths=[width/4]*4)
    cards.setStyle(TableStyle([
        ("BACKGROUND", (0,0), (-1,-1), pale),
        ("BOX", (0,0),(-1,-1), 0.5, line),
        ("INNERGRID", (0,0),(-1,-1), 0.5,line),
        ("TOPPADDING",(0,0),(-1,-1),10),
        ("BOTTOMPADDING",(0,0),(-1,-1),9),
        ("VALIGN",(0,0),(-1,-1),"TOP"),
    ]))
    story.extend([cards,Spacer(1,6*mm),p("Actividad del período", "DirectorHead")])

    overview = [
        ("RPE registrados", str(summary["rpe_count"])),
        ("TQR registrados", str(summary["tqr_count"])),
        ("Futbolistas con TQR", str(summary["tqr_players"])),
        ("TQR medio registrado", fmt_tqr(summary["mean_tqr"])),
        ("Avisos DOMS (>= 3)", str(summary["doms_alerts"]) if summary["doms_alerts"] is not None else "N/D"),
        ("Variación de carga vs. período anterior", fmt_delta(summary["load_change_pct"])),
        ("CMJ registrados", str(summary["cmj_count"]) if summary["cmj_available"] else "N/D"),
        ("Futbolistas con CMJ", str(summary["cmj_players"]) if summary["cmj_available"] else "N/D"),
    ]
    def kv_table(pairs):
        rows = [[p(k),p(v)] for k,v in pairs]
        tbl = Table(rows, colWidths=[width*0.68,width*0.32],hAlign="LEFT")
        tbl.setStyle(TableStyle([
            ("ROWBACKGROUNDS",(0,0),(-1,-1),[colors.white,pale]),
            ("LINEBELOW",(0,0),(-1,-1),0.3,line),
            ("TOPPADDING",(0,0),(-1,-1),6), ("BOTTOMPADDING",(0,0),(-1,-1),6),
            ("LEFTPADDING",(0,0),(-1,-1),9),
        ]))
        return tbl
    story.append(kv_table(overview))
    story.append(p("Participación en sesiones planificadas", "DirectorHead"))
    if summary["sessions_count"] > 0:
        story.append(kv_table([
            ("RPE recibidos / esperados", f"{summary['rpe_sent']}/{summary['rpe_expected']}   ({fmt_pct(summary['rpe_coverage'])})"),
            ("TQR recibidos / esperados", f"{summary['tqr_sent']}/{summary['tqr_expected']}   ({fmt_pct(summary['tqr_coverage'])})"),
        ]))
    else:
        story.append(p("Sin sesiones planificadas disponibles en el período: no se calcula el porcentaje de respuesta.","DirectorBody"))

    class LoadChart(Flowable):
        def __init__(self, daily, chart_width):
            Flowable.__init__(self)
            self.values = daily["Carga"].tolist()
            self.labels = daily["Día"].tolist()
            self.width = chart_width
            self.height = 65*mm
        def draw(self):
            canv = self.canv
            w,h=self.width,self.height
            l=28; r=12; bottom=26; top=10
            plot_w=w-l-r; plot_h=h-bottom-top
            vmax = max(1.0, max(self.values, default=0.0))
            canv.setStrokeColor(line)
            canv.line(l,bottom,l,bottom+plot_h)
            canv.line(l,bottom,l+plot_w,bottom)
            n = max(1,len(self.values))
            gap = max(1.0, 0.18*plot_w/n)
            bar_w = max(1.6,plot_w/n-gap)
            for i,(label,v) in enumerate(zip(self.labels,self.values)):
                bar_h = max(0, (v/vmax)*plot_h)
                x=l+i*plot_w/n+gap/2
                canv.setFillColor(red)
                canv.rect(x,bottom,bar_w,bar_h,stroke=0,fill=1)
                if n<=10 or i % max(1,(n+6)//7)==0:
                    canv.setFillColor(muted)
                    canv.setFont("Helvetica",6.4)
                    canv.drawCentredString(x+bar_w/2,bottom-12,label.strftime("%d/%m"))
            canv.setFillColor(muted)
            canv.setFont("Helvetica",8)
            canv.drawString(0,bottom+plot_h-2, f"{vmax:,.0f}")
            canv.drawString(0,bottom+1,"0")
    story.extend([p("Distribución diaria de carga RPE registrada (UA)","DirectorHead"),
                  LoadChart(summary["daily"],width)])

    story.append(p("Planificación del período", "DirectorHead"))
    if summary["events"]:
        headings = ["Fecha","Sesión","Tipo","Esperados","RPE","TQR"]
        rows = [[p(h,"DirectorCellHead") for h in headings]]
        for entry in summary["events"][:20]:
            rows.append([p(pd.Timestamp(entry["Fecha"]).strftime("%d/%m")),
                         p(entry["Sesión"][:42]),p(entry["Tipo"][:35]),
                         p(entry["Esperados"]),p(entry["RPE"]),p(entry["TQR"])])
        tbl = Table(rows, colWidths=[width*x for x in [.12,.22,.28,.14,.12,.12]],repeatRows=1, hAlign="LEFT")
        tbl.setStyle(TableStyle([
            ("BACKGROUND",(0,0),(-1,0),red),
            ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,pale]),
            ("VALIGN",(0,0),(-1,-1),"MIDDLE"),
            ("BOX",(0,0),(-1,-1),.4,line),
            ("INNERGRID",(0,0),(-1,-1),.25,line),
            ("TOPPADDING",(0,0),(-1,-1),6), ("BOTTOMPADDING",(0,0),(-1,-1),6),
        ]))
        story.append(tbl)
        if len(summary["events"])>20:
            story.append(p("Tabla limitada a las primeras 20 sesiones del período.", "DirectorBody"))
    else:
        story.append(p("No constan sesiones planificadas para el período o la hoja no está disponible.","DirectorBody"))
    story.extend([
        Spacer(1,5*mm),
        p("Notas de interpretación", "DirectorHead"),
        p("Los valores reflejan respuestas y cargas REGISTRADAS, no asistencia confirmada ni descanso en días sin respuesta. "
          "El denominador de participación procede de los futbolistas esperados definidos en la planificación. "
          "Los registros anteriores sin ID de sesión solo se vinculan por fecha si hay una única sesión ese día. "
          "El aviso DOMS identifica respuestas con valor 3 o superior y no equivale a diagnóstico.","DirectorBody"),
        p("Origen: cuestionarios TQR/RPE y planificación del club en Google Sheets. La publicación CSV y la caché "
          "pueden retrasar la actualización de los datos. Documento interno de consulta; sin observaciones "
          "personales ni fichas individuales.","DirectorBody"),
    ])
    doc.build(story,onFirstPage=footer,onLaterPages=footer)
    return buf.getvalue()



# ========================= MÓDULO MULTIEQUIPO V8 =========================
"""Módulo V8 · Gestión multiequipo en Google Sheets privado.

Se integra en la aplicación Streamlit V7 sin sustituir el sistema de TQR/RPE.
Todas las tablas del club se leen/escriben a través de Apps Script V8.
"""

from datetime import date, datetime
from uuid import uuid4
import hashlib
import os
import unicodedata
from typing import Any

import pandas as pd
import requests
import streamlit as st
import plotly.express as px

CLUB_TABLE_SCHEMAS = {
    "Club_Temporadas": ["Temporada_ID", "Nombre", "Fecha_inicio", "Fecha_fin", "Estado", "Actualizado_en", "Request_ID"],
    "Club_Equipos": ["Equipo_ID", "Nombre", "Categoria", "Estado", "Actualizado_en", "Request_ID"],
    "Club_EquipoTemporadas": ["EquipoTemporada_ID", "Temporada_ID", "Equipo_ID", "Categoria", "Estado", "Actualizado_en", "Request_ID"],
    "Club_Jugadores": ["Jugador_ID", "Usuario", "Nombre", "Apellidos", "Fecha_nacimiento", "Posicion", "Estado", "Actualizado_en", "Request_ID", "Telefono", "Direccion", "Lateralidad"],
    "Club_Inscripciones": ["Inscripcion_ID", "Temporada_ID", "Equipo_ID", "Jugador_ID", "Dorsal", "Estado", "Actualizado_en", "Request_ID"],
    "Club_Asignaciones": ["Asignacion_ID", "Usuario_PF", "Temporada_ID", "Equipo_ID", "Estado", "Actualizado_en", "Request_ID"],
    "Club_Partidos": ["Partido_ID", "Temporada_ID", "Equipo_ID", "Fecha", "Rival", "Competicion", "Condicion", "Estado", "Actualizado_en", "Request_ID"],
    "Club_Minutos": ["Registro_ID", "Partido_ID", "Jugador_ID", "Minutos", "Titular", "Notas", "Registrado_por", "Actualizado_en", "Request_ID"],
    "Club_Sesiones": ["ID_Sesion", "Temporada_ID", "Equipo_ID", "Fecha", "Tipo", "Etiqueta", "Rival", "Notas", "Esperados_ID", "Estado", "Actualizado_en", "Request_ID"],
    "Club_Usuarios": ["Usuario_ID", "Usuario", "Rol", "Estado", "Password_Hash", "Actualizado_en", "Request_ID"],
}
CLUB_IDS = {
    "Club_Temporadas": "Temporada_ID", "Club_Equipos": "Equipo_ID", "Club_Jugadores": "Jugador_ID",
    "Club_EquipoTemporadas": "EquipoTemporada_ID", "Club_Inscripciones": "Inscripcion_ID", "Club_Asignaciones": "Asignacion_ID",
    "Club_Partidos": "Partido_ID", "Club_Minutos": "Registro_ID", "Club_Sesiones": "ID_Sesion", "Club_Usuarios": "Usuario_ID",
}


def _club_secret(name: str) -> str:
    try:
        val = st.secrets.get(name, "")
        if val:
            return str(val).strip()
    except Exception:
        pass
    return str(os.getenv(name, "") or "").strip()


def club_ready() -> bool:
    return bool(_club_secret("CLUB_API_URL") and _club_secret("CLUB_API_TOKEN"))


def club_api(action: str, sheet: str = "", values: dict | None = None, rows: list | None = None) -> dict:
    endpoint = _club_secret("CLUB_API_URL")
    token = _club_secret("CLUB_API_TOKEN")
    if not endpoint or not token:
        raise RuntimeError("Faltan CLUB_API_URL o CLUB_API_TOKEN en Streamlit Secrets.")
    payload = {"action": action, "token": token}
    if sheet:
        payload["sheet"] = sheet
    if values is not None:
        payload["values"] = values
    if rows is not None:
        payload["rows"] = rows
    result = requests.post(endpoint, json=payload, timeout=30)
    result.raise_for_status()
    try:
        data = result.json()
    except ValueError as exc:
        raise RuntimeError("La API privada no devolvió JSON; revisa el despliegue de Apps Script.") from exc
    if not isinstance(data, dict) or data.get("status") != "success":
        raise RuntimeError(str(data.get("message", "No se pudo completar la operación.")) if isinstance(data, dict)
                           else "Respuesta no válida de la API privada.")
    return data


@st.cache_data(ttl=60, show_spinner=False)
def club_read_all() -> dict[str, pd.DataFrame]:
    raw = club_api("read").get("sheets", {})
    data = {}
    for sheet, columns in CLUB_TABLE_SCHEMAS.items():
        entries = raw.get(sheet, [])
        if not isinstance(entries, list):
            entries = []
        df = pd.DataFrame(entries)
        for col in columns:
            if col not in df:
                df[col] = ""
        data[sheet] = df[columns].fillna("").astype(str)
    return data


def club_current(tables: dict[str, pd.DataFrame], name: str, active_only: bool = True) -> pd.DataFrame:
    """Último evento por identificador, sin eliminar su historia en Google Sheets."""
    columns = CLUB_TABLE_SCHEMAS[name]
    df = tables.get(name, pd.DataFrame(columns=columns))
    if df.empty:
        return pd.DataFrame(columns=columns)
    key = CLUB_IDS[name]
    out = df[df[key].astype(str).str.strip().ne("")].drop_duplicates(key, keep="last").copy()
    if active_only and name not in {"Club_Temporadas", "Club_Equipos"}:
        out = out[out["Estado"].str.casefold().eq("activa") | out["Estado"].str.casefold().eq("activo")].copy() if "Estado" in out.columns else out
    return out.reset_index(drop=True)


def club_submit(table: str, fields: dict, key: str) -> bool:
    """Request_ID estable tras respuestas ambiguas; el servidor lo hace idempotente."""
    if table not in CLUB_TABLE_SCHEMAS:
        st.error("Tabla no autorizada")
        return False
    request_key = "club_pending_request_" + key
    request_id = st.session_state.setdefault(request_key, uuid4().hex)
    payload = dict(fields)
    payload["Actualizado_en"] = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    payload["Request_ID"] = request_id
    try:
        response = club_api("append", table, values=payload)
        st.session_state.pop(request_key, None)
        club_read_all.clear()
        st.success("Guardado confirmado en Google Sheets" + (" (envío previamente registrado)." if response.get("duplicate") else "."))
        return True
    except Exception as exc:
        st.error(f"No se puede confirmar el guardado: {exc}")
        st.warning("No repitas la operación sin comprobar Google Sheets. La misma solicitud conserva su identificador para evitar duplicados.")
        return False


def club_batch(table: str, payload: list[dict], key: str) -> bool:
    pending = "club_pending_request_" + key
    base_id = st.session_state.setdefault(pending, uuid4().hex)
    rows = []
    now = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    for i, record in enumerate(payload):
        row = dict(record)
        row["Actualizado_en"] = now
        row["Request_ID"] = f"{base_id}-{i}"
        rows.append(row)
    try:
        result = club_api("bulk_append", table, rows=rows)
        st.session_state.pop(pending, None)
        club_read_all.clear()
        st.success(f"Operación completada: {result.get('created', 0)} altas nuevas.")
        return True
    except Exception as exc:
        st.error(f"Resultado no confirmado: {exc}. Comprueba la pestaña antes de repetir.")
        return False


def _name(value: str) -> str:
    return "".join(c for c in unicodedata.normalize("NFKD", str(value or "").strip().casefold()) if not unicodedata.combining(c))


def club_supervisors() -> set[str]:
    """Acceso para estructura y altas. No incluye dirección deportiva por defecto."""
    try:
        users = st.secrets.get("club_admin_users", ["Danirodriguez", "Manuelcarminati"])
    except Exception:
        users = ["Danirodriguez", "Manuelcarminati"]
    if isinstance(users, str):
        users = [users]
    return {_name(u) for u in users}


def _table_labels(rows: pd.DataFrame, ident: str, label: str) -> dict[str, str]:
    return {str(r[ident]): str(r[label]) for _, r in rows.iterrows()}


def club_accessible_teams(tables: dict, username: str, season_id: str, director: bool = False) -> list[str]:
    teams = club_current(tables, "Club_Equipos")
    all_ids = teams["Equipo_ID"].tolist()
    if director or club_v82_role(username) == "Director deportivo":
        return all_ids
    links = club_current(tables, "Club_Asignaciones")
    if links.empty:
        return []
    matches = links[(links["Usuario_PF"].map(_name) == _name(username)) & (links["Temporada_ID"] == season_id)]
    return [tid for tid in all_ids if tid in set(matches["Equipo_ID"])]


def _latest_season(seasons: pd.DataFrame) -> str | None:
    if seasons.empty:
        return None
    sorted_seasons = seasons.sort_values("Fecha_inicio", ascending=False)
    return str(sorted_seasons.iloc[0]["Temporada_ID"])


def _record_info(tables: dict) -> dict:
    # La consulta global conserva temporadas, jugadores y partidos históricos
    # aunque hayan sido cerrados/archivados. Los permisos sí requieren vigencia.
    state = {name: club_current(tables, name, active_only=(name in {"Club_Asignaciones", "Club_Sesiones"}))
             for name in CLUB_TABLE_SCHEMAS}
    state["Club_Minutos"] = club_current(tables, "Club_Minutos", active_only=False)
    return state


def club_summary_view(tables: dict, username: str, is_director: bool = False) -> None:
    state = _record_info(tables)
    seasons = state["Club_Temporadas"]
    teams = state["Club_Equipos"]
    players = state["Club_Jugadores"]
    memberships = state["Club_Inscripciones"]
    matches = state["Club_Partidos"]
    minutes = state["Club_Minutos"]
    st.markdown("### Visión global · equipos y competición" if is_director else "### Seguimiento por equipo y temporada")
    if seasons.empty or teams.empty:
        st.info("Primero hay que crear una temporada y los equipos. Los históricos existentes no se borran.")
        return
    slabels = _table_labels(seasons, "Temporada_ID", "Nombre")
    tlabels = {str(r["Equipo_ID"]): f"{r['Nombre']} · {r['Categoria']}" for _, r in teams.iterrows()}
    a,b = st.columns(2)
    with a:
        season_order = seasons.sort_values("Fecha_inicio",ascending=False)["Temporada_ID"].tolist()
        selected_season = st.selectbox("Temporada", season_order,
                                       format_func=lambda x: slabels.get(x,x), key="club_view_season")
    categories = club_current(tables, "Club_EquipoTemporadas", active_only=False)
    categories = categories[categories["Temporada_ID"] == selected_season] if not categories.empty else categories
    team_cats = dict(zip(categories["Equipo_ID"], categories["Categoria"])) if not categories.empty else {}
    tlabels = {str(r["Equipo_ID"]): f"{r['Nombre']} · {team_cats.get(r['Equipo_ID'], r['Categoria'])}" for _, r in teams.iterrows()}
    available = club_accessible_teams(tables, username, selected_season, is_director)
    with b:
        opts = (["*"] if is_director or _name(username) in club_supervisors() else []) + available
        opts = list(dict.fromkeys(opts))
        if not opts:
            st.warning("Tu usuario aún no tiene equipos asignados para esta temporada.")
            return
        selected_team = st.selectbox("Equipo", opts, format_func=lambda x: "Todos los equipos" if x=="*" else tlabels.get(x,x), key="club_view_team")
    mem = memberships[memberships["Temporada_ID"].eq(selected_season)]
    mat = matches[matches["Temporada_ID"].eq(selected_season)]
    if selected_team != "*":
        mem = mem[mem["Equipo_ID"].eq(selected_team)]
        mat = mat[mat["Equipo_ID"].eq(selected_team)]
    allowed = set(mat["Partido_ID"])
    mini = minutes[minutes["Partido_ID"].isin(allowed)].copy()
    mini["Minutos"] = pd.to_numeric(mini["Minutos"], errors="coerce").fillna(0.0)
    c1,c2,c3,c4=st.columns(4)
    c1.metric("Futbolistas inscritos", mem["Jugador_ID"].nunique())
    c2.metric("Partidos registrados", len(mat))
    c3.metric("Minutos-jugador anotados", f"{mini['Minutos'].sum():,.0f}")
    c4.metric("Registros de participación", len(mini))
    st.caption("Los minutos corresponden a competición, no a duración RPE. Un partido sin registros no equivale a cero minutos.")
    if not mini.empty:
        labels = {str(r["Jugador_ID"]): (str(r["Nombre"]) + " " + str(r["Apellidos"])).strip() or str(r["Usuario"])
                  for _, r in players.iterrows()}
        grouped = mini.groupby("Jugador_ID", as_index=False).agg(Minutos=("Minutos","sum"),Partidos=("Partido_ID","nunique"))
        grouped["Jugador"] = grouped["Jugador_ID"].map(lambda x: labels.get(x,x))
        grouped = grouped.sort_values("Minutos", ascending=False)
        st.dataframe(grouped[["Jugador","Partidos","Minutos"]],hide_index=True,use_container_width=True)
        fig = px.bar(grouped.head(20).sort_values("Minutos"), x="Minutos", y="Jugador", orientation="h",
                     color_discrete_sequence=["#c81f32"], title="Minutos de competición acumulados")
        fig.update_layout(height=max(340, 23 * min(len(grouped),20) + 140))
        st.plotly_chart(fig,use_container_width=True)
    if is_director and not matches.empty:
        st.markdown("**Calendario de partidos**")
        preview = mat[["Fecha","Rival","Competicion","Condicion","Equipo_ID"]].copy()
        preview["Equipo"] = preview["Equipo_ID"].map(tlabels)
        st.dataframe(preview[["Fecha","Equipo","Rival","Competicion","Condicion"]].sort_values("Fecha",ascending=False),
                     hide_index=True,use_container_width=True)
    if is_director:
        st.markdown("**Informe de equipos y minutos**")
        st.caption("PDF global de competición; no contiene notas ni datos de bienestar individuales.")
        try:
            shown_teams=teams[teams["Equipo_ID"].isin(set(mat["Equipo_ID"]))] if selected_team=="*" else teams[teams["Equipo_ID"]==selected_team]
            pdf=club_global_pdf(slabels.get(selected_season,selected_season),shown_teams,mat,mini)
            st.download_button("Descargar informe global en PDF",data=pdf,
                               file_name=f"Resumen_Club_{selected_season}.pdf",mime="application/pdf",use_container_width=True)
        except ImportError:
            st.error("Instala reportlab en requirements.txt para generar el PDF.")
        except Exception as exc:
            st.error(f"No se pudo generar el PDF: {exc}")


def club_manage_portal(tables: dict, roster: list[str], username: str) -> None:
    if _name(username) not in club_supervisors():
        st.error("Solo los responsables autorizados pueden crear temporadas, equipos o fichas.")
        return
    state = _record_info(tables)
    seasons, teams, players, memberships, assignments = [state[t] for t in
         ["Club_Temporadas","Club_Equipos","Club_Jugadores","Club_Inscripciones","Club_Asignaciones"]]
    st.subheader("Organización del club")
    st.caption("Alta y modificaciones desde la web, con histórico acumulativo en Google Sheets. No se eliminan temporadas anteriores.")
    tabs = st.tabs(["Temporadas", "Equipos / categorías", "Jugadores", "Inscripciones", "Asignar PF"])
    with tabs[0]:
        if not seasons.empty:
            st.dataframe(seasons[["Nombre","Fecha_inicio","Fecha_fin","Estado"]],hide_index=True,use_container_width=True)
        with st.form("club_new_season"):
            name=st.text_input("Nombre de la temporada",placeholder="Ej. 2027/28")
            a,b=st.columns(2)
            with a: start=st.date_input("Inicio",value=date.today(),key="season_start")
            with b: end=st.date_input("Fin",value=date(date.today().year+1,6,30),key="season_end")
            submit=st.form_submit_button("Añadir temporada")
        if submit:
            if not name.strip() or end<start:
                st.error("Introduce un nombre y un intervalo válido.")
            elif name.strip().casefold() in set(seasons["Nombre"].str.casefold()):
                st.warning("La temporada ya existe; no se ha duplicado.")
            else:
                club_submit("Club_Temporadas",{"Temporada_ID":"T-"+uuid4().hex[:12],"Nombre":name.strip(),
                    "Fecha_inicio":start.isoformat(),"Fecha_fin":end.isoformat(),"Estado":"Activa"},"season_new")
        if not seasons.empty:
            with st.expander("Cerrar una temporada anterior (conservar histórico)"):
                c_sid=st.selectbox("Temporada a cerrar",seasons["Temporada_ID"].tolist(),
                                  format_func=lambda x:_table_labels(seasons,"Temporada_ID","Nombre").get(x,x))
                if st.button("Confirmar cierre de temporada",key="club_close_season"):
                    current=seasons[seasons["Temporada_ID"]==c_sid].iloc[0].to_dict()
                    club_submit("Club_Temporadas",{"Temporada_ID":c_sid,"Nombre":current["Nombre"],
                        "Fecha_inicio":current["Fecha_inicio"],"Fecha_fin":current["Fecha_fin"],
                        "Estado":"Cerrada"},"season_close_"+c_sid)
    with tabs[1]:
        if not teams.empty:
            st.dataframe(teams[["Nombre","Categoria","Estado"]],hide_index=True,use_container_width=True)
        with st.form("club_new_team"):
            team_name=st.text_input("Nombre del equipo",placeholder="Primer equipo, Equipo B, Juvenil…")
            category=st.text_input("Categoría / competición",placeholder="Categoría del equipo")
            submit_team=st.form_submit_button("Crear equipo")
        if submit_team:
            if not team_name.strip(): st.error("Indica el nombre del equipo.")
            elif team_name.strip().casefold() in set(teams["Nombre"].str.casefold()): st.warning("El equipo ya está creado.")
            else:
                club_submit("Club_Equipos",{"Equipo_ID":"E-"+uuid4().hex[:12],"Nombre":team_name.strip(),
                    "Categoria":category.strip(),"Estado":"Activo"},"team_new")
        if not seasons.empty and not teams.empty:
            st.markdown("**Categoría deportiva por temporada**")
            previous = club_current(tables,"Club_EquipoTemporadas",active_only=False)
            with st.form("team_season_category"):
                c_season=st.selectbox("Temporada",seasons["Temporada_ID"].tolist(),
                                       format_func=lambda x:_table_labels(seasons,"Temporada_ID","Nombre").get(x,x),key="cat_season")
                c_team=st.selectbox("Equipo",teams["Equipo_ID"].tolist(),
                                     format_func=lambda x:_table_labels(teams,"Equipo_ID","Nombre").get(x,x),key="cat_team")
                c_cat=st.text_input("Categoría de ese equipo en esa temporada",placeholder="Ej. Juvenil Nacional")
                c_save=st.form_submit_button("Guardar categoría de temporada")
            if c_save:
                if not c_cat.strip(): st.error("Introduce una categoría.")
                else:
                    stable_key="ET-"+hashlib.sha256(f"{c_season}|{c_team}".encode()).hexdigest()[:18]
                    club_submit("Club_EquipoTemporadas",{"EquipoTemporada_ID":stable_key,
                         "Temporada_ID":c_season,"Equipo_ID":c_team,"Categoria":c_cat.strip(),"Estado":"Activa"},"cat_"+stable_key)
            if not previous.empty:
                st.dataframe(previous[["Temporada_ID","Equipo_ID","Categoria","Estado"]],hide_index=True,use_container_width=True)
    with tabs[2]:
        if not players.empty:
            st.dataframe(players[["Usuario","Nombre","Apellidos","Fecha_nacimiento","Posicion"]],hide_index=True,use_container_width=True)
        with st.form("club_new_player"):
            user=st.text_input("Usuario estable del futbolista",placeholder="Ej. jugador_123")
            first,last=st.columns(2)
            with first: first_name=st.text_input("Nombre")
            with last: last_name=st.text_input("Apellidos")
            birth=st.text_input("Fecha de nacimiento (AAAA-MM-DD)",placeholder="Opcional")
            pos=st.text_input("Posición",placeholder="Opcional")
            add_player=st.form_submit_button("Dar de alta al futbolista")
        if add_player:
            if not user.strip() or not first_name.strip():
                st.error("Usuario y nombre son obligatorios.")
            elif _name(user) in {_name(x) for x in players["Usuario"]}:
                st.warning("Este usuario ya tiene ficha: utiliza su identificador existente.")
            elif birth.strip() and (pd.isna(pd.to_datetime(birth,errors="coerce")) or not birth.strip().startswith(("19","20"))):
                st.error("La fecha debe tener formato AAAA-MM-DD.")
            else:
                club_submit("Club_Jugadores",{"Jugador_ID":"J-"+uuid4().hex[:12],"Usuario":user.strip(),
                    "Nombre":first_name.strip(),"Apellidos":last_name.strip(),"Fecha_nacimiento":birth.strip(),
                    "Posicion":pos.strip(),"Estado":"Activo"},"player_new")
        if True:
            with st.expander("Incorporar al catálogo los usuarios activos del primer equipo"):
                existing={_name(u) for u in players["Usuario"]}
                missing=[u for u in roster if _name(u) not in existing]
                st.caption(f"Jugadores pendientes de importar: {len(missing)}. Solo crea fichas; no modifica contraseñas.")
                if missing and st.button("Importar fichas pendientes"):
                    records=[{"Jugador_ID":"J-"+uuid4().hex[:12],"Usuario":u,"Nombre":u,
                              "Apellidos":"","Fecha_nacimiento":"","Posicion":"","Estado":"Activo"} for u in missing]
                    club_batch("Club_Jugadores", records, "roster_initial")
    if seasons.empty or teams.empty or players.empty:
        st.info("Crea una temporada, un equipo y fichas de jugadores antes de dar de alta inscripciones o asignaciones.")
        return
    slabels = _table_labels(seasons,"Temporada_ID","Nombre")
    tlabels = _table_labels(teams,"Equipo_ID","Nombre")
    plabels = {r["Jugador_ID"]:(f"{r['Nombre']} {r['Apellidos']}").strip() for _,r in players.iterrows()}
    with tabs[3]:
        st.dataframe(memberships[["Temporada_ID","Equipo_ID","Jugador_ID","Dorsal","Estado"]],use_container_width=True,hide_index=True)
        with st.form("club_enroll"):
            sid=st.selectbox("Temporada",seasons["Temporada_ID"].tolist(),format_func=lambda x:slabels.get(x,x),key="enroll_s")
            tid=st.selectbox("Equipo",teams["Equipo_ID"].tolist(),format_func=lambda x:tlabels.get(x,x),key="enroll_t")
            pid=st.selectbox("Futbolista",players["Jugador_ID"].tolist(),format_func=lambda x:plabels.get(x,x),key="enroll_p")
            number=st.text_input("Dorsal (opcional)")
            add=st.form_submit_button("Inscribir futbolista")
        if add:
            key=hashlib.sha256(f"{sid}|{tid}|{pid}".encode()).hexdigest()[:18]
            club_submit("Club_Inscripciones",{"Inscripcion_ID":"I-"+key,"Temporada_ID":sid,"Equipo_ID":tid,
                "Jugador_ID":pid,"Dorsal":number.strip(),"Estado":"Activa"},"enroll_"+key)
        st.caption("Si cambia de equipo o de temporada, se crea otra inscripción, conservando el mismo Jugador_ID.")
    with tabs[4]:
        with st.form("club_assign_pf"):
            s=st.selectbox("Temporada",seasons["Temporada_ID"].tolist(),format_func=lambda x:slabels.get(x,x),key="assign_s")
            t=st.selectbox("Equipo",teams["Equipo_ID"].tolist(),format_func=lambda x:tlabels.get(x,x),key="assign_t")
            staff=st.text_input("Usuario exacto del preparador físico (Secrets)",placeholder="Ej. Danimoreno")
            add=st.form_submit_button("Asignar acceso al PF")
        if add:
            if not staff.strip(): st.error("Indica un usuario de staff.")
            else:
                key=hashlib.sha256(f"{_name(staff)}|{s}|{t}".encode()).hexdigest()[:18]
                club_submit("Club_Asignaciones",{"Asignacion_ID":"A-"+key,"Usuario_PF":staff.strip(),
                     "Temporada_ID":s,"Equipo_ID":t,"Estado":"Activa"},"assign_"+key)
        st.caption("Dar de alta un PF en este módulo NO crea su contraseña. Debe estar autorizado como staff en Streamlit Secrets.")
        if not assignments.empty:
            st.dataframe(assignments[["Usuario_PF","Temporada_ID","Equipo_ID","Estado"]],hide_index=True,use_container_width=True)


def club_matches_minutes(tables: dict, username: str, director: bool = False) -> None:
    if director:
        club_summary_view(tables,username,is_director=True)
        return
    state=_record_info(tables)
    seasons, teams, players, memberships, matches, minutes = [state[t] for t in
        ["Club_Temporadas","Club_Equipos","Club_Jugadores","Club_Inscripciones","Club_Partidos","Club_Minutos"]]
    st.subheader("Partidos y minutos de competición")
    st.caption("El PF registra los minutos del futbolista por partido. Nico los consulta de forma global.")
    if seasons.empty or teams.empty or players.empty:
        st.info("Antes de registrar minutos hay que crear temporadas, equipos y jugadores en Organización del club.")
        return
    slabels=_table_labels(seasons,"Temporada_ID","Nombre")
    tlabels=_table_labels(teams,"Equipo_ID","Nombre")
    pnames={str(r["Jugador_ID"]):f"{r['Nombre']} {r['Apellidos']}".strip() or r["Usuario"] for _,r in players.iterrows()}
    sid=club_v81_season_options(seasons,"minute_season")
    available=club_accessible_teams(tables,username,sid)
    if not available:
        st.warning("Este preparador físico no tiene equipos asignados para la temporada elegida.")
        return
    tid=st.selectbox("Equipo",available,format_func=lambda x:tlabels.get(x,x),key="minute_team")
    mat=matches[(matches["Temporada_ID"]==sid)&(matches["Equipo_ID"]==tid)]
    with st.expander("Añadir partido",expanded=mat.empty):
        with st.form("add_match"):
            played=st.date_input("Fecha del partido",value=date.today(),key="match_date")
            opponent=st.text_input("Rival")
            league=st.text_input("Competición")
            home=st.selectbox("Condición",["Local","Visitante","Neutral"])
            add=st.form_submit_button("Guardar partido")
        if add:
            if not opponent.strip(): st.error("Indica el rival.")
            else:
                club_submit("Club_Partidos",{"Partido_ID":"P-"+uuid4().hex[:12],"Temporada_ID":sid,"Equipo_ID":tid,
                             "Fecha":played.isoformat(),"Rival":opponent.strip(),"Competicion":league.strip(),
                             "Condicion":home,"Estado":"Activo"},"match_new")
    if mat.empty:
        st.info("Registra un partido antes de añadir minutos.")
        return
    match_ids=mat.sort_values("Fecha",ascending=False)["Partido_ID"].tolist()
    labels={r["Partido_ID"]:f"{r['Fecha']} · {r['Rival']} ({r['Condicion']})" for _,r in mat.iterrows()}
    mid=st.selectbox("Partido",match_ids,format_func=lambda x:labels.get(x,x),key="minute_match")
    eligible=memberships[(memberships["Temporada_ID"]==sid)&(memberships["Equipo_ID"]==tid)]["Jugador_ID"].tolist()
    if not eligible:
        st.warning("No hay futbolistas inscritos en este equipo/temporada.")
        return
    with st.form("add_minutes"):
        pid=st.selectbox("Jugador",eligible,format_func=lambda x:pnames.get(x,x))
        reg_id="M-"+hashlib.sha256(f"{mid}|{pid}".encode()).hexdigest()[:20]
        old=minutes[minutes["Registro_ID"]==reg_id]
        old_val=int(pd.to_numeric(old.iloc[-1]["Minutos"],errors="coerce")) if not old.empty else 0
        mins=st.number_input("Minutos disputados",min_value=0,max_value=130,value=max(0,min(130,old_val)),step=1)
        starter=st.checkbox("Titular",value=str(old.iloc[-1]["Titular"]).lower()=="si" if not old.empty else False)
        notes=st.text_input("Notas opcionales",value=str(old.iloc[-1]["Notas"]) if not old.empty else "")
        submit=st.form_submit_button("Guardar minutos",type="primary")
    if submit:
        if not old.empty and str(mins)==str(old.iloc[-1]["Minutos"]) and ("Sí" if starter else "No")==old.iloc[-1]["Titular"] and notes.strip()==old.iloc[-1]["Notas"]:
            st.info("No hay cambios que guardar.")
        else:
            club_submit("Club_Minutos",{"Registro_ID":reg_id,"Partido_ID":mid,"Jugador_ID":pid,
                  "Minutos":str(mins),"Titular":"Sí" if starter else "No","Notas":notes.strip(),
                  "Registrado_por":username},"minutes_"+reg_id)
    subset=minutes[minutes["Partido_ID"]==mid].copy()
    if subset.empty:
        st.info("Todavía no hay minutos registrados para este partido.")
    else:
        subset["Jugador"]=subset["Jugador_ID"].map(lambda x:pnames.get(x,x))
        st.dataframe(subset[["Jugador","Minutos","Titular","Notas","Actualizado_en"]].sort_values("Jugador"),
                     use_container_width=True,hide_index=True)
        st.caption("Actualizar un registro añade una nueva versión con el mismo identificador; la lectura muestra la más reciente.")


def club_sessions_portal(tables: dict, username: str, director: bool=False) -> None:
    state=_record_info(tables)
    seasons, teams, players, memberships, sessions=[state[x] for x in
        ["Club_Temporadas","Club_Equipos","Club_Jugadores","Club_Inscripciones","Club_Sesiones"]]
    st.subheader("Microciclos por equipo y temporada")
    if seasons.empty or teams.empty:
        st.info("Primero crea la temporada y los equipos en Organización del club.")
        return
    slabels=_table_labels(seasons,"Temporada_ID","Nombre")
    tlabels=_table_labels(teams,"Equipo_ID","Nombre")
    sl=club_v81_season_options(seasons,"v8_plan_season")
    allowed=club_accessible_teams(tables,username,sl,director=director)
    opts = (["*"] if director else []) + allowed
    if not opts:
        st.warning("No tienes equipo asignado en esta temporada.")
        return
    te=st.selectbox("Equipo",opts,format_func=lambda x:"Todos los equipos" if x=="*" else tlabels.get(x,x),key="v8_plan_team")
    active=sessions[sessions["Temporada_ID"]==sl]
    if te!="*": active=active[active["Equipo_ID"]==te]
    if not active.empty:
        view=active[["Fecha","Equipo_ID","Tipo","Etiqueta","Rival","Notas","ID_Sesion","Esperados_ID"]].copy()
        view["Equipo_ID"]=view["Equipo_ID"].map(tlabels)
        st.dataframe(view.sort_values("Fecha",ascending=False).rename(columns={"Equipo_ID":"Equipo","Esperados_ID":"Jugadores esperados (IDs)"}),
                     hide_index=True,use_container_width=True)
    else:
        st.info("No hay sesiones en la selección.")
    if director or te=="*": return
    enrol=memberships[(memberships["Temporada_ID"]==sl)&(memberships["Equipo_ID"]==te)]
    player_ids=enrol["Jugador_ID"].tolist()
    plabels={r["Jugador_ID"]:f"{r['Nombre']} {r['Apellidos']}".strip() or r["Usuario"] for _,r in players.iterrows()}
    with st.form("v8_session_new"):
        a,b=st.columns(2)
        with a: session_date=st.date_input("Fecha de la sesión",value=date.today(),key="v8_session_date")
        with b: kind=st.selectbox("Tipo de sesión",["Campo","Gimnasio","Gimnasio + campo","Porteros + campo","Partido","Otro"])
        tag=st.text_input("Etiqueta",placeholder="MD-3, técnica, fuerza…")
        rival=st.text_input("Rival, si corresponde")
        notes=st.text_input("Notas de planificación")
        expected=st.multiselect("Jugadores esperados",player_ids,default=player_ids,format_func=lambda x:plabels.get(x,x))
        submitted=st.form_submit_button("Guardar sesión",type="primary")
    if submitted:
        club_submit("Club_Sesiones",{"ID_Sesion":"S-"+uuid4().hex[:12],"Temporada_ID":sl,"Equipo_ID":te,
           "Fecha":session_date.isoformat(),"Tipo":kind,"Etiqueta":tag.strip(),"Rival":rival.strip(),
           "Notas":notes.strip(),"Esperados_ID":"|".join(expected),"Estado":"Activa"},"club_session_new")


def club_player_enrolments(tables: dict, username: str) -> tuple[str, list[dict]]:
    """Jugador_ID y contextos activos, sin suponer el equipo por el nombre."""
    state=_record_info(tables)
    player=state["Club_Jugadores"]
    found=player[player["Usuario"].map(_name).eq(_name(username))]
    if found.empty:
        return "", []
    pid=str(found.iloc[0]["Jugador_ID"])
    rows=state["Club_Inscripciones"]
    rows=rows[(rows["Jugador_ID"]==pid)&(rows["Estado"].str.casefold()=="activa")]
    seasons=_table_labels(state["Club_Temporadas"],"Temporada_ID","Nombre")
    teams=_table_labels(state["Club_Equipos"],"Equipo_ID","Nombre")
    contexts=[]
    for _,r in rows.iterrows():
        contexts.append({"Jugador_ID":pid,"Temporada_ID":str(r["Temporada_ID"]),"Equipo_ID":str(r["Equipo_ID"]),
                         "label":f"{seasons.get(r['Temporada_ID'],'Temporada')} · {teams.get(r['Equipo_ID'],'Equipo')}"})
    starts={str(r["Temporada_ID"]):str(r["Fecha_inicio"]) for _,r in state["Club_Temporadas"].iterrows()}
    contexts.sort(key=lambda c:starts.get(c["Temporada_ID"],""),reverse=True)
    return pid, contexts


def club_login_active(username: str) -> bool:
    """Habilita usuarios añadidos a Club_Jugadores/Inscripciones sin ampliar ROSTER."""
    if not club_ready():
        return False
    try:
        data = club_read_all()
        _, contexts = club_player_enrolments(data, username)
        return bool(contexts)
    except Exception:
        return False


def _club_forms_enabled() -> bool:
    value = _club_secret("CLUB_FORMS_V8_ENABLED").lower()
    return value in {"true", "1", "yes", "si", "sí"}


def _club_form_headers_ready() -> tuple[bool, str]:
    wanted = {"ID_Sesion", "Temporada_ID", "Equipo_ID", "Jugador_ID"}
    try:
        for sheet_url, name in [(CSV_TQR_URL, "Import_TQR"), (CSV_RPE_URL, "Import_RPE")]:
            raw = load_data(sheet_url)
            if not wanted.issubset(set(raw.columns)):
                return False, f"La pestaña {name} necesita al final estos encabezados: ID_Sesion, Temporada_ID, Equipo_ID, Jugador_ID."
    except Exception as exc:
        return False, f"No se puede confirmar la estructura de cuestionarios: {exc}"
    return True, ""


def _club_duplicate_form(kind: str, user: str, sid: str, tid: str, team_id: str) -> tuple[bool,bool]:
    """Devuelve (existe, comprobación fiable); bloquea si falta lectura para evitar duplicados."""
    try:
        url=CSV_TQR_URL if kind=="TQR" else CSV_RPE_URL
        raw=load_data(url)
        date_col=next((c for c in raw.columns if c.casefold().startswith("marca temporal")),None)
        name_col=next((c for c in raw.columns if c.casefold().startswith("nombre")),None)
        if not date_col or not name_col:
            return False, False
        datevals=raw[date_col].astype(str).str.strip()
        iso=pd.to_datetime(datevals,format="%Y-%m-%d %H:%M:%S",errors="coerce")
        local=pd.to_datetime(datevals,format="mixed",dayfirst=True,errors="coerce")
        dated=iso.fillna(local).dt.date
        reg=raw[(raw[name_col].map(_name)==_name(user)) & (dated == date.today()) &
                (raw["Temporada_ID"].fillna("").astype(str).str.strip()==tid) &
                (raw["Equipo_ID"].fillna("").astype(str).str.strip()==team_id)]
        if kind=="TQR":
            return (bool(reg["ID_Sesion"].fillna("").astype(str).eq(sid).any()) if sid else bool(len(reg))), True
        if sid:
            return bool(reg["ID_Sesion"].fillna("").astype(str).eq(sid).any()), True
        return bool(len(reg)), True
    except Exception:
        return False,False


def club_player_portal() -> None:
    """Nuevo jugador de Equipo B/Juvenil: cuestionarios etiquetados con temporada/equipo/ID.

    No altera los cuestionarios V7 del primer equipo. Se activa solo cuando
    encabezados nuevos están preparados y CLUB_FORMS_V8_ENABLED=true.
    """
    username=str(st.session_state["user"])
    show_brand(compact=True)
    st.title(f"Hola, {username}")
    st.caption("Área de jugador · seguimiento multiequipo")
    if not club_ready():
        st.error("El nuevo módulo del club todavía no está conectado.")
        st.button("Cerrar sesión",on_click=logout)
        return
    try:
        data=club_read_all()
        pid,contexts=club_player_enrolments(data,username)
    except Exception as exc:
        st.error(f"No se puede consultar tu equipo: {exc}")
        st.button("Cerrar sesión",on_click=logout)
        return
    if not contexts:
        st.error("No consta una inscripción activa para tu usuario. Contacta con el responsable del club.")
        st.button("Cerrar sesión",on_click=logout)
        return
    selected=st.selectbox("Equipo y temporada",list(range(len(contexts))),format_func=lambda i:contexts[i]["label"])
    context=contexts[selected]
    season_id,team_id=context["Temporada_ID"],context["Equipo_ID"]
    season_data=club_current(data,"Club_Temporadas",active_only=False)
    active_seasons=season_data[season_data["Estado"].str.casefold().eq("activa")].sort_values("Fecha_inicio",ascending=False)
    current_sid=str(active_seasons.iloc[0]["Temporada_ID"]) if not active_seasons.empty else None
    if season_id != current_sid:
        st.info("La temporada seleccionada no es la temporada activa más reciente. Solo se permite consultar el histórico, no enviar nuevos cuestionarios.")
        try:
            t=normalize_tqr(load_data(CSV_TQR_URL));r=normalize_rpe(load_data(CSV_RPE_URL))
            t=t[t["Jugador_ID"]==pid] if "Jugador_ID" in t else t[t["Jugador"].map(_name)==_name(username)]
            r=r[r["Jugador_ID"]==pid] if "Jugador_ID" in r else r[r["Jugador"].map(_name)==_name(username)]
            st.metric("Cuestionarios TQR",len(t));st.metric("Sesiones RPE",len(r))
        except Exception as exc: st.warning(f"Histórico no disponible: {exc}")
        st.button("Cerrar sesión",on_click=logout)
        return
    if not _club_forms_enabled():
        st.warning("La activación de cuestionarios por categorías está pendiente de validación técnica. El responsable debe comprobar primero las columnas nuevas de Google Sheets y activar CLUB_FORMS_V8_ENABLED en Secrets.")
        st.button("Cerrar sesión",on_click=logout)
        return
    valid,problem=_club_form_headers_ready()
    if not valid:
        st.error(problem)
        st.button("Cerrar sesión",on_click=logout)
        return
    sessions=club_current(data,"Club_Sesiones")
    sessions=sessions[(sessions["Temporada_ID"]==season_id)&(sessions["Equipo_ID"]==team_id)]
    def choose_session(kind: str):
        dates={date.today().isoformat()}
        if kind=="RPE": dates.add((date.today()-pd.Timedelta(days=1)).isoformat())
        visible=sessions[sessions["Fecha"].isin(dates)]
        opts=[""]+visible["ID_Sesion"].tolist()
        names={r["ID_Sesion"]:f"{r['Fecha']} · {r['Tipo']} · {r['Etiqueta']}" for _,r in visible.iterrows()}
        chosen=st.selectbox("Sesión de entrenamiento",opts,
                index=1 if len(opts)==2 else 0,
                format_func=lambda x:names.get(x,"Sin sesión planificada"),key="v8_"+kind)
        return chosen, len(opts)>2
    tqr_tab,rpe_tab,history_tab=st.tabs(["🌤️ Bienestar (TQR)","🏃 Postentrenamiento (RPE)","📈 Mi seguimiento"])
    with tqr_tab:
        with st.form("v8_tqr"):
            sess,ambiguous=choose_session("TQR")
            rec=st.select_slider("¿Cómo te sientes de recuperado?",options=[1,3,5,7,9],value=7)
            sleep=st.select_slider("Calidad del sueño",options=[1,2,3,4,5],value=3)
            doms=st.select_slider("Dolor muscular (DOMS)",options=[1,2,3,4,5],value=1)
            stress=st.select_slider("Estrés",options=[1,2,3,4,5],value=2)
            zone=st.text_input("Zona de molestias (opcional)")
            submitted=st.form_submit_button("Enviar bienestar",type="primary")
        if submitted:
            if ambiguous and not sess: st.error("Hay varias sesiones; selecciona una.")
            else:
                exists,confirmed=_club_duplicate_form("TQR",username,sess,season_id,team_id)
                if not confirmed: st.error("No se puede verificar si ya has respondido. No se realizará un nuevo envío.")
                elif exists: st.warning("Ya existe una respuesta para esta sesión. No se enviará otra.")
                else:
                    payload=[datetime.now().strftime("%Y-%m-%d %H:%M:%S"),username,f"{rec} - Escala de recuperación",
                        f"{sleep} - Sueño",f"{doms} - DOMS",f"{stress} - Estrés",zone.strip(),
                        sess,season_id,team_id,pid]
                    ok,msg=submit_to_sheet("Import_TQR",payload)
                    (st.success if ok else st.error)(msg)
                    if ok: load_data.clear()
    with rpe_tab:
        with st.form("v8_rpe"):
            sess,ambiguous=choose_session("RPE")
            rpe=st.select_slider("¿Cómo de exigente fue la sesión?",options=list(range(1,11)),value=3)
            session_type=st.selectbox("Tipo de sesión",["Campo","Gimnasio","Sesión de gimnasio + sesión de campo",
                "Entrenamiento porteros + sesión de campo","Partido","Otro"])
            duration=st.number_input("Duración de la sesión (min)",min_value=0,max_value=240,value=90,step=5)
            notes=st.text_area("Observaciones (opcional)")
            send=st.form_submit_button("Registrar carga",type="primary")
        if send:
            if ambiguous and not sess: st.error("Hay varias sesiones; selecciona una.")
            else:
                exists,confirmed=_club_duplicate_form("RPE",username,sess,season_id,team_id)
                if not confirmed: st.error("No se ha podido comprobar si existe un envío previo. No se realizará un nuevo registro.")
                elif exists: st.warning("Ya existe una respuesta para esta sesión. No se enviará otra.")
                else:
                    payload=[datetime.now().strftime("%Y-%m-%d %H:%M:%S"),username,f"{rpe} - Escala RPE",
                         session_type,int(duration),notes.strip(),sess,season_id,team_id,pid]
                    ok,msg=submit_to_sheet("Import_RPE",payload)
                    (st.success if ok else st.error)(msg)
                    if ok: load_data.clear()
    with history_tab:
        try:
            t=normalize_tqr(load_data(CSV_TQR_URL))
            r=normalize_rpe(load_data(CSV_RPE_URL))
            t=t[t["Jugador"].map(_name)==_name(username)]
            r=r[r["Jugador"].map(_name)==_name(username)]
            a,b=st.columns(2)
            a.metric("Respuestas TQR",len(t)); b.metric("Respuestas RPE",len(r))
            if not r.empty: st.bar_chart(r.set_index("Fecha")[["Carga"]].tail(30))
            if not t.empty: st.line_chart(t.set_index("Fecha")[["TQR","DOMS"]].tail(30))
        except Exception as exc: st.warning(f"Histórico no disponible: {exc}")
    st.button("Cerrar sesión",on_click=logout)


def club_global_pdf(season_name: str, teams: pd.DataFrame, matches: pd.DataFrame, minutes: pd.DataFrame) -> bytes:
    """PDF agregado multiequipo: no incluye datos de bienestar ni observaciones."""
    from io import BytesIO
    from reportlab.lib import colors
    from reportlab.lib.pagesizes import A4
    from reportlab.lib.styles import getSampleStyleSheet, ParagraphStyle
    from reportlab.platypus import SimpleDocTemplate, Paragraph, Table, TableStyle, Spacer
    from reportlab.lib.enums import TA_CENTER
    from reportlab.lib.units import mm
    from xml.sax.saxutils import escape
    stream=BytesIO()
    document=SimpleDocTemplate(stream,pagesize=A4,leftMargin=20*mm,rightMargin=20*mm,topMargin=20*mm,bottomMargin=18*mm)
    styles=getSampleStyleSheet()
    styles.add(ParagraphStyle(name="clubTitle",parent=styles["Heading1"],fontSize=17,leading=20,textColor=colors.HexColor("#a5172a")))
    styles.add(ParagraphStyle(name="clubNormal",parent=styles["BodyText"],fontSize=9,leading=13))
    elements=[Paragraph("UCD La Cañada | Seguimiento deportivo",styles["clubTitle"]),
              Paragraph("Resumen por temporada y equipos · " + escape(season_name),styles["clubNormal"]),
              Spacer(1,8*mm)]
    labels={r["Equipo_ID"]:r["Nombre"] for _,r in teams.iterrows()}
    rows=[["Equipo","Partidos","Jugadores medidos","Minutos-jugador"]]
    for team_id,label in sorted(labels.items(),key=lambda x:x[1]):
        games=matches[matches["Equipo_ID"]==team_id]
        filtered=minutes[minutes["Partido_ID"].isin(games["Partido_ID"])]
        num=pd.to_numeric(filtered["Minutos"],errors="coerce").fillna(0).sum() if not filtered.empty else 0
        rows.append([str(label),str(len(games)),str(filtered["Jugador_ID"].nunique()),f"{num:,.0f}"])
    table=Table(rows,colWidths=[62*mm,26*mm,42*mm,36*mm],repeatRows=1)
    table.setStyle(TableStyle([
        ("BACKGROUND",(0,0),(-1,0),colors.HexColor("#9b172c")),
        ("TEXTCOLOR",(0,0),(-1,0),colors.white),
        ("GRID",(0,0),(-1,-1),0.3,colors.HexColor("#d9cbd0")),
        ("ROWBACKGROUNDS",(0,1),(-1,-1),[colors.white,colors.HexColor("#fcf3f5")]),
        ("VALIGN",(0,0),(-1,-1),"MIDDLE"),
        ("FONTSIZE",(0,0),(-1,-1),8.5),
        ("LEFTPADDING",(0,0),(-1,-1),7),
        ("TOPPADDING",(0,0),(-1,-1),7),
        ("BOTTOMPADDING",(0,0),(-1,-1),7),
    ]))
    elements.extend([table,Spacer(1,6*mm),Paragraph(
       "Minutos-jugador: suma de los minutos de los futbolistas con registro. "
       "La ausencia de un registro no confirma 0 minutos disputados. "
       "Los datos de salud y las observaciones individuales no se incluyen en este informe.",
       styles["clubNormal"])])
    document.build(elements)
    return stream.getvalue()


def director_detailed_screen(section: str, roster: list[str]) -> None:
    """Vista completa del trabajo del PF, pero sin formularios de modificación."""
    show_brand(compact=True)
    st.markdown('<div class="section-kicker">Dirección deportiva · Consulta</div>',unsafe_allow_html=True)
    st.title(section)
    try:
        tqr=normalize_tqr(load_data(CSV_TQR_URL))
        rpe=valid_rpe(normalize_rpe(load_data(CSV_RPE_URL)))
    except Exception as exc:
        st.error(f"No se pudieron leer los cuestionarios: {exc}")
        return
    club_data=None
    if club_ready():
        try: club_data=club_read_all()
        except Exception as exc: st.warning(f"Catálogo multiequipo no disponible: {exc}")
    all_players=list(roster)
    if club_data is not None:
        catalogue=club_current(club_data,"Club_Jugadores")
        all_players=list(dict.fromkeys(all_players+catalogue["Usuario"].tolist()))
    with st.sidebar:
        end=st.date_input("Fecha de referencia",value=date.today(),key="director_details_date")
        days=st.selectbox("Ventana temporal",[7,14,28,90],index=1,key="director_details_days")
        if st.button("Actualizar consulta",key="director_detail_refresh"):
            load_data.clear(); club_read_all.clear(); st.rerun()
    begin=pd.Timestamp(end)-pd.Timedelta(days=days-1)
    finish=pd.Timestamp(end)+pd.Timedelta(days=1)
    subset_rpe=rpe[(rpe["Fecha"]>=begin)&(rpe["Fecha"]<finish)] if not rpe.empty else rpe
    subset_tqr=tqr[(tqr["Fecha"]>=begin)&(tqr["Fecha"]<finish)] if not tqr.empty else tqr
    if section == "Bienestar y TQR":
        st.caption("Último cuestionario de cada futbolista · lectura sin edición")
        if subset_tqr.empty: st.info("Sin respuestas en el período."); return
        recent=subset_tqr.sort_values("Fecha").drop_duplicates("Jugador",keep="last").copy()
        recent["Semáforo"]=recent.apply(semaforo,axis=1)
        cols=["Jugador","Fecha","TQR","Sueño","DOMS","Estrés","Zona","Semáforo"]
        st.dataframe(recent[cols].sort_values("Jugador"),hide_index=True,use_container_width=True)
        st.plotly_chart(plot_wellness(subset_tqr),use_container_width=True)
    elif section == "Carga y RPE":
        if subset_rpe.empty: st.info("Sin RPE en el período."); return
        st.metric("Carga total registrada",f"{subset_rpe['Carga'].sum():,.0f} UA")
        day=subset_rpe.assign(Día=subset_rpe["Fecha"].dt.normalize()).groupby("Día",as_index=False)["Carga"].sum()
        st.plotly_chart(plot_daily(day,"Carga de todos los equipos · datos etiquetados y legados"),use_container_width=True)
        cols=["Fecha","Jugador","Temporada_ID","Equipo_ID","RPE","Minutos","Carga","Tipo","Observaciones"]
        st.dataframe(subset_rpe[[c for c in cols if c in subset_rpe]],hide_index=True,use_container_width=True)
        st.caption("Los RPE antiguos que no incluyen temporada/equipo no se atribuyen automáticamente a una categoría.")
    elif section == "Análisis semanal":
        analytics_panel(rpe,tqr,all_players)
    elif section == "Participación TQR y RPE":
        sessions,ok,err=get_planned_sessions()
        if err: st.warning(err)
        kind=st.radio("Cuestionario",["TQR","RPE"],horizontal=True,key="director_part_kind")
        participation_panel(tqr if kind=="TQR" else rpe,roster,sessions,kind)
        st.caption("Este apartado muestra la planificación histórica del primer equipo; los nuevos equipos se consultan en Microciclos del club.")
    elif section == "Microciclos":
        st.markdown("**Planificación existente · Primer equipo**")
        sessions,ok,err=get_planned_sessions()
        if err: st.warning(err)
        if sessions.empty: st.info("Sin sesiones del primer equipo.")
        else:
            st.dataframe(sessions[[c for c in ["Fecha","Tipo","Etiqueta","Rival","Notas","Esperados","ID_Sesion"] if c in sessions]],
                         use_container_width=True,hide_index=True)
            ids=sessions["ID_Sesion"].tolist()
            selected=st.selectbox("Consultar respuestas de una sesión",ids,format_func=lambda x:session_label(sessions[sessions["ID_Sesion"]==x].iloc[0]))
            record=sessions[sessions["ID_Sesion"]==selected].iloc[0]
            for k,frame in [("RPE",rpe),("TQR",tqr)]:
                matched=session_records(frame,sessions,record)
                with st.expander(f"Respuestas {k} ({len(matched)})"):
                    if not matched.empty: st.dataframe(matched,use_container_width=True,hide_index=True)
                    else: st.info("No hay registros asociados.")
        if club_data is not None:
            st.markdown("**Planificación multiequipo**")
            club_sessions_portal(club_data,st.session_state["user"],director=True)
    elif section == "Jugadores y CMJ":
        player=st.selectbox("Futbolista", sorted(all_players,key=str.casefold))
        a,b=st.columns(2)
        with a:
            st.markdown("**Carga individual**")
            rr=rpe[rpe["Jugador"].map(_name)==_name(player)]
            if not rr.empty: st.bar_chart(rr.set_index("Fecha")[["Carga"]].tail(40))
            else: st.info("Sin registros RPE.")
        with b:
            st.markdown("**Bienestar individual**")
            tt=tqr[tqr["Jugador"].map(_name)==_name(player)]
            if not tt.empty: st.line_chart(tt.set_index("Fecha")[["TQR","DOMS"]].tail(40))
            else: st.info("Sin registros TQR.")
        cmj,available,error=get_cmj_records()
        if error: st.warning(error)
        cmj_chart(cmj,player)
    elif section == "Temporadas, equipos y minutos":
        if club_data is None: st.info("Pendiente de conectar la API privada de gestión del club."); return
        club_summary_view(club_data,st.session_state["user"],is_director=True)
    else:
        st.info("Apartado sin configurar.")


# ========================= V8.1 · ORGANIZACIÓN AUTOGESTIONADA =========================
import re as _season_re


def club_v81_is_director(username: str) -> bool:
    return club_v82_role(username) == "Director deportivo"


def club_v81_next_season(name: str, start: str, end: str) -> tuple[str, str, str]:
    """Una temporada anual hacia delante, sin alterar los históricos anteriores."""
    match = _season_re.fullmatch(r"\s*(\d{4})\s*/\s*(\d{2}|\d{4})\s*", str(name))
    if match:
        year1 = int(match.group(1)) + 1
        tail = f"{(year1+1)%100:02d}" if len(match.group(2)) == 2 else str(year1+1)
        label = f"{year1}/{tail}"
    else:
        raise ValueError("La temporada debe tener formato 2026/27 o 2026/2027.")
    def plus_one(iso: str) -> str:
        d = date.fromisoformat(str(iso)[:10])
        try:
            return d.replace(year=d.year + 1).isoformat()
        except ValueError:
            return d.replace(year=d.year + 1, day=28).isoformat()
    return label, plus_one(start), plus_one(end)


def club_v81_active_season(seasons: pd.DataFrame) -> str | None:
    if seasons.empty:
        return None
    recent = seasons[seasons["Estado"].astype(str).str.casefold() == "activa"]
    recent = recent if not recent.empty else seasons
    # Si hay una transición incompleta y dos activas, devolver la antigua
    # para permitir reanudarla con el mismo identificador.
    oldest_first = len(recent) > 1
    return str(recent.sort_values("Fecha_inicio", ascending=oldest_first).iloc[0]["Temporada_ID"])


def club_v81_season_options(seasons: pd.DataFrame, key: str) -> str:
    ordered = seasons.sort_values("Fecha_inicio", ascending=False)
    opts = ordered["Temporada_ID"].tolist()
    labels = _table_labels(seasons,"Temporada_ID","Nombre")
    current = club_v81_active_season(seasons)
    return st.selectbox("Temporada",opts,index=(opts.index(current) if current in opts else 0),
                        format_func=lambda x:labels.get(x,x),key=key)


def club_v81_org(tables: dict, username: str) -> None:
    """Temporadas, equipos/categorías y asignaciones: exclusivamente dirección deportiva."""
    if not club_v81_is_director(username):
        st.error("Las temporadas y las categorías solo las administra dirección deportiva.")
        return
    state = _record_info(tables)
    seasons, teams, links, assigns = (state[x] for x in
        ["Club_Temporadas","Club_Equipos","Club_EquipoTemporadas","Club_Asignaciones"])
    st.markdown('<div class="section-kicker">Dirección deportiva · Configuración</div>',unsafe_allow_html=True)
    st.title("Temporadas y categorías")
    st.caption("El equipo mantiene su identificador; la categoría deportiva puede cambiar de una temporada a otra. Todos los cambios quedan en la base privada del club.")
    tab_season,tab_team,tab_assign = st.tabs(["Temporada actual y siguiente","Equipos y categorías","Asignar preparadores físicos"])
    with tab_season:
        current_id = club_v81_active_season(seasons)
        current = seasons[seasons["Temporada_ID"] == current_id].iloc[0].to_dict() if current_id else None
        if current:
            st.metric("Temporada vigente",current["Nombre"])
            st.caption(f"Del {current['Fecha_inicio']} al {current['Fecha_fin']} · El historial anterior no se borra.")
            with st.container(border=True):
                st.markdown("**Pasar a la siguiente temporada**")
                try:
                    new_name,new_start,new_end=club_v81_next_season(current["Nombre"],current["Fecha_inicio"],current["Fecha_fin"])
                    already = new_name.casefold() in set(seasons["Nombre"].str.casefold())
                    st.write(f"Se creará **{new_name}** ({new_start} a {new_end}) y se conservarán todos los datos anteriores.")
                    with st.form("v81_rollover_form"):
                        carry_roster=st.checkbox("Copiar las inscripciones de jugadores para su revisión",value=True)
                        carry_pf=st.checkbox("Mantener las asignaciones de preparadores físicos",value=True)
                        confirm=st.checkbox("He revisado la temporada siguiente y confirmo el cambio")
                        go=st.form_submit_button("Completar paso de temporada" if already else "Pasar a la siguiente temporada",type="primary")
                    if already:
                        st.info(f"La temporada {new_name} ya existe. Si la anterior sigue abierta, puedes completar una transición interrumpida sin duplicarla.")
                    elif go:
                        if not confirm:
                            st.error("Marca la confirmación antes de realizar el cambio.")
                        else:
                            req = st.session_state.setdefault("v81_pending_rollover",uuid4().hex)
                            try:
                                result = club_api("rollover", values={
                                    "source_season_id":current_id,
                                    "new_season_id":"T-"+_name(new_name).replace("/","-"),
                                    "name":new_name,"start":new_start,"end":new_end,
                                    "carry_roster":carry_roster,"carry_staff":carry_pf,"request_id":req
                                })
                                st.session_state.pop("v81_pending_rollover",None)
                                club_read_all.clear()
                                st.success(f"Temporada {new_name} abierta. {result.get('categories',0)} categorías, {result.get('players',0)} inscripciones y {result.get('staff',0)} asignaciones copiadas.")
                                st.warning("Revisa las plantillas y las categorías antes de registrar actividad de la nueva temporada.")
                                st.rerun()
                            except Exception as exc:
                                st.error(f"No se puede confirmar el cambio: {exc}")
                                st.warning("No pulses de nuevo con otro identificador sin comprobar el estado de la base.")
                except ValueError as exc:
                    st.warning(f"No se puede calcular automáticamente la siguiente temporada: {exc}")
        else:
            st.info("Primero crea la temporada inicial. Después aparecerá el botón para pasar a la siguiente.")
            with st.form("v81_first_season"):
                year=date.today().year
                name=st.text_input("Temporada",value=f"{year}/{(year+1)%100:02d}")
                a,b=st.columns(2)
                with a: start=st.date_input("Inicio",value=date(year,7,1))
                with b: end=st.date_input("Fin",value=date(year+1,6,30))
                saved=st.form_submit_button("Crear temporada inicial",type="primary")
            if saved:
                try: club_v81_next_season(name,start.isoformat(),end.isoformat())
                except ValueError as exc: st.error(str(exc))
                else:
                    if end<start: st.error("La fecha final debe ser posterior al inicio.")
                    else: club_submit("Club_Temporadas",{"Temporada_ID":"T-"+uuid4().hex[:12],"Nombre":name.strip(),"Fecha_inicio":start.isoformat(),"Fecha_fin":end.isoformat(),"Estado":"Activa"},"v81_first_season")
        if not seasons.empty:
            st.dataframe(seasons[["Nombre","Fecha_inicio","Fecha_fin","Estado"]].sort_values("Fecha_inicio",ascending=False),hide_index=True,use_container_width=True)
    with tab_team:
        if seasons.empty:
            st.info("Crea una temporada antes de añadir equipos.")
        else:
            sid=club_v81_season_options(seasons,"v81_category_season")
            if not teams.empty:
                cats = links[links["Temporada_ID"]==sid]
                labels=dict(zip(cats["Equipo_ID"],cats["Categoria"])) if not cats.empty else {}
                preview=teams[["Equipo_ID","Nombre"]].copy()
                preview["Categoría de la temporada"]=preview["Equipo_ID"].map(lambda x:labels.get(x,"Pendiente de definir"))
                st.dataframe(preview[["Nombre","Categoría de la temporada"]],hide_index=True,use_container_width=True)
            with st.form("v81_new_team"):
                st.markdown("**Crear equipo**")
                team_name=st.text_input("Nombre del equipo",placeholder="Primer equipo, Equipo B, Juvenil…")
                comp=st.text_input("Categoría deportiva en esta temporada",placeholder="Ej. Juvenil Nacional")
                create=st.form_submit_button("Añadir equipo",type="primary")
            if create:
                if not team_name.strip(): st.error("Escribe el nombre del equipo.")
                elif _name(team_name) in {_name(n) for n in teams["Nombre"]}:
                    st.warning("El equipo ya está creado. Modifica su categoría en el apartado inferior.")
                else:
                    tid=st.session_state.setdefault("v81_new_team_id","E-"+uuid4().hex[:12])
                    entry={"Equipo_ID":tid,"Nombre":team_name.strip(),"Categoria":comp.strip(),"Estado":"Activo",
                           "Actualizado_en":datetime.now().strftime("%Y-%m-%d %H:%M:%S"),
                           "Request_ID":st.session_state.setdefault("v81_team_req",uuid4().hex)+"-team"}
                    key="ET-"+hashlib.sha256(f"{sid}|{tid}".encode()).hexdigest()[:18]
                    cat_entry={"EquipoTemporada_ID":key,"Temporada_ID":sid,"Equipo_ID":tid,
                               "Categoria":comp.strip() or "Pendiente", "Estado":"Activa",
                               "Actualizado_en":entry["Actualizado_en"],"Request_ID":st.session_state["v81_team_req"]+"-category"}
                    try:
                        club_api("create_team",values={"team":entry,"category":cat_entry})
                        st.session_state.pop("v81_new_team_id",None)
                        st.session_state.pop("v81_team_req",None)
                        club_read_all.clear()
                        st.success("Equipo y categoría guardados en la temporada seleccionada.")
                    except Exception as exc:
                        st.error(f"Guardado no confirmado: {exc}. No repitas el alta sin comprobar el registro.")
            if not teams.empty:
                st.markdown("**Editar categoría por temporada**")
                tid=st.selectbox("Equipo",teams["Equipo_ID"].tolist(),format_func=lambda x:_table_labels(teams,"Equipo_ID","Nombre").get(x,x),key="v81_cat_team")
                saved_cat=links[(links["Temporada_ID"]==sid)&(links["Equipo_ID"]==tid)]
                existing_cat=str(saved_cat.iloc[-1]["Categoria"]) if not saved_cat.empty else ""
                with st.form(f"v81_team_cat_{sid}_{tid}"):
                    cat=st.text_input("Categoría",value=existing_cat)
                    change=st.form_submit_button("Guardar categoría")
                if change:
                    if not cat.strip(): st.error("La categoría no puede quedar vacía.")
                    else:
                        key=(str(saved_cat.iloc[-1]["EquipoTemporada_ID"]) if not saved_cat.empty
                             else "ET-"+hashlib.sha256(f"{sid}|{tid}".encode()).hexdigest()[:18])
                        club_submit("Club_EquipoTemporadas",{"EquipoTemporada_ID":key,"Temporada_ID":sid,"Equipo_ID":tid,"Categoria":cat.strip(),"Estado":"Activa"},f"v81_editcat_{key}")
    with tab_assign:
        if seasons.empty or teams.empty:
            st.info("Primero crea equipos y una temporada.")
        else:
            with st.form("v81_new_pf"):
                sid=st.selectbox("Temporada",seasons["Temporada_ID"].tolist(),format_func=lambda x:_table_labels(seasons,"Temporada_ID","Nombre").get(x,x),key="v81_pf_s")
                tid=st.selectbox("Equipo",teams["Equipo_ID"].tolist(),format_func=lambda x:_table_labels(teams,"Equipo_ID","Nombre").get(x,x),key="v81_pf_t")
                pf_options=club_v82_assignable_users(tables)
                pf=st.selectbox("Usuario del preparador físico o entrenador",pf_options,key="v82_assign_user") if pf_options else ""
                assign=st.form_submit_button("Asignar preparador físico")
            if assign:
                if not pf.strip(): st.error("Indica un usuario de preparador físico.")
                else:
                    exists=assigns[(assigns["Temporada_ID"]==sid)&(assigns["Equipo_ID"]==tid)&(assigns["Usuario_PF"].map(_name)==_name(pf))]
                    key=(str(exists.iloc[-1]["Asignacion_ID"]) if not exists.empty
                         else "A-"+hashlib.sha256(f"{_name(pf)}|{sid}|{tid}".encode()).hexdigest()[:18])
                    club_submit("Club_Asignaciones",{"Asignacion_ID":key,"Usuario_PF":pf.strip(),"Temporada_ID":sid,"Equipo_ID":tid,"Estado":"Activa"},f"v81_assign_{key}")
            if not assigns.empty:
                st.dataframe(assigns[["Usuario_PF","Temporada_ID","Equipo_ID","Estado"]],hide_index=True,use_container_width=True)
            st.caption("La asignación delimita los equipos que gestiona cada PF. La cuenta y su contraseña deben existir previamente en el sistema de acceso.")


def club_v81_create_player(payload: dict, season_id: str, team_id: str, dorsal: str) -> bool:
    """Alta de ficha + inscripción; identificadores persistentes para reintentos."""
    pending = st.session_state.setdefault("v81_pending_player",{
        "player_id":"J-"+uuid4().hex[:12],
        "request_id":uuid4().hex,
    })
    pid=pending["player_id"]
    data=dict(payload)
    data.update({"Jugador_ID":pid,"Estado":"Activo","Actualizado_en":datetime.now().strftime("%Y-%m-%d %H:%M:%S"),"Request_ID":pending["request_id"]+"-player"})
    ins_id="I-"+hashlib.sha256(f"{season_id}|{team_id}|{pid}".encode()).hexdigest()[:18]
    enrol={"Inscripcion_ID":ins_id,"Temporada_ID":season_id,"Equipo_ID":team_id,"Jugador_ID":pid,
           "Dorsal":dorsal,"Estado":"Activa","Actualizado_en":data["Actualizado_en"],"Request_ID":pending["request_id"]+"-enrol"}
    try:
        club_api("create_player",values={"player":data,"enrollment":enrol})
        st.session_state.pop("v81_pending_player",None)
        club_read_all.clear()
        st.success("Futbolista creado e inscrito. Los datos se han guardado en Google Sheets.")
        return True
    except Exception as exc:
        st.error(f"No se pudo confirmar el alta: {exc}")
        st.warning("Antes de repetir la operación, comprueba los datos. El reintento conserva el mismo ID para evitar duplicados.")
        return False


def club_v81_players(tables: dict, username: str) -> None:
    """Nico y PF autorizados: gestionar fichas e inscripciones dentro de su ámbito."""
    state=_record_info(tables)
    seasons,teams,players,entries = [state[x] for x in ["Club_Temporadas","Club_Equipos","Club_Jugadores","Club_Inscripciones"]]
    director=club_v81_is_director(username)
    st.markdown('<div class="section-kicker">Club · Plantilla y fichas</div>',unsafe_allow_html=True)
    st.title("Jugadores por equipo")
    st.caption("Los datos se guardan desde aquí. No se modifica GitHub ni se borran temporadas anteriores.")
    if seasons.empty or teams.empty:
        st.info("Dirección deportiva debe crear primero una temporada y los equipos.")
        return
    s=club_v81_season_options(seasons,"v81_player_season")
    allowed=club_accessible_teams(tables,username,s,director=director)
    cats=club_current(tables,"Club_EquipoTemporadas")
    season_team_ids=set(cats[cats["Temporada_ID"]==s]["Equipo_ID"].tolist())
    allowed=[tid for tid in allowed if tid in season_team_ids]
    if not allowed:
        st.warning("No hay equipos de esta temporada autorizados para tu usuario. Nico debe definir la categoría del equipo y asignarte acceso desde Organización del club.")
        return
    te=st.selectbox("Equipo",allowed,format_func=lambda x:_table_labels(teams,"Equipo_ID","Nombre").get(x,x),key="v81_player_team")
    current=entries[(entries["Temporada_ID"]==s)&(entries["Equipo_ID"]==te)&(entries["Estado"].str.casefold()=="activa")]
    own_ids=set(current["Jugador_ID"].tolist())
    own=players[players["Jugador_ID"].isin(own_ids)].copy()
    roster_tab,add_tab,edit_tab,movements_tab=st.tabs(["Plantilla actual","Añadir jugador","Editar ficha","Inscripciones y bajas"])
    with roster_tab:
        st.metric("Futbolistas inscritos",len(own))
        if own.empty: st.info("Aún no hay jugadores inscritos en este equipo y temporada.")
        else:
            show=own.merge(current[["Jugador_ID","Dorsal"]],on="Jugador_ID",how="left")
            cols=["Nombre","Apellidos","Fecha_nacimiento","Posicion","Lateralidad","Dorsal"]
            st.dataframe(show[[x for x in cols if x in show.columns]].sort_values(["Apellidos","Nombre"]),hide_index=True,use_container_width=True)
        st.caption("Por protección de datos, teléfonos y direcciones no se muestran en la tabla general. Solo se consultan dentro de la ficha autorizada.")
    with add_tab:
        st.markdown("**Nueva ficha e inscripción en el equipo seleccionado**")
        with st.form("v81_new_player_form"):
            a,b=st.columns(2)
            with a: first=st.text_input("Nombre *")
            with b: last=st.text_input("Apellidos *")
            a,b=st.columns(2)
            with a: birth=st.text_input("Fecha de nacimiento",placeholder="AAAA-MM-DD (opcional)")
            with b: user=st.text_input("Usuario de acceso",placeholder="Opcional si ya tiene cuenta")
            a,b=st.columns(2)
            with a: phone=st.text_input("Teléfono",placeholder="Opcional")
            with b: pos=st.selectbox("Posición",["Sin especificar","Portero","Defensa central","Lateral","Carrilero","Mediocentro","Interior","Mediapunta","Extremo","Delantero","Otra"])
            address=st.text_input("Dirección",placeholder="Opcional, datos privados")
            a,b=st.columns(2)
            with a: foot=st.selectbox("Lateralidad",["Sin especificar","Diestro","Zurdo","Ambidiestro"])
            with b: dorsal=st.text_input("Dorsal (para esta temporada)")
            save=st.form_submit_button("Crear futbolista e inscribirlo",type="primary")
        if save:
            full_name=_name(first+" "+last)
            dup=players[(players["Nombre"].map(_name)+" "+players["Apellidos"].map(_name)).str.strip()==full_name]
            if not first.strip() or not last.strip():
                st.error("Nombre y apellidos son obligatorios.")
            elif user.strip() and _name(user) in {_name(u) for u in players["Usuario"] if str(u).strip()}:
                st.error("Ya existe una ficha con ese usuario. Inscríbelo en lugar de crear otro.")
            elif birth.strip() and (pd.isna(pd.to_datetime(birth,format="%Y-%m-%d",errors="coerce"))):
                st.error("Introduce la fecha como AAAA-MM-DD.")
            elif len(phone)>40 or len(address)>300:
                st.error("Teléfono o dirección demasiado largos.")
            elif not dup.empty and (not birth.strip() or birth.strip() in set(dup["Fecha_nacimiento"])):
                st.warning("Ya existe un futbolista con nombre y fecha similares. Comprueba la ficha antes de crear otro.")
            else:
                club_v81_create_player({"Usuario":user.strip(),"Nombre":first.strip(),"Apellidos":last.strip(),
                    "Fecha_nacimiento":birth.strip(),"Posicion":"" if pos=="Sin especificar" else pos,
                    "Telefono":phone.strip(),"Direccion":address.strip(),"Lateralidad":"" if foot=="Sin especificar" else foot},s,te,dorsal.strip())
        st.caption("Crear la ficha no crea automáticamente la contraseña del jugador. La gestión de accesos es independiente y debe configurarse antes de permitirle responder cuestionarios.")
    with edit_tab:
        if own.empty:
            st.info("No hay jugadores para editar en este equipo.")
        else:
            ids=own["Jugador_ID"].tolist()
            labels={r["Jugador_ID"]:f"{r['Nombre']} {r['Apellidos']}".strip() for _,r in own.iterrows()}
            pid=st.selectbox("Selecciona un jugador",ids,format_func=lambda x:labels.get(x,x),key="v81_edit_player_id")
            obj=own[own["Jugador_ID"]==pid].iloc[0]
            with st.form(f"v81_edit_player_{pid}"):
                a,b=st.columns(2)
                with a: first=st.text_input("Nombre",value=str(obj["Nombre"]))
                with b: last=st.text_input("Apellidos",value=str(obj["Apellidos"]))
                a,b=st.columns(2)
                with a: birth=st.text_input("Fecha de nacimiento",value=str(obj["Fecha_nacimiento"]))
                with b: user=st.text_input("Usuario vinculado",value=str(obj["Usuario"]))
                a,b=st.columns(2)
                with a: phone=st.text_input("Teléfono",value=str(obj.get("Telefono","")))
                with b: pos=st.text_input("Posición",value=str(obj["Posicion"]))
                addr=st.text_input("Dirección",value=str(obj.get("Direccion","")))
                lat=st.selectbox("Lateralidad",["","Diestro","Zurdo","Ambidiestro"],
                                 index=(["","Diestro","Zurdo","Ambidiestro"].index(str(obj.get("Lateralidad",""))) if str(obj.get("Lateralidad","")) in ["","Diestro","Zurdo","Ambidiestro"] else 0))
                save=st.form_submit_button("Guardar ficha")
            if save:
                if not first.strip() or not last.strip(): st.error("Nombre y apellidos son obligatorios.")
                elif birth.strip() and pd.isna(pd.to_datetime(birth,format="%Y-%m-%d",errors="coerce")): st.error("Fecha inválida (AAAA-MM-DD).")
                elif user.strip() and any(_name(user)==_name(r["Usuario"]) and str(r["Jugador_ID"])!=pid for _,r in players.iterrows()):
                    st.error("Ese usuario ya está vinculado a otro futbolista.")
                elif len(phone)>40 or len(addr)>300: st.error("Teléfono o dirección demasiado largos.")
                else:
                    club_submit("Club_Jugadores",{"Jugador_ID":pid,"Usuario":user.strip(),"Nombre":first.strip(),"Apellidos":last.strip(),
                        "Fecha_nacimiento":birth.strip(),"Posicion":pos.strip(),"Telefono":phone.strip(),"Direccion":addr.strip(),"Lateralidad":lat,
                        "Estado":"Activo"},f"v81_edit_player_{pid}")
    with movements_tab:
        st.markdown("**Inscribir un jugador que ya existe en el club**")
        selectable=players if director else own
        names={r["Jugador_ID"]:f"{r['Nombre']} {r['Apellidos']}".strip() for _,r in selectable.iterrows()}
        if not director:
            st.caption("Por protección de datos, el PF solo puede modificar la inscripción de futbolistas que ya tiene asignados. Nico gestiona las transferencias entre equipos.")
        with st.form("v81_enroll_existing"):
            pid=st.selectbox("Jugador existente",selectable["Jugador_ID"].tolist(),format_func=lambda x:names.get(x,x)) if not selectable.empty else None
            dorsal=st.text_input("Dorsal")
            op=st.radio("Acción",["Inscribir / actualizar dorsal","Dar de baja de este equipo"],horizontal=True)
            go=st.form_submit_button("Aplicar a esta temporada y equipo")
        if go:
            if not pid: st.error("No hay jugadores disponibles.")
            elif op.startswith("Dar de baja") and pid not in own_ids: st.warning("El jugador no figura inscrito en este equipo.")
            else:
                old_entries=entries[(entries["Temporada_ID"]==s)&(entries["Equipo_ID"]==te)&(entries["Jugador_ID"]==pid)]
                iid=(str(old_entries.iloc[-1]["Inscripcion_ID"]) if not old_entries.empty
                     else "I-"+hashlib.sha256(f"{s}|{te}|{pid}".encode()).hexdigest()[:18])
                club_submit("Club_Inscripciones",{"Inscripcion_ID":iid,"Temporada_ID":s,"Equipo_ID":te,
                    "Jugador_ID":pid,"Dorsal":dorsal.strip(),"Estado":"Baja" if op.startswith("Dar de baja") else "Activa"},f"v81_member_{iid}")
        st.caption("Las bajas no eliminan la ficha del futbolista ni sus registros de temporadas anteriores.")


def director_portal() -> None:
    """Dirección deportiva: acceso completo de lectura, organizado por áreas."""
    with st.sidebar:
        st.markdown("### 🔴 Dirección deportiva")
        section = st.radio("Área", ["Resumen ejecutivo", "Bienestar y TQR", "Carga y RPE",
                                 "Análisis semanal", "Participación TQR y RPE", "Microciclos",
                                 "Jugadores y CMJ", "Temporadas, equipos y minutos",
                                 "Gestión · Temporadas y categorías", "Gestión · Jugadores"],
                           key="director_v8_section")
        st.divider()
    if section in ("Gestión · Temporadas y categorías", "Gestión · Jugadores"):
        show_brand(compact=True)
        if not club_ready():
            st.warning("Primero configura la API privada V8.1 en los Secrets de Streamlit.")
        else:
            try:
                tables=club_read_all()
                if st.button("Actualizar datos del club",key="v81_director_refresh"):
                    club_read_all.clear();st.rerun()
                if section == "Gestión · Temporadas y categorías":
                    club_v81_org(tables,st.session_state["user"])
                else:
                    club_v81_players(tables,st.session_state["user"])
            except Exception as exc:
                st.error(f"No se puede consultar el catálogo del club: {exc}")
        with st.sidebar:
            st.button("Cerrar sesión",on_click=logout,key="v81_director_logout")
        return
    if section != "Resumen ejecutivo":
        director_detailed_screen(section, ROSTER)
        with st.sidebar:
            st.button("Cerrar sesión",on_click=logout,key="director_v8_logout")
        return
    show_brand(compact=True)
    st.markdown('<div class="section-kicker">Dirección deportiva</div>', unsafe_allow_html=True)
    st.title("Resumen ejecutivo · primer equipo")
    st.caption(f"{CLUB} · Usuario: {st.session_state['user']} · {APP_VERSION} · Consulta el resto de equipos en «Temporadas, equipos y minutos»")
    with st.sidebar:
        st.markdown("### 🔴 Dirección deportiva")
        st.caption("Resumen ejecutivo · solo lectura")
        days = st.selectbox("Período", [7,14,28], index=0, format_func=lambda d:f"Últimos {d} días")
        end_date = st.date_input("Fecha de referencia",value=date.today(),key="director_reference_date")
        if st.button("Actualizar datos",use_container_width=True,key="director_refresh"):
            load_data.clear()
            st.rerun()
        st.button("Cerrar sesión",on_click=logout,use_container_width=True)
    try:
        tqr = normalize_tqr(load_data(CSV_TQR_URL))
        rpe = normalize_rpe(load_data(CSV_RPE_URL))
    except Exception as exc:
        st.error("No se pueden obtener los registros de Google Sheets para el resumen.")
        st.caption(f"Detalle técnico: {exc}")
        return
    players = sorted(set(ROSTER))
    sessions, sessions_ready, sessions_error = get_planned_sessions()
    cmj, cmj_ready, cmj_error = get_cmj_records()
    summary = build_director_summary(tqr,rpe,sessions,cmj,players,end_date,days,
                                     sessions_ready,cmj_ready)
    st.caption(f"Del {summary['start']:%d/%m/%Y} al {summary['end']:%d/%m/%Y} ·"
               " Datos registrados, sujetos a actualización de Google Sheets")
    if sessions_error:
        st.warning("La planificación no está accesible. Los indicadores de participación no pueden calcularse.")
    if cmj_error:
        st.caption("Mediciones CMJ no disponibles para este resumen.")

    a,b,c,d=st.columns(4)
    a.metric("Plantilla activa",summary["players_total"])
    b.metric("Sesiones planificadas", summary["sessions_count"] if sessions_ready else "N/D")
    c.metric("Carga RPE registrada",f"{summary['load']:,.0f} UA")
    d.metric("Jugadores con RPE",summary["rpe_players"])
    a,b,c,d=st.columns(4)
    a.metric("Respuestas RPE",summary["rpe_count"])
    b.metric("Respuestas TQR",summary["tqr_count"])
    c.metric("TQR medio",f"{summary['mean_tqr']:.1f}/9" if pd.notna(summary["mean_tqr"]) else "N/D")
    d.metric("Avisos DOMS >= 3",summary["doms_alerts"] if summary["doms_alerts"] is not None else "N/D")

    st.markdown("### Participación en las sesiones")
    left,right=st.columns(2)
    with left:
        label = f"{summary['rpe_coverage']:.0f}%" if summary["rpe_coverage"] is not None else "N/D"
        st.metric("Cumplimiento RPE",label)
        if summary["rpe_expected"]:
            st.progress(summary["rpe_sent"]/summary["rpe_expected"],text=f"{summary['rpe_sent']} de {summary['rpe_expected']} respuestas esperadas")
    with right:
        label = f"{summary['tqr_coverage']:.0f}%" if summary["tqr_coverage"] is not None else "N/D"
        st.metric("Cumplimiento TQR",label)
        if summary["tqr_expected"]:
            st.progress(summary["tqr_sent"]/summary["tqr_expected"],text=f"{summary['tqr_sent']} de {summary['tqr_expected']} respuestas esperadas")
    st.caption("Participación = respuestas recibidas / respuestas esperadas según la planificación; no mide asistencia presencial.")

    st.markdown("### Evolución de la actividad")
    left,right=st.columns([1.7,1])
    with left:
        st.plotly_chart(plot_daily(summary["daily"],f"Carga registrada · últimos {days} días",show_mean=False),
                        use_container_width=True)
    with right:
        st.metric("Variación de carga vs. período anterior",
                  f"{summary['load_change_pct']:+.1f}%" if summary["load_change_pct"] is not None else "N/D")
        st.metric("CMJ realizados",summary["cmj_count"] if cmj_ready else "N/D")
        st.metric("Futbolistas evaluados en CMJ",summary["cmj_players"] if cmj_ready else "N/D")
        st.caption("Las cargas muestran registros recibidos; no se interpretan los días sin respuestas como descanso.")

    st.markdown("### Sesiones y trabajo planificado")
    if summary["events"]:
        table=pd.DataFrame(summary["events"])
        table["Fecha"] = pd.to_datetime(table["Fecha"]).dt.strftime("%d/%m/%Y")
        st.dataframe(table,use_container_width=True,hide_index=True)
    else:
        st.info("No hay sesiones planificadas disponibles para las fechas seleccionadas.")
    st.divider()
    st.markdown("### Informe para dirección deportiva")
    st.caption("El PDF contiene exclusivamente un resumen agregado de actividad, cargas y participación. "
               "No incluye nombres, observaciones individuales ni datos sanitarios detallados.")
    try:
        pdf_data = create_director_pdf(summary)
        st.download_button("Descargar resumen en PDF",data=pdf_data,
                           file_name=f"Resumen_Direccion_Deportiva_{end_date:%Y%m%d}_{days}d.pdf",
                           mime="application/pdf",use_container_width=True,type="primary")
    except ImportError:
        st.error("Falta instalar reportlab en requirements.txt para activar la descarga PDF.")
    except Exception as exc:
        st.error(f"No se ha podido generar el PDF: {exc}")


def staff_portal() -> None:
    show_brand(compact=True)
    st.title("Panel de control · Rendimiento")
    st.caption(f"Bienvenido, {st.session_state['user']} · {date.today().strftime('%d/%m/%Y')}")
    refresh_col, logout_col = st.columns([5, 1])
    with refresh_col:
        st.caption(f"{APP_VERSION} · Google Sheets · caché de lectura de 90 segundos")
    with logout_col:
        st.button("Cerrar sesión", on_click=logout)

    # La gestión multiequipo usa un API privado separado del webhook histórico.
    try:
        allowed_first_team = st.secrets.get("first_team_staff_users", ["Danirodriguez", "Danimoreno", "Manuelcarminati"])
    except Exception:
        allowed_first_team = ["Danirodriguez", "Danimoreno", "Manuelcarminati"]
    legacy_staff = {str(x).strip().casefold() for x in allowed_first_team}
    own_user = str(st.session_state["user"])
    with st.sidebar:
        view_options = (["Primer equipo · Panel de rendimiento"] if own_user.casefold() in legacy_staff else [])
        view_options += ["Club · Jugadores", "Club · Microciclos por equipo", "Club · Partidos y minutos"]
        chosen_area = st.radio("Ámbito de trabajo",view_options,key="staff_v8_area")
    if chosen_area != "Primer equipo · Panel de rendimiento":
        if not club_ready():
            st.info("La gestión central del club aún no está activada. Configura CLUB_API_URL y CLUB_API_TOKEN en Streamlit Secrets. El primer equipo sigue funcionando sin cambios.")
            return
        try:
            tables=club_read_all()
        except Exception as exc:
            st.error(f"No se puede consultar la base del club: {exc}")
            return
        if st.button("Actualizar datos del club",key="club_v8_refresh"):
            club_read_all.clear();st.rerun()
        if chosen_area == "Club · Jugadores":
            club_v81_players(tables,own_user)
        elif chosen_area == "Club · Microciclos por equipo":
            club_sessions_portal(tables,own_user)
        else:
            club_matches_minutes(tables,own_user)
        return

    try:
        raw_tqr = load_data(CSV_TQR_URL)
        raw_rpe = load_data(CSV_RPE_URL)
        tqr = normalize_tqr(raw_tqr)
        rpe = normalize_rpe(raw_rpe)
    except Exception as exc:
        st.error("No se han podido leer las hojas publicadas de Google Sheets.")
        st.caption(f"Detalle técnico: {exc}")
        if st.button("Reintentar carga"):
            load_data.clear()
            st.rerun()
        return

    with st.sidebar:
        st.markdown("### 🔴 Primer equipo")
        section = st.radio("Área", ["Panel de rendimiento", "Jugadores", "Participación RPE", "Participación TQR", "Análisis semanal", "Microciclos"], key="staff_section")

    profiles = load_profiles()
    players = sorted(set(ROSTER) | set(profiles["Usuario"].dropna()))
    # Exjugadores fuera del panel, sin borrar sus respuestas de las hojas.
    tqr = tqr[tqr["Jugador"].map(is_active_player)].copy() if not tqr.empty else tqr.copy()
    rpe = rpe[rpe["Jugador"].map(is_active_player)].copy() if not rpe.empty else rpe.copy()
    rpe = valid_rpe(rpe)
    cmj, cmj_remote, cmj_error = get_cmj_records()
    cmj = cmj[cmj["Jugador"].map(is_active_player)].copy() if not cmj.empty else cmj
    sessions, sessions_ready, sessions_error = get_planned_sessions()
    if section == "Participación RPE":
        participation_panel(rpe,players,sessions,"RPE")
        return
    if section == "Participación TQR":
        participation_panel(tqr,players,sessions,"TQR")
        return
    if section == "Análisis semanal":
        analytics_panel(rpe,tqr,players)
        return
    if section == "Microciclos":
        microcycles_panel(sessions,players,rpe,tqr,sessions_ready,sessions_error)
        return

    if section == "Jugadores":
        profiles = load_profiles()
        players = sorted(set(ROSTER) | set(profiles["Usuario"].dropna()))
        st.subheader("Primer equipo · Gestión de plantilla")
        st.caption("Fichas, carga individual y edición de datos. Los cambios de fichas se exportan a CSV para conservarlos en el repositorio.")
        search = st.text_input("Buscar jugador", placeholder="Usuario, nombre o apellidos")
        filtered = [u for u in players if search.casefold() in
                    (u + " " + player_profile(u, profiles).get("Nombre", "") + " " +
                     player_profile(u, profiles).get("Apellidos", "")).casefold()]
        if not filtered:
            st.info("No hay jugadores que coincidan con la búsqueda.")
            return
        selected = st.selectbox("Seleccionar futbolista", filtered)
        if "profiles_edit" not in st.session_state:
            st.session_state["profiles_edit"] = profiles.copy()
        working = st.session_state["profiles_edit"].copy()
        working["Usuario"] = working["Usuario"].map(canonical_player)
        working = working[working["Usuario"].map(is_active_player)].drop_duplicates("Usuario", keep="last")
        st.session_state["profiles_edit"] = working
        info = player_profile(selected, working)
        name = " ".join(x for x in [info.get("Nombre", ""), info.get("Apellidos", "")] if x).strip() or selected
        st.markdown(f"### {name}")
        profile_tab, performance_tab, edit_tab = st.tabs(["Ficha", "Rendimiento", "Editar ficha"])
        own_rpe = rpe[rpe["Jugador"].astype(str).str.casefold() == selected.casefold()].copy() if not rpe.empty else rpe.copy()
        own_tqr = tqr[tqr["Jugador"].astype(str).str.casefold() == selected.casefold()].copy() if not tqr.empty else tqr.copy()
        with profile_tab:
            a, b, c = st.columns(3)
            a.metric("Edad", age_from_birthdate(info.get("Fecha_nacimiento", "")))
            b.metric("Posición", info.get("Posicion") or "Sin completar")
            c.metric("Dorsal", info.get("Dorsal") or "Sin completar")
            st.write(f"**Nombre:** {info.get('Nombre') or 'Sin completar'}")
            st.write(f"**Apellidos:** {info.get('Apellidos') or 'Sin completar'}")
            st.write(f"**Fecha de nacimiento:** {info.get('Fecha_nacimiento') or 'Sin completar'}")
            st.caption(f"Identificador de acceso: {selected}")
        with performance_tab:
            st.markdown("#### Carga interna · RPE × minutos")
            end_date = st.date_input("Fecha de referencia", value=date.today(), key="player_end_date")
            end_ts = pd.Timestamp(end_date) + pd.Timedelta(days=1) - pd.Timedelta(microseconds=1)
            metrics = st.columns(3)
            for col, window in zip(metrics, (7, 14, 28)):
                cutoff = pd.Timestamp(end_date) - pd.Timedelta(days=window-1)
                window_rpe = own_rpe[(own_rpe["Fecha"] >= cutoff) & (own_rpe["Fecha"] <= end_ts)] if not own_rpe.empty else own_rpe
                col.metric(f"Últimos {window} días", f"{window_rpe['Carga'].sum():.0f} UA", f"{len(window_rpe)} sesiones", delta_color="off")
            a, b, c = st.columns(3)
            a.metric("Sesiones registradas", len(own_rpe))
            b.metric("Carga total histórica", f"{own_rpe['Carga'].sum():.0f} UA" if not own_rpe.empty else "0 UA")
            c.metric("Respuestas de bienestar", len(own_tqr))
            st.markdown("#### Ratio agudo/crónico (ACWR)")
            a7, c28, acwr, level = acwr_metrics(rpe, selected, end_date)
            x1,x2,x3=st.columns(3)
            x1.metric("Aguda · 7 días", f"{a7:,.0f} UA")
            x2.metric("Crónica · 28 días / 4", f"{c28:,.0f} UA")
            x3.metric("ACWR", f"{acwr:.2f}" if acwr is not None else "N/D")
            show_acwr_status(level)
            st.caption("Clasificación descriptiva según el Excel del PF. No predice lesiones.")
            if not own_rpe.empty:
                chart_rpe = own_rpe.copy()
                chart_rpe["Día"] = chart_rpe["Fecha"].dt.date
                daily = chart_rpe.groupby("Día", as_index=False)["Carga"].sum()
                st.plotly_chart(px.bar(daily, x="Día", y="Carga", title="Evolución diaria de la carga interna"), use_container_width=True)
                st.dataframe(own_rpe[["Fecha", "RPE", "Minutos", "Carga", "Tipo", "Observaciones", "ID_Sesion"]].sort_values("Fecha", ascending=False), use_container_width=True, hide_index=True)
            else:
                st.info("No hay sesiones RPE reconocidas para este futbolista. Comprueba la coincidencia del nombre de usuario con Google Sheets.")
            if not own_tqr.empty:
                st.markdown("#### Evolución del bienestar")
                wellness_cols = [c for c in ["TQR", "Sueño", "DOMS", "Estrés"] if c in own_tqr]
                if wellness_cols:
                    st.plotly_chart(plot_wellness(own_tqr.tail(60)),use_container_width=True)
            st.markdown("#### Evolución del salto CMJ")
            if cmj_error:
                st.warning(cmj_error)
            cmj_chart(cmj, selected)
        with edit_tab:
            st.info("La edición se mantiene durante esta sesión. Descarga el CSV y sustituye jugadores.csv en GitHub para guardar los cambios de forma permanente. No modifica Google Sheets ni los registros de carga.")
            with st.form("edit_player_profile"):
                first = st.text_input("Nombre", value=info.get("Nombre", ""))
                last = st.text_input("Apellidos", value=info.get("Apellidos", ""))
                birth = st.text_input("Fecha de nacimiento (DD/MM/AAAA)", value=info.get("Fecha_nacimiento", ""))
                position = st.text_input("Posición", value=info.get("Posicion", ""))
                number = st.text_input("Dorsal", value=info.get("Dorsal", ""))
                save = st.form_submit_button("Aplicar cambios a la plantilla", type="primary")
            if save:
                if birth.strip() and pd.isna(pd.to_datetime(birth, dayfirst=True, errors="coerce")):
                    st.error("La fecha de nacimiento no es válida. Usa DD/MM/AAAA.")
                else:
                    row = {"Usuario": selected, "Nombre": first.strip(), "Apellidos": last.strip(),
                           "Fecha_nacimiento": birth.strip(), "Posicion": position.strip(), "Dorsal": number.strip()}
                    working = working[working["Usuario"].str.casefold() != selected.casefold()].copy()
                    working = pd.concat([working, pd.DataFrame([row])], ignore_index=True)
                    st.session_state["profiles_edit"] = working
                    st.success("Cambios aplicados en esta sesión. Descarga el CSV para conservarlos.")
            st.download_button("Descargar jugadores.csv actualizado",
                               data=st.session_state["profiles_edit"].to_csv(index=False).encode("utf-8-sig"),
                               file_name="jugadores.csv", mime="text/csv", use_container_width=True)
        return

    if tqr.empty and rpe.empty:
        st.info("Las hojas están accesibles, pero aún no hay registros que se puedan interpretar.")
        return

    tqr["Semáforo"] = tqr.apply(semaforo, axis=1) if not tqr.empty else []
    all_players = players
    today = date.today()
    with st.sidebar:
        st.header("Filtros")
        selected_date = st.date_input("Fecha de referencia", value=today)
        player_filter = st.selectbox("Jugador", ["Toda la plantilla"] + all_players)
        days = st.selectbox("Ventana de carga", [7, 14, 28], index=1, format_func=lambda x: f"Últimos {x} días")
        if st.button("Actualizar datos", use_container_width=True):
            load_data.clear()
            st.rerun()

    ref = pd.Timestamp(selected_date) + pd.Timedelta(days=1) - pd.Timedelta(seconds=1)
    start = ref - pd.Timedelta(days=days-1)
    recent_tqr = tqr[(tqr["Fecha"] >= start) & (tqr["Fecha"] <= ref)] if not tqr.empty else tqr
    recent_rpe = rpe[(rpe["Fecha"] >= start) & (rpe["Fecha"] <= ref)] if not rpe.empty else rpe
    if player_filter != "Toda la plantilla":
        recent_tqr = recent_tqr[recent_tqr["Jugador"] == player_filter]
        recent_rpe = recent_rpe[recent_rpe["Jugador"] == player_filter]

    latest = (recent_tqr.sort_values("Fecha").groupby("Jugador", as_index=False).tail(1)
              if not recent_tqr.empty else pd.DataFrame())
    red_count = int(latest["Semáforo"].str.startswith("🔴").sum()) if not latest.empty else 0
    yellow_count = int(latest["Semáforo"].str.startswith("🟡").sum()) if not latest.empty else 0
    responses_today = int((recent_tqr["Fecha"].dt.date == selected_date).sum()) if not recent_tqr.empty else 0
    total_load = float(recent_rpe["Carga"].sum()) if not recent_rpe.empty else 0.0
    avg_tqr = float(latest["TQR"].mean()) if not latest.empty else float("nan")

    st.subheader("Vista rápida")
    k1, k2, k3, k4 = st.columns(4)
    k1.metric("Respuestas de bienestar", len(recent_tqr), f"{responses_today} en la fecha elegida")
    k2.metric("Jugadores en rojo", red_count, "Revisar individualmente")
    k3.metric("TQR medio más reciente", "—" if pd.isna(avg_tqr) else f"{avg_tqr:.1f}/9")
    k4.metric(f"Carga acumulada · {days} días", f"{total_load:,.0f} UA".replace(",", "."))

    if not recent_rpe.empty:
        st.markdown("### Pulso de la plantilla")
        a,b=st.columns([1.5,1])
        with a:
            by_day=recent_rpe.assign(Día=recent_rpe["Fecha"].dt.normalize()).groupby("Día",as_index=False)["Carga"].sum()
            st.plotly_chart(plot_daily(by_day,"Carga diaria · plantilla"),use_container_width=True)
        with b:
            types=recent_rpe.groupby("Tipo",as_index=False)["Carga"].sum().sort_values("Carga",ascending=False)
            fig=px.pie(types,values="Carga",names="Tipo",hole=.68,
                       color_discrete_sequence=[RED,"#f07584","#7e2335","#b88492","#d3a0a9","#754952"])
            fig.update_layout(title="Distribución de carga por tipo",showlegend=True)
            fig.update_traces(textinfo="percent",hovertemplate="%{label}: %{value:,.0f} UA<extra></extra>")
            st.plotly_chart(chart_style(fig),use_container_width=True)

    tab1, tab2, tab3, tab4 = st.tabs(
        ["🚦 Bienestar diario", "🏃 Carga interna", "📈 Evolución individual", "📋 Datos y exportación"]
    )
    with tab1:
        st.subheader("Última respuesta disponible por jugador")
        if latest.empty:
            st.info("No hay respuestas de bienestar en el periodo seleccionado.")
        else:
            view = latest[["Jugador", "Fecha", "TQR", "Sueño", "DOMS", "Estrés", "Zona", "Semáforo"]].copy()
            view["Fecha"] = view["Fecha"].dt.strftime("%d/%m/%Y %H:%M")
            view = view.sort_values(["Semáforo", "TQR"], ascending=[True, True])
            st.dataframe(view, use_container_width=True, hide_index=True)
            st.caption("Semáforo rojo exclusivamente si DOMS ≥ 3. TQR bajo o molestias no activan por sí solos el rojo; se consultan en sus columnas. No es diagnóstico médico.")
            if red_count:
                st.warning(f"Hay {red_count} jugador(es) que requieren revisión individual antes de decidir la carga.")
            if not recent_tqr.empty:
                daily = recent_tqr.groupby(recent_tqr["Fecha"].dt.date).agg(
                    TQR_medio=("TQR", "mean"), Respuestas=("Jugador", "nunique")
                ).reset_index(names="Fecha")
                fig=px.line(daily,x="Fecha",y="TQR_medio",markers=True,
                            color_discrete_sequence=[RED],title="Evolución del TQR medio")
                fig.update_traces(line_width=3,marker_size=8)
                st.plotly_chart(chart_style(fig),use_container_width=True)
    with tab2:
        st.subheader("Carga interna (RPE × duración)")
        if recent_rpe.empty:
            st.info("No hay cargas en el periodo seleccionado.")
        else:
            daily_load = recent_rpe.groupby(recent_rpe["Fecha"].dt.date, as_index=False).agg(
                Carga=("Carga", "sum"), Sesiones=("Jugador", "count"), RPE_medio=("RPE", "mean")
            ).rename(columns={"Fecha": "Día"})
            st.plotly_chart(plot_daily(daily_load,"Carga interna registrada por día"),use_container_width=True)
            per_player = recent_rpe.groupby("Jugador", as_index=False).agg(
                Carga_total=("Carga", "sum"), Minutos=("Minutos", "sum"), Sesiones=("Carga", "count"),
                RPE_medio=("RPE", "mean")
            ).sort_values("Carga_total", ascending=False)
            st.dataframe(per_player, use_container_width=True, hide_index=True)
            with st.expander("Observaciones individuales de RPE", expanded=True):
                obs = recent_rpe.copy()
                obs = obs[obs["Observaciones"].astype(str).str.strip().ne("")]
                if obs.empty:
                    st.info("No hay observaciones RPE registradas en este periodo.")
                else:
                    st.dataframe(obs[["Fecha","Jugador","Tipo","RPE","Minutos","Observaciones"]]
                                 .sort_values("Fecha",ascending=False),hide_index=True,use_container_width=True)
            st.caption("UA = RPE de la sesión × minutos. Comparar tendencias del mismo jugador es más útil que interpretar un valor aislado.")
    with tab3:
        st.subheader("Histórico de un jugador")
        if not all_players:
            st.info("No hay jugadores en los registros.")
        else:
            chosen = st.selectbox("Selecciona jugador para el histórico", all_players, key="history_player")
            ptqr = tqr[tqr["Jugador"] == chosen].sort_values("Fecha") if not tqr.empty else pd.DataFrame()
            prpe = rpe[rpe["Jugador"] == chosen].sort_values("Fecha") if not rpe.empty else pd.DataFrame()
            left, right = st.columns(2)
            with left:
                st.markdown("**Bienestar**")
                if not ptqr.empty:
                    st.plotly_chart(plot_wellness(ptqr.tail(60)),use_container_width=True)
                else:
                    st.info("Sin datos de bienestar.")
            with right:
                st.markdown("**Carga interna**")
                if not prpe.empty:
                    prpe_daily=prpe.assign(Día=prpe["Fecha"].dt.normalize()).groupby("Día",as_index=False)["Carga"].sum()
                    st.plotly_chart(plot_daily(prpe_daily,"Carga interna individual"),use_container_width=True)
                else:
                    st.info("Sin datos de carga.")
            if not ptqr.empty and not prpe.empty:
                st.markdown("**Contexto reciente**")
                st.write(f"Último TQR: {ptqr.iloc[-1]['TQR'] if pd.notna(ptqr.iloc[-1]['TQR']) else 'sin dato'} · "
                         f"Última respuesta: {ptqr.iloc[-1]['Fecha']:%d/%m/%Y %H:%M}")
                st.write(f"Última carga registrada: {prpe.iloc[-1]['Carga']:.0f} UA · "
                         f"{prpe.iloc[-1]['Fecha']:%d/%m/%Y %H:%M}")
            if not prpe.empty:
                st.markdown("**Observaciones registradas en RPE**")
                obs = prpe[prpe["Observaciones"].astype(str).str.strip().ne("")]
                if obs.empty:
                    st.caption("No hay comentarios de este jugador.")
                else:
                    st.dataframe(obs[["Fecha","Tipo","Observaciones"]].sort_values("Fecha",ascending=False),
                                 hide_index=True,use_container_width=True)
            st.divider()
            st.markdown("### Seguimiento CMJ · salto vertical")
            if cmj_error:
                st.warning(cmj_error)
            cmj_chart(cmj, chosen)
            cmj_staff_entry(cmj, chosen, cmj_remote)
    with tab4:
        st.subheader("Registros del periodo")
        c1, c2 = st.columns(2)
        with c1:
            st.markdown("**Bienestar (TQR)**")
            st.dataframe(recent_tqr.sort_values("Fecha", ascending=False), use_container_width=True, hide_index=True)
            st.download_button("Descargar TQR CSV", recent_tqr.to_csv(index=False).encode("utf-8-sig"),
                               file_name="control_tqr.csv", mime="text/csv", use_container_width=True)
        with c2:
            st.markdown("**Carga (RPE)**")
            st.dataframe(recent_rpe.sort_values("Fecha", ascending=False), use_container_width=True, hide_index=True)
            st.download_button("Descargar RPE CSV", recent_rpe.to_csv(index=False).encode("utf-8-sig"),
                               file_name="control_rpe.csv", mime="text/csv", use_container_width=True)


# V8.2: inicio de sesión y vistas organizadas por rol al final del archivo.
# ========================= V8.2 · USUARIOS, ALCANCE Y MIGRACIÓN =========================
# No modifica las respuestas históricas; normaliza la vista por equipo/temporada.

ROLE_DIRECTOR = "Director deportivo"
ROLE_PF = "Preparador físico"
ROLE_COACH = "Entrenador"
ROLE_PLAYER = "Jugador"
ROLE_LIST = [ROLE_DIRECTOR, ROLE_PF, ROLE_COACH, ROLE_PLAYER]


def club_v82_user_rows(tables: dict | None = None) -> pd.DataFrame:
    if tables is None:
        if not club_ready():
            return pd.DataFrame(columns=CLUB_TABLE_SCHEMAS["Club_Usuarios"])
        tables = club_read_all()
    return club_current(tables, "Club_Usuarios", active_only=False)


def club_v82_profile(username: str, tables: dict | None = None) -> dict | None:
    users=club_v82_user_rows(tables)
    if users.empty: return None
    matching=users[users["Usuario"].map(_name).eq(_name(username))]
    return matching.iloc[-1].to_dict() if not matching.empty else None


def club_v82_role(username: str, tables: dict | None = None) -> str:
    row=club_v82_profile(username,tables)
    if row:
        if row.get("Estado") != "Activo": return "Bloqueado"
        return str(row.get("Rol",""))
    if _name(username) in {_name(x) for x in get_directors()}: return ROLE_DIRECTOR
    if _name(username) in {_name(x) for x in get_staff()}: return ROLE_PF
    if is_active_player(username) or club_login_active(username): return ROLE_PLAYER
    return "Bloqueado"


def club_v82_assignable_users(tables: dict) -> list[str]:
    users=club_v82_user_rows(tables)
    new=users[(users["Estado"]=="Activo") & users["Rol"].isin([ROLE_PF,ROLE_COACH])]["Usuario"].tolist() if not users.empty else []
    legacy=[s for s in get_staff() if s.casefold() not in get_directors()]
    return sorted(set(new+legacy),key=str.casefold)


def club_v82_hash_password(raw: str) -> str:
    if len(raw)<12: raise ValueError("La clave debe tener al menos 12 caracteres.")
    salt=pysecrets.token_bytes(16)
    rounds=260000
    result=hashlib.pbkdf2_hmac("sha256",raw.encode("utf-8"),salt,rounds)
    return f"pbkdf2_sha256${rounds}${base64.urlsafe_b64encode(salt).decode()}${base64.urlsafe_b64encode(result).decode()}"


def club_v82_check_password(raw: str, stored: str) -> bool:
    try:
        scheme,iters,salt,expected=stored.split("$")
        if scheme!="pbkdf2_sha256" or not 100000<=int(iters)<=600000: return False
        actual=hashlib.pbkdf2_hmac("sha256",raw.encode("utf-8"),base64.urlsafe_b64decode(salt),int(iters))
        return hmac.compare_digest(actual,base64.urlsafe_b64decode(expected))
    except (ValueError,TypeError):
        return False


def club_v82_login() -> None:
    _, center, _ = st.columns([1,1.3,1])
    with center:
        show_brand()
        st.subheader("Acceso a la plataforma del club")
        with st.form("login_v82"):
            username=st.text_input("Usuario").strip()
            password=st.text_input("Contraseña",type="password")
            submitted=st.form_submit_button("Entrar",type="primary",use_container_width=True)
        if not submitted:return
        legacy_users=get_users()
        lookup=next((key for key in legacy_users if _name(key)==_name(username)),username)
        verified_legacy=lookup in legacy_users and hmac.compare_digest(legacy_users[lookup],password)
        account=None
        if club_ready():
            try:
                account=club_v82_profile(username)
            except Exception:
                if not verified_legacy:
                    st.error("No se pudo verificar el acceso en la base privada del club.")
                    return
                st.warning("No se pudo comprobar el estado de los usuarios. Contacta con el responsable.")
                return
        if account:
            if account["Estado"] != "Activo":
                st.error("La cuenta está bloqueada. Contacta con dirección deportiva.")
                return
            if account["Password_Hash"]:
                verified=club_v82_check_password(password,str(account["Password_Hash"]))
            else:
                verified=verified_legacy
            role=account["Rol"]
            user=account["Usuario"]
        else:
            verified=verified_legacy
            role=club_v82_role(lookup)
            user=lookup
        if not verified or role not in ROLE_LIST:
            st.error("Usuario o contraseña incorrectos, o cuenta no habilitada.")
            return
        # Los jugadores nuevos deben contar con ficha e inscripción (no basta darles contraseña).
        if role==ROLE_PLAYER and not (is_active_player(user) or club_login_active(user)):
            st.error("El futbolista todavía no tiene una inscripción activa.")
            return
        st.session_state["user"]=user
        st.session_state["role"]=role
        st.rerun()


def club_v82_scope(tables: dict, username: str, *, key_prefix: str="v82") -> dict | None:
    seasons=club_current(tables,"Club_Temporadas",active_only=False)
    teams=club_current(tables,"Club_Equipos",active_only=False)
    cats=club_current(tables,"Club_EquipoTemporadas",active_only=False)
    if seasons.empty or teams.empty or cats.empty:
        st.info("La dirección deportiva debe crear la temporada, el equipo y su categoría.")
        return None
    director=club_v82_role(username,tables)==ROLE_DIRECTOR
    with st.sidebar:
        st.markdown("### Filtros de club")
        season_ids=seasons.sort_values("Fecha_inicio",ascending=False)["Temporada_ID"].tolist()
        active=club_v81_active_season(seasons)
        sid=st.selectbox("Temporada",season_ids,index=season_ids.index(active) if active in season_ids else 0,
            format_func=lambda x:_table_labels(seasons,"Temporada_ID","Nombre").get(x,x),key=key_prefix+"_season")
        allowed=set(club_accessible_teams(tables,username,sid,director=director))
        available=cats[(cats["Temporada_ID"]==sid)&cats["Estado"].str.casefold().eq("activa")]
        available=available[available["Equipo_ID"].isin(allowed)]
        if available.empty:
            st.warning("No tienes equipos o categorías asignados para esta temporada.")
            return {"season_id":sid,"season_name":_table_labels(seasons,"Temporada_ID","Nombre").get(sid,sid),"teams":set(),"team":"*","category":"", "is_director":director}
        categories=sorted(set(available["Categoria"].astype(str)))
        category_options=["Todas las categorías"]+categories
        cat=st.selectbox("Categoría",category_options,key=key_prefix+"_category")
        if cat!="Todas las categorías": available=available[available["Categoria"]==cat]
        team_ids=available["Equipo_ID"].tolist()
        tlabels=_table_labels(teams,"Equipo_ID","Nombre")
        team_options=["*"]+team_ids if len(team_ids)>1 else team_ids
        selected=st.selectbox("Equipo",team_options,format_func=lambda x:"Todos los equipos permitidos" if x=="*" else tlabels.get(x,x),key=key_prefix+"_team")
        team_set=set(team_ids if selected=="*" else [selected])
    return {"season_id":sid,"season_name":_table_labels(seasons,"Temporada_ID","Nombre").get(sid,sid),
      "teams":team_set,"team":selected,"category":cat,"is_director":director}


def club_v82_players_scope(tables: dict, scope: dict) -> pd.DataFrame:
    state=_record_info(tables)
    mem=state["Club_Inscripciones"]
    mem=mem[(mem["Temporada_ID"]==scope["season_id"])&mem["Equipo_ID"].isin(scope["teams"])&mem["Estado"].str.casefold().eq("activa")]
    return state["Club_Jugadores"][state["Club_Jugadores"]["Jugador_ID"].isin(mem["Jugador_ID"])].copy()


def club_v82_is_legacy_scope(tables: dict,scope: dict) -> bool:
    labels=_table_labels(club_current(tables,"Club_Equipos",active_only=False),"Equipo_ID","Nombre")
    # Registros sin etiquetar: solo primer equipo y temporada histórica 2026/27.
    return bool(scope["season_name"].strip() in ("2026/27","2026/2027") and
        any(_name(labels.get(t,""))=="primer equipo" for t in scope["teams"]))


def club_v82_filter_form(frame:pd.DataFrame,tables:dict,scope:dict) -> pd.DataFrame:
    if frame.empty or not scope["teams"]: return frame.iloc[0:0].copy()
    data=frame.copy()
    if "Equipo_ID" not in data: data["Equipo_ID"]=""
    if "Temporada_ID" not in data: data["Temporada_ID"]=""
    tagged=data["Equipo_ID"].fillna("").astype(str).str.strip().ne("")
    match=tagged & data["Equipo_ID"].isin(scope["teams"]) & data["Temporada_ID"].eq(scope["season_id"])
    if club_v82_is_legacy_scope(tables,scope):
        # Solo usuarios históricos inscritos en Primer equipo; los nombres sin contexto
        # no pueden asignarse automáticamente a categorías distintas.
        players=club_v82_players_scope(tables,scope)
        first_team_users={_name(u) for u in players["Usuario"] if is_active_player(u)}
        season=club_current(tables,"Club_Temporadas",active_only=False)
        selected=season[season["Temporada_ID"]==scope["season_id"]]
        if not selected.empty:
            s=selected.iloc[0];dates=pd.to_datetime(data["Fecha"],errors="coerce").dt.date
            date_ok=dates.between(date.fromisoformat(s["Fecha_inicio"]),date.fromisoformat(s["Fecha_fin"]))
            match=match | (~tagged & date_ok & data["Jugador"].map(_name).isin(first_team_users))
    return data[match].copy()


def club_v82_scope_sessions(tables:dict,scope:dict) -> pd.DataFrame:
    source=club_current(tables,"Club_Sesiones",active_only=False)
    return source[(source["Temporada_ID"]==scope["season_id"])&source["Equipo_ID"].isin(scope["teams"])&source["Estado"].str.casefold().eq("activa")].copy()


def club_v82_legacy_sessions(tables:dict,scope:dict) -> pd.DataFrame:
    # Las sesiones antiguas solo corresponden al Primer equipo.
    if not club_v82_is_legacy_scope(tables,scope): return pd.DataFrame(columns=SESSION_COLS)
    data,ready,error=get_planned_sessions()
    return data if ready else pd.DataFrame(columns=SESSION_COLS)


def club_v82_sessions_for_summary(tables:dict,scope:dict,players:list[str]) -> pd.DataFrame:
    raw=club_v82_scope_sessions(tables,scope)
    p=club_current(tables,"Club_Jugadores",active_only=False)
    usernames={str(r["Jugador_ID"]):str(r["Usuario"]) for _,r in p.iterrows()}
    result=[]
    for _,r in raw.iterrows():
        expected=[usernames.get(pid,"") for pid in str(r["Esperados_ID"]).split("|") if pid]
        result.append({"ID_Sesion":r["ID_Sesion"],"Fecha":r["Fecha"],"Tipo":r["Tipo"],"Etiqueta":r["Etiqueta"],"Rival":r["Rival"],
                       "Notas":r["Notas"],"Esperados":"|".join(u for u in expected if u),"Estado":r["Estado"]})
    if result:return pd.DataFrame(result)
    # En cuanto existen sesiones de club para el equipo, no mezclarlas con planificación antigua.
    if club_v82_is_legacy_scope(tables,scope):return club_v82_legacy_sessions(tables,scope)
    return pd.DataFrame(columns=SESSION_COLS)


def club_v82_user_management(tables:dict, username:str) -> None:
    if club_v82_role(username,tables)!=ROLE_DIRECTOR:
        st.error("Solo dirección deportiva puede gestionar cuentas y permisos.");return
    state=_record_info(tables)
    users=club_v82_user_rows(tables)
    seasons=state["Club_Temporadas"];teams=state["Club_Equipos"]
    registrations=state["Club_Inscripciones"];players=state["Club_Jugadores"]
    st.title("Usuarios y permisos")
    st.caption("Las nuevas contraseñas se guardan como hashes PBKDF2, no como texto. Las cuentas antiguas pueden seguir verificándose con Secrets durante la migración.")
    existing_names=set(users["Usuario"].map(_name)) if not users.empty else set()
    if not users.empty:
        view=users[["Usuario","Rol","Estado"]].sort_values("Usuario")
        st.dataframe(view,use_container_width=True,hide_index=True)
    if seasons.empty or teams.empty:
        st.info("Primero crea una temporada y un equipo.");return
    season=club_v81_season_options(seasons,"v82_user_s")
    names=_table_labels(teams,"Equipo_ID","Nombre")
    cats=state["Club_EquipoTemporadas"]
    valid_teams=cats[cats["Temporada_ID"].eq(season)]["Equipo_ID"].tolist()
    if not valid_teams:
        st.info("Primero vincula equipos a esta temporada.");return
    tab_new,tab_existing,tab_assign=st.tabs(["Crear usuario","Editar o bloquear cuenta","Permisos por equipo"])
    with tab_new:
        st.markdown("**Alta de usuario**")
        mode=st.radio("Origen de la cuenta",["Nueva cuenta (contraseña privada)","Cuenta actual de Secrets"],horizontal=True,key="v82_origin")
        role=st.selectbox("Rol",ROLE_LIST,index=1,key="v82_new_role")
        team=st.selectbox("Equipo y categoría de destino",valid_teams,format_func=lambda x:names.get(x,x),key="v82_new_account_team")
        with st.form("v82_new_account"):
            if mode.startswith("Cuenta actual"):
                available=[u for u in get_users() if _name(u) not in existing_names]
                account=st.selectbox("Usuario existente",available) if available else ""
                password=""
            elif role==ROLE_PLAYER:
                candidates=players[players["Jugador_ID"].isin(registrations[(registrations["Temporada_ID"]==season)&registrations["Equipo_ID"].eq(team)&registrations["Estado"].eq("Activa")]["Jugador_ID"])]
                candidates=candidates[candidates["Usuario"].astype(str).str.strip().ne("")]
                options=candidates["Usuario"].tolist()
                account=st.selectbox("Jugador inscrito con usuario vinculado",options) if options else ""
                password=st.text_input("Contraseña inicial (mín. 12 caracteres)",type="password")
            else:
                account=st.text_input("Nombre de usuario nuevo")
                password=st.text_input("Contraseña inicial (mín. 12 caracteres)",type="password")
            submit=st.form_submit_button("Crear acceso",type="primary")
        if submit:
            if not account.strip(): st.error("Selecciona o escribe el usuario.")
            elif _name(account) in existing_names: st.error("Ese usuario ya existe en Club_Usuarios.")
            elif mode.startswith("Cuenta actual") and role in (ROLE_PF,ROLE_COACH,ROLE_DIRECTOR) and is_active_player(account):
                st.error("No conviertas una cuenta de futbolista en cuenta de staff. Crea un usuario distinto.")
            elif mode.startswith("Cuenta actual") and role==ROLE_PLAYER and not club_login_active(account):
                st.error("El jugador debe estar inscrito antes de activar el acceso.")
            elif mode.startswith("Nueva") and _name(account) in {_name(u) for u in get_users()}:
                st.error("Este usuario ya tiene una cuenta en Secrets. Utiliza 'Cuenta actual de Secrets'.")
            else:
                try:
                    hashpw="" if mode.startswith("Cuenta actual") else club_v82_hash_password(password)
                    uid="U-"+hashlib.sha256(_name(account).encode()).hexdigest()[:20]
                    added=club_submit("Club_Usuarios",{"Usuario_ID":uid,"Usuario":account.strip(),"Rol":role,
                        "Estado":"Activo","Password_Hash":hashpw},"v82_account_"+uid)
                    if added:
                        # Si es PF/entrenador, la asignación del equipo es independiente y revocable.
                        if role in (ROLE_PF,ROLE_COACH):
                            assign_id="A-"+hashlib.sha256(f"{_name(account)}|{season}|{team}".encode()).hexdigest()[:18]
                            club_submit("Club_Asignaciones",{"Asignacion_ID":assign_id,"Usuario_PF":account,
                                "Temporada_ID":season,"Equipo_ID":team,"Estado":"Activa"},"v82_role_assignment_"+assign_id)
                        elif role==ROLE_PLAYER:
                            st.info("El jugador accede únicamente a sus inscripciones de Club_Inscripciones. Revisa que coincide la cuenta con Club_Jugadores.Usuario.")
                        st.success("Acceso creado. Comunica la contraseña por un canal privado; no se puede recuperar desde Google Sheets.")
                except ValueError as exc:st.error(str(exc))
    with tab_existing:
        if users.empty:st.info("Aún no hay cuentas de gestión creadas.")
        else:
            selected=st.selectbox("Cuenta",users["Usuario"].tolist(),key="v82_edit_account")
            old=users[users["Usuario"]==selected].iloc[0].to_dict()
            with st.form("v82_change_account"):
                role=st.selectbox("Rol actualizado",ROLE_LIST,index=ROLE_LIST.index(old["Rol"]) if old["Rol"] in ROLE_LIST else 1)
                status=st.selectbox("Estado",["Activo","Bloqueado"],index=0 if old["Estado"]=="Activo" else 1)
                pw=st.text_input("Nueva contraseña (en blanco = mantener)",type="password")
                confirm=st.checkbox("Confirmo el cambio de permisos")
                submit=st.form_submit_button("Guardar permisos")
            if submit:
                if not confirm:st.error("Confirma el cambio de permisos.")
                elif _name(selected)==_name(username) and (status!="Activo" or role!=ROLE_DIRECTOR):
                    st.error("No puedes quitarte a ti mismo el acceso de dirección deportiva.")
                else:
                    try:
                        credentials=club_v82_hash_password(pw) if pw else old["Password_Hash"]
                        club_submit("Club_Usuarios",{"Usuario_ID":old["Usuario_ID"],"Usuario":selected,"Rol":role,
                             "Estado":status,"Password_Hash":credentials},"v82_user_edit_"+old["Usuario_ID"])
                    except ValueError as exc:st.error(str(exc))
    with tab_assign:
        eligible=club_v82_assignable_users(tables)
        if not eligible: st.info("Primero crea usuarios PF/Entrenador o vincula los actuales.")
        else:
            with st.form("v82_assign_staff"):
                user=st.selectbox("Usuario con rol PF/Entrenador",eligible)
                team=st.selectbox("Equipo autorizado",valid_teams,format_func=lambda x:names.get(x,x))
                action=st.radio("Acción",["Conceder acceso","Revocar acceso"],horizontal=True)
                assign=st.form_submit_button("Guardar asignación")
            if assign:
                id_="A-"+hashlib.sha256(f"{_name(user)}|{season}|{team}".encode()).hexdigest()[:18]
                club_submit("Club_Asignaciones",{"Asignacion_ID":id_,"Usuario_PF":user,"Temporada_ID":season,
                    "Equipo_ID":team,"Estado":"Activa" if action.startswith("Conceder") else "Revocada"},"v82_permissions_"+id_)
        links=state["Club_Asignaciones"]
        if not links.empty:
            data=links[links["Temporada_ID"]==season][["Usuario_PF","Equipo_ID","Estado"]].copy()
            data["Equipo_ID"]=data["Equipo_ID"].map(lambda x:names.get(x,x))
            st.dataframe(data.rename(columns={"Equipo_ID":"Equipo"}),hide_index=True,use_container_width=True)


def club_v82_operational(tables:dict,scope:dict,username:str,section:str) -> None:
    role=club_v82_role(username,tables)
    director=role==ROLE_DIRECTOR
    editor=role in (ROLE_DIRECTOR,ROLE_PF)
    players=club_v82_players_scope(tables,scope)
    player_names=sorted(set(players["Usuario"].astype(str))-{''},key=str.casefold)
    with st.sidebar:
        end=st.date_input("Fecha de referencia",value=date.today(),key="v82_reference_date")
        days=st.selectbox("Ventana temporal (días)",[7,14,28,90],index=1,key="v82_days")
        if st.button("Actualizar consulta",key="v82_refresh"):
            load_data.clear();club_read_all.clear();st.rerun()
    st.caption(f"Temporada {scope['season_name']} · {scope['category']} · {len(scope['teams'])} equipo(s) · datos según permisos de acceso")
    if not scope["teams"]:
        st.warning("No hay equipos disponibles para esta selección.");return
    try:
        tqr=club_v82_filter_form(normalize_tqr(load_data(CSV_TQR_URL)),tables,scope)
        rpe=valid_rpe(club_v82_filter_form(normalize_rpe(load_data(CSV_RPE_URL)),tables,scope))
    except Exception as exc:
        st.error(f"No se pudieron leer los datos TQR/RPE: {exc}");return
    start=pd.Timestamp(end)-pd.Timedelta(days=days-1)
    stop=pd.Timestamp(end)+pd.Timedelta(days=1)
    now_rpe=rpe[(rpe["Fecha"]>=start)&(rpe["Fecha"]<stop)] if not rpe.empty else rpe
    now_tqr=tqr[(tqr["Fecha"]>=start)&(tqr["Fecha"]<stop)] if not tqr.empty else tqr
    sessions=club_v82_sessions_for_summary(tables,scope,player_names)
    if section=="Resumen ejecutivo":
        try:cmj,cmj_available,cmj_error=get_cmj_records()
        except Exception:cmj=pd.DataFrame(columns=["Fecha","Jugador"]);cmj_available=False
        cmj = cmj[cmj["Jugador"].map(_name).isin({_name(x) for x in player_names})] if club_v82_is_legacy_scope(tables,scope) and not cmj.empty else cmj.iloc[0:0]
        summary=build_director_summary(tqr,rpe,sessions,cmj,player_names,end,days,True,cmj_available)
        tlabels=_table_labels(club_current(tables,"Club_Equipos",active_only=False),"Equipo_ID","Nombre")
        summary["scope_label"]=(scope["season_name"]+" · "+scope["category"]+" · "+", ".join(tlabels.get(t,t) for t in sorted(scope["teams"])))
        a,b,c,d=st.columns(4)
        a.metric("Jugadores inscritos",summary["players_total"]);b.metric("Sesiones planificadas",summary["sessions_count"])
        c.metric("Carga registrada",f"{summary['load']:,.0f} UA");d.metric("Respuestas RPE",summary["rpe_count"])
        e,f,g,h=st.columns(4)
        e.metric("Cuestionarios TQR",summary["tqr_count"])
        f.metric("TQR medio",f"{summary['mean_tqr']:.1f}" if pd.notna(summary["mean_tqr"]) else "N/D")
        g.metric("Participación RPE",f"{summary['rpe_coverage']:.0f}%" if summary["rpe_coverage"] is not None else "N/D")
        h.metric("Participación TQR",f"{summary['tqr_coverage']:.0f}%" if summary["tqr_coverage"] is not None else "N/D")
        st.plotly_chart(plot_daily(summary["daily"],"Carga interna de la selección",show_mean=False),use_container_width=True)
        if summary["events"]:st.dataframe(pd.DataFrame(summary["events"]),hide_index=True,use_container_width=True)
        if director:
            try:
                pdf=create_director_pdf(summary)
                st.download_button("Descargar resumen PDF",pdf,file_name=f"Resumen_{scope['season_name'].replace('/','-')}_{end:%Y%m%d}.pdf",mime="application/pdf")
            except Exception as exc:st.warning(f"Informe PDF no disponible: {exc}")
        st.caption("Los cuestionarios sin equipo de origen solo se atribuyen al Primer equipo histórico de 2026/27.")
    elif section=="Bienestar y TQR":
        st.subheader("Bienestar diario")
        if now_tqr.empty:st.info("No hay respuestas TQR para esta selección.")
        else:
            latest=now_tqr.sort_values("Fecha").drop_duplicates("Jugador",keep="last").copy()
            latest["Semáforo"]=latest.apply(semaforo,axis=1)
            st.dataframe(latest[["Fecha","Jugador","TQR","Sueño","DOMS","Estrés","Zona","Semáforo"]],hide_index=True,use_container_width=True)
            st.plotly_chart(plot_wellness(now_tqr),use_container_width=True)
    elif section=="Carga y RPE":
        st.subheader("Carga interna por equipo")
        if now_rpe.empty:st.info("No hay registros RPE para esta selección.")
        else:
            st.metric("Carga total",f"{now_rpe['Carga'].sum():,.0f} UA")
            daily=now_rpe.assign(Día=now_rpe["Fecha"].dt.normalize()).groupby("Día",as_index=False)["Carga"].sum()
            st.plotly_chart(plot_daily(daily,"Carga registrada"),use_container_width=True)
            st.dataframe(now_rpe[["Fecha","Jugador","Tipo","RPE","Minutos","Carga","Observaciones"]].sort_values("Fecha",ascending=False),hide_index=True,use_container_width=True)
    elif section=="Análisis semanal":
        if player_names: analytics_panel(rpe,tqr,player_names)
        else: st.info("Todavía no hay jugadores inscritos en la selección.")
    elif section in ("Participación TQR y RPE", "Participación TQR", "Participación RPE"):
        kind = ("TQR" if section=="Participación TQR" else
                "RPE" if section=="Participación RPE" else
                st.radio("Cuestionario",["TQR","RPE"],horizontal=True,key="v82_part_kind"))
        st.subheader(f"Participación · {kind}")
        if sessions.empty:st.info("Planifica una sesión para conocer pendientes y respuestas.");return
        target=sessions.sort_values("Fecha",ascending=False)
        sid=st.selectbox("Sesión",target["ID_Sesion"].tolist(),format_func=lambda x:session_label(target[target["ID_Sesion"]==x].iloc[0]),key="v82_part_session")
        row=target[target["ID_Sesion"]==sid].iloc[0]
        expected={_name(x):x for x in session_expected(row,player_names)}
        f=tqr if kind=="TQR" else rpe
        matches=session_records(f,sessions,row)
        answered={_name(x) for x in matches["Jugador"]} if not matches.empty else set()
        a,b,c=st.columns(3)
        a.metric("Esperados",len(expected));b.metric("Registrados",len(answered&set(expected)));c.metric("Pendientes",len(set(expected)-answered))
        records=pd.DataFrame({"Jugador":[name for name in expected.values()],"Estado":["Registrado" if k in answered else "Pendiente" for k in expected]})
        st.dataframe(records,hide_index=True,use_container_width=True)
        st.caption("Pendiente de cuestionario no equivale a ausencia presencial.")
    elif section=="Microciclos":
        st.subheader("Microciclos de la selección")
        raw=club_v82_scope_sessions(tables,scope)
        if not raw.empty:
            show=raw[["Fecha","Equipo_ID","Tipo","Etiqueta","Rival","Notas","ID_Sesion"]].copy()
            mapping=_table_labels(club_current(tables,"Club_Equipos",active_only=False),"Equipo_ID","Nombre")
            show["Equipo_ID"]=show["Equipo_ID"].map(lambda x:mapping.get(x,x))
            st.dataframe(show.sort_values("Fecha",ascending=False).rename(columns={"Equipo_ID":"Equipo"}),hide_index=True,use_container_width=True)
        else:st.info("Aún no hay sesiones planificadas en esta selección.")
        if editor and len(scope["teams"])==1:
            tid=next(iter(scope["teams"]))
            own=club_v82_players_scope(tables,scope)
            options=own["Jugador_ID"].tolist()
            labels={str(r["Jugador_ID"]):f"{r['Nombre']} {r['Apellidos']}".strip() for _,r in own.iterrows()}
            with st.form("v82_new_session"):
                dt=st.date_input("Fecha de entrenamiento",value=date.today())
                kind=st.selectbox("Tipo de sesión",SESSION_TYPES)
                tag=st.text_input("Etiqueta")
                rival=st.text_input("Rival, si aplica")
                expected=st.multiselect("Jugadores esperados",options,default=options,format_func=lambda x:labels.get(x,x))
                notes=st.text_input("Notas")
                send=st.form_submit_button("Guardar sesión",type="primary")
            if send:
                club_submit("Club_Sesiones",{"ID_Sesion":"S-"+uuid4().hex[:12],"Temporada_ID":scope["season_id"],"Equipo_ID":tid,
                    "Fecha":dt.isoformat(),"Tipo":kind,"Etiqueta":tag,"Rival":rival,"Notas":notes,
                    "Esperados_ID":"|".join(expected),"Estado":"Activa"},"v82_session_create")
        elif editor:st.info("Selecciona un solo equipo para crear una sesión.")
    elif section=="Jugadores":
        st.subheader("Plantilla y evolución individual")
        if players.empty:
            st.info("No hay jugadores inscritos en la selección.")
            return
        visible=[c for c in ("Nombre", "Apellidos", "Usuario", "Posicion", "Lateralidad", "Fecha_nacimiento") if c in players.columns]
        if visible:
            st.dataframe(players[visible].sort_values("Nombre"),hide_index=True,use_container_width=True)
        if not player_names:
            st.info("No hay usuarios de jugadores para consultar sus registros.")
            return
        player=st.selectbox("Consultar futbolista",player_names,key="v83_player_detail")
        detail=players[players["Usuario"].map(_name)==_name(player)]
        if not detail.empty:
            row=detail.iloc[0]
            parts=[str(row.get(c,"")).strip() for c in ("Nombre","Apellidos")]
            st.markdown("**"+" ".join(p for p in parts if p)+"**")
            st.caption("Posición: "+str(row.get("Posicion","") or "Sin completar")+
                       " · Lateralidad: "+str(row.get("Lateralidad","") or "Sin completar"))
        a,b=st.columns(2)
        with a:
            own=now_tqr[now_tqr["Jugador"].map(_name)==_name(player)]
            st.markdown("**Bienestar (TQR)**")
            if own.empty:st.info("Sin respuestas TQR para el periodo seleccionado.")
            else:st.plotly_chart(plot_wellness(own),use_container_width=True)
        with b:
            own=now_rpe[now_rpe["Jugador"].map(_name)==_name(player)]
            st.markdown("**Carga interna (RPE)**")
            if own.empty:st.info("Sin respuestas RPE para el periodo seleccionado.")
            else:
                daily=own.assign(Día=own["Fecha"].dt.normalize()).groupby("Día",as_index=False)["Carga"].sum()
                st.plotly_chart(plot_daily(daily,"Carga individual"),use_container_width=True)
                notes=own[own["Observaciones"].fillna("").astype(str).str.strip().ne("")]
                if not notes.empty:
                    with st.expander("Observaciones RPE del periodo"):
                        st.dataframe(notes[["Fecha","Observaciones"]].sort_values("Fecha",ascending=False),
                                     hide_index=True,use_container_width=True)
        st.caption("Para editar o dar de alta futbolistas: Gestión → Jugadores y fichas.")
    elif section=="CMJ":
        st.subheader("Seguimiento de salto vertical · CMJ")
        if not player_names:
            st.info("No hay jugadores inscritos en la selección.")
            return
        player=st.selectbox("Consultar futbolista",player_names,key="v83_cmj_player")
        if club_v82_is_legacy_scope(tables,scope):
            cmj,available,error=get_cmj_records()
            if error:st.warning(error)
            cmj_chart(cmj,player)
            if editor:cmj_staff_entry(cmj,player,available)
        else:
            st.info("Las mediciones CMJ de otras categorías requieren el registro de equipo y temporada antes de habilitarse.")
    elif section=="Jugadores y CMJ":
        st.subheader("Evolución individual")
        if not player_names:st.info("No hay jugadores inscritos en el equipo.");return
        player=st.selectbox("Futbolista",player_names,key="v82_history_player")
        a,b=st.columns(2)
        with a:
            own=tqr[tqr["Jugador"].map(_name)==_name(player)]
            if not own.empty: st.plotly_chart(plot_wellness(own),use_container_width=True)
            else:st.info("No hay datos TQR")
        with b:
            own=rpe[rpe["Jugador"].map(_name)==_name(player)]
            if not own.empty:
                plot=own.assign(Día=own["Fecha"].dt.normalize()).groupby("Día",as_index=False)["Carga"].sum()
                st.plotly_chart(plot_daily(plot,"Carga individual"),use_container_width=True)
            else:st.info("No hay datos RPE")
        if club_v82_is_legacy_scope(tables,scope):
            cmj,available,error=get_cmj_records()
            if error:st.warning(error)
            cmj_chart(cmj,player)
            if editor:cmj_staff_entry(cmj,player,available)
        else:st.caption("CMJ de nuevas categorías pendiente de guardar también temporada/equipo en su pestaña.")
    elif section=="Partidos y minutos":
        state=_record_info(tables)
        matches=state["Club_Partidos"]
        matches=matches[(matches["Temporada_ID"]==scope["season_id"])&matches["Equipo_ID"].isin(scope["teams"])]
        minutes=state["Club_Minutos"]
        minutes=minutes[minutes["Partido_ID"].isin(matches["Partido_ID"])]
        if matches.empty:st.info("No hay partidos registrados para esta selección.")
        else:
            st.metric("Partidos",len(matches));st.metric("Minutos-jugador",pd.to_numeric(minutes["Minutos"],errors="coerce").fillna(0).sum())
            st.dataframe(matches[["Fecha","Rival","Competicion","Condicion"]],hide_index=True,use_container_width=True)
            if not minutes.empty:
                names={str(r["Jugador_ID"]):f"{r['Nombre']} {r['Apellidos']}".strip() for _,r in players.iterrows()}
                view=minutes[["Jugador_ID","Minutos","Titular"]].copy()
                view["Jugador_ID"]=view["Jugador_ID"].map(lambda x:names.get(x,x))
                st.dataframe(view.rename(columns={"Jugador_ID":"Jugador"}),hide_index=True,use_container_width=True)
        if editor:st.info("Para añadir minutos selecciona «Gestión · Partidos y minutos»; se respetarán tus equipos asignados.")



def club_v83_director_navigation() -> tuple[str,str]:
    """Navegación jerárquica de Nico sin cambiar la autorización ni las consultas."""
    groups=["Resumen Club","Bienestar TQR","Carga y RPE","Participación",
            "Jugadores y competición","Microciclos","Gestión"]
    submenus={
        "Resumen Club": {
            "Resumen general":"Resumen ejecutivo",
            "Análisis semanal":"Análisis semanal",
        },
        "Participación": {
            "Cuestionario TQR":"Participación TQR",
            "Cuestionario RPE":"Participación RPE",
        },
        "Jugadores y competición": {
            "Jugadores":"Jugadores",
            "CMJ · Saltos":"CMJ",
            "Partidos y minutos":"Partidos y minutos",
        },
        "Gestión": {
            "Temporadas y categorías":"Gestión · Temporadas y categorías",
            "Jugadores y fichas":"Gestión · Jugadores",
            "Partidos y minutos":"Gestión · Partidos y minutos",
            "Usuarios y permisos":"Gestión · Usuarios y permisos",
        },
    }
    direct={"Bienestar TQR":"Bienestar y TQR", "Carga y RPE":"Carga y RPE",
            "Microciclos":"Microciclos"}
    with st.sidebar:
        st.markdown("### 🔴 Dirección deportiva")
        st.caption("CONSULTA Y GESTIÓN DEL CLUB")
        group=st.radio("Menú principal",groups,key="v83_director_group")
        if group in submenus:
            st.caption("APARTADOS DE "+group.upper())
            label=st.radio("Submenú",list(submenus[group]),key="v83_sub_"+groups.index(group).__str__(),
                           label_visibility="collapsed")
            return submenus[group][label],f"{group} · {label}"
    return direct[group],group


def club_v82_portal() -> None:
    username=str(st.session_state["user"])
    role=st.session_state["role"]
    if not club_ready():
        # No mostrar el panel histórico sin filtro a un rol nuevo, aunque
        # falle la conexión de club: los permisos deben aplicarse al dato.
        st.error("La conexión privada del club no está disponible. Por seguridad, los paneles de staff permanecen bloqueados.")
        return
    try: tables=club_read_all()
    except Exception as exc:
        st.error(f"No se puede cargar la base privada del club: {exc}");return
    current_role=club_v82_role(username,tables)
    if current_role!=role or current_role not in ROLE_LIST:
        st.warning("Los permisos de esta sesión han cambiado. Vuelve a iniciar sesión.")
        logout();return
    if role==ROLE_DIRECTOR:
        section,page_title=club_v83_director_navigation()
    else:
        # PF y entrenadores mantienen su navegación actual.
        with st.sidebar:
            st.markdown("### 🔴 "+role)
            sections=["Resumen ejecutivo","Bienestar y TQR","Carga y RPE","Análisis semanal",
                      "Participación TQR y RPE","Microciclos","Jugadores y CMJ","Partidos y minutos"]
            if role==ROLE_PF:
                sections += ["Gestión · Jugadores","Gestión · Partidos y minutos"]
            section=st.radio("Área",sections,key="v82_section")
        page_title=section
    with st.sidebar:
        st.divider()
    show_brand(compact=True)
    st.markdown(f'<div class="section-kicker">{html.escape(role)} · Área autorizada</div>',unsafe_allow_html=True)
    st.title(page_title)
    scope=club_v82_scope(tables,username)
    with st.sidebar:st.button("Cerrar sesión",on_click=logout,key="v82_signout")
    club_v82_own_password()
    if section=="Gestión · Usuarios y permisos":club_v82_user_management(tables,username);return
    if section=="Gestión · Temporadas y categorías":club_v81_org(tables,username);return
    if section=="Gestión · Jugadores":club_v81_players(tables,username);return
    if section=="Gestión · Partidos y minutos":club_matches_minutes(tables,username);return
    if scope is None:return
    club_v82_operational(tables,scope,username,section)


# Corrección visual para todos los filtros de fecha, incluidos estados no seleccionados.
st.markdown("""<style>
[data-testid="stSidebar"] [data-testid="stDateInput"] input,
[data-testid="stSidebar"] input[type="date"],
[data-testid="stSidebar"] input::placeholder,
[data-testid="stSidebar"] div[data-baseweb="input"] input,
[data-testid="stSidebar"] div[data-baseweb="select"] div[role="combobox"],
[data-testid="stSidebar"] [data-baseweb="select"] * {
    color: #141414 !important;
    font-weight: 700 !important;
    -webkit-text-fill-color: #141414 !important;
}
[data-testid="stSidebar"] [data-baseweb="select"] svg {fill:#141414 !important;color:#141414 !important;}
</style>""",unsafe_allow_html=True)

def club_v82_own_password() -> None:
    """Cambio voluntario: solo cuentas nuevas gestionadas desde la app."""
    user=str(st.session_state.get("user", ""))
    if not club_ready():return
    row=club_v82_profile(user)
    if not row or not row.get("Password_Hash"):
        return  # Las cuentas anteriores siguen administrándose en Secrets.
    with st.sidebar.expander("Cambiar mi contraseña"):
        with st.form("v82_own_password"):
            old=st.text_input("Contraseña actual",type="password")
            new=st.text_input("Nueva contraseña (mín. 12)",type="password")
            again=st.text_input("Repite la nueva contraseña",type="password")
            submit=st.form_submit_button("Cambiar contraseña")
        if submit:
            if not club_v82_check_password(old,row["Password_Hash"]):
                st.error("Contraseña actual incorrecta.")
            elif new!=again:st.error("Las contraseñas nuevas no coinciden.")
            else:
                try:
                    hashed=club_v82_hash_password(new)
                    club_submit("Club_Usuarios",{
                        "Usuario_ID":row["Usuario_ID"],"Usuario":row["Usuario"],"Rol":row["Rol"],
                        "Estado":row["Estado"],"Password_Hash":hashed},"v82_self_change_"+row["Usuario_ID"])
                except ValueError as exc:st.error(str(exc))


# V8.2 lectura privada de cuestionarios: se prioriza el mismo libro Google Sheets,
# sin consultar los enlaces CSV públicos. La escritura original no se modifica.
_legacy_csv_loader_v82 = load_data

@st.cache_data(ttl=60, show_spinner=False)
def club_v82_private_forms() -> dict[str,pd.DataFrame]:
    raw=club_api('read_forms').get('forms',{})
    forms={}
    for name in ('Import_TQR','Import_RPE','Import_CMJ','Planificacion_Sesiones'):
        data=raw.get(name,{})
        cols=[str(x).strip() for x in data.get('headers',[])]
        rows=data.get('rows',[])
        forms[name]=pd.DataFrame(rows,columns=cols) if cols else pd.DataFrame()
    return forms


def load_data(url: str) -> pd.DataFrame:
    if club_ready():
        mapping={CSV_TQR_URL:'Import_TQR',CSV_RPE_URL:'Import_RPE',
                 CSV_CMJ_URL:'Import_CMJ',CSV_SESSIONS_URL:'Planificacion_Sesiones'}
        if url in mapping:
            # Un fallo de lectura privada no debe provocar que los paneles
            # consulten involuntariamente un CSV público sin controlar.
            return club_v82_private_forms()[mapping[url]].copy()
    return _legacy_csv_loader_v82(url)


def _clear_data_v82() -> None:
    _legacy_csv_loader_v82.clear()
    club_v82_private_forms.clear()

load_data.clear = _clear_data_v82


# Router principal; los roles nuevos no se basan únicamente en un menú oculto.
init_state()
if st.session_state["user"] is None:
    club_v82_login()
else:
    username=st.session_state["user"]
    role=st.session_state["role"]
    if role==ROLE_PLAYER:
        club_v82_own_password()
        try: now_role=club_v82_role(username)
        except Exception:now_role="Bloqueado"
        if now_role!=ROLE_PLAYER:
            st.error("Acceso suspendido o permisos modificados. Vuelve a entrar.")
            logout()
        elif club_login_active(username) and (_club_forms_enabled() or not is_active_player(username)):
            club_player_portal()
        else:
            player_portal()
    elif role in (ROLE_DIRECTOR,ROLE_PF,ROLE_COACH):
        club_v82_portal()
    else:
        logout()

