"""Torneos de ejemplo para mostrarle a un club: /torneos/ejemplo/padel y /torneos/ejemplo/tenis.

Usan las pantallas reales con jugadores inventados. Se crean solos la primera vez que
alguien abre el link y los horarios se corren solos, así siempre hay partidos "hoy".
No aparecen en la cartelera, en Google ni en los números del admin.
"""
import random
import secrets
from datetime import datetime, time, timedelta

from flask import abort
from sqlalchemy.exc import IntegrityError
from werkzeug.security import generate_password_hash

from models import db
from . import cuadro as cdr, escalera as esc, zonas as zns
from .bp import bp
from .hora import ahora as hora_argentina
from .models import (Categoria, Competencia, Inscripcion, Jugador, Organizador, Partido, Resultado,
                     EST_EN_CURSO, PAGO_CONFIRMADO, PAR_AGENDADO)
from .reglas import por_defecto

# El dominio .invalid no existe: nunca puede llegarle un mail a nadie
EMAIL = "ejemplo@sopi.invalid"
SLUGS = {"padel": "ejemplo-padel", "tenis": "ejemplo-tenis"}
TURNO = 75

# (nombre, apellido) inventados. De a dos forman una pareja.
DAMAS = [("Carla", "Acosta"), ("Julieta", "Benítez"), ("Romina", "Cabral"), ("Sol", "Domínguez"),
         ("Lucía", "Escobar"), ("Marina", "Ferreyra"), ("Paula", "Galarza"), ("Noelia", "Herrera"),
         ("Agustina", "Ibáñez"), ("Belén", "Juárez"), ("Camila", "Ledesma"), ("Daniela", "Maidana"),
         ("Eugenia", "Navarro"), ("Florencia", "Ojeda"), ("Gisela", "Paredes"), ("Helena", "Quiroga"),
         ("Ivana", "Ríos"), ("Jimena", "Sosa"), ("Karina", "Toledo"), ("Lorena", "Urquiza"),
         ("Micaela", "Vera"), ("Natalia", "Weber"), ("Patricia", "Yedro"), ("Rocío", "Zárate")]
MIXTO = [("Ana", "Aguirre"), ("Bruno", "Bravo"), ("Cecilia", "Correa"), ("Diego", "Duarte"),
         ("Elisa", "Espíndola"), ("Fabián", "Franco"), ("Gabriela", "Giménez"), ("Hernán", "Haedo"),
         ("Inés", "Insaurralde"), ("Javier", "Jara"), ("Laura", "Leiva"), ("Martín", "Miño")]
ALUMNOS = [("Tomás", "Alegre"), ("Valentina", "Barrios"), ("Joaquín", "Cáceres"), ("Milagros", "Delgado"),
           ("Santiago", "Encina"), ("Emilia", "Fleitas"), ("Nicolás", "Gauna"), ("Abril", "Luna")]


def es_ejemplo(comp):
    return bool(comp and comp.reglas.get("ejemplo"))


def ids_ejemplo():
    """(id del organizador de ejemplo, [ids de sus torneos]) o (None, [])."""
    org = Organizador.query.filter_by(email=EMAIL).first()
    return (org.id, [c.id for c in org.competencias]) if org else (None, [])


# ---------------------------------------------------------
# CREAR
# ---------------------------------------------------------
def _organizador():
    org = Organizador.query.filter_by(email=EMAIL).first()
    if not org:
        org = Organizador(nombre="Club de ejemplo", slug="club-de-ejemplo", email=EMAIL, aprobado=True,
                          clave_hash=generate_password_hash(secrets.token_urlsafe(32)))   # nadie la sabe
        db.session.add(org)
        db.session.flush()
    return org


def _competencia(cual, nombre, deporte, descripcion, precio, **reglas):
    comp = Competencia(organizador_id=_organizador().id, tipo="cuadro", nombre=nombre, slug=SLUGS[cual],
                       deporte=deporte, sede="Club de ejemplo", localidad="", descripcion=descripcion,
                       precio=precio, estado=EST_EN_CURSO, en_cartelera=False)
    comp.reglas = {**por_defecto("cuadro", deporte), **reglas, "ejemplo": True}
    db.session.add(comp)
    db.session.flush()
    return comp


def _anotar(comp, nombre, personas, orden, prefijo, dobles):
    cat = Categoria(competencia_id=comp.id, nombre=nombre, modalidad="dobles" if dobles else "singles", orden=orden)
    db.session.add(cat)
    db.session.flush()
    jugadores = []
    for k, (nom, ape) in enumerate(personas, 1):
        # el DNI lleva letras: no puede coincidir con el de un jugador real
        jugadores.append(Jugador(dni=f"{prefijo}{k:03d}", nombre=nom, apellido=ape, celular="0"))
    db.session.add_all(jugadores)
    db.session.flush()
    grupos = list(zip(jugadores[::2], jugadores[1::2])) if dobles else [(j, None) for j in jugadores]
    for a, b in grupos:
        db.session.add(Inscripcion(categoria_id=cat.id, jugador1_id=a.id, jugador2_id=b.id if b else None,
                                   estado_pago=PAGO_CONFIRMADO))
    db.session.flush()
    db.session.refresh(cat)
    return cat


def _jugar(p, rng, tenis=False):
    """Carga un resultado: suele ganar quien se anotó antes, así las tablas quedan claras."""
    gana_a = (p.lado_a_id < p.lado_b_id) if rng.random() < 0.8 else (p.lado_a_id > p.lado_b_id)
    sets = [rng.choice(["6-3", "6-4", "6-2", "7-5", "7-6"]), rng.choice(["6-4", "6-1", "7-5", "6-3"])]
    if rng.random() < 0.3:
        sets = [sets[0], esc.invertir(sets[1]), "6-4" if tenis else "10-7"]
    texto = " ".join(sets)
    texto = texto if gana_a else esc.invertir(texto)
    db.session.add(Resultado(partido_id=p.id, cargado_por="organizador", sets=texto, confirmado=True))
    db.session.flush()
    db.session.refresh(p)
    esc.aplicar_resultado(p, texto)
    db.session.flush()


def _ronda(cat, ronda):
    return [p for p in cdr.partidos(cat) if p.ronda == str(ronda)]


def _crear_padel():
    rng = random.Random(28)
    comp = _competencia("padel", "Americano de verano: damas y mixto", "Pádel",
                        "Zonas de 3 parejas: pasan las dos primeras. Después, cuadro hasta la final.\n"
                        "Todas juegan al menos dos partidos.",
                        25000, canchas=3, grilla={"turno": TURNO, "desde": "08:45", "hasta": "00:00", "descanso": 0})
    damas = _anotar(comp, "Damas 7ma", DAMAS, 0, "EJD", True)
    mixto = _anotar(comp, "Mixto", MIXTO, 1, "EJM", True)
    for cat in (damas, mixto):
        zns.armar(cat, rng)
        db.session.flush()
        for p in zns.partidos(cat):
            _jugar(p, rng)
        zns.pasar_al_cuadro(cat, rng)
        db.session.flush()
    for p in _ronda(damas, 1):      # cuartos, jugados ayer
        _jugar(p, rng)
    _jugar(_ronda(damas, 2)[0], rng)   # una semifinal ya terminó; la otra se está jugando
    _jugar(_ronda(mixto, 1)[0], rng)
    return comp


def _crear_tenis():
    rng = random.Random(12)
    comp = _competencia("tenis", "Torneo interno de la escuela", "Tenis",
                        "Dos zonas de 4: todos contra todos, un partido por semana.\n"
                        "Los dos primeros de cada zona juegan las semifinales.",
                        15000, canchas=2, zonas={"activo": True, "tamano": 4, "clasifican": 2},
                        grilla={"turno": 90, "desde": "17:00", "hasta": "23:00", "descanso": 0})
    cat = _anotar(comp, "Alumnos intermedios", ALUMNOS, 0, "EJT", False)
    zns.armar(cat, rng)
    db.session.flush()
    for p in zns.partidos(cat):
        if p.semana < 3:
            _jugar(p, rng, tenis=True)
    return comp


# ---------------------------------------------------------
# HORARIOS QUE SE CORREN SOLOS
# ---------------------------------------------------------
def _poner(p, cuando, cancha):
    if p.fecha_hora != cuando or p.cancha != str(cancha):
        p.fecha_hora, p.cancha = cuando, str(cancha)


def _horarios_padel(comp, ahora):
    """Zonas y cuartos ayer; hoy una semi terminada, la otra en juego y la final más tarde."""
    damas, mixto = sorted(comp.categorias, key=lambda c: c.orden)
    hoy, ayer = ahora.date(), ahora.date() - timedelta(days=1)
    paso = timedelta(minutes=TURNO)
    comp.fecha_inicio, comp.fecha_fin = ayer, hoy
    inicio = datetime.combine(ayer, time(10, 0))
    zona = sorted(zns.partidos(damas) + zns.partidos(mixto), key=lambda p: (p.semana, p.categoria_id, p.posicion))
    for k, p in enumerate(zona):
        _poner(p, inicio + paso * (k // 3), k % 3 + 1)
    for k, p in enumerate(_ronda(damas, 1)):
        _poner(p, inicio + paso * (7 + k // 3), k % 3 + 1)
    # turnos de hoy alineados con la grilla (8:45, 10:00, 11:15...), sin pasarse de la medianoche
    primero = datetime.combine(hoy, time(8, 45))
    turno = int((ahora - primero) // paso)
    turno = min(max(turno, 1), 10)
    for cat, ronda, cancha in ((damas, 2, 1), (mixto, 1, 2)):
        for p in _ronda(cat, ronda):
            _poner(p, primero + paso * (turno - (1 if p.posicion == 0 else 0)), cancha)
    _poner(_ronda(mixto, 2)[0], primero + paso * (turno + 1), 2)
    _poner(_ronda(damas, 3)[0], primero + paso * (turno + 1), 1)


def _horarios_tenis(comp, ahora):
    """Dos fechas jugadas (hace 13 y 6 días) y la tercera repartida en esta semana."""
    cat = comp.categorias[0]
    hoy = ahora.date()
    comp.fecha_inicio, comp.fecha_fin = hoy - timedelta(days=13), hoy + timedelta(days=14)
    por_fecha = {}
    for p in zns.partidos(cat):
        por_fecha.setdefault(p.semana, []).append(p)
    for semana, dias in ((1, 13), (2, 6)):
        for k, p in enumerate(por_fecha[semana]):
            _poner(p, datetime.combine(hoy - timedelta(days=dias), time(17, 0)) + timedelta(minutes=90 * (k // 2)), k % 2 + 1)
    for k, p in enumerate(por_fecha[3]):
        _poner(p, datetime.combine(hoy + timedelta(days=1 + k // 2), time(18, 30)), k % 2 + 1)


CREAR = {"padel": _crear_padel, "tenis": _crear_tenis}
HORARIOS = {"padel": _horarios_padel, "tenis": _horarios_tenis}


def al_dia(cual, ahora=None):
    """El torneo de ejemplo, creado si hace falta y con los horarios corridos a hoy."""
    ahora = ahora or hora_argentina()
    comp = Competencia.query.filter_by(slug=SLUGS[cual]).first()
    if not comp:
        try:
            comp = CREAR[cual]()
            HORARIOS[cual](comp, ahora)
            db.session.commit()
            return comp
        except IntegrityError:     # dos personas lo abrieron a la vez: queda el del otro
            db.session.rollback()
            comp = Competencia.query.filter_by(slug=SLUGS[cual]).first()
            if not comp:
                raise
    HORARIOS[cual](comp, ahora)
    db.session.commit()            # si no cambió nada, no escribe
    return comp


@bp.route("/ejemplo/<cual>")
def ejemplo(cual):
    if cual not in SLUGS:
        abort(404)
    from .publico import torneo
    return torneo(al_dia(cual).slug)
