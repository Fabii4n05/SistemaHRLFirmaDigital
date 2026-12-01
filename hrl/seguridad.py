"""Utilidades de seguridad: control de acceso por rol, auditoría, CSRF, política de claves y archivos."""
import hashlib
import re
import secrets
from functools import wraps

from flask import abort, current_app, g, redirect, request, session, url_for
from markupsafe import Markup

from .models import Archivo, Auditoria, db


# ---------------------------------------------------------------- auditoría (ISO/IEC 27001 – 8.15)
def ip_cliente():
    reenviada = request.headers.get("X-Forwarded-For", "")
    return (reenviada.split(",")[0].strip() if reenviada else request.remote_addr or "")[:45]


def auditar(accion, detalle="", usuario_id=None):
    uid = usuario_id if usuario_id is not None else session.get("uid")
    db.session.add(Auditoria(usuario_id=uid, accion=accion, detalle=detalle, ip=ip_cliente()))


# ---------------------------------------------------------------- control de acceso por rol (5.15)
def requiere(*roles):
    def deco(f):
        @wraps(f)
        def envuelta(*a, **kw):
            if not g.usuario:
                if request.path.startswith("/api/"):
                    abort(401)
                return redirect(url_for("login", siguiente=request.path))
            if roles and g.usuario.rol not in roles:
                abort(403)
            return f(*a, **kw)
        return envuelta
    return deco


# ---------------------------------------------------------------- CSRF
def csrf_token():
    if "_csrf" not in session:
        session["_csrf"] = secrets.token_urlsafe(32)
    return session["_csrf"]


def csrf_input():
    return Markup(f'<input type="hidden" name="_csrf" value="{csrf_token()}">')


def csrf_valido():
    enviado = request.form.get("_csrf") or request.headers.get("X-CSRF-Token", "")
    esperado = session.get("_csrf", "")
    return bool(esperado) and secrets.compare_digest(enviado, esperado)


# ---------------------------------------------------------------- política de claves (POL-SI-03, 5.17)
def problemas_clave(clave, usuario="", dni=""):
    """Devuelve la lista de reglas que la clave no cumple (vacía si es válida)."""
    minimo = current_app.config["CLAVE_LONGITUD_MINIMA"]
    problemas = []
    if len(clave) < minimo:
        problemas.append(f"debe tener al menos {minimo} caracteres")
    if not re.search(r"[A-Za-zÁÉÍÓÚáéíóúÑñ]", clave) or not re.search(r"\d", clave):
        problemas.append("debe combinar letras y números")
    if usuario and usuario.lower() in clave.lower():
        problemas.append("no debe contener el nombre de usuario")
    if dni and dni in clave:
        problemas.append("no debe contener el DNI")
    return problemas


# ---------------------------------------------------------------- archivos en la base de datos
def sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def guardar_archivo(nombre, datos, tipo_mime="application/pdf"):
    archivo = Archivo(nombre=nombre[:255], tipo_mime=tipo_mime, tamano=len(datos), sha256=sha256(datos), datos=datos)
    db.session.add(archivo)
    return archivo


# ---------------------------------------------------------------- validaciones simples
def dni_valido(dni):
    return bool(dni) and dni.isdigit() and len(dni) == 8
