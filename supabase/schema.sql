-- HRL Digital – esquema de la base de datos para Supabase (PostgreSQL)
-- Normalmente NO hace falta: «python seed.py» crea las tablas, activa RLS y carga los catálogos y la cuenta admin.
-- Úselo solo si prefiere crear las tablas desde Supabase → SQL Editor.

CREATE TABLE archivos (
	id SERIAL NOT NULL, 
	nombre VARCHAR(255) NOT NULL, 
	tipo_mime VARCHAR(60) NOT NULL, 
	tamano INTEGER NOT NULL, 
	sha256 VARCHAR(64) NOT NULL, 
	datos BYTEA NOT NULL, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id)
);

CREATE TABLE cie10 (
	codigo VARCHAR(8) NOT NULL, 
	descripcion VARCHAR(150) NOT NULL, 
	PRIMARY KEY (codigo)
);

CREATE TABLE especialidades (
	id SERIAL NOT NULL, 
	nombre VARCHAR(80) NOT NULL, 
	icono VARCHAR(40), 
	PRIMARY KEY (id), 
	UNIQUE (nombre)
);

CREATE TABLE medicamentos (
	id SERIAL NOT NULL, 
	nombre VARCHAR(100) NOT NULL, 
	presentacion VARCHAR(60), 
	stock INTEGER NOT NULL, 
	stock_minimo INTEGER NOT NULL, 
	PRIMARY KEY (id)
);

CREATE TABLE usuarios (
	id SERIAL NOT NULL, 
	usuario VARCHAR(40) NOT NULL, 
	clave_hash VARCHAR(255) NOT NULL, 
	nombre VARCHAR(120) NOT NULL, 
	rol VARCHAR(20) NOT NULL, 
	dni VARCHAR(8), 
	colegiatura VARCHAR(20), 
	correo VARCHAR(120), 
	especialidad_id INTEGER, 
	estado VARCHAR(12) NOT NULL, 
	debe_cambiar_clave BOOLEAN NOT NULL, 
	intentos_fallidos INTEGER NOT NULL, 
	bloqueado_hasta TIMESTAMP WITHOUT TIME ZONE, 
	ultimo_ingreso TIMESTAMP WITHOUT TIME ZONE, 
	ingreso_anterior TIMESTAMP WITHOUT TIME ZONE, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	aprobado_por_id INTEGER, 
	aprobado_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (usuario), 
	FOREIGN KEY(especialidad_id) REFERENCES especialidades (id), 
	FOREIGN KEY(aprobado_por_id) REFERENCES usuarios (id)
);

CREATE TABLE auditoria (
	id SERIAL NOT NULL, 
	fecha TIMESTAMP WITHOUT TIME ZONE NOT NULL, 
	usuario_id INTEGER, 
	accion VARCHAR(60) NOT NULL, 
	detalle TEXT, 
	ip VARCHAR(45), 
	PRIMARY KEY (id), 
	FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
);
CREATE INDEX ix_auditoria_fecha ON auditoria (fecha);

CREATE TABLE pacientes (
	id SERIAL NOT NULL, 
	dni VARCHAR(8) NOT NULL, 
	nombres VARCHAR(80) NOT NULL, 
	apellidos VARCHAR(80) NOT NULL, 
	fecha_nacimiento DATE, 
	sexo VARCHAR(1), 
	tiene_sis BOOLEAN NOT NULL, 
	origen_datos VARCHAR(10) NOT NULL, 
	registrado_por_id INTEGER, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (dni), 
	FOREIGN KEY(registrado_por_id) REFERENCES usuarios (id)
);

CREATE TABLE citas (
	id SERIAL NOT NULL, 
	paciente_id INTEGER NOT NULL, 
	especialidad_id INTEGER NOT NULL, 
	medico_id INTEGER NOT NULL, 
	fecha DATE NOT NULL, 
	hora VARCHAR(5) NOT NULL, 
	estado VARCHAR(15) NOT NULL, 
	origen VARCHAR(15) NOT NULL, 
	observacion VARCHAR(200), 
	creado_por_id INTEGER, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(paciente_id) REFERENCES pacientes (id), 
	FOREIGN KEY(especialidad_id) REFERENCES especialidades (id), 
	FOREIGN KEY(medico_id) REFERENCES usuarios (id), 
	FOREIGN KEY(creado_por_id) REFERENCES usuarios (id)
);

CREATE TABLE atenciones (
	id SERIAL NOT NULL, 
	cita_id INTEGER NOT NULL, 
	paciente_id INTEGER NOT NULL, 
	medico_id INTEGER NOT NULL, 
	motivo TEXT NOT NULL, 
	examen TEXT, 
	cie10_codigo VARCHAR(8) NOT NULL, 
	diagnostico_detalle TEXT, 
	indicaciones TEXT, 
	estado VARCHAR(20) NOT NULL, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (cita_id), 
	FOREIGN KEY(cita_id) REFERENCES citas (id), 
	FOREIGN KEY(paciente_id) REFERENCES pacientes (id), 
	FOREIGN KEY(medico_id) REFERENCES usuarios (id), 
	FOREIGN KEY(cie10_codigo) REFERENCES cie10 (codigo)
);

CREATE TABLE notificaciones (
	id SERIAL NOT NULL, 
	usuario_id INTEGER NOT NULL, 
	tipo VARCHAR(30) NOT NULL, 
	titulo VARCHAR(120) NOT NULL, 
	mensaje VARCHAR(300), 
	url VARCHAR(200), 
	cita_id INTEGER, 
	leida BOOLEAN NOT NULL, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	leida_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(usuario_id) REFERENCES usuarios (id), 
	FOREIGN KEY(cita_id) REFERENCES citas (id)
);
CREATE INDEX ix_notificaciones_usuario_id ON notificaciones (usuario_id);

CREATE TABLE interconsultas (
	id SERIAL NOT NULL, 
	atencion_id INTEGER NOT NULL, 
	paciente_id INTEGER NOT NULL, 
	especialidad_destino_id INTEGER NOT NULL, 
	motivo TEXT, 
	estado VARCHAR(15) NOT NULL, 
	cita_id INTEGER, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	FOREIGN KEY(atencion_id) REFERENCES atenciones (id), 
	FOREIGN KEY(paciente_id) REFERENCES pacientes (id), 
	FOREIGN KEY(especialidad_destino_id) REFERENCES especialidades (id), 
	FOREIGN KEY(cita_id) REFERENCES citas (id)
);

CREATE TABLE recetas (
	id SERIAL NOT NULL, 
	atencion_id INTEGER NOT NULL, 
	estado VARCHAR(20) NOT NULL, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (atencion_id), 
	FOREIGN KEY(atencion_id) REFERENCES atenciones (id)
);

CREATE TABLE dispensaciones (
	id SERIAL NOT NULL, 
	receta_id INTEGER NOT NULL, 
	usuario_id INTEGER NOT NULL, 
	fecha TIMESTAMP WITHOUT TIME ZONE, 
	observacion VARCHAR(200), 
	PRIMARY KEY (id), 
	UNIQUE (receta_id), 
	FOREIGN KEY(receta_id) REFERENCES recetas (id), 
	FOREIGN KEY(usuario_id) REFERENCES usuarios (id)
);

CREATE TABLE documentos (
	id SERIAL NOT NULL, 
	codigo VARCHAR(20) NOT NULL, 
	tipo VARCHAR(10) NOT NULL, 
	atencion_id INTEGER NOT NULL, 
	receta_id INTEGER, 
	archivo_original_id INTEGER NOT NULL, 
	hash_original VARCHAR(64) NOT NULL, 
	estado VARCHAR(12) NOT NULL, 
	archivo_firmado_id INTEGER, 
	hash_firmado VARCHAR(64), 
	firmante_nombre VARCHAR(200), 
	firmante_dni VARCHAR(8), 
	firmante_emisor VARCHAR(255), 
	fecha_firma TIMESTAMP WITHOUT TIME ZONE, 
	cadena_confianza BOOLEAN, 
	validado_en TIMESTAMP WITHOUT TIME ZONE, 
	creado_en TIMESTAMP WITHOUT TIME ZONE, 
	PRIMARY KEY (id), 
	UNIQUE (codigo), 
	FOREIGN KEY(atencion_id) REFERENCES atenciones (id), 
	FOREIGN KEY(receta_id) REFERENCES recetas (id), 
	FOREIGN KEY(archivo_original_id) REFERENCES archivos (id), 
	FOREIGN KEY(archivo_firmado_id) REFERENCES archivos (id)
);

CREATE TABLE receta_items (
	id SERIAL NOT NULL, 
	receta_id INTEGER NOT NULL, 
	medicamento_id INTEGER NOT NULL, 
	dosis VARCHAR(60), 
	frecuencia VARCHAR(60), 
	duracion_dias INTEGER, 
	cantidad INTEGER NOT NULL, 
	PRIMARY KEY (id), 
	FOREIGN KEY(receta_id) REFERENCES recetas (id), 
	FOREIGN KEY(medicamento_id) REFERENCES medicamentos (id)
);

CREATE TABLE intentos_firma (
	id SERIAL NOT NULL, 
	documento_id INTEGER NOT NULL, 
	usuario_id INTEGER NOT NULL, 
	fecha TIMESTAMP WITHOUT TIME ZONE, 
	nombre_archivo VARCHAR(255), 
	hash_archivo VARCHAR(64), 
	archivo_id INTEGER, 
	resultado VARCHAR(10) NOT NULL, 
	detalle_json TEXT, 
	PRIMARY KEY (id), 
	FOREIGN KEY(documento_id) REFERENCES documentos (id), 
	FOREIGN KEY(usuario_id) REFERENCES usuarios (id), 
	FOREIGN KEY(archivo_id) REFERENCES archivos (id)
);

-- Row Level Security: sin políticas, la API pública de Supabase (clave publishable/anon) no puede leer las tablas.
-- La aplicación se conecta con el usuario de la base de datos (DATABASE_URL), que no se ve afectado.
ALTER TABLE public."archivos" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."cie10" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."especialidades" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."medicamentos" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."usuarios" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."auditoria" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."pacientes" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."citas" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."atenciones" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."notificaciones" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."interconsultas" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."recetas" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."dispensaciones" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."documentos" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."receta_items" ENABLE ROW LEVEL SECURITY;
ALTER TABLE public."intentos_firma" ENABLE ROW LEVEL SECURITY;
