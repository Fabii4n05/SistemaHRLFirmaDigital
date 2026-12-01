"""Proceso 1 – Cita médica (admisión): pacientes, búsqueda por DNI con RENIEC y programación de citas."""
from datetime import date, timedelta

from flask import abort, flash, g, redirect, render_template, request, url_for
from sqlalchemy import or_

from ..models import Cita, Especialidad, Interconsulta, Notificacion, Paciente, Usuario, db
from ..notificaciones import notificar
from ..reniec import consultar_dni, verificado
from ..seguridad import auditar, dni_valido, requiere
from ..tiempo import ahora, hoy

# Turnos de consulta externa (propuesta): cada 20 minutos
HORARIOS = [f"{h:02d}:{m:02d}" for h in list(range(8, 13)) + list(range(14, 18)) for m in (0, 20, 40)]


def _fecha(valor, defecto):
    try:
        return date.fromisoformat(valor) if valor else defecto
    except ValueError:
        return defecto


def crear_paciente_desde_formulario(f, dni):
    """Registra al paciente con los datos que devolvió la API de DNI en esta sesión. Solo si el servicio no respondió
    se aceptan nombres escritos a mano (tomados del DNI físico del paciente)."""
    datos = verificado(dni)
    if datos:
        nombres, apellidos, fuente = datos["nombres"], datos["apellidos"], "RENIEC"
        nacimiento, sexo = _fecha(datos.get("fecha_nacimiento"), None), datos.get("sexo") or None
    else:
        nombres = " ".join(f.get("nombres", "").split())
        apellidos = " ".join(f.get("apellidos", "").split())
        fuente, nacimiento, sexo = "MANUAL", None, None
        if not nombres or not apellidos:
            return None, "Busque el DNI para completar los datos del paciente (o, si el servicio no responde, escríbalos tal como figuran en su DNI)."
    p = Paciente(dni=dni, nombres=nombres, apellidos=apellidos, sexo=sexo, fecha_nacimiento=nacimiento,
                 tiene_sis=bool(f.get("tiene_sis")), origen_datos=fuente, registrado_por_id=g.usuario.id)
    db.session.add(p)
    db.session.flush()
    auditar("PACIENTE_REGISTRADO", f"Paciente {p.id} DNI {p.dni} (datos: {fuente})")
    return p, None


def registrar(app):

    @app.route("/admision")
    @requiere("ADMISION", "ADMIN")
    def admision():
        dia = _fecha(request.args.get("fecha"), hoy())
        esp_id = request.args.get("especialidad", type=int)
        q = Cita.query.filter(Cita.fecha == dia)
        if esp_id:
            q = q.filter(Cita.especialidad_id == esp_id)
        citas = q.order_by(Cita.hora).all()
        de_hoy = Cita.query.filter(Cita.fecha == hoy()).all()
        kpi = {
            "hoy": len(de_hoy),
            "atendidas": sum(c.estado == "ATENDIDA" for c in de_hoy),
            "por_atender": sum(c.estado == "PROGRAMADA" for c in de_hoy),
            "proximas": Cita.query.filter(Cita.fecha > hoy(), Cita.estado == "PROGRAMADA").count(),
            "pacientes": Paciente.query.count(),
        }
        interconsultas = Interconsulta.query.filter_by(estado="PENDIENTE").order_by(Interconsulta.creado_en).all()
        return render_template("admision.html", citas=citas, dia=dia, esp_id=esp_id, kpi=kpi, interconsultas=interconsultas,
                               especialidades=Especialidad.query.order_by(Especialidad.nombre).all(), timedelta=timedelta)

    @app.route("/admision/pacientes")
    @requiere("ADMISION", "ADMIN")
    def pacientes():
        q = request.args.get("q", "").strip()
        consulta = Paciente.query
        reniec = None
        if q:
            patron = f"%{q}%"
            consulta = consulta.filter(or_(Paciente.dni.contains(q), Paciente.apellidos.ilike(patron), Paciente.nombres.ilike(patron)))
            if dni_valido(q) and not Paciente.query.filter_by(dni=q).first():
                reniec = consultar_dni(q)
                auditar("CONSULTA_DNI", f"DNI {q} desde Pacientes: {'encontrado' if reniec['ok'] else 'sin datos'} ({reniec.get('fuente')})")
                db.session.commit()
        lista = consulta.order_by(Paciente.apellidos, Paciente.nombres).limit(200).all()
        return render_template("pacientes.html", pacientes=lista, q=q, reniec=reniec, total=Paciente.query.count())

    @app.route("/admision/pacientes/nuevo", methods=["GET", "POST"])
    @requiere("ADMISION", "ADMIN")
    def paciente_nuevo():
        f = request.form if request.method == "POST" else request.args
        if request.method == "POST":
            dni = f.get("dni", "").strip()
            if not dni_valido(dni):
                flash("El DNI debe tener 8 dígitos.", "error")
            elif Paciente.query.filter_by(dni=dni).first():
                flash("Ya existe un paciente con ese DNI.", "error")
            else:
                p, error = crear_paciente_desde_formulario(f, dni)
                if error:
                    flash(error, "error")
                else:
                    db.session.commit()
                    flash(f"Paciente {p.nombres} {p.apellidos} registrado.", "ok")
                    return redirect(url_for("cita_nueva", dni=p.dni))
        return render_template("paciente_nuevo.html", f=f)

    @app.route("/admision/pacientes/<int:pid>")
    @requiere("ADMISION", "ADMIN")
    def paciente_detalle(pid):
        p = db.get_or_404(Paciente, pid)
        citas = Cita.query.filter_by(paciente_id=p.id).order_by(Cita.fecha.desc(), Cita.hora.desc()).all()
        return render_template("paciente_detalle.html", p=p, citas=citas)

    @app.route("/admision/citas/nueva", methods=["GET", "POST"])
    @requiere("ADMISION", "ADMIN")
    def cita_nueva():
        interconsulta = db.session.get(Interconsulta, request.values.get("interconsulta_id", type=int) or 0)
        f = request.form if request.method == "POST" else request.args
        if request.method == "POST":
            errores = []
            dni = f.get("dni", "").strip()
            medico = db.session.get(Usuario, f.get("medico_id", type=int) or 0)
            dia = _fecha(f.get("fecha"), None)
            hora = f.get("hora", "")
            if not dni_valido(dni):
                errores.append("Ingrese un DNI de 8 dígitos y búsquelo.")
            if not medico or medico.rol != "MEDICO" or not medico.activo:
                errores.append("Seleccione un médico válido.")
            if not dia or dia < hoy():
                errores.append("La fecha de la cita no puede ser anterior a hoy.")
            if hora not in HORARIOS:
                errores.append("Seleccione un horario de la lista.")
            elif dia == hoy() and hora <= ahora().strftime("%H:%M"):
                errores.append("Ese horario de hoy ya pasó. Elija uno posterior.")
            if not errores and Cita.query.filter_by(medico_id=medico.id, fecha=dia, hora=hora, estado="PROGRAMADA").first():
                errores.append(f"{medico.nombre} ya tiene una cita el {dia:%d/%m/%Y} a las {hora}. Elija otro horario.")
            paciente = Paciente.query.filter_by(dni=dni).first() if dni_valido(dni) else None
            if paciente and not errores and Cita.query.filter_by(paciente_id=paciente.id, fecha=dia, hora=hora, estado="PROGRAMADA").first():
                errores.append("El paciente ya tiene otra cita a esa misma hora.")
            if not errores and not paciente:
                paciente, error = crear_paciente_desde_formulario(f, dni)
                if error:
                    errores.append(error)
            if errores:
                db.session.rollback()
                for e in errores:
                    flash(e, "error")
            else:
                cita = Cita(paciente=paciente, especialidad_id=medico.especialidad_id, medico=medico, fecha=dia, hora=hora,
                            creado_por_id=g.usuario.id, observacion=(f.get("observacion") or "").strip()[:200] or None,
                            origen="INTERCONSULTA" if interconsulta else "ADMISION")
                db.session.add(cita)
                db.session.flush()
                if interconsulta:
                    interconsulta.estado, interconsulta.cita_id = "PROGRAMADA", cita.id
                auditar("CITA_PROGRAMADA", f"Cita {cita.id}: paciente {paciente.dni}, {medico.especialidad.nombre}, "
                                           f"{medico.usuario}, {cita.fecha} {cita.hora}")
                cuando = "hoy" if dia == hoy() else f"el {dia:%d/%m/%Y}"
                notificar(medico, "CITA_ASIGNADA", "Nueva cita asignada",
                          f"{paciente.nombres} {paciente.apellidos} · {cuando} a las {hora} · {medico.especialidad.nombre}",
                          url_for("medico", fecha=dia.isoformat(), resaltar=cita.id), cita=cita)
                db.session.commit()
                flash(f"Cita programada para {paciente.nombres} {paciente.apellidos} {cuando} a las {hora}. "
                      f"Se notificó a {medico.nombre}.", "ok")
                return redirect(url_for("admision", fecha=dia.isoformat()))
        medicos = Usuario.query.filter_by(rol="MEDICO", estado="ACTIVO").order_by(Usuario.especialidad_id, Usuario.nombre).all()
        sel_esp = interconsulta.especialidad_destino_id if interconsulta else f.get("especialidad_id", type=int)
        dni_inicial = f.get("dni") or (interconsulta.paciente.dni if interconsulta else "")
        return render_template("cita_nueva.html", f=f, medicos=medicos, sel_esp=sel_esp, dni_inicial=dni_inicial,
                               interconsulta=interconsulta, horarios=HORARIOS,
                               especialidades=Especialidad.query.order_by(Especialidad.nombre).all())

    @app.route("/admision/citas/<int:cid>/cancelar", methods=["POST"])
    @requiere("ADMISION", "ADMIN")
    def cita_cancelar(cid):
        cita = db.get_or_404(Cita, cid)
        if cita.estado == "PROGRAMADA":
            cita.estado = "CANCELADA"
            auditar("CITA_CANCELADA", f"Cita {cid}")
            Notificacion.query.filter_by(cita_id=cita.id, leida=False).update({"leida": True, "leida_en": ahora()})
            notificar(cita.medico, "CITA_CANCELADA", "Cita cancelada",
                      f"{cita.paciente.nombres} {cita.paciente.apellidos} · {cita.fecha:%d/%m/%Y} {cita.hora}",
                      url_for("medico", fecha=cita.fecha.isoformat()))
            db.session.commit()
            flash("Cita cancelada. Se avisó al médico.", "ok")
        return redirect(url_for("admision", fecha=cita.fecha.isoformat()))

    @app.route("/admision/horarios")
    @requiere("ADMISION", "ADMIN")
    def horarios_ocupados():
        medico_id = request.args.get("medico_id", type=int)
        dia = _fecha(request.args.get("fecha"), None)
        if not medico_id or not dia:
            abort(400)
        ocupados = [c.hora for c in Cita.query.filter_by(medico_id=medico_id, fecha=dia, estado="PROGRAMADA").all()]
        pasados = [h for h in HORARIOS if dia == hoy() and h <= ahora().strftime("%H:%M")]
        return {"ocupados": ocupados, "pasados": pasados}
