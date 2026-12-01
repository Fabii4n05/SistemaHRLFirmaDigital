# HRL Digital – Historia clínica con firma digital (DNIe)

**Entregable 2 del PETI · Hospital Regional Lambayeque** · Curso Gobierno y Gestión de TI · Versión 2.3

Sistema web que sigue los cuatro procesos del hospital y solo deja avanzar los documentos firmados con el DNIe del médico:

| Proceso | Qué se hace | Rol |
|---|---|---|
| 1. Cita médica | Buscar al paciente por DNI (padrón de RENIEC), verificar el SIS y programar la cita | Admisión |
| 2. Especialidades | Agenda del médico; recibe la notificación de cada cita nueva en tiempo real | Médico (Medicina Interna, Cardiología, Pediatría) |
| 3. Diagnóstico | Registrar la atención (CIE-10) y la receta, generar los PDF y **validar el PDF firmado con DNIe** | Médico |
| 4. Farmacia | **Solo dispensa recetas con firma válida** (la vuelve a verificar antes de dispensar) | Farmacia |
| DITI | Reporte con estadísticas, usuarios y solicitudes de acceso, auditoría y respaldo | Administrador DITI |

**Solo datos reales.** El sistema no trae pacientes ni personal de ejemplo. Los datos de cada persona salen de su DNI real consultado en el padrón de RENIEC (mediante la API configurada); si el servicio no responde, Admisión los escribe tal como figuran en el DNI físico.

---

## Qué cambió en la versión 2.0 (observaciones del profesor)

| Pedido | Dónde está |
|---|---|
| Login más profesional, con imágenes | Pantalla de ingreso nueva, con ilustración del hospital, mostrar u ocultar la clave y bloqueo tras 5 intentos |
| Registro de nuevos usuarios con roles | **Solicitar cuenta**: Admisión, Farmacia y Médico de Medicina Interna, de Cardiología o de Pediatría. La DITI aprueba la solicitud y también puede crear usuarios con **Nuevo usuario** |
| Base de datos en Supabase | Variable `DATABASE_URL`. Las tablas y los PDF se guardan en Supabase, con RLS activado |
| Hosting en Vercel | `app.py` + `vercel.json` + `public/`, listos para Vercel |
| Cita médica: buscar cualquier DNI y autocompletar el nombre | **Programar cita** → campo DNI. Busca en los pacientes del hospital y, si no está, en la **API de RENIEC** |
| Pacientes: buscar por DNI con RENIEC | **Pacientes** → buscador. Con 8 dígitos muestra los datos del DNI y permite registrar al paciente |
| Consultar cualquier DNI | API de DNI con **APIsPERU** (por defecto desde la v2.3), json.pe, ApiPeruDev, Decolecta o Factiliza; asistente `configurar_api_dni.py` y prueba en **Integraciones** |
| Reporte con estadísticas | **Reporte y estadísticas**: indicadores, 7 gráficos, filtros por fechas y especialidad, CSV e impresión (se llenan con la atención real) |
| Notificación en tiempo real de la cita | Al programar una cita, el médico asignado ve al instante la **campana** con el número de pendientes y un aviso emergente (Supabase Realtime) |

### Versión 2.3 (revisión del jefe de la DITI)
- **API de DNI: APIsPERU** (apisperu.com, *API Consultas DNI/RUC*) es el proveedor por defecto (`DNI_API_PROVEEDOR=apisperu`). El token va en la dirección de la consulta y nunca se muestra en pantalla ni en los registros. Configuración en el paso 3.
- **Firma con Firma Perú:** el médico firma los PDF con el **Firmador de documentos de Firma Perú** (Plataforma Nacional de Firma Digital de la PCM) y su DNIe, en lugar de ReFirma. Se actualizaron las pantallas, el texto del recuadro de firma de los PDF y este README (paso 7).
- **Validación más simple:** al subir el PDF firmado ya **no se muestran** las comprobaciones «El DNI del certificado coincide con el del médico» ni «Cadena de confianza hasta la entidad emisora (RENIEC)», y no bloquean la firma. Se mantienen: PDF con firma, integridad, firma válida, mismo documento y vigencia del certificado. Si en el futuro se quieren activar: `VALIDAR_DNI_MEDICO=1` y `EXIGIR_CADENA_RENIEC=1` (paso 7).

### Versión 2.2
- **Sin DNI ficticios:** se quitaron el padrón de demostración, los pacientes y usuarios de ejemplo y el historial simulado. `seed.py` solo carga catálogos y la cuenta `admin`.
- **Datos que se completan:** nombres y apellidos siempre; **fecha de nacimiento (con la edad) y sexo solo si el proveedor los devuelve**. Si no los devuelve, esos campos no aparecen.
- **Teléfono eliminado:** ningún proveedor de DNI lo entrega (el padrón de RENIEC no lo tiene).
- Los datos se guardan **tal como los devolvió la API** (el navegador no puede cambiarlos). Proveedor nuevo: **Factiliza**.

---

## 1. Instalarlo en su PC

Necesitan **Python 3.12 o 3.13** (python.org; al instalarlo marquen **"Add Python to PATH"**).

- **Windows:** doble clic en **`INICIAR.bat`**. La primera vez instala todo (unos minutos), **pide el token de la API de DNI** (paso 3), prepara la base de datos, muestra la **clave temporal del usuario `admin`** y abre http://127.0.0.1:5000.
- **Mac/Linux:** `./iniciar.sh`

**Sin el token de la API de DNI no se completa ningún DNI** (el sistema no usa datos inventados). Sin Supabase funciona con una base SQLite local y la campana se actualiza cada 15 segundos. Para Supabase y Vercel, sigan los pasos 2 y 4.

Desde Visual Studio Code (terminal):
```
py -3.12 -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
copy .env.example .env
python seed.py
python app.py
```

---

## 2. Supabase: base de datos y tiempo real

1. Entren a **https://supabase.com** → *Start your project* → creen una organización y un **proyecto** (región: *South America (São Paulo)*). Anoten la **contraseña de la base de datos**. Usen una contraseña sin `@ # / :` para no tener que codificarla.
2. En el proyecto, pulsen **Connect** (arriba) → *Connection string* → **Transaction pooler** (puerto **6543**). Copien la cadena, que se ve así:
   ```
   postgresql://postgres.abcdefghijk:[YOUR-PASSWORD]@aws-0-sa-east-1.pooler.supabase.com:6543/postgres
   ```
3. En **Project Settings → API Keys** copien la **Publishable key** (`sb_publishable_…`; en proyectos antiguos, la *anon key*). La **Project URL** (`https://abcdefghijk.supabase.co`) está en el mismo cuadro **Connect** o en *Project Settings → Data API*.
4. Abran el archivo **`.env`** (copia de `.env.example`) y completen:
   ```
   SECRET_KEY=una-frase-larga-y-secreta-del-grupo
   DATABASE_URL=postgresql://postgres.abcdefghijk:SuClave@aws-0-sa-east-1.pooler.supabase.com:6543/postgres
   SUPABASE_URL=https://abcdefghijk.supabase.co
   SUPABASE_PUBLISHABLE_KEY=sb_publishable_xxxxxxxx
   ```
5. Creen las tablas **en Supabase** (una sola vez):
   ```
   python seed.py
   ```
   El script crea las 16 tablas, **activa RLS** en todas (la clave pública no puede leerlas), carga los catálogos (especialidades, CIE-10, medicamentos) y crea la cuenta `admin` con una **clave temporal que se muestra una sola vez**. Si la pierden: `python seed.py --clave-admin`. Para empezar de cero: `python seed.py --reiniciar`.
6. Ejecuten `python app.py`. En la campana debe aparecer **"Tiempo real activo"** con un punto verde.

> Si prefieren crear las tablas desde *Supabase → SQL Editor*, está el script `supabase/schema.sql`. Igual deben ejecutar `python seed.py` para cargar los catálogos y crear la cuenta `admin`.

**Cómo funciona el tiempo real:** la notificación se guarda en la tabla `notificaciones` y el servidor envía un aviso por **Supabase Realtime (Broadcast)** al canal privado del usuario. El aviso no lleva datos del paciente; el navegador pide el detalle al servidor con su sesión. Si Realtime no está disponible, la campana se actualiza cada 15 segundos.

---

## 3. API de DNI: consultar cualquier DNI

**Es obligatoria:** sin token no se completa ningún DNI. Al escribir un DNI de 8 dígitos, el sistema completa los nombres y apellidos y, **si el proveedor los devuelve**, la fecha de nacimiento (con la edad) y el sexo; si no los devuelve, esos datos no se muestran. **Ningún proveedor entrega el teléfono**, por eso el sistema no lo pide. Esto funciona en *Programar cita*, *Pacientes*, *Registrar paciente*, *Solicitar cuenta* y *Nuevo usuario*. Primero busca en los pacientes del hospital (sin gastar consultas) y, si no está, consulta la API.

El DNI lo emite RENIEC, así que todos los proveedores devuelven datos de su padrón. RENIEC no publica una API abierta: en el hospital real se usaría la **PIDE** por convenio. Para la propuesta se usa **APIsPERU** (*API Consultas DNI/RUC*), que fue la recomendada:

| Proveedor | `DNI_API_PROVEEDOR` | Dónde se saca el token | Cómo consulta el sistema |
|---|---|---|---|
| **APIsPERU** (por defecto) | `apisperu` | https://apisperu.com → panel → *API Consultas DNI/RUC* | `GET https://dniruc.apisperu.com/api/v1/dni/{dni}?token=…` |
| json.pe | `jsonpe` | https://app.json.pe | `POST` con `Authorization: Bearer` |
| ApiPeruDev (no es APIsPERU) | `apiperu` | https://apiperu.dev | `POST` con `Authorization: Bearer` |
| Decolecta | `decolecta` | https://decolecta.com | `GET` con `Authorization: Bearer` |
| Factiliza | `factiliza` | https://factiliza.com | `GET`; además trae fecha de nacimiento y sexo |

APIsPERU devuelve `dni`, `nombres`, `apellidoPaterno`, `apellidoMaterno` y `codVerifica`: el sistema completa **nombres y apellidos** (no trae fecha de nacimiento ni sexo, así que esos campos no se muestran).

**Integrar APIsPERU (2 minutos):**
1. Entren a su cuenta en **https://apisperu.com**, abran el panel, elijan **API Consultas DNI/RUC** y copien el **token**.
2. Ejecuten el asistente (en la carpeta del proyecto, con el entorno activado), elijan **1) APIsPERU**, peguen el token y prueben con un DNI real (con autorización de su dueño). Si responde bien, lo guarda en `.env`:
   ```
   python configurar_api_dni.py
   ```
   `INICIAR.bat` también lo ofrece si todavía no hay token. O editen `.env` a mano:
   ```
   DNI_API_PROVEEDOR=apisperu
   DNI_API_TOKEN=su_token_de_apisperu
   ```
   Si su `.env` viene de la versión 2.2, cambien `DNI_API_PROVEEDOR=jsonpe` por `apisperu` y dejen comentadas (`#`) `DNI_API_URL` y `DNI_API_METODO`.
3. Reinicien el sistema. Para comprobarlo: entren como `admin` → **Integraciones**. La tarjeta *API de DNI* debe decir **APIsPERU**; en *Probar la consulta de DNI* escriban un DNI y deben ver los nombres.
4. En Vercel: *Settings → Environment Variables* → `DNI_API_PROVEEDOR=apisperu` y `DNI_API_TOKEN=su_token` → *Redeploy*.

El token es secreto: no lo suban a GitHub (el archivo `.env` ya está en `.gitignore`) ni lo pongan en el código.

Para otro proveedor, pongan `DNI_API_URL` (con `{dni}` si el número va en la dirección), `DNI_API_METODO` (`GET` o `POST`) y, si el token va en la dirección, `DNI_API_TOKEN_EN=query`; si no, el sistema envía `Authorization: Bearer <token>` y, con POST, `{"dni": "..."}`. Reconoce las respuestas de los proveedores más comunes. Cada consulta queda en la auditoría, y la del registro público tiene un límite de 8 por IP cada 10 minutos. Un DNI ya consultado en la sesión no vuelve a gastar consultas del plan.

---

## 4. Publicar en Vercel

**Antes:** completen el paso 2 y ejecuten `python seed.py` con el `.env` apuntando a Supabase.

### Opción A – con GitHub (recomendada)
1. Creen un repositorio **privado** en GitHub y suban esta carpeta. El `.gitignore` ya excluye `.env`, `.venv` e `instance/`.
2. En **https://vercel.com** → *Add New → Project* → importen el repositorio. Vercel detecta Flask por `app.py`.
3. En **Environment Variables** agreguen las mismas variables del `.env`: `SECRET_KEY`, `DATABASE_URL`, `SUPABASE_URL`, `SUPABASE_PUBLISHABLE_KEY`, `DNI_API_PROVEEDOR` y `DNI_API_TOKEN`.
4. Pulsen **Deploy**. Al terminar, abran `https://su-proyecto.vercel.app/salud`: debe decir `"base_de_datos": "ok"` y `"tiempo_real": true`.

### Opción B – con la consola (Vercel CLI)
```
npm i -g vercel
vercel login
vercel            (primera vez: crea el proyecto)
vercel env add DATABASE_URL     (repita con cada variable)
vercel --prod
```

**Notas de Vercel:** los archivos de `public/` se sirven desde la CDN. Los PDF se guardan en Supabase, porque Vercel no conserva archivos entre peticiones. El PDF firmado puede pesar hasta 4 MB. El plan gratuito (Hobby) es para uso no comercial; en una implementación real el hospital usaría un plan institucional o sus propios servidores.

---

## 5. Primer ingreso y cuentas del personal

1. Entren con `admin` y la **clave temporal** que mostró `seed.py`. El sistema les pide crear una clave propia.
2. Den de alta al personal con su **DNI real** (los nombres se completan con RENIEC):
   - la DITI, en **Usuarios → Nuevo usuario** (con clave temporal), o
   - cada persona, en **Solicite su cuenta** del login; la DITI la aprueba en **Usuarios**.
3. Para los médicos, registren su DNI. Solo si activan `VALIDAR_DNI_MEDICO=1` debe ser **el mismo del DNIe** con el que firmarán.

Para la presentación, cada integrante puede tener su cuenta con su propio DNI (uno de Admisión, uno de Farmacia y los médicos).

---

## 6. Guion de la presentación (≈ 12 minutos)

1. **Login y registro:** muestren el ingreso. En **Solicitar cuenta**, elijan *Médico de Cardiología*, escriban su DNI (sus nombres se completan con RENIEC) y envíen. Como `admin`, la solicitud aparece **al instante** en la campana; apruébenla en **Usuarios**.
2. **Notificación en tiempo real:** abran **dos navegadores** (o uno normal y otro en incógnito). En uno, la cuenta del médico con su agenda; en el otro, la de Admisión.
3. **Cita médica** (Admisión): **Programar cita** → escriban el DNI del paciente (con su autorización). Se completan nombre y, si el proveedor los da, fecha de nacimiento y sexo; marquen SIS, elijan *Medicina Interna*, el médico y un horario (los ocupados aparecen tachados). Al pulsar **Programar cita**, en la pantalla del médico se mueve la campana, sube el contador y aparece el aviso **"Nueva cita asignada"**.
4. **Especialidad** (médico): pulsen **Revisar** en el aviso; la cita aparece resaltada. Pulsen **Atender**.
5. **Diagnóstico:** motivo, examen, CIE-10, receta y, si quieren, una interconsulta a Cardiología. Admisión recibe el aviso. Pulsen **Guardar y generar PDF**.
6. **Firma:** **Descargar PDF para firmar** → Firmador de **Firma Perú** con el DNIe → PIN → suban el PDF firmado. Se muestran las comprobaciones y el documento queda **bloqueado**. Repitan con la receta: farmacia recibe el aviso "Receta firmada lista para dispensar".
7. **Farmacia**: abran la receta. Sin firma, el botón está bloqueado; con firma, se vuelve a verificar y se dispensa.
8. **DITI** (`admin`): **Reporte y estadísticas** (se llenan con lo atendido) (indicadores, gráficos, filtros, CSV), **Integraciones** (prueba de la API de DNI), **Auditoría** (intentos rechazados, bloqueos, consultas de DNI) y **Respaldo** (ZIP con huellas SHA-256).

### Pruebas de seguridad para mostrar

| Qué hacen | Resultado |
|---|---|
| Suben el PDF sin firmar | ❌ Rechazado: no tiene firma |
| Suben un PDF firmado y luego modificado | ❌ Rechazado: falla la integridad |
| Suben la receta firmada en lugar de la atención | ❌ Rechazado: no es el mismo documento |
| Escriben mal la clave 5 veces | 🔒 Cuenta bloqueada 15 minutos; la DITI puede desbloquearla |
| Dejan la sesión 15 minutos sin uso | 🔒 Se cierra la sesión |

Para crear un PDF "alterado": `python herramientas/simular_firma.py alterar "C:\ruta\PDF_firmado.pdf"` (el PDF que devolvió Firma Perú)

---

## 7. Firma con DNIe (Firma Perú)

**Para firmar de verdad** (PC del médico, Windows 10 u 11):
- un lector USB de tarjeta inteligente y los drivers del DNIe de RENIEC;
- el **Firmador de documentos de Firma Perú**, la Plataforma Nacional de Firma Digital de la PCM: se descarga gratis en https://apps.firmaperu.gob.pe/web/firmador.xhtml (instalador `FirmaPeru.exe`; necesita .NET Framework 4.8, que ya viene en Windows 10 y 11) y deja un acceso directo en el escritorio;
- el DNIe con su PIN de firma.

Prueben antes Firma Perú solo: firmen cualquier PDF y revísenlo en el **Validador de Firma Perú** (https://apps.firmaperu.gob.pe/web/validador.xhtml) o en Adobe Reader.

**Cómo firma el médico:** pulsa *Descargar PDF para firmar* → abre el Firmador de Firma Perú → selecciona el PDF, el motivo y la firma visible (horizontal o vertical) → *Firmar* → escribe el PIN del DNIe → sube el PDF firmado en la misma atención.

El navegador no puede usar el lector por seguridad. Por eso la web **prepara** el PDF y guarda su huella SHA-256; el médico lo firma con Firma Perú (la clave privada nunca sale del chip del DNIe). Al subirlo, la web verifica con **pyHanko** que:
- tenga firma;
- no se haya modificado;
- la firma sea válida;
- sea el mismo documento;
- el certificado estuviera vigente al firmar (informativa).

El nombre y el DNI de quien firmó se guardan y se muestran como datos del firmante. Dos comprobaciones están **desactivadas por defecto** y no aparecen en la pantalla; se pueden activar en `.env` o en Vercel:

| Variable | Qué hace con `=1` |
|---|---|
| `VALIDAR_DNI_MEDICO` | Muestra y exige que el DNI del certificado sea el del médico de la atención |
| `EXIGIR_CADENA_RENIEC` | Muestra y exige que el certificado se encadene a RENIEC (requiere los certificados en `certs_confianza/`) |

**Sin lector (solo para practicar):** `python herramientas/simular_firma.py firmar ATE-000001.pdf --dni <DNI del médico>` genera un PDF firmado con un certificado de prueba (sin validez legal).

**Siguiente paso en el hospital:** Firma Perú también ofrece un componente **Firmador** que se integra a las aplicaciones web de las entidades públicas. Con él, el médico firmaría sin descargar ni subir el PDF; para usarlo, la DITI solicita las credenciales a la Secretaría de Gobierno y Transformación Digital (PCM).

---

## 8. Controles de seguridad aplicados (relación con el Entregable 1)

| Control ISO/IEC 27002 | Cómo lo aplica el sistema |
|---|---|
| 5.15 Control de acceso | Cada rol ve solo sus procesos; las rutas se protegen por rol |
| 5.16 / 5.18 Identidades y derechos de acceso | Solicitud de cuenta con aprobación de la DITI; altas, bajas (desactivar) y restablecimiento con registro |
| 5.17 Información de autenticación | Claves con hash; mínimo 10 caracteres con letras y números; clave temporal con cambio obligatorio |
| **8.5 Autenticación segura** | Bloqueo tras 5 intentos (15 min), mensaje único "usuario o clave incorrectos", cierre por 15 min de inactividad, último ingreso visible, aviso de uso autorizado (política POL-SI-03) |
| 8.3 Restricción del acceso a la información | RLS activado en Supabase; protección CSRF en todos los formularios |
| 8.13 Copias de seguridad | Respaldo descargable con manifiesto SHA-256 (política POL-SI-02) |
| 8.15 Registro | Auditoría de accesos, consultas de DNI, firmas, dispensaciones y cambios de usuarios |
| 8.24 Uso de criptografía | Firma digital con DNIe, huellas SHA-256 y HTTPS en Vercel |
| 5.33 Protección de registros | El documento firmado queda bloqueado |

---

## 9. Estructura del proyecto

```
app.py                  punto de entrada (local y Vercel)
hrl/                    aplicación
  config.py             configuración (.env / variables de Vercel)
  models.py             tablas (Supabase/PostgreSQL o SQLite)
  reniec.py             consulta de DNI (APIsPERU por defecto; json.pe, ApiPeruDev, Decolecta, Factiliza u otro)
  notificaciones.py     notificaciones y aviso por Supabase Realtime
  firma.py              validación del PDF firmado (pyHanko)
  pdfs.py               PDF de atención y receta (ReportLab)
  seguridad.py          roles, auditoría, CSRF, política de claves
  rutas/                auth, admisión, médico, farmacia, DITI, API
  templates/            pantallas (HTML)
public/static/          estilos, imágenes, JavaScript y librerías (Bootstrap, Chart.js, Supabase)
seed.py                 crea las tablas, los catálogos y la cuenta admin
configurar_api_dni.py   asistente para poner el token de la API de DNI
supabase/schema.sql     esquema SQL con RLS (opcional)
vercel.json             configuración de Vercel
.env.example            variables de configuración
tests/                  pruebas automáticas:  pip install -r requirements-dev.txt  y  python -m pytest -v
herramientas/           firma de prueba y alteración de PDF (solo para practicar)
docs/modelo_datos.png   diagrama del modelo de datos
```

---

## 10. Problemas frecuentes

| Problema | Solución |
|---|---|
| «No se pudo acceder a la base de datos» | Revisen `DATABASE_URL` (que use el *Transaction pooler*, puerto 6543, y su contraseña). Ejecuten `python seed.py` para crear las tablas. |
| La contraseña de Supabase tiene `@`, `#` o `/` | Cámbienla en *Project Settings → Database* por una sin esos signos, o codifíquenla (`@` = `%40`). |
| La campana dice "Actualización cada 15 s" | Falta `SUPABASE_URL` o `SUPABASE_PUBLISHABLE_KEY`, o en *Realtime → Settings* está desactivado el acceso público a los canales. |
| «… rechazó el token» o ningún DNI da resultados | Revisen `DNI_API_TOKEN` y `DNI_API_PROVEEDOR=apisperu` (no `apiperu`, que es otro servicio), y el saldo de consultas de su plan en apisperu.com. Pruébenlo en *Integraciones*. |
| En Vercel: «Falta configurar la base de datos» | Agreguen `DATABASE_URL` en *Environment Variables* y vuelvan a desplegar (*Redeploy*). |
| «El DNI del certificado no coincide» (solo con `VALIDAR_DNI_MEDICO=1`) | En `admin → Usuarios`, pongan en el médico el DNI de quien firmó, o vuelvan a `VALIDAR_DNI_MEDICO=0`. |
| «No corresponde al documento» con un PDF correcto | Verifiquen que subieron el PDF de esa misma atención. Si Firma Perú reescribe el archivo, configuren `EXIGIR_MISMO_DOCUMENTO=0`. |
| Firma Perú no detecta el DNIe | Reinstalen los drivers del DNIe de RENIEC, reconecten el lector y vuelvan a abrir el Firmador. |
| Firma Perú no se instala | Apliquen las actualizaciones de Windows Update (necesita .NET Framework 4.8). |
| Cuenta bloqueada | Esperen 15 minutos o entren como `admin` → Usuarios → *Desbloquear*. |
| «La consulta de DNI no está configurada» | Falta `DNI_API_TOKEN`: ejecuten `python configurar_api_dni.py` (o agréguenlo en Vercel) y reinicien. |
| Perdieron la clave de `admin` | `python seed.py --clave-admin` genera otra clave temporal. |
