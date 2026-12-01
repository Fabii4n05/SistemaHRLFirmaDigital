"""Notificaciones en tiempo real.

1. Se guarda la notificación en la tabla `notificaciones` (Supabase).
2. Se envía un aviso por Supabase Realtime (Broadcast) al canal privado del usuario.
3. El navegador del usuario, que está escuchando ese canal, actualiza al instante la campana.

El aviso no lleva datos del paciente: solo dice "tiene una notificación nueva". El detalle lo pide el
navegador al servidor con la sesión del usuario. El nombre del canal se deriva de la SECRET_KEY, así que
nadie puede adivinar el canal de otro usuario.

Si Supabase Realtime no está configurado, el navegador consulta cada 15 segundos (respaldo).
"""
import hashlib
import hmac
import json
import logging
import urllib.request

from flask import current_app, g

from .models import Notificacion, Usuario, db

log = logging.getLogger(__name__)

ICONOS = {
    "CITA_ASIGNADA": "bi-calendar2-plus",
    "REGISTRO_PENDIENTE": "bi-person-plus",
    "INTERCONSULTA": "bi-arrow-left-right",
    "RECETA_FIRMADA": "bi-capsule",
    "CITA_CANCELADA": "bi-calendar2-x",
}


def canal_de(usuario_id):
    clave = current_app.config["SECRET_KEY"].encode()
    return "hrl-" + hmac.new(clave, f"notificaciones:{usuario_id}".encode(), hashlib.sha256).hexdigest()[:32]


def realtime_configurado():
    cfg = current_app.config
    return bool(cfg.get("SUPABASE_URL") and cfg.get("SUPABASE_PUBLISHABLE_KEY"))


def notificar(usuarios, tipo, titulo, mensaje="", url=None, cita=None):
    """Crea la notificación para uno o varios usuarios. El aviso en tiempo real se envía al final de la petición."""
    if isinstance(usuarios, Usuario):
        usuarios = [usuarios]
    for u in usuarios:
        db.session.add(Notificacion(usuario_id=u.id, tipo=tipo, titulo=titulo[:120], mensaje=(mensaje or "")[:300],
                                    url=url, cita_id=cita.id if cita else None))
        g.setdefault("notificar_a", set()).add(u.id)


def notificar_rol(rol, tipo, titulo, mensaje="", url=None):
    usuarios = Usuario.query.filter_by(rol=rol, estado="ACTIVO").all()
    notificar(usuarios, tipo, titulo, mensaje, url)


def enviar_avisos_pendientes():
    """Se llama al final de cada petición: avisa por Supabase Realtime a los usuarios con notificaciones nuevas."""
    destinatarios = g.pop("notificar_a", None)
    if not destinatarios or not realtime_configurado():
        return
    cfg = current_app.config
    clave = cfg.get("SUPABASE_SECRET_KEY") or cfg["SUPABASE_PUBLISHABLE_KEY"]
    mensajes = [{"topic": canal_de(uid), "event": "nueva", "payload": {"t": "notificacion"}, "private": False}
                for uid in destinatarios]
    url = f"{cfg['SUPABASE_URL']}/realtime/v1/api/broadcast"
    cuerpo = json.dumps({"messages": mensajes}).encode()

    def enviar():
        try:
            peticion = urllib.request.Request(url, data=cuerpo, method="POST",
                                              headers={"apikey": clave, "Content-Type": "application/json"})
            with urllib.request.urlopen(peticion, timeout=4) as r:
                r.read()
        except Exception as e:  # la notificación ya está guardada; el navegador la verá en la próxima consulta
            log.warning("No se pudo enviar el aviso por Supabase Realtime: %s", e)

    if current_app.config.get("TESTING"):
        g.ultimo_broadcast = {"url": url, "mensajes": mensajes}
        return
    # Se envía antes de responder: en Vercel la función se detiene al terminar la respuesta.
    enviar()


def resumen(usuario, limite=12):
    q = Notificacion.query.filter_by(usuario_id=usuario.id)
    pendientes = q.filter_by(leida=False).count()
    items = q.order_by(Notificacion.id.desc()).limit(limite).all()
    return pendientes, items


def a_dict(n):
    return {"id": n.id, "tipo": n.tipo, "titulo": n.titulo, "mensaje": n.mensaje, "url": n.url, "leida": n.leida,
            "fecha": n.creado_en.isoformat() if n.creado_en else None, "icono": ICONOS.get(n.tipo, "bi-bell")}
