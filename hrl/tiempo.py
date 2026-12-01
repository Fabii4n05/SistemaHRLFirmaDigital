"""Fecha y hora del hospital (America/Lima), aunque el servidor (por ejemplo, Vercel) esté en UTC."""
import os
from datetime import datetime
from zoneinfo import ZoneInfo

_ZONA = ZoneInfo(os.environ.get("ZONA_HORARIA", "America/Lima"))


def ahora():
    """Fecha y hora local del hospital, sin zona (así se guarda en la base de datos)."""
    return datetime.now(_ZONA).replace(tzinfo=None, microsecond=0)


def hoy():
    return ahora().date()
