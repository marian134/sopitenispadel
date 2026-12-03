"""Grilla de canchas y horarios: turnos fijos por día, una columna por cancha.

La configuración vive en comp.reglas["grilla"] y la cantidad de canchas en
comp.reglas["canchas"] (la misma que usa el formulario de horario de cada
partido). Un partido "está en la grilla" cuando su fecha_hora cae en un turno
del día y su cancha es un número de cancha válido."""
from datetime import date, datetime, time, timedelta

from . import cuadro as cdr
from .models import Partido, PAR_AGENDADO, PAR_ANULADO, PAR_EN_DISPUTA

POR_DEFECTO = {
    "turno": 90,          # minutos que dura cada turno
    "desde": "18:00",     # primer turno de cada día
    "hasta": "00:00",     # hora en que se termina el último turno ("00:00" = medianoche)
    "descanso": 30,       # minutos mínimos entre dos partidos de la misma pareja
    "nombres": [],        # nombre opcional de cada cancha (ej. "Central", "Techada")
}
CANCHAS_POR_DEFECTO = 2
MAX_DIAS = 21


def config(comp):
    cfg = dict(POR_DEFECTO)
    cfg.update({k: v for k, v in (comp.reglas.get("grilla") or {}).items() if k in POR_DEFECTO})
    try:
        cfg["turno"] = min(240, max(30, int(cfg["turno"])))
        cfg["descanso"] = min(240, max(0, int(cfg["descanso"])))
    except (TypeError, ValueError):
        cfg["turno"], cfg["descanso"] = POR_DEFECTO["turno"], POR_DEFECTO["descanso"]
    for k in ("desde", "hasta"):
        if not _hora(cfg[k]):
            cfg[k] = POR_DEFECTO[k]
    return cfg


def _hora(texto):
    try:
        return datetime.strptime((texto or "")[:5], "%H:%M").time()
    except ValueError:
        return None


def canchas(comp):
    """[{"numero": "1", "nombre": "Cancha 1", "detalle": "Central"}, ...]"""
    n = comp.reglas.get("canchas") or CANCHAS_POR_DEFECTO
    nombres = config(comp)["nombres"]
    return [{"numero": str(k), "nombre": f"Cancha {k}",
             "detalle": (nombres[k - 1] if k - 1 < len(nombres) else "") or ""}
            for k in range(1, n + 1)]


def dias(comp):
    """Días del torneo (o los días que ya tienen partidos, si no hay fechas)."""
    if comp.fecha_inicio and comp.fecha_fin and comp.fecha_fin >= comp.fecha_inicio:
        total = min((comp.fecha_fin - comp.fecha_inicio).days + 1, MAX_DIAS)
        lista = [comp.fecha_inicio + timedelta(days=k) for k in range(total)]
    else:
        lista = []
    con_partidos = {p.fecha_hora.date() for p in _partidos(comp) if p.fecha_hora}
    return sorted(set(lista) | con_partidos)


def turnos(comp, dia):
    """Inicio de cada turno del día (datetime)."""
    cfg = config(comp)
    inicio = datetime.combine(dia, _hora(cfg["desde"]))
    fin = datetime.combine(dia, _hora(cfg["hasta"]))
    if fin <= inicio:   # termina pasada la medianoche
        fin += timedelta(days=1)
    paso = timedelta(minutes=cfg["turno"])
    lista, t = [], inicio
    while t + paso <= fin:
        lista.append(t)
        t += paso
    return lista


def _partidos(comp):
    return [p for p in Partido.query.filter_by(competencia_id=comp.id).all()
            if p.estado != PAR_ANULADO and (p.lado_a_id or p.lado_b_id)]


def _indice_cancha(comp, p):
    valor = (p.cancha or "").strip()
    if valor.lower().startswith("cancha"):
        valor = valor[6:].strip()
    return valor if valor.isdigit() and 1 <= int(valor) <= len(canchas(comp)) else None


def sin_horario(comp):
    """Partidos con los dos rivales definidos que todavía no tienen horario."""
    from .panel_cuadro import _orden_partido
    ps = [p for p in _partidos(comp) if p.estado == PAR_AGENDADO and not p.fecha_hora
          and p.lado_a_id and p.lado_b_id]
    return sorted(ps, key=_orden_partido)


def se_puede_mover(p):
    """Solo los partidos sin resultado se pueden mover o sacar de la grilla."""
    return p.estado == PAR_AGENDADO and not p.resultados


def armar(comp, dia):
    """La grilla de un día: filas por turno con una celda por cancha, más los
    partidos de ese día que no entran en ningún turno o cancha."""
    cfg = config(comp)
    paso = timedelta(minutes=cfg["turno"])
    cs = canchas(comp)
    lista_turnos = turnos(comp, dia)
    del_dia = [p for p in _partidos(comp) if p.fecha_hora and p.fecha_hora.date() == dia]
    celdas, fuera = {}, []
    for p in sorted(del_dia, key=lambda p: (p.fecha_hora, p.id)):
        num = _indice_cancha(comp, p)
        turno = next((t for t in lista_turnos if t <= p.fecha_hora < t + paso), None)
        if num and turno and (turno, num) not in celdas:
            celdas[(turno, num)] = p
        else:
            fuera.append(p)
    filas = [{"hora": t, "celdas": [{"cancha": c, "partido": celdas.get((t, c["numero"]))} for c in cs]}
             for t in lista_turnos]
    return {"filas": filas, "fuera": fuera, "canchas": cs, "total": len(del_dia)}


def conflictos(comp):
    """{partido_id: [avisos]}: misma pareja superpuesta o sin el descanso
    mínimo, dos partidos en la misma cancha y turno, o una ronda antes que la anterior."""
    cfg = config(comp)
    dura = timedelta(minutes=cfg["turno"])
    descanso = timedelta(minutes=cfg["descanso"])
    ps = [p for p in _partidos(comp) if p.fecha_hora and p.estado not in cdr.TERMINADOS]
    avisos = {}

    def agregar(p, texto):
        if texto not in avisos.setdefault(p.id, []):
            avisos[p.id].append(texto)

    for i, p in enumerate(ps):
        for q in ps[i + 1:]:
            primero, segundo = sorted((p, q), key=lambda x: x.fecha_hora)
            hueco = segundo.fecha_hora - (primero.fecha_hora + dura)
            for lado in {p.lado_a_id, p.lado_b_id} & {q.lado_a_id, q.lado_b_id} - {None}:
                nombre = _nombre(p.lado_a if p.lado_a_id == lado else p.lado_b)
                if hueco < timedelta(0):
                    texto = f"{nombre} tiene otro partido a la misma hora"
                elif hueco < descanso:
                    texto = f"{nombre} juega dos partidos sin descanso"
                else:
                    continue
                agregar(p, texto)
                agregar(q, texto)
            if (_indice_cancha(comp, p) and _indice_cancha(comp, p) == _indice_cancha(comp, q)
                    and hueco < timedelta(0)):
                agregar(p, "La cancha ya tiene otro partido en ese turno")
                agregar(q, "La cancha ya tiene otro partido en ese turno")
    for p in ps:
        limite = _desde_cuando(p, ps, dura + descanso)
        if limite and p.fecha_hora < limite:
            agregar(p, "Está antes de que terminen los partidos de donde salen las parejas")
    return avisos


def _nombre(insc):
    if not insc:
        return "Una pareja"
    return insc.jugador1.apellido + (f" / {insc.jugador2.apellido}" if insc.jugador2 else "")


def _desde_cuando(p, programados, margen):
    """Primer horario posible para p según los partidos anteriores de su categoría:
    la ronda siguiente va después de la anterior, y el cuadro después de las zonas."""
    if p.cuadro == cdr.ZONA:
        return None
    previos = []
    for x in programados:
        if x.categoria_id != p.categoria_id or x.id == p.id or not x.fecha_hora:
            continue
        if p.cuadro in (cdr.PRINCIPAL, cdr.PLATA) and x.cuadro == cdr.ZONA:
            previos.append(x)
        elif x.cuadro == p.cuadro and int(x.ronda or 0) < int(p.ronda or 0):
            previos.append(x)
        elif p.cuadro == cdr.TERCER and x.cuadro == cdr.PRINCIPAL and _es_semi(x):
            previos.append(x)
    ultimo = max((x.fecha_hora for x in previos), default=None)
    return ultimo + margen if ultimo else None


def _es_semi(x):
    from models import db
    from .models import Categoria
    return int(x.ronda or 0) == cdr.rondas_de(db.session.get(Categoria, x.categoria_id)) - 1


def ordenar(comp, dia):
    """Pone en turnos libres del día los partidos sin horario, en orden (zonas,
    después el cuadro por ronda), sin superponer parejas y respetando el descanso.
    Devuelve (puestos, quedaron)."""
    from .panel_cuadro import dias_habilitados
    cfg = config(comp)
    dura = timedelta(minutes=cfg["turno"])
    descanso = timedelta(minutes=cfg["descanso"])
    cs = [c["numero"] for c in canchas(comp)]
    lista_turnos = turnos(comp, dia)
    programados = [p for p in _partidos(comp) if p.fecha_hora]
    ocupado = {(p.fecha_hora, _indice_cancha(comp, p)) for p in programados if _indice_cancha(comp, p)}
    # turnos ocupados por partidos que no están alineados a la grilla: bloquean su cancha igual
    for p in programados:
        num = _indice_cancha(comp, p)
        for t in lista_turnos:
            if num and t < p.fecha_hora + dura and p.fecha_hora < t + dura:
                ocupado.add((t, num))
    puestos, quedaron = 0, 0
    for p in sin_horario(comp):
        habil, _ = dias_habilitados(comp, p)
        if habil and dia not in habil:
            quedaron += 1
            continue
        lados = {p.lado_a_id, p.lado_b_id}
        limite = _desde_cuando(p, programados, dura + descanso)
        lugar = None
        for t in lista_turnos:
            if limite and t < limite:
                continue
            choca = any(
                lados & {x.lado_a_id, x.lado_b_id}
                and t < x.fecha_hora + dura + descanso and x.fecha_hora < t + dura + descanso
                for x in programados)
            if choca:
                continue
            libre = next((c for c in cs if (t, c) not in ocupado), None)
            if libre:
                lugar = (t, libre)
                break
        if not lugar:
            quedaron += 1
            continue
        p.fecha_hora, p.cancha, p.recordado = lugar[0], lugar[1], False
        ocupado.add(lugar)
        programados.append(p)
        puestos += 1
    return puestos, quedaron


def leer_config(form, comp):
    """Lee el formulario de canchas y turnos. Devuelve (reglas, error)."""
    reglas = comp.reglas
    try:
        n = int(form.get("canchas") or 0)
        turno = int(form.get("turno") or 0)
        descanso = int(form.get("descanso") or 0)
    except ValueError:
        return reglas, "Revisá los números."
    if not 1 <= n <= 20:
        return reglas, "La cantidad de canchas va de 1 a 20."
    if not 30 <= turno <= 240:
        return reglas, "El turno tiene que durar entre 30 y 240 minutos."
    if not 0 <= descanso <= 240:
        return reglas, "El descanso va de 0 a 240 minutos."
    desde, hasta = _hora(form.get("desde")), _hora(form.get("hasta"))
    if not desde or not hasta:
        return reglas, "Revisá la hora del primer turno y la de cierre."
    prueba = datetime.combine(date.today(), desde)
    cierre = datetime.combine(date.today(), hasta)
    if cierre <= prueba:
        cierre += timedelta(days=1)
    if prueba + timedelta(minutes=turno) > cierre:
        return reglas, "Entre la primera hora y el cierre no entra ni un turno."
    reglas["canchas"] = n
    reglas["grilla"] = {
        "turno": turno, "descanso": descanso,
        "desde": desde.strftime("%H:%M"), "hasta": hasta.strftime("%H:%M"),
        "nombres": [(form.get(f"nombre_{k}") or "").strip()[:20] for k in range(1, n + 1)],
    }
    return reglas, None


def en_juego(p, ahora, comp):
    """Si el partido se está jugando ahora (según su turno), sin resultado todavía."""
    if not p.fecha_hora or p.estado not in (PAR_AGENDADO, PAR_EN_DISPUTA):
        return False
    return p.fecha_hora <= ahora < p.fecha_hora + timedelta(minutes=config(comp)["turno"])


def etiqueta(p):
    """"Zona 2" / "Semifinal" / "Copa de Plata · Final", sin la categoría."""
    if p.cuadro == cdr.ZONA:
        return f"Zona {p.posicion}"
    cat = _categoria(p)
    return cdr.nombre_ronda(cat, p.cuadro, p.ronda) if cat else ""


def _categoria(p):
    from models import db
    from .models import Categoria
    return db.session.get(Categoria, p.categoria_id) if p.categoria_id else None


def nombre_categoria(p):
    cat = _categoria(p)
    return cat.nombre if cat else ""


def hora_texto(t):
    return t.strftime("%H:%M") if isinstance(t, (datetime, time)) else ""
