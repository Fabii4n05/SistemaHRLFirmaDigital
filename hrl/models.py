"""Modelo de datos (SQLAlchemy). Funciona con Supabase (PostgreSQL) y, para desarrollo, con SQLite."""
from flask_sqlalchemy import SQLAlchemy
from sqlalchemy.orm import deferred
from werkzeug.security import check_password_hash, generate_password_hash

from .tiempo import ahora

db = SQLAlchemy()

ROLES = {
    "ADMISION": "Admisión",
    "MEDICO": "Médico",
    "FARMACIA": "Farmacia",
    "ADMIN": "DITI (administrador)",
}

# Tipos de cuenta que se pueden solicitar en el registro: (código, rol, especialidad, etiqueta)
OPCIONES_REGISTRO = [
    ("ADMISION", "ADMISION", None, "Admisión (cita médica)"),
    ("FARMACIA", "FARMACIA", None, "Farmacia"),
    ("MED_MI", "MEDICO", "Medicina Interna", "Médico de Medicina Interna"),
    ("MED_CARD", "MEDICO", "Cardiología", "Médico de Cardiología"),
    ("MED_PED", "MEDICO", "Pediatría", "Médico de Pediatría"),
]

ESTADOS_USUARIO = {"ACTIVO": "Activo", "PENDIENTE": "Pendiente de aprobación", "RECHAZADO": "Rechazado", "INACTIVO": "Inactivo"}


class Especialidad(db.Model):
    __tablename__ = "especialidades"
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(80), unique=True, nullable=False)
    icono = db.Column(db.String(40), default="bi-hospital")


class Usuario(db.Model):
    __tablename__ = "usuarios"
    id = db.Column(db.Integer, primary_key=True)
    usuario = db.Column(db.String(40), unique=True, nullable=False)
    clave_hash = db.Column(db.String(255), nullable=False)
    nombre = db.Column(db.String(120), nullable=False)
    rol = db.Column(db.String(20), nullable=False)
    dni = db.Column(db.String(8))  # obligatorio para médicos: se compara con el DNI del certificado
    colegiatura = db.Column(db.String(20))
    correo = db.Column(db.String(120))
    especialidad_id = db.Column(db.Integer, db.ForeignKey("especialidades.id"))
    estado = db.Column(db.String(12), default="ACTIVO", nullable=False)
    debe_cambiar_clave = db.Column(db.Boolean, default=False, nullable=False)
    intentos_fallidos = db.Column(db.Integer, default=0, nullable=False)
    bloqueado_hasta = db.Column(db.DateTime)
    ultimo_ingreso = db.Column(db.DateTime)
    ingreso_anterior = db.Column(db.DateTime)
    creado_en = db.Column(db.DateTime, default=ahora)
    aprobado_por_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"))
    aprobado_en = db.Column(db.DateTime)

    especialidad = db.relationship("Especialidad")

    def fijar_clave(self, clave):
        self.clave_hash = generate_password_hash(clave)

    def verificar_clave(self, clave):
        return check_password_hash(self.clave_hash, clave)

    @property
    def activo(self):
        return self.estado == "ACTIVO"

    @property
    def nombre_rol(self):
        if self.rol == "MEDICO" and self.especialidad:
            return f"Médico · {self.especialidad.nombre}"
        return ROLES.get(self.rol, self.rol)

    @property
    def iniciales(self):
        partes = [p for p in self.nombre.replace("Dr.", "").replace("Dra.", "").split() if p[:1].isalpha()]
        return "".join(p[0] for p in partes[:2]).upper() or "U"


class Paciente(db.Model):
    __tablename__ = "pacientes"
    id = db.Column(db.Integer, primary_key=True)
    dni = db.Column(db.String(8), unique=True, nullable=False)
    nombres = db.Column(db.String(80), nullable=False)
    apellidos = db.Column(db.String(80), nullable=False)
    fecha_nacimiento = db.Column(db.Date)
    sexo = db.Column(db.String(1))
    tiene_sis = db.Column(db.Boolean, default=False, nullable=False)
    origen_datos = db.Column(db.String(10), default="MANUAL", nullable=False)  # RENIEC (API de DNI) o MANUAL (escrito del DNI físico)
    registrado_por_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"))
    creado_en = db.Column(db.DateTime, default=ahora)

    @property
    def nombre_completo(self):
        return f"{self.apellidos}, {self.nombres}"

    @property
    def edad(self):
        if not self.fecha_nacimiento:
            return None
        h = ahora().date()
        f = self.fecha_nacimiento
        return h.year - f.year - ((h.month, h.day) < (f.month, f.day))


class Cita(db.Model):
    __tablename__ = "citas"
    id = db.Column(db.Integer, primary_key=True)
    paciente_id = db.Column(db.Integer, db.ForeignKey("pacientes.id"), nullable=False)
    especialidad_id = db.Column(db.Integer, db.ForeignKey("especialidades.id"), nullable=False)
    medico_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False)
    fecha = db.Column(db.Date, nullable=False)
    hora = db.Column(db.String(5), nullable=False)
    estado = db.Column(db.String(15), default="PROGRAMADA", nullable=False)  # PROGRAMADA, ATENDIDA, CANCELADA
    origen = db.Column(db.String(15), default="ADMISION", nullable=False)  # ADMISION, INTERCONSULTA
    observacion = db.Column(db.String(200))
    creado_por_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"))
    creado_en = db.Column(db.DateTime, default=ahora)

    paciente = db.relationship("Paciente")
    especialidad = db.relationship("Especialidad")
    medico = db.relationship("Usuario", foreign_keys=[medico_id])
    creado_por = db.relationship("Usuario", foreign_keys=[creado_por_id])


class Cie10(db.Model):
    __tablename__ = "cie10"
    codigo = db.Column(db.String(8), primary_key=True)
    descripcion = db.Column(db.String(150), nullable=False)


class Atencion(db.Model):
    """Registro de la atención y del diagnóstico (parte de la historia clínica)."""
    __tablename__ = "atenciones"
    id = db.Column(db.Integer, primary_key=True)
    cita_id = db.Column(db.Integer, db.ForeignKey("citas.id"), unique=True, nullable=False)
    paciente_id = db.Column(db.Integer, db.ForeignKey("pacientes.id"), nullable=False)
    medico_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False)
    motivo = db.Column(db.Text, nullable=False)
    examen = db.Column(db.Text)
    cie10_codigo = db.Column(db.String(8), db.ForeignKey("cie10.codigo"), nullable=False)
    diagnostico_detalle = db.Column(db.Text)
    indicaciones = db.Column(db.Text)
    estado = db.Column(db.String(20), default="PENDIENTE_FIRMA", nullable=False)  # PENDIENTE_FIRMA, FIRMADA
    creado_en = db.Column(db.DateTime, default=ahora)

    cita = db.relationship("Cita")
    paciente = db.relationship("Paciente")
    medico = db.relationship("Usuario")
    cie10 = db.relationship("Cie10")
    receta = db.relationship("Receta", uselist=False, back_populates="atencion")
    documentos = db.relationship("Documento", back_populates="atencion", order_by="Documento.id")
    interconsulta = db.relationship("Interconsulta", uselist=False, back_populates="atencion")


class Interconsulta(db.Model):
    """Derivación a otra especialidad; admisión la convierte en una nueva cita."""
    __tablename__ = "interconsultas"
    id = db.Column(db.Integer, primary_key=True)
    atencion_id = db.Column(db.Integer, db.ForeignKey("atenciones.id"), nullable=False)
    paciente_id = db.Column(db.Integer, db.ForeignKey("pacientes.id"), nullable=False)
    especialidad_destino_id = db.Column(db.Integer, db.ForeignKey("especialidades.id"), nullable=False)
    motivo = db.Column(db.Text)
    estado = db.Column(db.String(15), default="PENDIENTE", nullable=False)  # PENDIENTE, PROGRAMADA
    cita_id = db.Column(db.Integer, db.ForeignKey("citas.id"))
    creado_en = db.Column(db.DateTime, default=ahora)

    atencion = db.relationship("Atencion", back_populates="interconsulta")
    paciente = db.relationship("Paciente")
    especialidad_destino = db.relationship("Especialidad")


class Medicamento(db.Model):
    __tablename__ = "medicamentos"
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(100), nullable=False)
    presentacion = db.Column(db.String(60))
    stock = db.Column(db.Integer, default=0, nullable=False)
    stock_minimo = db.Column(db.Integer, default=50, nullable=False)


class Receta(db.Model):
    __tablename__ = "recetas"
    id = db.Column(db.Integer, primary_key=True)
    atencion_id = db.Column(db.Integer, db.ForeignKey("atenciones.id"), unique=True, nullable=False)
    estado = db.Column(db.String(20), default="PENDIENTE_FIRMA", nullable=False)  # PENDIENTE_FIRMA, FIRMADA, DISPENSADA
    creado_en = db.Column(db.DateTime, default=ahora)

    atencion = db.relationship("Atencion", back_populates="receta")
    items = db.relationship("RecetaItem", back_populates="receta", order_by="RecetaItem.id")
    documento = db.relationship("Documento", uselist=False, back_populates="receta")
    dispensacion = db.relationship("Dispensacion", uselist=False, back_populates="receta")


class RecetaItem(db.Model):
    __tablename__ = "receta_items"
    id = db.Column(db.Integer, primary_key=True)
    receta_id = db.Column(db.Integer, db.ForeignKey("recetas.id"), nullable=False)
    medicamento_id = db.Column(db.Integer, db.ForeignKey("medicamentos.id"), nullable=False)
    dosis = db.Column(db.String(60))
    frecuencia = db.Column(db.String(60))
    duracion_dias = db.Column(db.Integer)
    cantidad = db.Column(db.Integer, nullable=False)

    receta = db.relationship("Receta", back_populates="items")
    medicamento = db.relationship("Medicamento")


class Dispensacion(db.Model):
    __tablename__ = "dispensaciones"
    id = db.Column(db.Integer, primary_key=True)
    receta_id = db.Column(db.Integer, db.ForeignKey("recetas.id"), unique=True, nullable=False)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False)
    fecha = db.Column(db.DateTime, default=ahora)
    observacion = db.Column(db.String(200))

    receta = db.relationship("Receta", back_populates="dispensacion")
    usuario = db.relationship("Usuario")


class Archivo(db.Model):
    """PDF guardado en la base de datos (Supabase). Así funciona igual en una PC o en Vercel,
    donde el servidor no conserva archivos entre peticiones."""
    __tablename__ = "archivos"
    id = db.Column(db.Integer, primary_key=True)
    nombre = db.Column(db.String(255), nullable=False)
    tipo_mime = db.Column(db.String(60), default="application/pdf", nullable=False)
    tamano = db.Column(db.Integer, nullable=False)
    sha256 = db.Column(db.String(64), nullable=False)
    datos = deferred(db.Column(db.LargeBinary, nullable=False))
    creado_en = db.Column(db.DateTime, default=ahora)


class Documento(db.Model):
    """PDF generado por el sistema y su versión firmada con el DNIe."""
    __tablename__ = "documentos"
    id = db.Column(db.Integer, primary_key=True)
    codigo = db.Column(db.String(20), unique=True, nullable=False)  # ATE-000001, REC-000001
    tipo = db.Column(db.String(10), nullable=False)  # ATENCION, RECETA
    atencion_id = db.Column(db.Integer, db.ForeignKey("atenciones.id"), nullable=False)
    receta_id = db.Column(db.Integer, db.ForeignKey("recetas.id"))
    archivo_original_id = db.Column(db.Integer, db.ForeignKey("archivos.id"), nullable=False)
    hash_original = db.Column(db.String(64), nullable=False)
    estado = db.Column(db.String(12), default="PENDIENTE", nullable=False)  # PENDIENTE, FIRMADO
    archivo_firmado_id = db.Column(db.Integer, db.ForeignKey("archivos.id"))
    hash_firmado = db.Column(db.String(64))
    firmante_nombre = db.Column(db.String(200))
    firmante_dni = db.Column(db.String(8))
    firmante_emisor = db.Column(db.String(255))
    fecha_firma = db.Column(db.DateTime)
    cadena_confianza = db.Column(db.Boolean)
    validado_en = db.Column(db.DateTime)
    creado_en = db.Column(db.DateTime, default=ahora)

    atencion = db.relationship("Atencion", back_populates="documentos")
    receta = db.relationship("Receta", back_populates="documento")
    archivo_original = db.relationship("Archivo", foreign_keys=[archivo_original_id])
    archivo_firmado = db.relationship("Archivo", foreign_keys=[archivo_firmado_id])
    intentos = db.relationship("IntentoFirma", back_populates="documento", order_by="IntentoFirma.id.desc()")

    @property
    def nombre_tipo(self):
        return "Atención y diagnóstico" if self.tipo == "ATENCION" else "Receta médica"


class IntentoFirma(db.Model):
    """Cada PDF firmado que se sube queda registrado, se acepte o se rechace."""
    __tablename__ = "intentos_firma"
    id = db.Column(db.Integer, primary_key=True)
    documento_id = db.Column(db.Integer, db.ForeignKey("documentos.id"), nullable=False)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False)
    fecha = db.Column(db.DateTime, default=ahora)
    nombre_archivo = db.Column(db.String(255))
    hash_archivo = db.Column(db.String(64))
    archivo_id = db.Column(db.Integer, db.ForeignKey("archivos.id"))
    resultado = db.Column(db.String(10), nullable=False)  # ACEPTADO, RECHAZADO
    detalle_json = db.Column(db.Text)

    documento = db.relationship("Documento", back_populates="intentos")
    usuario = db.relationship("Usuario")


class Notificacion(db.Model):
    """Aviso para un usuario (por ejemplo, al médico cuando admisión le programa una cita)."""
    __tablename__ = "notificaciones"
    id = db.Column(db.Integer, primary_key=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"), nullable=False, index=True)
    tipo = db.Column(db.String(30), nullable=False)  # CITA_ASIGNADA, REGISTRO_PENDIENTE, INTERCONSULTA, RECETA_FIRMADA
    titulo = db.Column(db.String(120), nullable=False)
    mensaje = db.Column(db.String(300))
    url = db.Column(db.String(200))
    cita_id = db.Column(db.Integer, db.ForeignKey("citas.id"))
    leida = db.Column(db.Boolean, default=False, nullable=False)
    creado_en = db.Column(db.DateTime, default=ahora)
    leida_en = db.Column(db.DateTime)

    usuario = db.relationship("Usuario")


class Auditoria(db.Model):
    __tablename__ = "auditoria"
    id = db.Column(db.Integer, primary_key=True)
    fecha = db.Column(db.DateTime, default=ahora, nullable=False, index=True)
    usuario_id = db.Column(db.Integer, db.ForeignKey("usuarios.id"))
    accion = db.Column(db.String(60), nullable=False)
    detalle = db.Column(db.Text)
    ip = db.Column(db.String(45))

    usuario = db.relationship("Usuario")
