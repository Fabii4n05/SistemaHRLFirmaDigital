"""DITI: reporte con estadísticas, auditoría, gestión de usuarios y respaldo."""
import csv
import io
import json
import secrets
import string
import zipfile
from collections import Counter, defaultdict
from datetime import date, datetime, timedelta

from flask import Response, abort, flash, g, redirect, render_template, request, send_file, url_for
from sqlalchemy import or_

from ..models import (ESTADOS_USUARIO, OPCIONES_REGISTRO, Archivo, Atencion, Auditoria, Cita, Dispensacion, Documento,
                      Especialidad, IntentoFirma, Paciente, Receta, Usuario, db)
from ..notificaciones import realtime_configurado
from ..reniec import PROVEEDORES, consultar_dni, proveedor_actual
from ..seguridad import auditar, dni_valido, problemas_clave, requiere, sha256
from ..tiempo import ahora, hoy
from .auth import crear_usuario, validar_datos_usuario

OPCIONES_ALTA = OPCIONES_REGISTRO + [("ADMIN", "ADMIN", None, "DITI (administrador)")]


def _rango():
    """Rango de fechas del reporte: últimos N días o desde/hasta."""
    try:
        hasta = date.fromisoformat(request.args["hasta"]) if request.args.get("hasta") else hoy()
        desde = date.fromisoformat(request.args["desde"]) if request.args.get("desde") else None
    except ValueError:
        hasta, desde = hoy(), None
    dias = request.args.get("dias", type=int) or 30
    if not desde:
        desde = hasta - timedelta(days=dias - 1)
    if desde > hasta:
        desde, hasta = hasta, desde
    return desde, hasta


MOTIVO_CORTO = {
    "El archivo es un PDF legible": "PDF dañado o inválido",
    "El PDF contiene una firma digital": "PDF sin firma digital",
    "La firma se pudo analizar": "Firma no analizable",
    "Integridad: el documento no se modificó después de firmar": "PDF alterado tras firmar",
    "La firma es criptográficamente válida": "Firma inválida",
    "Es el mismo documento que generó el sistema": "No es el mismo documento",
    "El DNI del certificado coincide con el del médico": "DNI no coincide",
    "Cadena de confianza hasta la entidad emisora (RENIEC)": "Sin cadena RENIEC",
}


def calcular_estadisticas(desde, hasta, esp_id=None):
    ini, fin = datetime.combine(desde, datetime.min.time()), datetime.combine(hasta, datetime.max.time())
    especialidades = Especialidad.query.order_by(Especialidad.nombre).all()
    q_citas = Cita.query.filter(Cita.fecha >= desde, Cita.fecha <= hasta)
    q_at = Atencion.query.join(Cita, Atencion.cita_id == Cita.id).filter(Atencion.creado_en >= ini, Atencion.creado_en <= fin)
    if esp_id:
        q_citas = q_citas.filter(Cita.especialidad_id == esp_id)
        q_at = q_at.filter(Cita.especialidad_id == esp_id)
    citas, atenciones = q_citas.all(), q_at.all()
    ids_at = {a.id for a in atenciones}
    documentos = [d for a in atenciones for d in a.documentos]
    firmados = [d for d in documentos if d.estado == "FIRMADO"]
    intentos = [i for d in documentos for i in d.intentos]
    recetas = [a.receta for a in atenciones if a.receta]

    # Serie diaria
    etiquetas, serie_citas, serie_atenciones, serie_firmas = [], [], [], []
    por_dia_citas = Counter(c.fecha for c in citas if c.estado != "CANCELADA")
    por_dia_at = Counter(a.creado_en.date() for a in atenciones)
    por_dia_firmas = Counter(d.validado_en.date() for d in firmados if d.validado_en)
    d = desde
    while d <= hasta:
        etiquetas.append(d.strftime("%d/%m"))
        serie_citas.append(por_dia_citas.get(d, 0))
        serie_atenciones.append(por_dia_at.get(d, 0))
        serie_firmas.append(por_dia_firmas.get(d, 0))
        d += timedelta(days=1)

    # Por especialidad
    filas = []
    for esp in especialidades:
        if esp_id and esp.id != esp_id:
            continue
        docs_e = [x for x in documentos if x.atencion.cita.especialidad_id == esp.id]
        firm_e = sum(1 for x in docs_e if x.estado == "FIRMADO")
        filas.append({"especialidad": esp.nombre, "icono": esp.icono,
                      "citas": sum(1 for c in citas if c.especialidad_id == esp.id and c.estado != "CANCELADA"),
                      "atenciones": sum(1 for a in atenciones if a.cita.especialidad_id == esp.id),
                      "total": len(docs_e), "firmados": firm_e, "pendientes": len(docs_e) - firm_e,
                      "pct": round(100 * firm_e / len(docs_e), 1) if docs_e else None})

    # Diagnósticos, médicos, rechazos
    top_cie = Counter(f"{a.cie10_codigo} · {a.cie10.descripcion}" for a in atenciones).most_common(6)
    por_medico = Counter(a.medico.nombre for a in atenciones).most_common(8)
    motivos = Counter()
    for i in intentos:
        if i.resultado == "RECHAZADO":
            try:
                res = json.loads(i.detalle_json or "{}")
            except ValueError:
                res = {}
            fallidas = [c["nombre"] for c in res.get("comprobaciones", []) if c.get("obligatoria") and not c.get("ok")]
            motivo = fallidas[0] if fallidas else "Otro motivo"
            motivos[MOTIVO_CORTO.get(motivo, motivo)] += 1
    horas_firma = [(x.validado_en - x.creado_en).total_seconds() / 3600 for x in firmados if x.validado_en and x.creado_en]
    pacientes_nuevos = Paciente.query.filter(Paciente.creado_en >= ini, Paciente.creado_en <= fin).all()
    estados_citas = Counter(c.estado for c in citas)
    estados_recetas = Counter(r.estado for r in recetas)
    origen = Counter(p.origen_datos for p in pacientes_nuevos)

    kpi = {
        "citas": len(citas) - estados_citas.get("CANCELADA", 0),
        "pct_atendidas": round(100 * estados_citas.get("ATENDIDA", 0) / max(1, len(citas) - estados_citas.get("CANCELADA", 0)), 1),
        "atenciones": len(atenciones),
        "documentos": len(documentos), "firmados": len(firmados),
        "pct_firmados": round(100 * len(firmados) / len(documentos), 1) if documentos else None,
        "horas_firma": round(sum(horas_firma) / len(horas_firma), 1) if horas_firma else None,
        "dispensadas": estados_recetas.get("DISPENSADA", 0), "recetas": len(recetas),
        "rechazos": sum(1 for i in intentos if i.resultado == "RECHAZADO"),
        "intentos": len(intentos),
        "pacientes_nuevos": len(pacientes_nuevos),
        "pct_reniec": round(100 * origen.get("RENIEC", 0) / len(pacientes_nuevos), 1) if pacientes_nuevos else None,
        "servicios_100": sum(1 for f in filas if f["total"] and f["firmados"] == f["total"]),
        "servicios_con_docs": sum(1 for f in filas if f["total"]),
    }
    graficos = {
        "diario": {"etiquetas": etiquetas, "citas": serie_citas, "atenciones": serie_atenciones, "firmas": serie_firmas},
        "especialidad": {"etiquetas": [f["especialidad"] for f in filas], "firmados": [f["firmados"] for f in filas],
                         "pendientes": [f["pendientes"] for f in filas], "citas": [f["citas"] for f in filas]},
        "cie10": {"etiquetas": [c for c, _ in top_cie], "valores": [n for _, n in top_cie]},
        "medicos": {"etiquetas": [m for m, _ in por_medico], "valores": [n for _, n in por_medico]},
        "validacion": {"aceptados": kpi["intentos"] - kpi["rechazos"], "rechazados": kpi["rechazos"]},
        "motivos": {"etiquetas": [m for m, _ in motivos.most_common(5)], "valores": [n for _, n in motivos.most_common(5)]},
        "recetas": {"etiquetas": ["Pendiente de firma", "Firmada", "Dispensada"],
                    "valores": [estados_recetas.get("PENDIENTE_FIRMA", 0), estados_recetas.get("FIRMADA", 0), estados_recetas.get("DISPENSADA", 0)]},
        "citas_estado": {"etiquetas": ["Atendida", "Programada", "Cancelada"],
                         "valores": [estados_citas.get("ATENDIDA", 0), estados_citas.get("PROGRAMADA", 0), estados_citas.get("CANCELADA", 0)]},
    }
    return {"kpi": kpi, "filas": filas, "graficos": graficos, "especialidades": especialidades}


def clave_temporal():
    alfabeto = string.ascii_letters + string.digits
    while True:
        c = "".join(secrets.choice(alfabeto) for _ in range(12))
        if any(x.isdigit() for x in c) and any(x.isalpha() for x in c):
            return c


def registrar(app):

    @app.route("/reporte")
    @requiere("ADMIN")
    def reporte():
        desde, hasta = _rango()
        esp_id = request.args.get("especialidad", type=int)
        datos = calcular_estadisticas(desde, hasta, esp_id)
        return render_template("reporte.html", desde=desde, hasta=hasta, esp_id=esp_id, dias=request.args.get("dias", type=int), **datos)

    @app.route("/reporte/csv")
    @requiere("ADMIN")
    def reporte_csv():
        desde, hasta = _rango()
        datos = calcular_estadisticas(desde, hasta, request.args.get("especialidad", type=int))
        salida = io.StringIO()
        w = csv.writer(salida, delimiter=";")
        w.writerow([f"Reporte de firma digital HRL – del {desde:%d/%m/%Y} al {hasta:%d/%m/%Y}"])
        w.writerow(["Especialidad", "Citas", "Atenciones", "Documentos", "Firmados", "Pendientes", "% firmado"])
        for f in datos["filas"]:
            w.writerow([f["especialidad"], f["citas"], f["atenciones"], f["total"], f["firmados"], f["pendientes"],
                        "" if f["pct"] is None else str(f["pct"]).replace(".", ",")])
        w.writerow([])
        w.writerow(["Fecha", "Citas", "Atenciones", "Documentos firmados"])
        gd = datos["graficos"]["diario"]
        for i, e in enumerate(gd["etiquetas"]):
            w.writerow([e, gd["citas"][i], gd["atenciones"][i], gd["firmas"][i]])
        auditar("REPORTE_EXPORTADO", f"CSV del {desde} al {hasta}")
        db.session.commit()
        return Response("﻿" + salida.getvalue(), mimetype="text/csv",
                        headers={"Content-Disposition": f"attachment; filename=reporte_firma_{desde}_{hasta}.csv"})

    @app.route("/auditoria")
    @requiere("ADMIN")
    def auditoria():
        q = Auditoria.query
        accion, texto = request.args.get("accion", ""), request.args.get("q", "").strip()
        if accion:
            q = q.filter(Auditoria.accion == accion)
        if texto:
            q = q.outerjoin(Usuario, Auditoria.usuario_id == Usuario.id).filter(
                or_(Auditoria.detalle.ilike(f"%{texto}%"), Usuario.usuario.ilike(f"%{texto}%"), Auditoria.ip.ilike(f"%{texto}%")))
        pagina = max(1, request.args.get("pagina", 1, type=int))
        total = q.count()
        registros = q.order_by(Auditoria.id.desc()).offset((pagina - 1) * 50).limit(50).all()
        acciones = [a for (a,) in db.session.query(Auditoria.accion).distinct().order_by(Auditoria.accion).all()]
        intentos = IntentoFirma.query.order_by(IntentoFirma.id.desc()).limit(15).all()
        return render_template("auditoria.html", registros=registros, intentos=intentos, acciones=acciones, accion=accion, q=texto,
                               pagina=pagina, paginas=max(1, (total + 49) // 50), total=total)

    # ---------- usuarios
    @app.route("/usuarios")
    @requiere("ADMIN")
    def usuarios():
        rol, texto = request.args.get("rol", ""), request.args.get("q", "").strip()
        q = Usuario.query.filter(Usuario.estado != "PENDIENTE")
        if rol:
            q = q.filter(Usuario.rol == rol)
        if texto:
            q = q.filter(or_(Usuario.nombre.ilike(f"%{texto}%"), Usuario.usuario.ilike(f"%{texto}%"), Usuario.dni.contains(texto)))
        pendientes = Usuario.query.filter_by(estado="PENDIENTE").order_by(Usuario.creado_en).all()
        return render_template("usuarios.html", usuarios=q.order_by(Usuario.rol, Usuario.nombre).all(), pendientes=pendientes,
                               rol=rol, q=texto, ESTADOS=ESTADOS_USUARIO, especialidades=Especialidad.query.order_by(Especialidad.nombre).all())

    @app.route("/usuarios/nuevo", methods=["GET", "POST"])
    @requiere("ADMIN")
    def usuario_nuevo():
        f = request.form if request.method == "POST" else {}
        if request.method == "POST":
            errores, datos = validar_datos_usuario(f, para_registro=False)
            if f.get("tipo_cuenta") == "ADMIN":
                errores = [e for e in errores if e != "Seleccione el tipo de cuenta."]
                datos["opcion"] = OPCIONES_ALTA[-1]
            clave = f.get("clave") or clave_temporal()
            errores += [f"La clave {p}." for p in problemas_clave(clave, datos["usuario"], datos["dni"])]
            if errores:
                for e in errores:
                    flash(e, "error")
            else:
                u = crear_usuario(datos, clave, "ACTIVO", debe_cambiar=True)
                u.aprobado_por_id, u.aprobado_en = g.usuario.id, ahora()
                auditar("USUARIO_CREADO", f"{u.usuario} ({u.nombre_rol}) creado por la DITI")
                db.session.commit()
                flash(f"Usuario {u.usuario} creado. Clave temporal: {clave} — entréguela al usuario; "
                      "deberá cambiarla en su primer ingreso.", "ok")
                return redirect(url_for("usuarios"))
        return render_template("usuario_nuevo.html", opciones=OPCIONES_ALTA, f=f)

    def _usuario_o_404(uid):
        u = db.get_or_404(Usuario, uid)
        return u

    @app.route("/usuarios/<int:uid>/aprobar", methods=["POST"])
    @requiere("ADMIN")
    def usuario_aprobar(uid):
        u = _usuario_o_404(uid)
        if u.estado == "PENDIENTE":
            u.estado, u.aprobado_por_id, u.aprobado_en = "ACTIVO", g.usuario.id, ahora()
            auditar("USUARIO_APROBADO", f"{u.usuario} ({u.nombre_rol})")
            db.session.commit()
            flash(f"Cuenta de {u.nombre} aprobada. Ya puede ingresar con su usuario {u.usuario}.", "ok")
        return redirect(url_for("usuarios"))

    @app.route("/usuarios/<int:uid>/rechazar", methods=["POST"])
    @requiere("ADMIN")
    def usuario_rechazar(uid):
        u = _usuario_o_404(uid)
        if u.estado == "PENDIENTE":
            u.estado = "RECHAZADO"
            auditar("USUARIO_RECHAZADO", f"{u.usuario} ({u.nombre_rol})")
            db.session.commit()
            flash(f"Solicitud de {u.nombre} rechazada.", "ok")
        return redirect(url_for("usuarios"))

    @app.route("/usuarios/<int:uid>/editar", methods=["POST"])
    @requiere("ADMIN")
    def usuario_editar(uid):
        u = _usuario_o_404(uid)
        dni = request.form.get("dni", "").strip()
        if u.rol == "MEDICO" and not (dni.isdigit() and len(dni) == 8):
            flash("El DNI del médico debe tener 8 dígitos.", "error")
            return redirect(url_for("usuarios"))
        antes = (u.nombre, u.dni, u.colegiatura)
        u.nombre = " ".join(request.form.get("nombre", "").split()) or u.nombre
        u.dni = dni or None
        u.colegiatura = request.form.get("colegiatura", "").strip() or None
        u.correo = request.form.get("correo", "").strip() or None
        if u.rol == "MEDICO" and request.form.get("especialidad_id", type=int):
            u.especialidad_id = request.form.get("especialidad_id", type=int)
        auditar("USUARIO_MODIFICADO", f"{u.usuario}: {antes} → {(u.nombre, u.dni, u.colegiatura)}")
        db.session.commit()
        flash(f"Usuario {u.usuario} actualizado.", "ok")
        return redirect(url_for("usuarios"))

    @app.route("/usuarios/<int:uid>/estado", methods=["POST"])
    @requiere("ADMIN")
    def usuario_estado(uid):
        u = _usuario_o_404(uid)
        if u.id == g.usuario.id:
            flash("No puede desactivar su propia cuenta.", "error")
        else:
            u.estado = "INACTIVO" if u.estado == "ACTIVO" else "ACTIVO"
            auditar("USUARIO_" + ("DESACTIVADO" if u.estado == "INACTIVO" else "ACTIVADO"), u.usuario)
            db.session.commit()
            flash(f"Usuario {u.usuario}: {ESTADOS_USUARIO[u.estado].lower()}.", "ok")
        return redirect(url_for("usuarios"))

    @app.route("/usuarios/<int:uid>/desbloquear", methods=["POST"])
    @requiere("ADMIN")
    def usuario_desbloquear(uid):
        u = _usuario_o_404(uid)
        u.bloqueado_hasta, u.intentos_fallidos = None, 0
        auditar("USUARIO_DESBLOQUEADO", u.usuario)
        db.session.commit()
        flash(f"Usuario {u.usuario} desbloqueado.", "ok")
        return redirect(url_for("usuarios"))

    @app.route("/usuarios/<int:uid>/restablecer", methods=["POST"])
    @requiere("ADMIN")
    def usuario_restablecer(uid):
        u = _usuario_o_404(uid)
        clave = clave_temporal()
        u.fijar_clave(clave)
        u.debe_cambiar_clave, u.bloqueado_hasta, u.intentos_fallidos = True, None, 0
        auditar("CLAVE_RESTABLECIDA", f"{u.usuario} (clave temporal entregada por la DITI)")
        db.session.commit()
        flash(f"Clave temporal de {u.usuario}: {clave} — entréguela verificando la identidad; deberá cambiarla al ingresar.", "ok")
        return redirect(url_for("usuarios"))

    # ---------- integraciones (Supabase, Realtime y API de DNI)
    @app.route("/integraciones", methods=["GET", "POST"])
    @requiere("ADMIN")
    def integraciones():
        prueba = None
        if request.method == "POST":
            dni = request.form.get("dni", "").strip()
            if not dni_valido(dni):
                flash("Ingrese un DNI de 8 dígitos para la prueba.", "error")
            else:
                prueba = consultar_dni(dni)
                prueba["dni"] = dni
                auditar("PRUEBA_API_DNI", f"DNI {dni}: {'encontrado' if prueba['ok'] else 'sin datos'} ({prueba.get('proveedor') or prueba.get('fuente')})")
                db.session.commit()
        motor = db.engine.url.get_backend_name()
        host = db.engine.url.host or ""
        return render_template("integraciones.html", prov=proveedor_actual(), proveedores=PROVEEDORES, prueba=prueba,
                               motor=motor, es_supabase="supabase" in host, rt_ok=realtime_configurado(),
                               supabase_url=app.config.get("SUPABASE_URL"))

    # ---------- respaldo (control 8.13)
    @app.route("/respaldo", methods=["GET", "POST"])
    @requiere("ADMIN")
    def respaldo():
        if request.method == "POST":
            buf = io.BytesIO()
            manifiesto = []
            with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
                for tabla in db.metadata.sorted_tables:
                    columnas = [c for c in tabla.columns if c.name != "datos"]
                    filas = [{c.name: (v.isoformat() if isinstance(v, (date, datetime)) else v) for c, v in zip(columnas, fila)}
                             for fila in db.session.execute(db.select(*columnas)).all()]
                    contenido = json.dumps(filas, ensure_ascii=False, indent=1, default=str).encode()
                    z.writestr(f"datos/{tabla.name}.json", contenido)
                    manifiesto.append((f"datos/{tabla.name}.json", sha256(contenido), len(filas)))
                for doc in Documento.query.filter_by(estado="FIRMADO").order_by(Documento.id).all():
                    datos = doc.archivo_firmado.datos
                    z.writestr(f"pdf_firmados/{doc.codigo}_firmado.pdf", datos)
                    manifiesto.append((f"pdf_firmados/{doc.codigo}_firmado.pdf", sha256(datos), 1))
                lineas = ["archivo;sha256;registros"] + [f"{a};{h};{n}" for a, h, n in manifiesto]
                z.writestr("MANIFIESTO_SHA256.csv", "\n".join(lineas))
            nombre = f"respaldo_hrl_{ahora():%Y%m%d_%H%M%S}.zip"
            auditar("RESPALDO_DESCARGADO", f"{nombre}: {len(manifiesto)} archivos; SHA-256 {sha256(buf.getvalue())}")
            db.session.commit()
            buf.seek(0)
            return send_file(buf, as_attachment=True, download_name=nombre, mimetype="application/zip")
        ultimos = Auditoria.query.filter(Auditoria.accion.in_(("RESPALDO_DESCARGADO", "RESPALDO_CREADO"))).order_by(Auditoria.id.desc()).limit(10).all()
        conteo = {"tablas": len(db.metadata.sorted_tables), "firmados": Documento.query.filter_by(estado="FIRMADO").count(),
                  "archivos": Archivo.query.count(), "pacientes": Paciente.query.count()}
        es_supabase = db.engine.url.get_backend_name() == "postgresql"
        return render_template("respaldo.html", ultimos=ultimos, conteo=conteo, es_supabase=es_supabase)
