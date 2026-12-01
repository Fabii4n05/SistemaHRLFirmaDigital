"""Inicio de sesión, registro de usuarios y cambio de clave."""
import math
import re
from datetime import datetime, timedelta

from flask import current_app, flash, g, redirect, render_template, request, session, url_for
from sqlalchemy import func

from ..models import OPCIONES_REGISTRO, Especialidad, Usuario, db
from ..notificaciones import notificar_rol
from ..reniec import verificado
from ..seguridad import auditar, dni_valido, problemas_clave, requiere
from ..tiempo import ahora

INICIO_POR_ROL = {"ADMISION": "admision", "MEDICO": "medico", "FARMACIA": "farmacia", "ADMIN": "reporte"}
RE_USUARIO = re.compile(r"^[a-z0-9._]{4,30}$")
RE_CORREO = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def destino_seguro(url):
    """Evita redirecciones a otros sitios (open redirect)."""
    return url if url and url.startswith("/") and not url.startswith("//") else None


def validar_datos_usuario(f, para_registro=True):
    """Valida los datos comunes del registro y del alta por la DITI. Devuelve (errores, datos)."""
    errores = []
    opcion = next((o for o in OPCIONES_REGISTRO if o[0] == f.get("tipo_cuenta")), None)
    if not opcion:
        errores.append("Seleccione el tipo de cuenta.")
    dni = f.get("dni", "").strip()
    # Si el DNI se consultó en la API en esta sesión se usan esos nombres (no los del formulario).
    real = verificado(dni) if dni_valido(dni) else None
    if real:
        nombres, apellidos, fuente = real["nombres"], real["apellidos"], "RENIEC"
    else:
        nombres = " ".join(f.get("nombres", "").split())
        apellidos = " ".join(f.get("apellidos", "").split())
        fuente = "MANUAL"
    usuario = f.get("usuario", "").strip().lower()
    correo = f.get("correo", "").strip().lower()
    cmp_ = re.sub(r"\D", "", f.get("colegiatura", ""))
    if not dni_valido(dni):
        errores.append("El DNI debe tener 8 dígitos.")
    elif Usuario.query.filter(Usuario.dni == dni, Usuario.estado.in_(("ACTIVO", "PENDIENTE"))).first():
        errores.append("Ya existe una cuenta activa o pendiente con ese DNI.")
    if not nombres or not apellidos:
        errores.append("Consulte el DNI para completar nombres y apellidos (o escríbalos tal como figuran en el DNI).")
    if not RE_USUARIO.match(usuario):
        errores.append("El usuario debe tener de 4 a 30 caracteres: letras minúsculas, números, punto o guion bajo.")
    elif Usuario.query.filter(func.lower(Usuario.usuario) == usuario).first():
        errores.append("Ese nombre de usuario ya está en uso.")
    if correo and not RE_CORREO.match(correo):
        errores.append("El correo no es válido.")
    if para_registro and not correo:
        errores.append("Ingrese un correo de contacto.")
    if opcion and opcion[1] == "MEDICO" and not (3 <= len(cmp_) <= 6):
        errores.append("Para médicos, ingrese el número de colegiatura (CMP).")
    datos = {"opcion": opcion, "dni": dni, "nombres": nombres, "apellidos": apellidos, "usuario": usuario, "fuente": fuente,
             "correo": correo or None, "colegiatura": f"CMP {cmp_.zfill(5)}" if cmp_ and opcion and opcion[1] == "MEDICO" else None}
    return errores, datos


def crear_usuario(datos, clave, estado, debe_cambiar=False):
    _, rol, esp_nombre, _ = datos["opcion"]
    esp = Especialidad.query.filter_by(nombre=esp_nombre).first() if esp_nombre else None
    u = Usuario(usuario=datos["usuario"], nombre=f"{datos['nombres']} {datos['apellidos']}", rol=rol, dni=datos["dni"],
                colegiatura=datos["colegiatura"], correo=datos["correo"], especialidad=esp, estado=estado,
                debe_cambiar_clave=debe_cambiar)
    u.fijar_clave(clave)
    db.session.add(u)
    db.session.flush()
    return u


def registrar(app):

    @app.route("/")
    def inicio():
        if not g.usuario:
            return redirect(url_for("login"))
        return redirect(url_for(INICIO_POR_ROL[g.usuario.rol]))

    @app.route("/login", methods=["GET", "POST"])
    def login():
        if g.usuario:
            return redirect(url_for("inicio"))
        cfg = current_app.config
        if request.method == "POST":
            nombre = request.form.get("usuario", "").strip().lower()
            clave = request.form.get("clave", "")
            u = Usuario.query.filter(func.lower(Usuario.usuario) == nombre).first() if nombre else None
            if u and u.bloqueado_hasta and u.bloqueado_hasta > ahora():
                minutos = max(1, math.ceil((u.bloqueado_hasta - ahora()).total_seconds() / 60))
                auditar("INICIO_SESION_BLOQUEADO", f"{u.usuario}: cuenta bloqueada", usuario_id=u.id)
                db.session.commit()
                flash(f"La cuenta está bloqueada temporalmente por intentos fallidos. Intente en {minutos} min "
                      "o comuníquese con Soporte técnico de la DITI.", "error")
            elif u and u.verificar_clave(clave):
                if u.estado == "PENDIENTE":
                    flash("Su solicitud de acceso está pendiente de aprobación por la DITI. Le avisaremos cuando esté activa.", "warning")
                elif u.estado != "ACTIVO":
                    flash("Su cuenta no está activa. Comuníquese con la DITI.", "error")
                else:
                    u.intentos_fallidos, u.bloqueado_hasta = 0, None
                    u.ingreso_anterior, u.ultimo_ingreso = u.ultimo_ingreso, ahora()
                    session.clear()
                    session["uid"] = u.id
                    session["ultima_actividad"] = datetime.now().timestamp()
                    auditar("INICIO_SESION", f"{u.usuario} ({u.nombre_rol})", usuario_id=u.id)
                    db.session.commit()
                    return redirect(destino_seguro(request.args.get("siguiente")) or url_for("inicio"))
            else:
                if u:
                    u.intentos_fallidos = (u.intentos_fallidos or 0) + 1
                    if u.intentos_fallidos >= cfg["BLOQUEO_INTENTOS"]:
                        u.bloqueado_hasta = ahora() + timedelta(minutes=cfg["BLOQUEO_MINUTOS"])
                        u.intentos_fallidos = 0
                        auditar("CUENTA_BLOQUEADA", f"{u.usuario}: {cfg['BLOQUEO_INTENTOS']} intentos fallidos; "
                                                    f"bloqueada {cfg['BLOQUEO_MINUTOS']} min", usuario_id=u.id)
                auditar("INICIO_SESION_FALLIDO", nombre[:40], usuario_id=None)
                db.session.commit()
                flash("Usuario o clave incorrectos.", "error")
        return render_template("login.html")

    @app.route("/logout")
    def logout():
        if g.usuario:
            auditar("CIERRE_SESION", g.usuario.usuario)
            db.session.commit()
        session.clear()
        flash("Sesión cerrada correctamente.", "ok")
        return redirect(url_for("login"))

    @app.route("/registro", methods=["GET", "POST"])
    def registro():
        if g.usuario:
            return redirect(url_for("inicio"))
        cfg = current_app.config
        if request.method == "POST":
            f = request.form
            errores, datos = validar_datos_usuario(f)
            clave = f.get("clave", "")
            if clave != f.get("confirmacion", ""):
                errores.append("Las claves no coinciden.")
            errores += [f"La clave {p}." for p in problemas_clave(clave, datos["usuario"], datos["dni"])]
            if not f.get("acepta"):
                errores.append("Debe aceptar el compromiso de confidencialidad.")
            if errores:
                for e in errores:
                    flash(e, "error")
                return render_template("registro.html", opciones=OPCIONES_REGISTRO, f=f), 400
            aprobar = cfg["REGISTRO_REQUIERE_APROBACION"]
            u = crear_usuario(datos, clave, "PENDIENTE" if aprobar else "ACTIVO")
            auditar("REGISTRO_SOLICITADO", f"{u.usuario} · {datos['opcion'][3]} · DNI {u.dni} (datos: {datos['fuente']})", usuario_id=u.id)
            if aprobar:
                notificar_rol("ADMIN", "REGISTRO_PENDIENTE", "Nueva solicitud de acceso",
                              f"{u.nombre} solicita una cuenta de {datos['opcion'][3]}.", url_for("usuarios") + "#solicitudes")
            db.session.commit()
            return render_template("registro_enviado.html", u=u, aprobar=aprobar)
        return render_template("registro.html", opciones=OPCIONES_REGISTRO, f={})

    @app.route("/cambiar-clave", methods=["GET", "POST"])
    @requiere()
    def cambiar_clave():
        u = g.usuario
        if request.method == "POST":
            actual, nueva = request.form.get("actual", ""), request.form.get("nueva", "")
            errores = []
            if not u.verificar_clave(actual):
                errores.append("La clave actual no es correcta.")
            if nueva != request.form.get("confirmacion", ""):
                errores.append("Las claves nuevas no coinciden.")
            if nueva == actual:
                errores.append("La clave nueva debe ser distinta de la actual.")
            errores += [f"La clave {p}." for p in problemas_clave(nueva, u.usuario, u.dni or "")]
            if errores:
                for e in errores:
                    flash(e, "error")
            else:
                u.fijar_clave(nueva)
                u.debe_cambiar_clave = False
                auditar("CLAVE_CAMBIADA", u.usuario)
                db.session.commit()
                flash("Su clave se cambió correctamente.", "ok")
                return redirect(url_for("inicio"))
        return render_template("cambiar_clave.html")
