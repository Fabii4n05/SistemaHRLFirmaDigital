"""Validación de PDF firmados con el DNIe (pyHanko).

La firma se hace fuera de la web, en la PC del médico, con el Firmador de documentos de Firma Perú
(Plataforma Nacional de Firma Digital de la PCM) y el lector de DNIe.
Aquí solo se comprueba el PDF que el médico sube:
  1. que tenga una firma digital,
  2. que no se haya modificado después de firmar,
  3. que la firma sea criptográficamente válida,
  4. que sea el mismo documento que generó el sistema,
  5. (opcional, VALIDAR_DNI_MEDICO=1) que el DNI del certificado sea el del médico de la atención,
  6. (opcional, EXIGIR_CADENA_RENIEC=1) que el certificado se encadene a un certificado raíz de confianza (RENIEC).
Las comprobaciones opcionales que no están activadas no se muestran ni se exigen.
"""
import glob
import hashlib
import io
import logging
import os
import re

from pyhanko.keys import load_cert_from_pemder
from pyhanko.pdf_utils.reader import PdfFileReader
from pyhanko.sign.validation import validate_pdf_signature
from pyhanko.sign.validation.status import ModificationLevel, SignatureCoverageLevel
from pyhanko_certvalidator import ValidationContext

# pyHanko escribe trazas largas cuando no encuentra la cadena de confianza; se silencian.
for _nombre in ("pyhanko", "pyhanko_certvalidator"):
    logging.getLogger(_nombre).setLevel(logging.CRITICAL)


def sha256(datos: bytes) -> str:
    return hashlib.sha256(datos).hexdigest()


def cargar_certificados_confianza(carpeta):
    """Lee los certificados (.cer, .crt, .pem, .der) de la carpeta. Los autofirmados son raíces."""
    raices, intermedios, nombres = [], [], []
    for ruta in sorted(glob.glob(os.path.join(carpeta, "*"))):
        if not ruta.lower().endswith((".cer", ".crt", ".pem", ".der")):
            continue
        try:
            cert = load_cert_from_pemder(ruta)
        except Exception:
            continue
        nombres.append(os.path.basename(ruta))
        (raices if cert.self_signed else intermedios).append(cert)
    return raices, intermedios, nombres


def _dni_del_certificado(sujeto: dict):
    """El DNI suele venir en el campo serialNumber del sujeto (por ejemplo, 'PNOPE-12345678')."""
    for campo in ("serial_number", "common_name"):
        valor = str(sujeto.get(campo, ""))
        m = re.search(r"(?<!\d)(\d{8})(?!\d)", valor)
        if m:
            return m.group(1)
    return None


def _nombre_del_certificado(sujeto: dict):
    if sujeto.get("common_name"):
        return str(sujeto["common_name"])
    partes = [sujeto.get("given_name"), sujeto.get("surname")]
    return " ".join(str(p) for p in partes if p) or "—"


def _codigo_en_metadatos(lector, codigo):
    try:
        info = lector.trailer["/Info"]
        for clave in ("/Keywords", "/Subject", "/Title"):
            if codigo in str(info.get(clave, "")):
                return True
    except Exception:
        pass
    return False


def validar_pdf_firmado(datos_firmados: bytes, datos_originales: bytes, codigo: str, dni_esperado: str,
                        carpeta_confianza: str, exigir_cadena=False, exigir_mismo_documento=True, validar_dni=False):
    """Devuelve un diccionario con el resultado, la lista de comprobaciones y los datos del firmante."""
    resultado = {"aceptado": False, "comprobaciones": [], "firmante": None, "firmas_encontradas": 0}
    comprobar = resultado["comprobaciones"]

    def agregar(nombre, ok, detalle, obligatoria=True):
        comprobar.append({"nombre": nombre, "ok": bool(ok), "detalle": detalle, "obligatoria": obligatoria})

    # 1. ¿Es un PDF con firma?
    try:
        lector = PdfFileReader(io.BytesIO(datos_firmados), strict=False)
        firmas = list(lector.embedded_signatures)
    except Exception as e:  # archivo dañado o que no es PDF
        agregar("El archivo es un PDF legible", False, f"No se pudo leer el PDF: {e}")
        return resultado
    resultado["firmas_encontradas"] = len(firmas)
    agregar("El PDF contiene una firma digital", len(firmas) > 0,
            f"Se encontraron {len(firmas)} firma(s)." if firmas else "El PDF no tiene firma. Fírmelo con Firma Perú y vuelva a subirlo.")
    if not firmas:
        return resultado

    raices, intermedios, nombres_confianza = cargar_certificados_confianza(carpeta_confianza)
    contexto = ValidationContext(trust_roots=raices, other_certs=intermedios, allow_fetching=False)

    # 2. Validar cada firma y quedarse con la del médico (o la última)
    evaluadas = []
    for firma in firmas:
        try:
            st = validate_pdf_signature(firma, contexto)
        except Exception as e:
            evaluadas.append({"error": str(e)})
            continue
        sujeto = st.signing_cert.subject.native
        evaluadas.append({
            "status": st,
            "dni": _dni_del_certificado(sujeto),
            "nombre": _nombre_del_certificado(sujeto),
            "emisor": st.signing_cert.issuer.human_friendly,
            "vigencia": (st.signing_cert.not_valid_before, st.signing_cert.not_valid_after),
            "fecha": st.signer_reported_dt,
        })
    validas = [e for e in evaluadas if "status" in e]
    if not validas:
        agregar("La firma se pudo analizar", False, "No se pudo validar ninguna firma: " + "; ".join(e.get("error", "") for e in evaluadas))
        return resultado
    elegida = next((e for e in reversed(validas) if e["dni"] == dni_esperado), validas[-1])
    st = elegida["status"]

    # 3. Integridad: nada cambió después de firmar
    cobertura_ok = st.coverage == SignatureCoverageLevel.ENTIRE_FILE or (
        st.coverage == SignatureCoverageLevel.ENTIRE_REVISION
        and st.modification_level in (ModificationLevel.NONE, ModificationLevel.LTA_UPDATES)
    )
    integro = st.intact and cobertura_ok
    if not st.intact:
        detalle = "El contenido no coincide con lo que se firmó: el PDF fue alterado."
    elif not cobertura_ok:
        detalle = "Se agregaron cambios al PDF después de la firma."
    else:
        detalle = "El contenido es exactamente el que se firmó."
    agregar("Integridad: el documento no se modificó después de firmar", integro, detalle)

    # 4. Firma criptográficamente válida
    agregar("La firma es criptográficamente válida", st.valid,
            f"Algoritmo de resumen: {st.md_algorithm.upper()}." if st.valid else "La firma no corresponde al certificado.")

    # 5. Mismo documento que generó el sistema
    por_bytes = datos_firmados.startswith(datos_originales)
    por_codigo = _codigo_en_metadatos(lector, codigo)
    mismo = por_bytes or por_codigo
    agregar("Es el mismo documento que generó el sistema", mismo,
            ("Coincide byte a byte con el PDF original." if por_bytes else
             f"Contiene el código {codigo}." if por_codigo else
             f"No corresponde al documento {codigo}. ¿Subió otro PDF?"),
            obligatoria=exigir_mismo_documento)

    # 6. DNI del firmante = DNI del médico (solo si VALIDAR_DNI_MEDICO=1)
    if validar_dni:
        agregar("El DNI del certificado coincide con el del médico", elegida["dni"] == dni_esperado,
                f"Certificado: {elegida['dni'] or 'sin DNI'} · Médico de la atención: {dni_esperado or 'sin DNI registrado'}")

    # 7. Vigencia del certificado al momento de firmar (informativa)
    ini, fin = elegida["vigencia"]
    fecha = elegida["fecha"]
    fecha_local = fecha.astimezone() if fecha else None  # se muestra en la hora de la PC
    if fecha:
        vigente = ini <= fecha <= fin
        agregar("El certificado estaba vigente al firmar", vigente,
                f"Vigencia: {ini.astimezone():%d/%m/%Y} – {fin.astimezone():%d/%m/%Y}; firmado el {fecha_local:%d/%m/%Y %H:%M}.", obligatoria=False)

    # 8. Cadena de confianza (RENIEC), solo si EXIGIR_CADENA_RENIEC=1
    if exigir_cadena:
        if raices:
            detalle = ("La cadena llega a un certificado raíz de confianza." if st.trusted else
                       "La cadena no llega a ninguno de los certificados raíz cargados.") + f" Raíces cargadas: {', '.join(nombres_confianza)}."
        else:
            detalle = "No hay certificados raíz en la carpeta certs_confianza/ (vea el archivo LEEME.txt). Emisor del certificado: " + elegida["emisor"]
        agregar("Cadena de confianza hasta la entidad emisora (RENIEC)", st.trusted, detalle)

    resultado["firmante"] = {
        "nombre": elegida["nombre"], "dni": elegida["dni"], "emisor": elegida["emisor"],
        "fecha": fecha_local.isoformat() if fecha_local else None, "confianza": bool(st.trusted),
    }
    resultado["aceptado"] = all(c["ok"] for c in comprobar if c["obligatoria"])
    return resultado
