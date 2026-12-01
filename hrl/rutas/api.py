"""API interna (JSON): consulta de DNI y notificaciones."""
from datetime import timedelta

from flask import current_app, g, jsonify, redirect, render_template, request, url_for

from ..models import Auditoria, Cita, Notificacion, Paciente, Usuario, db
from ..notificaciones import a_dict, realtime_configurado, resumen
from ..reniec import consultar_dni, proveedor_actual
from ..seguridad import auditar, dni_valido, ip_cliente, requiere
from ..tiempo import ahora

LIMITE_CONSULTAS_REGISTRO = 8  # por IP cada 10 minutos (el registro es público)


def _codigo(r):
    """200 con datos, 503 si falta configurar la API, 404 si el proveedor no devolvió datos."""
    return 200 if r["ok"] else (503 if r.get("sin_configurar") else 404)


def registrar(app):

    @app.route("/api/dni/<dni>")
    @requiere("ADMISION", "ADMIN")
    def api_dni(dni):
        """Primero busca en los pacientes del hospital; si no está, consulta RENIEC."""
        if not dni_valido(dni):
            return jsonify({"ok": False, "mensaje": "El DNI debe tener 8 dígitos."}), 400
        p = Paciente.query.filter_by(dni=dni).first()
        if p:
            ultima = Cita.query.filter_by(paciente_id=p.id).order_by(Cita.fecha.desc()).first()
            return jsonify({"ok": True, "fuente": "LOCAL", "paciente_id": p.id, "dni": p.dni, "nombres": p.nombres,
                            "apellidos": p.apellidos, "nombre_completo": f"{p.nombres} {p.apellidos}",
                            "edad": p.edad, "sexo": p.sexo, "tiene_sis": p.tiene_sis,
                            "ultima_cita": f"{ultima.fecha:%d/%m/%Y} · {ultima.especialidad.nombre}" if ultima else None,
                            "url": url_for("paciente_detalle", pid=p.id),
                            "mensaje": "Paciente registrado en el hospital."})
        r = consultar_dni(dni)
        auditar("CONSULTA_DNI", f"DNI {dni}: {'encontrado' if r['ok'] else 'sin datos'} ({r.get('fuente')})")
        db.session.commit()
        return jsonify(r), _codigo(r)

    @app.route("/api/registro/dni/<dni>")
    def api_registro_dni(dni):
        """Usado en el formulario público de registro: devuelve solo nombres y apellidos, con límite de consultas."""
        if not dni_valido(dni):
            return jsonify({"ok": False, "mensaje": "El DNI debe tener 8 dígitos."}), 400
        ip = ip_cliente()
        recientes = Auditoria.query.filter(Auditoria.accion == "CONSULTA_DNI_REGISTRO", Auditoria.ip == ip,
                                           Auditoria.fecha >= ahora() - timedelta(minutes=10)).count()
        if recientes >= LIMITE_CONSULTAS_REGISTRO:
            return jsonify({"ok": False, "mensaje": "Demasiadas consultas. Espere unos minutos o ingrese sus datos manualmente."}), 429
        if Usuario.query.filter(Usuario.dni == dni, Usuario.estado.in_(("ACTIVO", "PENDIENTE"))).first():
            return jsonify({"ok": False, "mensaje": "Ya existe una cuenta activa o pendiente con ese DNI."}), 409
        r = consultar_dni(dni)
        auditar("CONSULTA_DNI_REGISTRO", f"DNI {dni}: {'encontrado' if r['ok'] else 'sin datos'} ({r.get('fuente')})", usuario_id=None)
        db.session.commit()
        datos = {k: r.get(k) for k in ("ok", "fuente", "proveedor", "nombres", "apellidos", "nombre_completo", "mensaje")}
        return jsonify(datos), _codigo(r)

    # ---------- notificaciones
    @app.route("/api/notificaciones")
    @requiere()
    def api_notificaciones():
        pendientes, items = resumen(g.usuario)
        return jsonify({"pendientes": pendientes, "items": [a_dict(n) for n in items], "tiempo_real": realtime_configurado()})

    @app.route("/api/notificaciones/<int:nid>/leer", methods=["POST"])
    @requiere()
    def api_notificacion_leer(nid):
        n = Notificacion.query.filter_by(id=nid, usuario_id=g.usuario.id).first_or_404()
        if not n.leida:
            n.leida, n.leida_en = True, ahora()
            db.session.commit()
        return jsonify({"ok": True, "url": n.url})

    @app.route("/api/notificaciones/leer-todas", methods=["POST"])
    @requiere()
    def api_notificaciones_leer_todas():
        Notificacion.query.filter_by(usuario_id=g.usuario.id, leida=False).update({"leida": True, "leida_en": ahora()})
        db.session.commit()
        return jsonify({"ok": True})

    @app.route("/notificaciones")
    @requiere()
    def notificaciones():
        items = Notificacion.query.filter_by(usuario_id=g.usuario.id).order_by(Notificacion.id.desc()).limit(100).all()
        return render_template("notificaciones.html", items=items)

    @app.route("/notificaciones/<int:nid>")
    @requiere()
    def notificacion_abrir(nid):
        n = Notificacion.query.filter_by(id=nid, usuario_id=g.usuario.id).first_or_404()
        if not n.leida:
            n.leida, n.leida_en = True, ahora()
            db.session.commit()
        return redirect(n.url or url_for("notificaciones"))

    @app.route("/salud")
    def salud():
        """Comprobación rápida del despliegue (Vercel): base de datos y servicios configurados."""
        try:
            db.session.execute(db.text("select 1"))
            bd = "ok"
        except Exception as e:  # noqa: BLE001
            bd = f"error: {type(e).__name__}"
        cfg = current_app.config
        return jsonify({"estado": "ok" if bd == "ok" else "error", "base_de_datos": bd,
                        "motor": db.engine.url.get_backend_name(), "tiempo_real": realtime_configurado(),
                        "api_dni": f"configurada ({proveedor_actual()['nombre']})" if cfg.get("DNI_API_TOKEN") else "sin configurar (falta DNI_API_TOKEN)",
                        "secret_key": "por defecto: cámbiela" if cfg["SECRET_KEY"] == "cambie-esta-clave-en-produccion" else "configurada"})
