"""Proceso 4 – Farmacia: solo se dispensan recetas con firma digital válida del médico tratante."""
from flask import flash, g, redirect, render_template, request, url_for

from ..models import Dispensacion, Medicamento, Notificacion, Receta, db
from ..seguridad import auditar, requiere, sha256
from ..tiempo import ahora, hoy
from .medico import validar


def registrar(app):

    @app.route("/farmacia")
    @requiere("FARMACIA", "ADMIN")
    def farmacia():
        filtro = request.args.get("estado", "")
        q = Receta.query
        if filtro:
            q = q.filter(Receta.estado == filtro)
        recetas = q.order_by(Receta.id.desc()).limit(200).all()
        medicamentos = Medicamento.query.order_by(Medicamento.nombre).all()
        dispensadas_hoy = sum(1 for r in Receta.query.filter_by(estado="DISPENSADA").all()
                              if r.dispensacion and r.dispensacion.fecha.date() == hoy())
        kpi = {"por_dispensar": Receta.query.filter_by(estado="FIRMADA").count(),
               "sin_firma": Receta.query.filter_by(estado="PENDIENTE_FIRMA").count(),
               "dispensadas_hoy": dispensadas_hoy,
               "stock_bajo": sum(1 for m in medicamentos if m.stock < m.stock_minimo)}
        return render_template("farmacia.html", recetas=recetas, medicamentos=medicamentos, kpi=kpi, filtro=filtro)

    @app.route("/farmacia/receta/<int:rid>", methods=["GET", "POST"])
    @requiere("FARMACIA", "ADMIN")
    def receta(rid):
        rec = db.get_or_404(Receta, rid)
        doc = rec.documento
        verificacion = None
        Notificacion.query.filter_by(usuario_id=g.usuario.id, leida=False, url=url_for("receta", rid=rid)).update(
            {"leida": True, "leida_en": ahora()})
        if doc and doc.estado == "FIRMADO":
            # Se vuelve a comprobar el archivo firmado antes de dispensar
            datos = doc.archivo_firmado.datos
            hash_ok = sha256(datos) == doc.hash_firmado
            res = validar(doc, datos)
            verificacion = {"hash_ok": hash_ok, "firma_ok": res["aceptado"], "ok": hash_ok and res["aceptado"]}
        if request.method == "POST":
            if rec.estado == "DISPENSADA":
                flash("Esta receta ya fue dispensada.", "error")
            elif not verificacion or not verificacion["ok"]:
                auditar("DISPENSACION_BLOQUEADA", f"Receta {rid}: sin firma digital válida")
                db.session.commit()
                flash("No se puede dispensar: la receta no tiene una firma digital válida del médico tratante.", "error")
            else:
                faltan = [it.medicamento.nombre for it in rec.items if it.medicamento.stock < it.cantidad]
                if faltan:
                    flash("Stock insuficiente: " + ", ".join(faltan), "error")
                else:
                    for it in rec.items:
                        it.medicamento.stock -= it.cantidad
                    rec.estado = "DISPENSADA"
                    db.session.add(Dispensacion(receta=rec, usuario_id=g.usuario.id, observacion=request.form.get("observacion")))
                    auditar("RECETA_DISPENSADA", f"Receta {rid} ({doc.codigo}); firma verificada nuevamente")
                    db.session.commit()
                    flash("Receta dispensada.", "ok")
            return redirect(url_for("receta", rid=rid))
        db.session.commit()
        return render_template("receta.html", rec=rec, doc=doc, verificacion=verificacion)
