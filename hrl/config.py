"""Configuración del sistema. Todo se puede cambiar con variables de entorno o con el archivo .env.

Local:   copie .env.example como .env y complete los valores (Supabase, API de DNI).
Vercel:  cargue las mismas variables en Project Settings → Environment Variables.
"""
import os
from urllib.parse import urlsplit

from dotenv import load_dotenv

BASE_DIR = os.path.abspath(os.path.join(os.path.dirname(__file__), ".."))
load_dotenv(os.path.join(BASE_DIR, ".env"))

ES_VERCEL = bool(os.environ.get("VERCEL"))


def _bool(nombre, defecto):
    return os.environ.get(nombre, "1" if defecto else "0").strip().lower() in ("1", "true", "si", "sí", "yes")


def normalizar_url_bd(url):
    """Acepta la cadena de conexión de Supabase tal como se copia del panel y la adapta a SQLAlchemy + psycopg 3."""
    if not url:
        return "sqlite:///" + os.path.join(BASE_DIR, "instance", "hrl_prototipo.db")
    url = url.strip()
    if url.startswith("postgres://"):
        url = "postgresql://" + url[len("postgres://"):]
    if url.startswith("postgresql://"):
        url = "postgresql+psycopg://" + url[len("postgresql://"):]
    if url.startswith("postgresql+psycopg://"):
        host = urlsplit(url).hostname or ""
        if "sslmode=" not in url and host not in ("localhost", "127.0.0.1"):
            url += ("&" if "?" in url else "?") + "sslmode=require"
    return url


def opciones_motor(url):
    """Opciones de conexión. Con Supabase (pooler en modo transacción, puerto 6543) y en Vercel no se
    mantiene un pool propio y se desactivan las sentencias preparadas, que el pooler no admite."""
    if not url.startswith("postgresql"):
        return {}
    from sqlalchemy.pool import NullPool
    opciones = {"pool_pre_ping": True, "connect_args": {"prepare_threshold": None, "connect_timeout": 10}}
    if ES_VERCEL or ":6543" in url:
        opciones["poolclass"] = NullPool
    return opciones


class Config:
    SECRET_KEY = os.environ.get("SECRET_KEY", "cambie-esta-clave-en-produccion")

    # ---------- Base de datos (Supabase = PostgreSQL). Sin DATABASE_URL se usa un archivo SQLite local.
    SQLALCHEMY_DATABASE_URI = normalizar_url_bd(os.environ.get("DATABASE_URL"))
    SQLALCHEMY_ENGINE_OPTIONS = opciones_motor(SQLALCHEMY_DATABASE_URI)
    SQLALCHEMY_TRACK_MODIFICATIONS = False

    # ---------- Supabase Realtime (notificaciones en tiempo real)
    SUPABASE_URL = os.environ.get("SUPABASE_URL", "").rstrip("/")
    # Clave pública (publishable / anon): la usa el navegador para escuchar las notificaciones.
    SUPABASE_PUBLISHABLE_KEY = os.environ.get("SUPABASE_PUBLISHABLE_KEY") or os.environ.get("SUPABASE_ANON_KEY", "")
    # Clave secreta (opcional): la usa el servidor para enviar el aviso. Si no se pone, usa la pública.
    SUPABASE_SECRET_KEY = os.environ.get("SUPABASE_SECRET_KEY") or os.environ.get("SUPABASE_SERVICE_ROLE_KEY", "")

    # ---------- API de consulta de DNI (proveedor con datos del padrón de RENIEC)
    # Proveedor: apisperu (APIsPERU, por defecto), jsonpe, apiperu, decolecta o factiliza. Vea hrl/reniec.py y el README.
    DNI_API_PROVEEDOR = os.environ.get("DNI_API_PROVEEDOR", "apisperu").strip().lower()
    DNI_API_TOKEN = (os.environ.get("DNI_API_TOKEN") or os.environ.get("RENIEC_API_TOKEN", "")).strip()
    # Solo para un proveedor distinto: URL (con {dni} si el número va en la dirección) y método GET o POST.
    DNI_API_URL = (os.environ.get("DNI_API_URL") or os.environ.get("RENIEC_API_URL", "")).strip()
    DNI_API_METODO = (os.environ.get("DNI_API_METODO") or os.environ.get("RENIEC_API_METODO", "")).strip().upper()
    # Solo para un proveedor distinto: "query" si el token va en la dirección (?token=) o "header" (Authorization: Bearer).
    DNI_API_TOKEN_EN = os.environ.get("DNI_API_TOKEN_EN", "").strip().lower()

    # ---------- Seguridad (alineado con la política POL-SI-03 del Entregable 1)
    REGISTRO_REQUIERE_APROBACION = _bool("REGISTRO_REQUIERE_APROBACION", True)
    BLOQUEO_INTENTOS = int(os.environ.get("BLOQUEO_INTENTOS", "5"))
    BLOQUEO_MINUTOS = int(os.environ.get("BLOQUEO_MINUTOS", "15"))
    SESION_MINUTOS_INACTIVIDAD = int(os.environ.get("SESION_MINUTOS_INACTIVIDAD", "15"))
    CLAVE_LONGITUD_MINIMA = int(os.environ.get("CLAVE_LONGITUD_MINIMA", "10"))
    SESSION_COOKIE_HTTPONLY = True
    SESSION_COOKIE_SAMESITE = "Lax"
    SESSION_COOKIE_SECURE = ES_VERCEL or _bool("COOKIE_SEGURA", False)

    # ---------- Presentación
    PDF_MARCA_AGUA = os.environ.get("PDF_MARCA_AGUA", "")
    ZONA_HORARIA = os.environ.get("ZONA_HORARIA", "America/Lima")

    # Vercel acepta peticiones de hasta 4,5 MB; un PDF firmado suele pesar menos de 1 MB.
    MAX_CONTENT_LENGTH = 4 * 1024 * 1024

    # ---------- Validación de la firma
    CARPETA_CERTS_CONFIANZA = os.path.join(BASE_DIR, "certs_confianza")
    # True = solo acepta firmas cuya cadena llegue a un certificado raíz cargado en certs_confianza/.
    # Con False (por defecto) esa comprobación no se muestra ni se exige.
    EXIGIR_CADENA_RENIEC = _bool("EXIGIR_CADENA_RENIEC", False)
    # True = rechaza la firma si el DNI del certificado no es el del médico de la atención.
    # Con False (por defecto) esa comprobación no se muestra ni se exige; el nombre y el DNI del firmante igual se registran.
    VALIDAR_DNI_MEDICO = _bool("VALIDAR_DNI_MEDICO", False)
    # True = el PDF subido debe ser el mismo que generó el sistema (por bytes o por su código)
    EXIGIR_MISMO_DOCUMENTO = _bool("EXIGIR_MISMO_DOCUMENTO", True)
