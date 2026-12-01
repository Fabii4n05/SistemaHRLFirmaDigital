"""Generación de los PDF que el médico firma con su DNIe (ReportLab)."""
import io

from flask import current_app

from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

AZUL = colors.HexColor("#1F4E79")
GRIS = colors.HexColor("#5A6470")

_estilos = getSampleStyleSheet()
E_TIT = ParagraphStyle("tit", parent=_estilos["Title"], fontSize=15, textColor=AZUL, spaceAfter=2)
E_SUB = ParagraphStyle("sub", parent=_estilos["Normal"], fontSize=8.5, textColor=GRIS, alignment=1)
E_H = ParagraphStyle("h", parent=_estilos["Heading3"], fontSize=10.5, textColor=AZUL, spaceBefore=8, spaceAfter=3)
E_N = ParagraphStyle("n", parent=_estilos["Normal"], fontSize=9.5, leading=13)
E_P = ParagraphStyle("p", parent=_estilos["Normal"], fontSize=8, leading=10, textColor=GRIS)


def _esc(t):
    return (str(t) if t is not None else "—").replace("&", "&amp;").replace("<", "&lt;").replace(">", "&gt;").replace("\n", "<br/>")


def _tabla_datos(filas, anchos=(38 * mm, 52 * mm, 38 * mm, 52 * mm)):
    data = [[Paragraph(f"<b>{_esc(a)}</b>", E_N), Paragraph(_esc(b), E_N), Paragraph(f"<b>{_esc(c)}</b>", E_N), Paragraph(_esc(d), E_N)] for a, b, c, d in filas]
    t = Table(data, colWidths=anchos)
    t.setStyle(TableStyle([
        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B8C2CC")),
        ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#EEF3F8")),
        ("BACKGROUND", (2, 0), (2, -1), colors.HexColor("#EEF3F8")),
        ("VALIGN", (0, 0), (-1, -1), "TOP"),
    ]))
    return t


def _caja_firma(medico):
    texto = "<b>Espacio para la firma digital</b><br/>Firme este PDF con Firma Perú usando el DNIe del médico. "
    if current_app.config.get("VALIDAR_DNI_MEDICO"):
        texto += f"El sistema verificará que el DNI del certificado sea <b>{_esc(medico.dni)}</b> ({_esc(medico.nombre)})."
    else:
        texto += f"Médico de la atención: <b>{_esc(medico.nombre)}</b>. El sistema verificará la firma y la integridad del documento."
    t = Table([[Paragraph(texto, E_N)]], colWidths=[180 * mm], rowHeights=[32 * mm])
    t.setStyle(TableStyle([("BOX", (0, 0), (-1, -1), 0.8, AZUL), ("LINESTYLE", (0, 0), (-1, -1), 0.8, AZUL),
                           ("VALIGN", (0, 0), (-1, -1), "TOP"), ("BACKGROUND", (0, 0), (-1, -1), colors.HexColor("#F7FAFD"))]))
    return t


def _marca_agua():
    try:
        return current_app.config.get("PDF_MARCA_AGUA", "")
    except RuntimeError:  # fuera de la aplicación (pruebas)
        return ""


def _pie(codigo, titulo):
    marca = _marca_agua()

    def dibujar(canvas, doc):
        # franja superior con la identidad del hospital
        canvas.saveState()
        canvas.setFillColor(AZUL)
        canvas.rect(0, 287 * mm, 210 * mm, 10 * mm, stroke=0, fill=1)
        canvas.setFillColor(colors.white)
        canvas.setFont("Helvetica-Bold", 9)
        canvas.drawString(15 * mm, 290.5 * mm, "HOSPITAL REGIONAL LAMBAYEQUE")
        canvas.setFont("Helvetica", 8)
        canvas.drawRightString(195 * mm, 290.5 * mm, "Historia clínica electrónica · Firma digital con DNIe")
        canvas.restoreState()
        if marca:
            canvas.saveState()
            canvas.setFont("Helvetica-Bold", 44)
            canvas.setFillColor(colors.Color(0.85, 0.1, 0.1, alpha=0.07))
            canvas.translate(105 * mm, 150 * mm)
            canvas.rotate(35)
            canvas.drawCentredString(0, 0, marca)
            canvas.restoreState()
        canvas.saveState()
        canvas.setFont("Helvetica", 7.5)
        canvas.setFillColor(GRIS)
        canvas.drawString(15 * mm, 10 * mm, f"{codigo} · {titulo} · Generado por HRL Digital"
                          + (f" · {marca.capitalize()}" if marca else ""))
        canvas.drawRightString(195 * mm, 10 * mm, f"Página {doc.page}")
        canvas.restoreState()
    return dibujar


def _documento(codigo, titulo, cuerpo):
    buf = io.BytesIO()
    doc = SimpleDocTemplate(buf, pagesize=A4, leftMargin=15 * mm, rightMargin=15 * mm, topMargin=18 * mm, bottomMargin=18 * mm,
                            title=f"{titulo} {codigo}", author="Hospital Regional Lambayeque - HRL Digital",
                            subject=codigo, keywords=f"HRL-DIGITAL;{codigo}", creator="HRL Digital - firma digital")
    encabezado = [
        Paragraph("Hospital Regional Lambayeque · Gobierno Regional de Lambayeque", E_SUB),
        Paragraph(_esc(titulo), E_TIT),
        Paragraph(f"Código del documento: <b>{_esc(codigo)}</b>", E_SUB),
        Spacer(1, 6),
    ]
    pie = _pie(codigo, titulo)
    doc.build(encabezado + cuerpo, onFirstPage=pie, onLaterPages=pie)
    return buf.getvalue()


def pdf_atencion(atencion, codigo):
    p, m, c = atencion.paciente, atencion.medico, atencion.cita
    # Edad y sexo solo aparecen si se obtuvieron del padrón de RENIEC.
    pares = [("Paciente", p.nombre_completo), ("DNI", p.dni)]
    if p.edad is not None:
        pares.append(("Edad", f"{p.edad} años"))
    if p.sexo in ("F", "M"):
        pares.append(("Sexo", "Femenino" if p.sexo == "F" else "Masculino"))
    pares += [("Seguro SIS", "Sí" if p.tiene_sis else "No"), ("Origen de la cita", c.origen.title())]
    if len(pares) % 2:
        pares.append(("", ""))
    filas = [(*pares[i], *pares[i + 1]) for i in range(0, len(pares), 2)]
    cuerpo = [
        Paragraph("1. Datos del paciente", E_H),
        _tabla_datos(filas),
        Paragraph("2. Datos de la atención", E_H),
        _tabla_datos([
            ("Especialidad", c.especialidad.nombre, "Fecha y hora", f"{c.fecha.strftime('%d/%m/%Y')} {c.hora}"),
            ("Médico", m.nombre, "DNI / CMP", f"{m.dni} / {m.colegiatura or '—'}"),
        ]),
        Paragraph("3. Motivo de consulta", E_H), Paragraph(_esc(atencion.motivo), E_N),
        Paragraph("4. Examen clínico", E_H), Paragraph(_esc(atencion.examen), E_N),
        Paragraph("5. Diagnóstico", E_H),
        Paragraph(f"<b>CIE-10 {_esc(atencion.cie10.codigo)}</b> – {_esc(atencion.cie10.descripcion)}", E_N),
        Paragraph(_esc(atencion.diagnostico_detalle) if atencion.diagnostico_detalle else "", E_N),
        Paragraph("6. Indicaciones", E_H), Paragraph(_esc(atencion.indicaciones), E_N),
    ]
    if atencion.interconsulta:
        ic = atencion.interconsulta
        cuerpo += [Paragraph("7. Interconsulta", E_H),
                   Paragraph(f"Se deriva a <b>{_esc(ic.especialidad_destino.nombre)}</b>. Motivo: {_esc(ic.motivo)}", E_N)]
    if atencion.receta and atencion.receta.items:
        cuerpo += [Paragraph("Receta asociada", E_H),
                   Paragraph(f"La receta se emite en un documento aparte ({len(atencion.receta.items)} medicamento(s)), que también se firma.", E_N)]
    cuerpo += [Spacer(1, 10), _caja_firma(m)]
    return _documento(codigo, "Historia clínica – Registro de atención y diagnóstico", cuerpo)


def pdf_receta(receta, codigo):
    a = receta.atencion
    p, m = a.paciente, a.medico
    filas = [[Paragraph(f"<b>{h}</b>", E_N) for h in ("N.°", "Medicamento", "Dosis", "Frecuencia", "Días", "Cantidad")]]
    for i, it in enumerate(receta.items, 1):
        filas.append([Paragraph(str(i), E_N), Paragraph(_esc(f"{it.medicamento.nombre} {it.medicamento.presentacion or ''}"), E_N),
                      Paragraph(_esc(it.dosis), E_N), Paragraph(_esc(it.frecuencia), E_N),
                      Paragraph(_esc(it.duracion_dias), E_N), Paragraph(str(it.cantidad), E_N)])
    t = Table(filas, colWidths=[10 * mm, 62 * mm, 30 * mm, 36 * mm, 16 * mm, 26 * mm], repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#B8C2CC")),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#D9EAF7")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    cuerpo = [
        Paragraph("Datos del paciente y de la atención", E_H),
        _tabla_datos([
            ("Paciente", p.nombre_completo, "DNI", p.dni),
            ("Especialidad", a.cita.especialidad.nombre, "Fecha", a.cita.fecha.strftime("%d/%m/%Y")),
            ("Médico", m.nombre, "DNI / CMP", f"{m.dni} / {m.colegiatura or '—'}"),
            ("Diagnóstico", f"CIE-10 {a.cie10.codigo} – {a.cie10.descripcion}", "Atención", f"ATE vinculada a la cita {a.cita_id}"),
        ]),
        Paragraph("Medicamentos indicados", E_H), t,
        Spacer(1, 6),
        Paragraph("Farmacia solo dispensa esta receta si su firma digital es válida y corresponde al médico tratante.", E_P),
        Spacer(1, 10), _caja_firma(m),
    ]
    return _documento(codigo, "Receta médica", cuerpo)
