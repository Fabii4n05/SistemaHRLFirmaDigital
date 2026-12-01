"""HRL Digital – Historia clínica con firma digital (DNIe) · Hospital Regional Lambayeque.

Entregable 2 del PETI (curso Gobierno y Gestión de TI).
Procesos: cita médica → especialidades → diagnóstico (firmado con DNIe) → farmacia (solo receta firmada).
"""
import logging
import os
from datetime import datetime, timedelta

from flask import Flask, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy.exc import OperationalError, ProgrammingError

from .config import BASE_DIR, ES_VERCEL, Config
from .models import ROLES, Usuario, db
from .notificaciones import canal_de, enviar_avisos_pendientes, realtime_configurado
from .seguridad import csrf_input, csrf_token, csrf_valido
from .tiempo import ahora, hoy

VERSION = "2.3"

# Rutas que no cuentan como "actividad" del usuario (la campana consulta sola)
_SIN_ACTIVIDAD = ("/api/notificaciones",)


def crear_app(config=Config):
    app = Flask(__name__, static_folder=os.path.join(BASE_DIR, "public", "static"), static_url_path="/static")
    app.config.from_object(config)
    logging.basicConfig(level=logging.INFO)
    uri = app.config["SQLALCHEMY_DATABASE_URI"]
    if uri.startswith("sqlite:///") and not ES_VERCEL:
        os.makedirs(os.path.dirname(uri.replace("sqlite:///", "", 1)), exist_ok=True)
    db.init_app(app)
    _registrar_ganchos(app)
    _registrar_filtros(app)
    _registrar_errores(app)

    from .rutas import admision, api, auth, diti, farmacia, medico
    for modulo in (auth, admision, medico, farmacia, diti, api):
        modulo.registrar(app)
    return app


def _registrar_ganchos(app):
    @app.before_request
    def antes():
        g.usuario = None
        if request.endpoint == "static":
            return None
        if ES_VERCEL and app.config["SQLALCHEMY_DATABASE_URI"].startswith("sqlite"):
            return render_template("error.html", titulo="Falta configurar la base de datos",
                                   mensaje="En Vercel debe cargar la variable DATABASE_URL con la cadena de conexión de Supabase "
                                           "(Project Settings → Environment Variables) y volver a desplegar."), 500
        uid = session.get("uid")
        if uid:
            u = db.session.get(Usuario, uid)
            if not u or not u.activo:
                session.clear()
            else:
                # Cierre de sesión por inactividad (POL-SI-03, regla 5.4)
                ultima = session.get("ultima_actividad")
                limite = app.config["SESION_MINUTOS_INACTIVIDAD"]
                if ultima and datetime.now().timestamp() - ultima > limite * 60:
                    session.clear()
                    if not request.path.startswith("/api/"):
                        flash(f"Su sesión se cerró por {limite} minutos de inactividad. Ingrese nuevamente.", "info")
                        return redirect(url_for("login", siguiente=request.path))
                else:
                    g.usuario = u
                    if not request.path.startswith(_SIN_ACTIVIDAD):
                        session["ultima_actividad"] = datetime.now().timestamp()
        # Protección CSRF en todos los formularios
        if request.method in ("POST", "PUT", "PATCH", "DELETE") and not app.config.get("WTF_CSRF_DESACTIVADO"):
            if not csrf_valido():
                if request.path.startswith("/api/"):
                    return {"error": "Token de seguridad inválido. Recargue la página."}, 400
                flash("La página expiró por seguridad. Vuelva a intentarlo.", "error")
                return redirect(request.referrer or url_for("inicio"))
        # Cambio de clave obligatorio en el primer ingreso o tras un restablecimiento
        if g.usuario and g.usuario.debe_cambiar_clave and request.endpoint not in ("cambiar_clave", "logout") \
                and not request.path.startswith("/api/"):
            return redirect(url_for("cambiar_clave"))
        return None

    @app.after_request
    def despues(resp):
        enviar_avisos_pendientes()
        resp.headers.setdefault("X-Content-Type-Options", "nosniff")
        resp.headers.setdefault("X-Frame-Options", "DENY")
        resp.headers.setdefault("Referrer-Policy", "same-origin")
        if g.get("usuario") and resp.mimetype == "text/html":
            resp.headers["Cache-Control"] = "no-store"
        return resp

    @app.context_processor
    def contexto():
        u = g.get("usuario")
        rt = None
        if u and realtime_configurado():
            rt = {"url": app.config["SUPABASE_URL"], "key": app.config["SUPABASE_PUBLISHABLE_KEY"], "canal": canal_de(u.id)}
        solicitudes = Usuario.query.filter_by(estado="PENDIENTE").count() if u and u.rol == "ADMIN" else 0
        return {"usuario": u, "ROLES": ROLES, "hoy": hoy(), "ahora": ahora(), "csrf": csrf_input,
                "csrf_token": csrf_token, "realtime": rt, "VERSION": VERSION, "solicitudes_pendientes": solicitudes,
                "minutos_sesion": app.config["SESION_MINUTOS_INACTIVIDAD"]}


def _registrar_filtros(app):
    meses = ["ene", "feb", "mar", "abr", "may", "jun", "jul", "ago", "sep", "oct", "nov", "dic"]

    @app.template_filter("fecha")
    def f_fecha(v, formato="%d/%m/%Y %H:%M"):
        if not v:
            return "—"
        if isinstance(v, str):
            try:
                v = datetime.fromisoformat(v)
            except ValueError:
                return v
        return v.strftime(formato)

    @app.template_filter("fecha_larga")
    def f_fecha_larga(v):
        dias = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
        return f"{dias[v.weekday()]} {v.day} de {meses[v.month - 1]} de {v.year}" if v else "—"

    @app.template_filter("hace")
    def f_hace(v):
        if not v:
            return "—"
        seg = (ahora() - v).total_seconds()
        if seg < 60:
            return "hace un momento"
        if seg < 3600:
            return f"hace {int(seg // 60)} min"
        if seg < 86400:
            return f"hace {int(seg // 3600)} h"
        if seg < 86400 * 7:
            return f"hace {int(seg // 86400)} d"
        return v.strftime("%d/%m/%Y")

    @app.template_filter("iniciales")
    def f_iniciales(nombre):
        partes = [p for p in (nombre or "").replace("Dr.", "").replace("Dra.", "").replace(",", " ").split() if p[:1].isalpha()]
        return "".join(p[0] for p in partes[:2]).upper() or "?"

    @app.template_filter("dia_corto")
    def f_dia_corto(v):
        if not v:
            return "—"
        if v == hoy():
            return "Hoy"
        if v == hoy() + timedelta(days=1):
            return "Mañana"
        return f"{v.day} {meses[v.month - 1]}"


def _registrar_errores(app):
    @app.errorhandler(401)
    def no_autenticado(e):
        return {"error": "Sesión expirada"}, 401

    @app.errorhandler(403)
    def prohibido(e):
        return render_template("error.html", titulo="Acceso no permitido", icono="bi-shield-lock",
                               mensaje="Su rol no tiene permiso para esta página (control de acceso por rol, ISO/IEC 27001 – 5.15)."), 403

    @app.errorhandler(404)
    def no_encontrado(e):
        return render_template("error.html", titulo="Página no encontrada", icono="bi-signpost-split",
                               mensaje="El recurso solicitado no existe o fue movido."), 404

    @app.errorhandler(413)
    def muy_grande(e):
        return render_template("error.html", titulo="Archivo muy grande", icono="bi-file-earmark-x",
                               mensaje="El archivo supera los 4 MB permitidos."), 413

    @app.errorhandler(OperationalError)
    @app.errorhandler(ProgrammingError)
    def error_bd(e):
        db.session.rollback()
        app.logger.error("Error de base de datos: %s", e)
        return render_template("error.html", titulo="No se pudo acceder a la base de datos", icono="bi-database-exclamation",
                               mensaje="Revise la variable DATABASE_URL (cadena de conexión de Supabase) y que las tablas "
                                       "estén creadas: ejecute «python seed.py» una vez con el archivo .env configurado."), 500
