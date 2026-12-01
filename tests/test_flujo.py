"""Pruebas automáticas de todo el flujo (con firmas de prueba).  Ejecutar:  python -m pytest -v"""
import io
import json
import os
import re
import sys
import tempfile
import zipfile
from datetime import timedelta

import pytest

RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, RAIZ)
sys.path.insert(0, os.path.join(RAIZ, "herramientas"))

from hrl.config import Config  # noqa: E402
from simular_firma import alterar_bytes, firmar_bytes  # noqa: E402


# ---------- Servidor que imita la API de DNI (formato de json.pe). Las personas existen solo en las pruebas.
PERSONAS = {
    "45871236": {"nombres": "JORGE LUIS", "apellido_paterno": "LLONTOP", "apellido_materno": "BANCES"},
    "46982347": {"nombres": "MARIA ISABEL", "apellido_paterno": "CAPUÑAY", "apellido_materno": "SANDOVAL"},
    "47093458": {"nombres": "LUIS ALBERTO", "apellido_paterno": "SIESQUEN", "apellido_materno": "CHAFLOQUE",
                 "fecha_nacimiento": "12/05/1988", "sexo": "MASCULINO"},
    "48104569": {"nombres": "CARMEN ROSA", "apellido_paterno": "INOÑAN", "apellido_materno": "PISFIL"},
}


@pytest.fixture(scope="session")
def api_dni():
    import threading
    from http.server import BaseHTTPRequestHandler, HTTPServer

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def do_POST(self):
            datos = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            p = PERSONAS.get(datos.get("dni"))
            if self.headers.get("Authorization") != "Bearer TOKEN":
                codigo, cuerpo = 401, {"message": "Unauthorized"}
            elif p:
                codigo, cuerpo = 200, {"success": True, "data": {"numero": datos["dni"], **p}}
            else:
                codigo, cuerpo = 404, {"success": False, "message": "No se encontró DNI"}
            self.send_response(codigo)
            self.end_headers()
            self.wfile.write(json.dumps(cuerpo).encode())

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    yield f"http://127.0.0.1:{srv.server_port}/api/dni"
    srv.shutdown()


CLAVES = {"admin": "Admin2026Hrl", "admision": "Admision2026", "farmacia": "Farmacia2026", "medico1": "Medico2026a",
          "medico2": "Medico2026b", "medico3": "Medico2026c"}


def preparar_personal():
    """Personal y pacientes de prueba (solo existen en la base temporal de las pruebas)."""
    from hrl.models import Cita, Especialidad, Paciente, Usuario, db
    from hrl.tiempo import hoy
    esp = {e.nombre: e for e in Especialidad.query.all()}
    admin = Usuario.query.filter_by(usuario="admin").first()
    admin.debe_cambiar_clave = False
    filas = [("admision", "Ana Torres Vega", "ADMISION", "41000001", None, None),
             ("farmacia", "Luis Campos Mena", "FARMACIA", "41000002", None, None),
             ("medico1", "Carlos Ramírez Soto", "MEDICO", "41000003", "CMP 00001", "Medicina Interna"),
             ("medico2", "Lucía Fernández Ruiz", "MEDICO", "41000004", "CMP 00002", "Cardiología"),
             ("medico3", "Jorge Salazar Ríos", "MEDICO", "41000005", "CMP 00003", "Pediatría")]
    u = {}
    for usuario, nombre, rol, dni, cmp_, e in filas:
        u[usuario] = Usuario(usuario=usuario, nombre=nombre, rol=rol, dni=dni, colegiatura=cmp_, especialidad=esp.get(e), estado="ACTIVO")
        u[usuario].fijar_clave(CLAVES[usuario])
    db.session.add_all(u.values())
    p1 = Paciente(dni="42000001", nombres="Rosa", apellidos="Sánchez Paredes", tiene_sis=True, origen_datos="RENIEC")
    p2 = Paciente(dni="42000002", nombres="Pedro", apellidos="Vásquez Cruz", tiene_sis=False, origen_datos="RENIEC")
    db.session.add_all([p1, p2])
    db.session.flush()
    db.session.add(Cita(paciente=p1, medico=u["medico1"], especialidad_id=u["medico1"].especialidad_id, fecha=hoy(), hora="08:00",
                        creado_por_id=u["admision"].id))
    db.session.commit()


@pytest.fixture()
def cliente(api_dni):
    tmp = tempfile.mkdtemp()

    class ConfigPrueba(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = os.environ.get("TEST_DATABASE_URL") or "sqlite:///" + os.path.join(tmp, "prueba.db")
        SQLALCHEMY_ENGINE_OPTIONS = {}
        CARPETA_CERTS_CONFIANZA = os.path.join(tmp, "certs")
        DNI_API_TOKEN = "TOKEN"
        DNI_API_PROVEEDOR = "jsonpe"
        DNI_API_URL = api_dni
        DNI_API_METODO = ""
        SUPABASE_URL = "https://proyecto-prueba.supabase.co"
        SUPABASE_PUBLISHABLE_KEY = "sb_publishable_prueba"
        SUPABASE_SECRET_KEY = ""
        SESSION_COOKIE_SECURE = False

    from hrl import crear_app
    import seed
    from hrl.models import db
    aplicacion = crear_app(ConfigPrueba)
    os.makedirs(ConfigPrueba.CARPETA_CERTS_CONFIANZA, exist_ok=True)
    with aplicacion.app_context():
        db.drop_all()
        seed.cargar(clave_admin=CLAVES["admin"])
        preparar_personal()
    yield aplicacion.test_client(), aplicacion


def token(c, url="/login"):
    t = c.get(url).get_data(as_text=True)
    return re.search(r'name="csrf-token" content="([^"]+)"', t).group(1) if 'name="csrf-token"' in t else \
        re.search(r'name="_csrf" value="([^"]+)"', t).group(1)


def post(c, url, data=None, desde=None, **kw):
    data = dict(data or {})
    data["_csrf"] = token(c, desde or url)
    return c.post(url, data=data, follow_redirects=True, **kw)


def entrar(c, usuario, clave):
    c.get("/logout")
    return post(c, "/login", {"usuario": usuario, "clave": clave})


def uid(app, usuario):
    from hrl.models import Usuario
    with app.app_context():
        return Usuario.query.filter_by(usuario=usuario).first().id


def test_login_bloqueo_y_csrf(cliente):
    c, app = cliente
    t = c.get("/login").get_data(as_text=True)
    assert "Bienvenido" in t and "Solicite su cuenta" in t
    # sin token CSRF se rechaza
    r = c.post("/login", data={"usuario": "admin", "clave": CLAVES["admin"]}, follow_redirects=True)
    assert "expiró por seguridad" in r.get_data(as_text=True)
    # 5 intentos fallidos bloquean la cuenta (POL-SI-03)
    for _ in range(5):
        r = entrar(c, "farmacia", "mala-clave")
    assert "Usuario o clave incorrectos" in r.get_data(as_text=True)
    r = entrar(c, "farmacia", CLAVES["farmacia"])
    assert "bloqueada temporalmente" in r.get_data(as_text=True)
    # la DITI lo desbloquea
    entrar(c, "admin", CLAVES["admin"])
    post(c, f"/usuarios/{uid(app, 'farmacia')}/desbloquear", desde="/usuarios")
    r = entrar(c, "farmacia", CLAVES["farmacia"])
    assert "Recetas y dispensación" in r.get_data(as_text=True)


def test_registro_aprobacion_y_cambio_de_clave(cliente):
    c, app = cliente
    # consulta pública de DNI para el registro (API de DNI)
    r = c.get("/api/registro/dni/45871236")
    d = r.get_json()
    assert d["ok"] and d["fuente"] == "RENIEC" and d["apellidos"] == "Llontop Bances" and d["proveedor"] == "json.pe"
    assert c.get("/api/registro/dni/41000003").status_code == 409  # ya tiene cuenta (medico1)
    # aunque se cambien los nombres en el navegador, se guardan los de RENIEC
    datos = {"tipo_cuenta": "MED_CARD", "dni": "45871236", "nombres": "Nombre", "apellidos": "Cambiado",
             "colegiatura": "45123", "correo": "jllontop@correo.pe", "usuario": "jllontop", "clave": "Corazon2026x",
             "confirmacion": "Corazon2026x", "acepta": "1"}
    r = post(c, "/registro", {**datos, "clave": "corta", "confirmacion": "corta"})
    assert "al menos 10 caracteres" in r.get_data(as_text=True)
    r = post(c, "/registro", datos)
    assert "Solicitud enviada" in r.get_data(as_text=True)
    r = entrar(c, "jllontop", "Corazon2026x")
    assert "pendiente de aprobación" in r.get_data(as_text=True)
    # la DITI ve la solicitud con notificación y la aprueba
    entrar(c, "admin", CLAVES["admin"])
    n = c.get("/api/notificaciones").get_json()
    assert n["pendientes"] >= 1 and any("Jorge Luis Llontop Bances" in x["mensaje"] for x in n["items"])
    assert "jllontop" in c.get("/usuarios").get_data(as_text=True)
    r = post(c, f"/usuarios/{uid(app, 'jllontop')}/aprobar", desde="/usuarios")
    assert "aprobada" in r.get_data(as_text=True)
    r = entrar(c, "jllontop", "Corazon2026x")
    t = r.get_data(as_text=True)
    assert "Agenda de Jorge Luis Llontop Bances" in t and "Cardiología" in t
    # alta directa por la DITI con clave temporal y cambio obligatorio
    entrar(c, "admin", CLAVES["admin"])
    assert c.get("/api/registro/dni/46982347").get_json()["nombre_completo"] == "Maria Isabel Capuñay Sandoval"
    r = post(c, "/usuarios/nuevo", {"tipo_cuenta": "FARMACIA", "dni": "46982347", "nombres": "", "apellidos": "",
                                    "usuario": "mcapunay", "clave": "Temporal2026"})
    assert "Clave temporal: Temporal2026" in r.get_data(as_text=True)
    from hrl.models import Usuario
    with app.app_context():
        assert Usuario.query.filter_by(usuario="mcapunay").first().nombre == "Maria Isabel Capuñay Sandoval"
    r = entrar(c, "mcapunay", "Temporal2026")
    assert "Está usando una clave temporal" in r.get_data(as_text=True)
    r = post(c, "/cambiar-clave", {"actual": "Temporal2026", "nueva": "Farmacia2026Hrl", "confirmacion": "Farmacia2026Hrl"})
    assert "se cambió correctamente" in r.get_data(as_text=True)


def test_cita_con_dni_reniec_y_notificacion_en_tiempo_real(cliente):
    c, app = cliente
    entrar(c, "admision", CLAVES["admision"])
    # el formulario no pide teléfono, ni fecha de nacimiento ni sexo (salen del DNI)
    t = c.get("/admision/citas/nueva").get_data(as_text=True)
    assert 'name="telefono"' not in t and 'name="fecha_nacimiento"' not in t and 'name="sexo"' not in t
    assert c.get("/api/dni/42000001").get_json()["fuente"] == "LOCAL"
    d = c.get("/api/dni/47093458").get_json()
    assert d["ok"] and d["fuente"] == "RENIEC" and d["nombre_completo"] == "Luis Alberto Siesquen Chafloque"
    assert d["fecha_nacimiento"] == "1988-05-12" and d["sexo"] == "M"          # el proveedor los devolvió
    d2 = c.get("/api/dni/48104569").get_json()
    assert d2["ok"] and d2["fecha_nacimiento"] is None and d2["sexo"] is None  # no los devolvió: no se muestran
    r = c.get("/api/dni/99999999")
    assert r.status_code == 404 and "No se encontró DNI" in r.get_json()["mensaje"]
    # búsqueda en Pacientes con un DNI no registrado → muestra los datos de RENIEC
    t = c.get("/admision/pacientes?q=48104569").get_data(as_text=True)
    assert "Carmen Rosa Inoñan Pisfil" in t and "Registrar paciente" in t
    # programar cita para un paciente nuevo: se guardan los datos de la API, no los del formulario
    from hrl.models import Cita, Paciente
    from hrl.tiempo import hoy
    m2 = uid(app, "medico2")
    manana = (hoy() + timedelta(days=1)).isoformat()
    datos = {"dni": "47093458", "nombres": "Otro", "apellidos": "Nombre", "tiene_sis": "1",
             "medico_id": m2, "fecha": manana, "hora": "10:20", "observacion": "Control"}
    r = post(c, "/admision/citas/nueva", datos, desde="/admision/citas/nueva")
    t = r.get_data(as_text=True)
    assert "Cita programada" in t and "Se notificó a Lucía Fernández Ruiz" in t
    with app.app_context():
        p = Paciente.query.filter_by(dni="47093458").first()
        assert p and p.origen_datos == "RENIEC" and p.tiene_sis and p.nombres == "Luis Alberto"
        assert p.fecha_nacimiento.isoformat() == "1988-05-12" and p.sexo == "M"
        cita = Cita.query.filter_by(paciente_id=p.id).first()
    # mismo médico, misma hora → se rechaza
    r = post(c, "/admision/citas/nueva", {**datos, "dni": "42000002"}, desde="/admision/citas/nueva")
    assert "ya tiene una cita" in r.get_data(as_text=True)
    assert "10:20" in c.get(f"/admision/horarios?medico_id={m2}&fecha={manana}").get_json()["ocupados"]
    # DNI que la API no encuentra: solo se registra escribiendo los datos del DNI físico
    r = post(c, "/admision/citas/nueva", {"dni": "99999999", "medico_id": m2, "fecha": manana, "hora": "11:00"}, desde="/admision/citas/nueva")
    assert "Busque el DNI" in r.get_data(as_text=True)
    r = post(c, "/admision/citas/nueva", {"dni": "99999999", "nombres": "Ana", "apellidos": "Ruiz Paz", "medico_id": m2,
                                          "fecha": manana, "hora": "11:00"}, desde="/admision/citas/nueva")
    assert "Cita programada" in r.get_data(as_text=True)
    with app.app_context():
        p = Paciente.query.filter_by(dni="99999999").first()
        assert p.origen_datos == "MANUAL" and p.fecha_nacimiento is None and p.sexo is None
    # el médico ve la notificación pendiente y al abrirla se marca como revisada
    entrar(c, "medico2", CLAVES["medico2"])
    n = c.get("/api/notificaciones").get_json()
    item = next(x for x in n["items"] if x["tipo"] == "CITA_ASIGNADA" and "Siesquen" in x["mensaje"])
    assert not item["leida"] and "Luis Alberto Siesquen Chafloque" in item["mensaje"]
    pendientes = n["pendientes"]
    r = c.get(f"/notificaciones/{item['id']}", follow_redirects=True)
    assert f'id="cita-{cita.id}"' in r.get_data(as_text=True)
    assert c.get("/api/notificaciones").get_json()["pendientes"] == pendientes - 1


def test_sin_token_no_se_inventan_datos(cliente):
    c, app = cliente
    app.config["DNI_API_TOKEN"] = ""
    entrar(c, "admision", CLAVES["admision"])
    r = c.get("/api/dni/47093458")
    assert r.status_code == 503 and "no está configurada" in r.get_json()["mensaje"]
    assert "sin configurar" in c.get("/salud").get_json()["api_dni"]


def test_seed_solo_catalogos_y_admin_con_clave_temporal(api_dni):
    """La instalación no crea pacientes ni personal de ejemplo; el admin debe cambiar su clave temporal."""
    tmp = tempfile.mkdtemp()

    class C(Config):
        TESTING = True
        SQLALCHEMY_DATABASE_URI = "sqlite:///" + os.path.join(tmp, "nueva.db")
        SQLALCHEMY_ENGINE_OPTIONS = {}
        SESSION_COOKIE_SECURE = False
        DNI_API_TOKEN = ""

    from hrl import crear_app
    import seed
    from hrl.models import Cita, Medicamento, Paciente, Usuario
    app = crear_app(C)
    with app.app_context():
        clave = seed.cargar()
        assert clave and len(clave) == 12
        assert Paciente.query.count() == 0 and Cita.query.count() == 0 and Usuario.query.count() == 1
        assert Medicamento.query.count() > 0
        assert seed.cargar() is None  # la segunda vez no cambia nada
    c = app.test_client()
    r = entrar(c, "admin", clave)
    assert "Está usando una clave temporal" in r.get_data(as_text=True)
    assert "accesos de demostración" not in c.get("/logout", follow_redirects=True).get_data(as_text=True).lower()
    entrar(c, "admin", clave)
    r = post(c, "/cambiar-clave", {"actual": clave, "nueva": "NuevaClave2026", "confirmacion": "NuevaClave2026"})
    assert "se cambió correctamente" in r.get_data(as_text=True)
    for url in ("/reporte", "/usuarios", "/usuarios/nuevo", "/integraciones", "/auditoria", "/respaldo", "/admision",
                "/admision/pacientes", "/admision/citas/nueva", "/admision/pacientes/nuevo"):
        assert c.get(url).status_code == 200, url  # pantallas vacías sin errores


def test_aviso_supabase_realtime(cliente):
    """Al programar una cita se envía el aviso por Supabase Realtime (Broadcast) al canal del médico."""
    c, app = cliente
    from flask import g
    from hrl.models import Usuario, db
    from hrl.notificaciones import canal_de, enviar_avisos_pendientes, notificar
    with app.test_request_context("/"):
        m1 = db.session.get(Usuario, uid(app, "medico1"))
        notificar(m1, "CITA_ASIGNADA", "Nueva cita asignada", "prueba")
        enviar_avisos_pendientes()
        envio = g.ultimo_broadcast
        assert envio["url"] == "https://proyecto-prueba.supabase.co/realtime/v1/api/broadcast"
        assert envio["mensajes"] == [{"topic": canal_de(m1.id), "event": "nueva", "payload": {"t": "notificacion"}, "private": False}]
        db.session.rollback()
    with app.app_context():
        canal = canal_de(uid(app, "medico1"))
    entrar(c, "medico1", CLAVES["medico1"])
    t = c.get("/medico").get_data(as_text=True)
    assert "supabase.min.js" in t and canal in t


def atender_primera_cita(c, app):
    from hrl.models import Atencion, Cita, Medicamento
    with app.app_context():
        cita = Cita.query.filter_by(medico_id=uid(app, "medico1"), estado="PROGRAMADA").order_by(Cita.id).first()
        med = Medicamento.query.first()
        cid, med_id = cita.id, med.id
    r = post(c, f"/medico/atender/{cid}", {
        "motivo": "Cefalea y mareos", "examen": "PA 150/95", "cie10": "I10", "diagnostico_detalle": "HTA no controlada",
        "indicaciones": "Dieta hiposódica", "med_1": med_id, "dosis_1": "1 tableta", "frec_1": "cada 8 h", "dias_1": 5, "cant_1": 15,
        "ic_especialidad": "2", "ic_motivo": "Evaluación cardiológica"})
    assert r.status_code == 200
    with app.app_context():
        at = Atencion.query.order_by(Atencion.id.desc()).first()
        return at.id, [(d.id, d.codigo, d.tipo) for d in at.documentos]


def descargar(c, did):
    r = c.get(f"/documento/{did}/original")
    assert r.status_code == 200 and r.data.startswith(b"%PDF")
    return r.data


def subir(c, did, aid, datos, nombre="firmado.pdf"):
    return post(c, f"/documento/{did}/subir", {"archivo": (io.BytesIO(datos), nombre)}, desde=f"/atencion/{aid}",
                content_type="multipart/form-data")


def test_flujo_firma_farmacia_reporte_respaldo(cliente):
    c, app = cliente
    entrar(c, "medico1", CLAVES["medico1"])
    aid, docs = atender_primera_cita(c, app)
    assert len(docs) == 2
    (d_at, _, _), (d_rec, _, _) = docs
    original = descargar(c, d_at)
    assert "Firma rechazada" in subir(c, d_at, aid, original).get_data(as_text=True)                       # sin firma
    app.config["VALIDAR_DNI_MEDICO"] = True                                                                   # opcional: exigir el DNI
    t = subir(c, d_at, aid, firmar_bytes(original, "99999999")).get_data(as_text=True)                       # otro DNI
    assert "Firma rechazada" in t and "99999999" in t and "El DNI del certificado coincide" in t
    app.config["VALIDAR_DNI_MEDICO"] = False                                                                  # por defecto: no se muestra
    from hrl.models import IntentoFirma
    with app.app_context():
        iid = IntentoFirma.query.filter_by(documento_id=d_at, resultado="RECHAZADO").order_by(IntentoFirma.id.desc()).first().id
    t = c.get(f"/documento/{d_at}/resultado/{iid}").get_data(as_text=True)
    assert "El DNI del certificado coincide" not in t and "Cadena de confianza" not in t
    assert "Firma rechazada" in subir(c, d_at, aid, alterar_bytes(firmar_bytes(original, "41000003"))).get_data(as_text=True)  # alterado
    otro = firmar_bytes(descargar(c, d_rec), "41000003")
    assert "Firma rechazada" in subir(c, d_at, aid, otro).get_data(as_text=True)                             # otro documento
    t = subir(c, d_at, aid, firmar_bytes(original, "41000003"), "ATE_firmado.pdf").get_data(as_text=True)
    assert "Firma aceptada" in t and "El DNI del certificado coincide" not in t and "Cadena de confianza" not in t
    assert "ya está firmado" in subir(c, d_at, aid, firmar_bytes(original, "41000003")).get_data(as_text=True)

    from hrl.models import Receta
    with app.app_context():
        rid = Receta.query.order_by(Receta.id.desc()).first().id
    entrar(c, "farmacia", CLAVES["farmacia"])
    r = post(c, f"/farmacia/receta/{rid}", {})
    assert "No se puede dispensar" in r.get_data(as_text=True)
    entrar(c, "medico1", CLAVES["medico1"])
    # sin VALIDAR_DNI_MEDICO, una firma válida con otro DNIe se acepta (se registra quién firmó)
    t = subir(c, d_rec, aid, firmar_bytes(descargar(c, d_rec), "99999999")).get_data(as_text=True)
    assert "Firma aceptada" in t and "99999999" in t and "El DNI del certificado coincide" not in t
    entrar(c, "farmacia", CLAVES["farmacia"])
    n = c.get("/api/notificaciones").get_json()
    assert any(x["tipo"] == "RECETA_FIRMADA" for x in n["items"])
    assert "Firma verificada" in c.get(f"/farmacia/receta/{rid}").get_data(as_text=True)
    assert "Receta dispensada" in post(c, f"/farmacia/receta/{rid}", {"observacion": "Entregado"}).get_data(as_text=True)

    # admisión recibió el aviso de la interconsulta y la programa
    entrar(c, "admision", CLAVES["admision"])
    assert any(x["tipo"] == "INTERCONSULTA" for x in c.get("/api/notificaciones").get_json()["items"])
    t = c.get("/admision").get_data(as_text=True)
    assert "Interconsultas por programar" in t
    ic_id = re.search(r"interconsulta_id=(\d+)", t).group(1)
    r = post(c, "/admision/citas/nueva", {"interconsulta_id": ic_id, "dni": "42000001", "medico_id": uid(app, "medico2"),
                                          "fecha": "2030-01-10", "hora": "09:00"}, desde=f"/admision/citas/nueva?interconsulta_id={ic_id}")
    assert "Cita programada" in r.get_data(as_text=True)

    # DITI: reporte con estadísticas, CSV, auditoría, respaldo y control de acceso
    entrar(c, "admin", CLAVES["admin"])
    t = c.get("/reporte").get_data(as_text=True)
    assert "100.0 %" in t and "g-diario" in t and "Diagnósticos más frecuentes" in t
    graficos = json.loads(re.search(r"const G = (\{.*?\});\n", t).group(1))
    assert sum(graficos["especialidad"]["firmados"]) == 2 and graficos["validacion"]["rechazados"] == 4
    csv = c.get("/reporte/csv")
    assert csv.status_code == 200 and "Medicina Interna" in csv.get_data(as_text=True)
    t = c.get("/auditoria").get_data(as_text=True)
    assert "FIRMA_RECHAZADA" in t and "FIRMA_ACEPTADA" in t and "RECETA_DISPENSADA" in t
    r = post(c, "/respaldo", {})
    z = zipfile.ZipFile(io.BytesIO(r.data))
    nombres = z.namelist()
    assert "MANIFIESTO_SHA256.csv" in nombres and "datos/usuarios.json" in nombres
    assert sum(1 for x in nombres if x.startswith("pdf_firmados/")) == 2
    assert "clave_hash" in z.read("datos/usuarios.json").decode()
    entrar(c, "farmacia", CLAVES["farmacia"])
    assert c.get("/reporte").status_code == 403
    assert c.get("/salud").get_json()["base_de_datos"] == "ok"


def test_api_dni_proveedores(cliente):
    """APIsPERU (GET con ?token=), json.pe y ApiPeruDev (POST), Decolecta y Factiliza (GET) contra un servidor simulado."""
    import threading
    import urllib.parse
    from http.server import BaseHTTPRequestHandler, HTTPServer
    c, app = cliente
    JSONPE = {"success": True, "message": "exito", "data": {"numero": "27427864", "nombre_completo": "CASTILLO TERRONES, JOSE PEDRO",
              "nombres": "JOSE PEDRO", "apellido_paterno": "CASTILLO", "apellido_materno": "TERRONES", "codigo_verificacion": 7}}
    APIPERU = {"success": True, "code": "found", "data": {"numero": "44556677", "nombres": "JUAN CARLOS", "apellido_paterno": "DE LA CRUZ",
               "apellido_materno": "GARCIA", "fecha_nacimiento": "14/03/1990", "sexo": "MASCULINO"}}
    APISPERU = {"dni": "27427864", "nombres": "JOSE PEDRO", "apellidoPaterno": "CASTILLO", "apellidoMaterno": "TERRONES", "codVerifica": "7"}
    DECOLECTA = {"first_name": "ROXANA KARINA", "first_last_name": "DELGADO", "second_last_name": "HUAMANI", "document_number": "46027897"}
    FACTILIZA = {"status": 200, "success": True, "message": "Exito", "data": {"numero": "27427864", "nombres": "JOSE PEDRO",
                 "apellido_paterno": "CASTILLO", "apellido_materno": "TERRONES", "nombre_completo": "CASTILLO TERRONES, JOSE PEDRO",
                 "departamento": "CAJAMARCA", "fecha_nacimiento": "1975-08-20", "sexo": "M"}}
    vistos = []

    class H(BaseHTTPRequestHandler):
        def log_message(self, *a):
            pass

        def responder(self, codigo, cuerpo):
            self.send_response(codigo)
            self.end_headers()
            self.wfile.write(json.dumps(cuerpo).encode())

        def do_POST(self):
            datos = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            vistos.append(("POST", self.path, datos, self.headers.get("Authorization")))
            if self.headers.get("Authorization") != "Bearer TOKEN":
                return self.responder(401, {"message": "Unauthorized"})
            r = {"27427864": JSONPE, "44556677": APIPERU}.get(datos.get("dni"))
            return self.responder(200, r) if r else self.responder(404, {"success": False, "message": "No se encontró DNI"})

        def do_GET(self):
            vistos.append(("GET", self.path, None, self.headers.get("Authorization")))
            if self.path.startswith("/api/v1/dni/"):  # formato de APIsPERU
                u = urllib.parse.urlparse(self.path)
                if urllib.parse.parse_qs(u.query).get("token") != ["TOKEN"]:
                    return self.responder(401, {"success": False, "message": "Token no valido"})
                if u.path.endswith("/27427864"):
                    return self.responder(200, APISPERU)
                return self.responder(200, {"success": False, "message": "No se encontraron resultados."})
            if self.path == "/v1/dni/info/27427864":
                return self.responder(200, FACTILIZA)
            return self.responder(200, DECOLECTA) if self.path.endswith("46027897") else self.responder(200, {"success": False, "message": "sin datos"})

    srv = HTTPServer(("127.0.0.1", 0), H)
    threading.Thread(target=srv.serve_forever, daemon=True).start()
    base = f"http://127.0.0.1:{srv.server_port}"
    from hrl.reniec import consultar_dni, proveedor_actual
    with app.app_context():
        app.config.update(DNI_API_PROVEEDOR="jsonpe", DNI_API_TOKEN="TOKEN", DNI_API_URL=f"{base}/api/dni", DNI_API_METODO="")
        assert proveedor_actual()["metodo"] == "POST" and proveedor_actual()["nombre"] == "json.pe"
        r = consultar_dni("27427864")
        assert r["ok"] and r["nombres"] == "Jose Pedro" and r["apellidos"] == "Castillo Terrones" and "json.pe" in r["mensaje"]
        assert vistos[-1] == ("POST", "/api/dni", {"dni": "27427864"}, "Bearer TOKEN")
        r = consultar_dni("44556677")
        assert r["apellidos"] == "De la Cruz Garcia" and r["fecha_nacimiento"] == "1990-03-14" and r["sexo"] == "M"
        r = consultar_dni("11111111")
        assert not r["ok"] and "No se encontró DNI" in r["mensaje"]
        app.config["DNI_API_TOKEN"] = "MALO"
        assert "rechazó el token" in consultar_dni("27427864")["mensaje"]
        app.config.update(DNI_API_PROVEEDOR="decolecta", DNI_API_TOKEN="TOKEN", DNI_API_URL=f"{base}/v1/reniec/dni?numero={{dni}}")
        r = consultar_dni("46027897")
        assert r["ok"] and r["nombre_completo"] == "Roxana Karina Delgado Huamani" and vistos[-1][0] == "GET"
        assert not consultar_dni("22222222")["ok"]
        app.config.update(DNI_API_PROVEEDOR="factiliza", DNI_API_URL=f"{base}/v1/dni/info/{{dni}}")
        assert proveedor_actual()["metodo"] == "GET" and proveedor_actual()["nombre"] == "Factiliza"
        r = consultar_dni("27427864")
        assert r["ok"] and r["fecha_nacimiento"] == "1975-08-20" and r["sexo"] == "M" and vistos[-1][1] == "/v1/dni/info/27427864"
        # APIsPERU: el token va en la dirección (?token=) y no en la cabecera
        app.config.update(DNI_API_PROVEEDOR="apisperu", DNI_API_TOKEN="TOKEN", DNI_API_URL=f"{base}/api/v1/dni/{{dni}}", DNI_API_METODO="")
        p = proveedor_actual()
        assert p["nombre"] == "APIsPERU" and p["metodo"] == "GET" and p["token_en"] == "query"
        r = consultar_dni("27427864")
        assert r["ok"] and r["nombres"] == "Jose Pedro" and r["apellidos"] == "Castillo Terrones" and r["proveedor"] == "APIsPERU"
        assert r["fecha_nacimiento"] is None and r["sexo"] is None and "APIsPERU" in r["mensaje"]
        assert vistos[-1] == ("GET", "/api/v1/dni/27427864?token=TOKEN", None, None)
        r = consultar_dni("33333333")
        assert not r["ok"] and "No se encontraron resultados" in r["mensaje"]
        app.config["DNI_API_TOKEN"] = "MALO"
        r = consultar_dni("27427864")
        assert "rechazó el token" in r["mensaje"] and "MALO" not in r["mensaje"]
        app.config["DNI_API_TOKEN"] = "a b/c"
        consultar_dni("27427864")
        assert vistos[-1][1].endswith("?token=a%20b%2Fc")
        # sin DNI_API_PROVEEDOR se usa APIsPERU con su dirección real
        app.config.update(DNI_API_PROVEEDOR="", DNI_API_URL="", DNI_API_TOKEN="TOKEN")
        p = proveedor_actual()
        assert p["clave"] == "apisperu" and p["url"] == "https://dniruc.apisperu.com/api/v1/dni/{dni}"
        app.config.update(DNI_API_PROVEEDOR="jsonpe", DNI_API_URL=f"{base}/api/dni")
    # la API interna y la pantalla Integraciones usan el proveedor configurado
    entrar(c, "admision", CLAVES["admision"])
    d = c.get("/api/dni/27427864").get_json()
    assert d["ok"] and d["fuente"] == "RENIEC" and d["proveedor"] == "json.pe"
    entrar(c, "admin", CLAVES["admin"])
    t = c.get("/integraciones").get_data(as_text=True)
    assert "API de DNI" in t and "json.pe" in t and "en uso" in t
    t = post(c, "/integraciones", {"dni": "44556677"}).get_data(as_text=True)
    assert "Juan Carlos De la Cruz Garcia" in t and "1990-03-14" in t
    assert "configurada (json.pe)" in c.get("/salud").get_json()["api_dni"]
    srv.shutdown()


def test_interpretar_formatos():
    from hrl.reniec import interpretar
    r = interpretar({"data": {"nombre_completo": "DIAZ PEREZ, ANA LUCIA"}})
    assert r["nombres"] == "Ana Lucia" and r["apellidos"] == "Diaz Perez" and r["fecha_nacimiento"] is None
    r = interpretar({"data": {"nombres": "ANA", "apellido_paterno": "DIAZ", "apellido_materno": "PEREZ", "fecha_nacimiento": "", "sexo": ""}})
    assert r["nombre_completo"] == "Ana Diaz Perez" and r["fecha_nacimiento"] is None and r["sexo"] is None


def test_asistente_guarda_env(tmp_path, monkeypatch):
    import configurar_api_dni as asis
    env = tmp_path / ".env"
    env.write_text("SECRET_KEY=x\nDNI_API_PROVEEDOR=jsonpe\nDNI_API_TOKEN=\n# DNI_API_URL=\n", encoding="utf-8")
    monkeypatch.setattr(asis, "ENV", str(env))
    asis.guardar({"DNI_API_PROVEEDOR": "apiperu", "DNI_API_TOKEN": "abc123"})
    texto = env.read_text(encoding="utf-8")
    assert "DNI_API_PROVEEDOR=apiperu" in texto and "DNI_API_TOKEN=abc123" in texto and texto.count("DNI_API_TOKEN") == 1
