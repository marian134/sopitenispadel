"""Hora argentina para Torneos.

El servidor (Render) corre en UTC. Los horarios de los partidos y los cierres de
inscripción se cargan en hora argentina, así que "ahora" y "hoy" tienen que serlo
también: si no, "en juego" y el cierre quedan corridos 3 horas.
Argentina es UTC-3 todo el año.
"""
from datetime import datetime, timedelta


def ahora():
    return datetime.utcnow() - timedelta(hours=3)


def hoy():
    return ahora().date()
