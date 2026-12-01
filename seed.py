"""Prepara la base de datos del sistema: crea las tablas y carga SOLO los catálogos.

No crea pacientes ni personal ficticio. Los pacientes se registran con su DNI real (padrón de RENIEC
mediante la API configurada) y el personal solicita su cuenta en "Solicite su cuenta" o lo da de alta la DITI.

Uso:
  python seed.py                 crea las tablas, los catálogos y la cuenta "admin" (DITI) si la base está vacía
  python seed.py --clave-admin   genera una nueva clave temporal para la cuenta "admin"
  python seed.py --reiniciar     BORRA todas las tablas y vuelve a empezar

La clave del administrador es temporal: se muestra una sola vez y el sistema obliga a cambiarla al ingresar.
También puede fijarla con la variable ADMIN_CLAVE_INICIAL. Con el .env apuntando a Supabase, crea las tablas
en Supabase y activa RLS en todas.
"""
import os
import secrets
import string
import sys

from app import app  # noqa: E402
from hrl.models import Cie10, Especialidad, Medicamento, Usuario, db  # noqa: E402

ESPECIALIDADES = [("Medicina Interna", "bi-heart-pulse"), ("Cardiología", "bi-activity"), ("Pediatría", "bi-balloon-heart")]

# Catálogo CIE-10 (OMS) con los diagnósticos usados en las tres especialidades.
CIE10 = [
    ("I10", "Hipertensión esencial (primaria)"), ("E11", "Diabetes mellitus tipo 2"),
    ("J00", "Rinofaringitis aguda (resfriado común)"), ("J18.9", "Neumonía, no especificada"),
    ("K29.7", "Gastritis, no especificada"), ("M54.5", "Lumbago no especificado"),
    ("N39.0", "Infección de vías urinarias, sitio no especificado"), ("R50.9", "Fiebre, no especificada"),
    ("I20.9", "Angina de pecho, no especificada"), ("I48", "Fibrilación y aleteo auricular"),
    ("I50.9", "Insuficiencia cardíaca, no especificada"), ("A09", "Diarrea y gastroenteritis de presunto origen infeccioso"),
    ("J45.9", "Asma, no especificada"), ("D50.9", "Anemia por deficiencia de hierro, sin otra especificación"),
]

# Medicamentos del petitorio con su stock inicial (la farmacia lo descuenta al dispensar).
MEDICAMENTOS = [
    ("Paracetamol", "500 mg tableta", 800), ("Ibuprofeno", "400 mg tableta", 500), ("Amoxicilina", "500 mg cápsula", 350),
    ("Omeprazol", "20 mg cápsula", 400), ("Losartán", "50 mg tableta", 300), ("Metformina", "850 mg tableta", 320),
    ("Enalapril", "10 mg tableta", 260), ("Salbutamol", "100 mcg inhalador", 180), ("Sales de rehidratación oral", "sobre", 220),
    ("Atorvastatina", "20 mg tableta", 240), ("Sulfato ferroso", "jarabe 150 ml", 150),
]


def activar_rls():
    """En Supabase (PostgreSQL) se activa Row Level Security en todas las tablas: sin políticas, la API pública
    (clave publishable/anon) no puede leerlas. La aplicación entra como el usuario de la base y no se ve afectada."""
    if db.engine.url.get_backend_name() != "postgresql":
        return
    with db.engine.begin() as con:
        for tabla in db.metadata.sorted_tables:
            con.execute(db.text(f'ALTER TABLE public."{tabla.name}" ENABLE ROW LEVEL SECURITY'))
    print("  RLS activado en todas las tablas (Supabase).")


def clave_temporal():
    """12 caracteres con letras y números (cumple la política de claves POL-SI-03), sin O/0 ni I/l/1 para no confundirlos."""
    alfabeto = "".join(c for c in string.ascii_letters + string.digits if c not in "O0Il1")
    while True:
        c = "".join(secrets.choice(alfabeto) for _ in range(12))
        if any(x.isdigit() for x in c) and any(x.isalpha() for x in c):
            return c


def fijar_clave_admin(clave=None):
    u = Usuario.query.filter_by(usuario="admin").first()
    if not u:
        u = Usuario(usuario="admin", nombre="Administrador DITI", rol="ADMIN", estado="ACTIVO")
        db.session.add(u)
    clave = clave or os.environ.get("ADMIN_CLAVE_INICIAL") or clave_temporal()
    u.fijar_clave(clave)
    u.debe_cambiar_clave = True
    u.intentos_fallidos, u.bloqueado_hasta = 0, None
    db.session.commit()
    return clave


def mostrar_clave(clave, pausar=False):
    lineas = ["Cuenta del administrador DITI", f"  usuario: admin      clave temporal: {clave}",
              "Anótela: se muestra una sola vez. Al ingresar,", "el sistema le pedirá crear una clave nueva."]
    ancho = max(len(x) for x in lineas) + 4
    print("\n  ┌" + "─" * ancho + "┐")
    for x in lineas:
        print("  │  " + x.ljust(ancho - 2) + "│")
    print("  └" + "─" * ancho + "┘\n")
    if pausar:
        input("  Pulse Enter cuando la haya anotado… ")


def cargar(clave_admin=None):
    """Crea tablas y catálogos. Devuelve la clave temporal del admin si lo creó (o None si ya había datos)."""
    db.create_all()
    activar_rls()
    if Usuario.query.first():
        print("  La base ya está preparada (no se cambió nada).")
        return None
    db.session.add_all(Especialidad(nombre=n, icono=i) for n, i in ESPECIALIDADES)
    db.session.add_all(Cie10(codigo=c, descripcion=d) for c, d in CIE10)
    db.session.add_all(Medicamento(nombre=n, presentacion=p, stock=s) for n, p, s in MEDICAMENTOS)
    db.session.commit()
    print(f"  Catálogos: {len(ESPECIALIDADES)} especialidades, {len(CIE10)} diagnósticos CIE-10, {len(MEDICAMENTOS)} medicamentos.")
    print("  Sin pacientes ni personal de ejemplo: se registran con su DNI real.")
    return fijar_clave_admin(clave_admin)


if __name__ == "__main__":
    pausar = "--pausar" in sys.argv
    with app.app_context():
        print(f"Base de datos: {db.engine.url.render_as_string(hide_password=True)}")
        if "--reiniciar" in sys.argv:
            if input("  Esto BORRA todos los datos. Escriba BORRAR para confirmar: ").strip() != "BORRAR":
                sys.exit("  Cancelado.")
            db.drop_all()
            print("  Tablas borradas.")
        if "--clave-admin" in sys.argv:
            db.create_all()
            mostrar_clave(fijar_clave_admin(), pausar)
        else:
            clave = cargar()
            if clave:
                mostrar_clave(clave, pausar)
