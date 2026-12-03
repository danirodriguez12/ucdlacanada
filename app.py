from __future__ import annotations

import os
import html
import math
import unicodedata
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
APP_VERSION = "7.0 · Dirección deportiva: resumen y PDF"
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
            active = director or staff or is_active_player(lookup)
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


def director_portal() -> None:
    """Acceso exclusivo de consulta. No muestra formularios ni menús de staff."""
    show_brand(compact=True)
    st.markdown('<div class="section-kicker">Dirección deportiva</div>', unsafe_allow_html=True)
    st.title("Resumen del primer equipo")
    st.caption(f"{CLUB} · Usuario: {st.session_state['user']} · {APP_VERSION}")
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


init_state()
if st.session_state["user"] is None:
    login()
elif str(st.session_state["user"]).casefold() in get_directors():
    # También convierte las sesiones antiguas de Nico que seguían con rol staff.
    st.session_state["role"] = "director"
    director_portal()
elif st.session_state["role"] == "jugador":
    player_portal()
elif st.session_state["role"] == "staff":
    staff_portal()
else:
    logout()
