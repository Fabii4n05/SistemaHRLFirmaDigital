"""Procesos 2 y 3 – Especialidades y diagnóstico (médico): agenda, atención, PDF y validación de la firma."""
import io
import json
from datetime import date, datetime

from flask import abort, current_app, flash, g, redirect, render_template, request, send_file, url_for
from sqlalchemy import func

from ..firma import validar_pdf_firmado
from ..models import (Atencion, Cie10, Cita, Documento, Especialidad, IntentoFirma, Interconsulta, Medicamento,
                      Notificacion, Receta, RecetaItem, db)
from ..notificaciones import notificar_rol
from ..pdfs import pdf_atencion, pdf_receta
from ..seguridad import auditar, guardar_archivo, requiere, sha256
from ..tiempo import ahora, hoy


def siguiente_codigo(prefijo):
    ultimo = db.session.query(func.count(Documento.id)).filter(Documento.codigo.like(f"{prefijo}-%")).scalar() or 0
    return f"{prefijo}-{ultimo + 1:06d}"


def guardar_documento(tipo, atencion, receta=None):
    prefijo = "ATE" if tipo == "ATENCION" else "REC"
    codigo = siguiente_codigo(prefijo)
    datos = pdf_atencion(atencion, codigo) if tipo == "ATENCION" else pdf_receta(receta, codigo)
    archivo = guardar_archivo(f"{codigo}.pdf", datos)
    doc = Documento(codigo=codigo, tipo=tipo, atencion=atencion, receta=receta, archivo_original=archivo, hash_original=archivo.sha256)
    db.session.add(doc)
    db.session.flush()
    return doc


def puede_ver_documento(doc):
    u = g.usuario
    if u.rol == "ADMIN":
        return True
    if u.rol == "MEDICO":
        return doc.atencion.medico_id == u.id
    if u.rol == "FARMACIA":
        return doc.tipo == "RECETA"
    return False


def validar(doc, datos):
    cfg = current_app.config
    return validar_pdf_firmado(datos, doc.archivo_original.datos, doc.codigo, doc.atencion.medico.dni, cfg["CARPETA_CERTS_CONFIANZA"],
                               exigir_cadena=cfg["EXIGIR_CADENA_RENIEC"], exigir_mismo_documento=cfg["EXIGIR_MISMO_DOCUMENTO"],
                               validar_dni=cfg.get("VALIDAR_DNI_MEDICO", False))


def registrar(app):

    @app.route("/medico")
    @requiere("MEDICO")
    def medico():
        u = g.usuario
        try:
            dia = date.fromisoformat(request.args.get("fecha", "")) if request.args.get("fecha") else hoy()
        except ValueError:
            dia = hoy()
        resaltar = request.args.get("resaltar", type=int)
        if resaltar:  # viene de una notificación: se marca como revisada
            Notificacion.query.filter_by(usuario_id=u.id, cita_id=resaltar, leida=False).update({"leida": True, "leida_en": ahora()})
            db.session.commit()
        citas = Cita.query.filter_by(medico_id=u.id, fecha=dia).filter(Cita.estado != "CANCELADA").order_by(Cita.hora).all()
        proximas = (Cita.query.filter(Cita.medico_id == u.id, Cita.fecha > dia, Cita.estado == "PROGRAMADA")
                    .order_by(Cita.fecha, Cita.hora).limit(8).all())
        nuevas = {n.cita_id for n in Notificacion.query.filter_by(usuario_id=u.id, leida=False, tipo="CITA_ASIGNADA").all()}
        pendientes = (Documento.query.join(Atencion).filter(Atencion.medico_id == u.id, Documento.estado == "PENDIENTE")
                      .order_by(Documento.id).all())
        atenciones = Atencion.query.filter_by(medico_id=u.id).order_by(Atencion.id.desc()).limit(8).all()
        inicio_mes = hoy().replace(day=1)
        firmados_mes = (Documento.query.join(Atencion).filter(Atencion.medico_id == u.id, Documento.estado == "FIRMADO",
                                                              Documento.validado_en >= datetime.combine(inicio_mes, datetime.min.time())).count())
        kpi = {"citas": len(citas), "por_atender": sum(c.estado == "PROGRAMADA" for c in citas),
               "pendientes": len(pendientes), "firmados_mes": firmados_mes}
        return render_template("medico.html", citas=citas, proximas=proximas, pendientes=pendientes, atenciones=atenciones,
                               dia=dia, resaltar=resaltar, nuevas=nuevas, kpi=kpi)

    @app.route("/medico/atender/<int:cid>", methods=["GET", "POST"])
    @requiere("MEDICO")
    def atender(cid):
        cita = db.get_or_404(Cita, cid)
        if cita.medico_id != g.usuario.id:
            abort(403)
        if cita.estado != "PROGRAMADA":
            flash("Esta cita ya fue atendida o cancelada.", "error")
            return redirect(url_for("medico"))
        if not (g.usuario.dni and len(g.usuario.dni) == 8):
            flash("Su usuario no tiene DNI registrado. Pida a la DITI que lo registre antes de atender "
                  "(es el DNI que se compara con el certificado del DNIe).", "error")
            return redirect(url_for("medico"))
        Notificacion.query.filter_by(usuario_id=g.usuario.id, cita_id=cita.id, leida=False).update({"leida": True, "leida_en": ahora()})
        if request.method == "POST":
            f = request.form
            if not f.get("motivo", "").strip() or not db.session.get(Cie10, f.get("cie10", "")):
                flash("Complete el motivo de consulta y el diagnóstico CIE-10.", "error")
                return redirect(url_for("atender", cid=cid))
            at = Atencion(cita=cita, paciente_id=cita.paciente_id, medico_id=g.usuario.id, motivo=f["motivo"].strip(),
                          examen=f.get("examen"), cie10_codigo=f["cie10"], diagnostico_detalle=f.get("diagnostico_detalle"),
                          indicaciones=f.get("indicaciones"))
            db.session.add(at)
            db.session.flush()
            if f.get("ic_especialidad", type=int):
                esp = db.session.get(Especialidad, f.get("ic_especialidad", type=int))
                db.session.add(Interconsulta(atencion=at, paciente_id=cita.paciente_id, especialidad_destino_id=esp.id,
                                             motivo=f.get("ic_motivo")))
                notificar_rol("ADMISION", "INTERCONSULTA", "Interconsulta por programar",
                              f"{cita.paciente.nombres} {cita.paciente.apellidos} → {esp.nombre}", url_for("admision") + "#interconsultas")
            items = []
            for i in range(1, 5):
                med_id, cant = f.get(f"med_{i}", type=int), f.get(f"cant_{i}", type=int)
                if med_id and cant:
                    items.append(RecetaItem(medicamento_id=med_id, dosis=f.get(f"dosis_{i}"), frecuencia=f.get(f"frec_{i}"),
                                            duracion_dias=f.get(f"dias_{i}", type=int), cantidad=cant))
            receta = None
            if items:
                receta = Receta(atencion=at, items=items)
                db.session.add(receta)
            cita.estado = "ATENDIDA"
            db.session.flush()
            db.session.refresh(at)
            docs = [guardar_documento("ATENCION", at).codigo]
            if receta:
                docs.append(guardar_documento("RECETA", at, receta).codigo)
            auditar("ATENCION_REGISTRADA", f"Atención {at.id} (cita {cid}); documentos generados: {', '.join(docs)}")
            db.session.commit()
            flash("Atención registrada. Descargue cada PDF, fírmelo con Firma Perú y súbalo firmado.", "ok")
            return redirect(url_for("atencion", aid=at.id))
        db.session.commit()
        historial = (Atencion.query.filter(Atencion.paciente_id == cita.paciente_id).order_by(Atencion.id.desc()).limit(5).all())
        return render_template("atender.html", cita=cita, historial=historial, cie10=Cie10.query.order_by(Cie10.codigo).all(),
                               medicamentos=Medicamento.query.order_by(Medicamento.nombre).all(),
                               especialidades=Especialidad.query.filter(Especialidad.id != cita.especialidad_id).order_by(Especialidad.nombre).all())

    @app.route("/atencion/<int:aid>")
    @requiere("MEDICO", "ADMIN")
    def atencion(aid):
        at = db.get_or_404(Atencion, aid)
        if g.usuario.rol == "MEDICO" and at.medico_id != g.usuario.id:
            abort(403)
        return render_template("atencion.html", at=at)

    # ---------- documentos y firma
    @app.route("/documento/<int:did>/original")
    @requiere("MEDICO", "ADMIN", "FARMACIA")
    def doc_original(did):
        doc = db.get_or_404(Documento, did)
        if not puede_ver_documento(doc):
            abort(403)
        auditar("DOCUMENTO_DESCARGADO", f"{doc.codigo} (original para firmar)")
        db.session.commit()
        return send_file(io.BytesIO(doc.archivo_original.datos), as_attachment=True, download_name=f"{doc.codigo}.pdf",
                         mimetype="application/pdf")

    @app.route("/documento/<int:did>/firmado")
    @requiere("MEDICO", "ADMIN", "FARMACIA")
    def doc_firmado(did):
        doc = db.get_or_404(Documento, did)
        if not puede_ver_documento(doc) or doc.estado != "FIRMADO":
            abort(404)
        return send_file(io.BytesIO(doc.archivo_firmado.datos), as_attachment=False, download_name=f"{doc.codigo}_firmado.pdf",
                         mimetype="application/pdf")

    @app.route("/documento/<int:did>/subir", methods=["POST"])
    @requiere("MEDICO")
    def doc_subir(did):
        doc = db.get_or_404(Documento, did)
        at = doc.atencion
        if at.medico_id != g.usuario.id:
            abort(403)
        if doc.estado == "FIRMADO":
            flash("Este documento ya está firmado y bloqueado.", "error")
            return redirect(url_for("atencion", aid=at.id))
        archivo = request.files.get("archivo")
        if not archivo or not archivo.filename:
            flash("Seleccione el PDF firmado.", "error")
            return redirect(url_for("atencion", aid=at.id))
        datos = archivo.read()
        res = validar(doc, datos)
        h = sha256(datos)
        aceptado = res["aceptado"]
        guardado = guardar_archivo(f"{doc.codigo}_{'firmado' if aceptado else 'rechazado_' + ahora().strftime('%Y%m%d%H%M%S')}.pdf", datos)
        db.session.flush()
        intento = IntentoFirma(documento=doc, usuario_id=g.usuario.id, nombre_archivo=archivo.filename[:255], hash_archivo=h,
                               archivo_id=guardado.id, resultado="ACEPTADO" if aceptado else "RECHAZADO",
                               detalle_json=json.dumps(res, ensure_ascii=False, default=str))
        db.session.add(intento)
        db.session.flush()
        if aceptado:
            fir = res["firmante"]
            doc.estado, doc.archivo_firmado, doc.hash_firmado = "FIRMADO", guardado, h
            doc.firmante_nombre, doc.firmante_dni, doc.firmante_emisor = fir["nombre"], fir["dni"], fir["emisor"][:255]
            doc.fecha_firma = datetime.fromisoformat(fir["fecha"]).replace(tzinfo=None) if fir["fecha"] else None
            doc.cadena_confianza, doc.validado_en = fir["confianza"], ahora()
            if doc.tipo == "ATENCION":
                at.estado = "FIRMADA"
            elif doc.receta:
                doc.receta.estado = "FIRMADA"
                notificar_rol("FARMACIA", "RECETA_FIRMADA", "Receta firmada lista para dispensar",
                              f"{doc.codigo} · {at.paciente.nombres} {at.paciente.apellidos} · {at.medico.nombre}",
                              url_for("receta", rid=doc.receta.id))
            auditar("FIRMA_ACEPTADA", f"{doc.codigo}: firmante {fir['nombre']} (DNI {fir['dni']}); SHA-256 {h}")
        else:
            motivos = "; ".join(c["nombre"] for c in res["comprobaciones"] if c["obligatoria"] and not c["ok"])
            auditar("FIRMA_RECHAZADA", f"{doc.codigo}: {motivos}")
        db.session.commit()
        return redirect(url_for("doc_resultado", did=doc.id, iid=intento.id))

    @app.route("/documento/<int:did>/resultado/<int:iid>")
    @requiere("MEDICO", "ADMIN")
    def doc_resultado(did, iid):
        intento = db.get_or_404(IntentoFirma, iid)
        if intento.documento_id != did or not puede_ver_documento(intento.documento):
            abort(404)
        return render_template("resultado.html", intento=intento, doc=intento.documento, res=json.loads(intento.detalle_json))
