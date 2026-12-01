"""Consulta de datos por DNI.

El DNI lo emite RENIEC, así que todos los servicios devuelven datos de su padrón. RENIEC no publica una
API abierta (el hospital real usaría la PIDE por convenio). Por eso el sistema se conecta con un
proveedor de API que consulta cualquier DNI con un token:

  DNI_API_PROVEEDOR    proveedor           cómo consulta
  apisperu (defecto)   APIsPERU            GET  https://dniruc.apisperu.com/api/v1/dni/{dni}?token=<token>
  jsonpe               json.pe             POST https://api.json.pe/api/dni  {"dni": "..."}
  apiperu              ApiPeruDev          POST https://api.apiperu.dev/dni  {"dni": "..."}
  decolecta            Decolecta           GET  https://api.decolecta.com/v1/reniec/dni?numero=
  factiliza            Factiliza           GET  https://api.factiliza.com/v1/dni/info/{dni}  (trae fecha de nacimiento y sexo)

APIsPERU (API Consultas DNI/RUC) recibe el token en la dirección (?token=); los demás, en la cabecera
Authorization: Bearer <DNI_API_TOKEN>. APIsPERU responde {"dni", "nombres", "apellidoPaterno",
"apellidoMaterno", "codVerifica"}. Ojo: APIsPERU (apisperu.com) y ApiPeruDev (apiperu.dev) son servicios distintos.
Para otro proveedor, ponga DNI_API_URL (con {dni} si el número va en la dirección), DNI_API_METODO y,
si el token va en la dirección, DNI_API_TOKEN_EN=query.
La respuesta se interpreta aunque el proveedor use otros nombres de campos.

Solo se trabaja con datos reales: sin token, la consulta no está disponible y el sistema lo avisa.
Ningún proveedor entrega el teléfono (el padrón de RENIEC no lo tiene). La fecha de nacimiento y el sexo
se usan solo si el proveedor los devuelve. El token nunca se escribe en los registros ni en pantalla.
"""
import json
import logging
import re
import urllib.error
import urllib.parse
import urllib.request

from flask import current_app, session

log = logging.getLogger(__name__)

PROVEEDORES = {
    "apisperu": {"nombre": "APIsPERU", "url": "https://dniruc.apisperu.com/api/v1/dni/{dni}", "metodo": "GET", "token_en": "query",
                 "registro": "https://apisperu.com", "plan": "API Consultas DNI/RUC; consultas según el plan de su cuenta (recomendado)"},
    "jsonpe": {"nombre": "json.pe", "url": "https://api.json.pe/api/dni", "metodo": "POST",
               "registro": "https://app.json.pe", "plan": "100 consultas gratis cada 30 días"},
    "apiperu": {"nombre": "ApiPeruDev", "url": "https://api.apiperu.dev/dni", "metodo": "POST",
                "registro": "https://apiperu.dev", "plan": "plan gratuito"},
    "decolecta": {"nombre": "Decolecta", "url": "https://api.decolecta.com/v1/reniec/dni?numero={dni}", "metodo": "GET",
                  "registro": "https://decolecta.com", "plan": "plan gratuito"},
    "factiliza": {"nombre": "Factiliza", "url": "https://api.factiliza.com/v1/dni/info/{dni}", "metodo": "GET",
                  "registro": "https://factiliza.com", "plan": "según su plan; incluye fecha de nacimiento y sexo cuando están disponibles"},
}

_CLAVES_NOMBRES = ("nombres", "first_name", "nombre", "names", "prenombres", "preNombres")
_CLAVES_PATERNO = ("apellido_paterno", "first_last_name", "apellidoPaterno", "apePaterno", "ape_paterno",
                   "paternal_surname", "surname")
_CLAVES_MATERNO = ("apellido_materno", "second_last_name", "apellidoMaterno", "apeMaterno", "ape_materno",
                   "maternal_surname")
_CLAVES_COMPLETO = ("nombre_completo", "full_name", "nombreCompleto", "fullName")
_CLAVES_NACIMIENTO = ("fecha_nacimiento", "fechaNacimiento", "birth_date", "date_of_birth", "nacimiento")
_CLAVES_SEXO = ("sexo", "genero", "gender", "sex")
_MINUSCULAS = {"de", "del", "la", "las", "los", "y", "e", "san"}


def proveedor_actual():
    """Datos del proveedor configurado (nombre, url, método, si tiene token)."""
    cfg = current_app.config
    clave = cfg.get("DNI_API_PROVEEDOR") or "apisperu"
    base = dict(PROVEEDORES.get(clave, PROVEEDORES["apisperu"]))
    if cfg.get("DNI_API_URL"):
        base.update(nombre="proveedor personalizado" if clave not in PROVEEDORES else base["nombre"], url=cfg["DNI_API_URL"])
    if cfg.get("DNI_API_METODO") in ("GET", "POST"):
        base["metodo"] = cfg["DNI_API_METODO"]
    if cfg.get("DNI_API_TOKEN_EN") in ("query", "header"):
        base["token_en"] = cfg["DNI_API_TOKEN_EN"]
    base.setdefault("token_en", "header")
    base["clave"] = clave
    base["token"] = bool(cfg.get("DNI_API_TOKEN"))
    return base


def formatear_nombre(texto):
    """'CHAPOÑÁN DE LA CRUZ' -> 'Chapoñán de la Cruz'."""
    palabras = (texto or "").replace(",", " ").strip().split()
    return " ".join(p.lower() if i and p.lower() in _MINUSCULAS else p.capitalize() for i, p in enumerate(palabras))


def _buscar(d, claves):
    for c in claves:
        v = d.get(c)
        if isinstance(v, str) and v.strip():
            return v.strip()
    return ""


def _fecha_iso(texto):
    """Acepta 'dd/mm/aaaa', 'aaaa-mm-dd' o 'aaaa/mm/dd' y devuelve 'aaaa-mm-dd' (o '' si no la reconoce)."""
    texto = (texto or "").strip()[:10]
    m = re.match(r"^(\d{2})[/-](\d{2})[/-](\d{4})$", texto)
    if m:
        return f"{m.group(3)}-{m.group(2)}-{m.group(1)}"
    m = re.match(r"^(\d{4})[/-](\d{2})[/-](\d{2})$", texto)
    return f"{m.group(1)}-{m.group(2)}-{m.group(3)}" if m else ""


def _sexo(texto):
    t = (texto or "").strip().upper()
    if t in ("M", "MASCULINO", "MALE", "HOMBRE", "1"):
        return "M"
    if t in ("F", "FEMENINO", "FEMALE", "MUJER", "2"):
        return "F"
    return ""


def interpretar(respuesta):
    """Extrae nombres, apellidos y, si vienen, fecha de nacimiento y sexo de la respuesta JSON."""
    datos = respuesta
    for envoltura in ("data", "result", "resultado", "persona"):
        if isinstance(datos, dict) and isinstance(datos.get(envoltura), dict):
            datos = datos[envoltura]
    if not isinstance(datos, dict):
        return None
    nombres = _buscar(datos, _CLAVES_NOMBRES)
    paterno = _buscar(datos, _CLAVES_PATERNO)
    materno = _buscar(datos, _CLAVES_MATERNO)
    extra = {"fecha_nacimiento": _fecha_iso(_buscar(datos, _CLAVES_NACIMIENTO)) or None, "sexo": _sexo(_buscar(datos, _CLAVES_SEXO)) or None}
    if not nombres and not paterno:
        completo = _buscar(datos, _CLAVES_COMPLETO)
        if not completo:
            return None
        if "," in completo:  # formato del padrón: "APELLIDOS, NOMBRES"
            ape, nom = (formatear_nombre(x) for x in completo.split(",", 1))
            return {"nombres": nom, "apellidos": ape, "nombre_completo": f"{nom} {ape}".strip(), **extra}
        return {"nombres": "", "apellidos": formatear_nombre(completo), "nombre_completo": formatear_nombre(completo), **extra}
    apellidos = formatear_nombre(f"{paterno} {materno}")
    nombres = formatear_nombre(nombres)
    return {"nombres": nombres, "apellidos": apellidos, "nombre_completo": f"{nombres} {apellidos}".strip(), **extra}


def _mensaje_de(cuerpo):
    try:
        d = json.loads(cuerpo or "{}")
    except ValueError:
        return ""
    if isinstance(d, dict):
        for c in ("message", "mensaje", "error", "detail"):
            if isinstance(d.get(c), str) and d[c].strip():
                return d[c].strip()[:150]
    return ""


def consultar_dni(dni):
    """Devuelve {"ok", "fuente": "RENIEC", "proveedor", "nombres", "apellidos", "nombre_completo",
    "fecha_nacimiento", "sexo", "mensaje"}. Los datos encontrados quedan verificados en la sesión del usuario."""
    if not (dni and dni.isdigit() and len(dni) == 8):
        return {"ok": False, "fuente": None, "mensaje": "El DNI debe tener 8 dígitos."}
    cfg = current_app.config
    prov = proveedor_actual()
    token = cfg.get("DNI_API_TOKEN")
    previo = _verificado_o_none(dni)
    if previo:  # ya se consultó en esta sesión: no se gasta otra consulta del plan
        nombres, apellidos = previo["nombres"], previo["apellidos"]
        return {"ok": True, "fuente": "RENIEC", "proveedor": previo.get("proveedor") or prov["nombre"], "dni": dni,
                "nombres": nombres, "apellidos": apellidos, "nombre_completo": f"{nombres} {apellidos}",
                "fecha_nacimiento": previo.get("fecha_nacimiento") or None, "sexo": previo.get("sexo") or None,
                "mensaje": "Datos obtenidos del padrón de RENIEC (consulta reciente)."}
    if not token:
        return {"ok": False, "fuente": None, "sin_configurar": True,
                "mensaje": "La consulta de DNI no está configurada: falta el token del proveedor (DNI_API_TOKEN). "
                           "Configúrelo con «python configurar_api_dni.py» o en Vercel y reinicie; la DITI puede probarlo en Integraciones."}

    url = prov["url"].replace("{dni}", dni)
    metodo = prov["metodo"]
    cabeceras = {"Accept": "application/json", "Content-Type": "application/json", "User-Agent": "HRL-Digital/2.3"}
    if prov["token_en"] == "query":  # APIsPERU: .../dni/{dni}?token=<token>
        url += ("&" if "?" in url else "?") + "token=" + urllib.parse.quote(token, safe="")
    else:
        cabeceras["Authorization"] = f"Bearer {token}"
    cuerpo = json.dumps({"dni": dni}).encode() if metodo == "POST" else None
    peticion = urllib.request.Request(url, data=cuerpo, headers=cabeceras, method=metodo)
    nombre = prov["nombre"]
    try:
        with urllib.request.urlopen(peticion, timeout=8) as r:
            texto = r.read().decode("utf-8", "replace")
        respuesta = json.loads(texto or "{}")
    except urllib.error.HTTPError as e:
        detalle = _mensaje_de(e.read().decode("utf-8", "replace") if e.fp else "")
        if e.code in (401, 403):
            return {"ok": False, "fuente": "RENIEC", "proveedor": nombre,
                    "mensaje": f"{nombre} rechazó el token (no es válido o se agotaron las consultas del plan)."}
        if e.code == 429:
            return {"ok": False, "fuente": "RENIEC", "proveedor": nombre, "mensaje": f"Se alcanzó el límite de consultas de {nombre}. Intente más tarde."}
        if e.code in (400, 404, 422):
            return {"ok": False, "fuente": "RENIEC", "proveedor": nombre,
                    "mensaje": f"{nombre} no encontró datos para el DNI {dni}" + (f" ({detalle})." if detalle else ".") +
                               " Si ocurre con todos los DNI, revise el token."}
        log.warning("API de DNI (%s) respondió %s", nombre, e.code)
        return {"ok": False, "fuente": "RENIEC", "proveedor": nombre, "mensaje": f"El servicio de {nombre} no está disponible (código {e.code})."}
    except Exception as e:  # sin conexión, tiempo agotado, respuesta no JSON
        log.warning("Error al consultar la API de DNI (%s): %s", nombre, e)
        return {"ok": False, "fuente": "RENIEC", "proveedor": nombre,
                "mensaje": f"No se pudo conectar con {nombre}. Ingrese los datos manualmente."}

    if isinstance(respuesta, dict) and respuesta.get("success") is False:
        detalle = _mensaje_de(json.dumps(respuesta))
        return {"ok": False, "fuente": "RENIEC", "proveedor": nombre,
                "mensaje": f"{nombre} no encontró datos para el DNI {dni}" + (f" ({detalle})." if detalle else ".")}
    datos = interpretar(respuesta)
    if not datos:
        detalle = _mensaje_de(json.dumps(respuesta)) if isinstance(respuesta, dict) else ""
        return {"ok": False, "fuente": "RENIEC", "proveedor": nombre,
                "mensaje": f"{nombre} no devolvió datos para el DNI {dni}" + (f" ({detalle})." if detalle else ".")}
    resultado = {"ok": True, "fuente": "RENIEC", "proveedor": nombre, "dni": dni, **datos,
                 "mensaje": f"Datos obtenidos con {nombre} (padrón de RENIEC)."}
    recordar(resultado)
    return resultado


def recordar(r):
    """Guarda en la sesión los datos que devolvió la API, para registrar al paciente con esos datos y no con lo que
    llegue del formulario (así no se pueden alterar los nombres en el navegador). Se guardan los 6 últimos."""
    try:
        cache = dict(session.get("dni_verificados", {}))
    except RuntimeError:  # fuera de una petición (asistente de configuración)
        return
    cache.pop(r["dni"], None)
    cache[r["dni"]] = {k: r.get(k) or "" for k in ("nombres", "apellidos", "fecha_nacimiento", "sexo", "proveedor")}
    while len(cache) > 6:
        cache.pop(next(iter(cache)))
    session["dni_verificados"] = cache


def verificado(dni):
    """Datos de la API para ese DNI consultados en esta sesión (o None)."""
    return session.get("dni_verificados", {}).get(dni)


def _verificado_o_none(dni):
    try:
        return verificado(dni)
    except RuntimeError:  # fuera de una petición
        return None
