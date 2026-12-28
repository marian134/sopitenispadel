"""Grilla de canchas: el organizador acomoda los partidos por cancha y turno,
y las parejas ven los horarios del día en una página pública."""
from datetime import date, datetime

from flask import abort, redirect, render_template, request, url_for

from models import db
from . import avisos
from .acceso import con_acceso
from . import grilla as grl
from .bp import bp, contexto
from .hora import ahora as hora_argentina, hoy as hoy_argentina
from .models import Partido, TIPO_CUADRO
from .panel import _mi_competencia
from .util import link_whatsapp, organizador_requerido

NOMBRES_DIA = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado", "Domingo"]


def _dia_elegido(comp, texto):
    dias = grl.dias(comp)
    try:
        dia = datetime.strptime(texto or "", "%Y-%m-%d").date()
    except ValueError:
        dia = None
    if dia:
        return dia, dias
    hoy = hoy_argentina()
    if hoy in dias:
        return hoy, dias
    futuros = [d for d in dias if d >= hoy]
    return (futuros or dias or [hoy])[0], dias


def _volver(comp, dia, **extra):
    return redirect(url_for("torneos.grilla_panel", comp_id=comp.id, dia=dia.isoformat(), **extra))


def _mi_partido(comp, partido_id):
    p = db.session.get(Partido, partido_id or 0)
    if not p or p.competencia_id != comp.id:
        abort(404)
    return p


def _tarjeta(p, conflictos, ahora, comp):
    return {
        "p": p, "etiqueta": grl.etiqueta(p), "categoria": grl.nombre_categoria(p),
        "a": grl._nombre(p.lado_a), "b": grl._nombre(p.lado_b),
        "avisos": conflictos.get(p.id, []), "mover": grl.se_puede_mover(p),
        "en_juego": grl.en_juego(p, ahora, comp), "terminado": p.estado in ("jugado", "wo"),
        "resultado": _resultado(p),
        "restricciones": [f"{grl._nombre(x)} no puede: {x.restricciones}" for x in (p.lado_a, p.lado_b)
                          if x and x.restricciones],
    }


def _resultado(p):
    """Games de cada lado según el resultado confirmado: ("6 6", "3 4"), o ("", "")."""
    if p.estado == "wo":
        return ("W.O." if p.ganador_id == p.lado_a_id else "", "W.O." if p.ganador_id == p.lado_b_id else "")
    confirmados = [r for r in p.resultados if r.confirmado and not r.ausente_id]
    if p.estado != "jugado" or not confirmados:
        return ("", "")
    a, b = [], []
    for s in confirmados[-1].sets.replace("/", "-").split():
        if "-" in s:
            x, _, y = s.partition("-")
            a.append(x)
            b.append(y)
    return (" ".join(a), " ".join(b))


def _datos_dia(comp, dia):
    ahora = hora_argentina()
    conflictos = grl.conflictos(comp)
    g = grl.armar(comp, dia)
    categorias = sorted({c.nombre for c in comp.categorias})
    tono = {nombre: k % 4 for k, nombre in enumerate(categorias)}
    for fila in g["filas"]:
        for celda in fila["celdas"]:
            if celda["partido"]:
                celda["t"] = _tarjeta(celda["partido"], conflictos, ahora, comp)
                celda["t"]["tono"] = tono.get(celda["t"]["categoria"], 0)
    g["fuera"] = [_tarjeta(p, conflictos, ahora, comp) for p in g["fuera"]]
    for t in g["fuera"]:
        t["tono"] = tono.get(t["categoria"], 0)
    return g, conflictos, tono, ahora


@bp.route("/panel/<int:comp_id>/grilla")
@organizador_requerido
def grilla_panel(comp_id):
    comp = _mi_competencia(comp_id)
    if comp.tipo != TIPO_CUADRO:
        abort(404)
    dia, dias = _dia_elegido(comp, request.args.get("dia"))
    g, conflictos, tono, ahora = _datos_dia(comp, dia)
    pendientes = [_tarjeta(p, conflictos, ahora, comp) for p in grl.sin_horario(comp)]
    for t in pendientes:
        t["tono"] = tono.get(t["categoria"], 0)
    por_dia = {}
    for p in Partido.query.filter(Partido.competencia_id == comp.id, Partido.fecha_hora.isnot(None)).all():
        if p.estado != "anulado":
            por_dia[p.fecha_hora.date()] = por_dia.get(p.fecha_hora.date(), 0) + 1
    url_publica = con_acceso(url_for("torneos.grilla_publica", slug=comp.slug, dia=dia.isoformat(), _external=True))
    return render_template(
        "torneos/grilla_panel.html",
        **contexto(comp=comp, dia=dia, dias=dias, g=g, pendientes=pendientes, tono=tono, por_dia=por_dia,
                   cfg=grl.config(comp), nombres_dia=NOMBRES_DIA, canchas_cargadas=bool(comp.reglas.get("canchas")),
                   con_conflictos=sum(1 for fila in g["filas"] for c in fila["celdas"] if c.get("t") and c["t"]["avisos"]),
                   url_publica=url_publica,
                   wa=link_whatsapp("", f"Horarios de {comp.nombre}, {NOMBRES_DIA[dia.weekday()].lower()} "
                                        f"{dia.strftime('%d/%m')}: {url_publica}"),
                   ok=request.args.get("ok"), error=request.args.get("error"),
                   abrir_config=request.args.get("config")),
    )


@bp.route("/panel/<int:comp_id>/grilla/asignar", methods=["POST"])
@organizador_requerido
def grilla_asignar(comp_id):
    comp = _mi_competencia(comp_id)
    f = request.form
    dia, _ = _dia_elegido(comp, f.get("dia"))
    p = _mi_partido(comp, f.get("partido_id", type=int))
    if not grl.se_puede_mover(p):
        return _volver(comp, dia, error="Ese partido ya tiene resultado: no se puede mover.")
    try:
        nuevo = datetime.strptime(f.get("hora") or "", "%Y-%m-%dT%H:%M")
    except ValueError:
        return _volver(comp, dia, error="El turno no es válido.")
    cancha = (f.get("cancha") or "").strip()
    if cancha not in {c["numero"] for c in grl.canchas(comp)}:
        return _volver(comp, dia, error="La cancha no es válida.")
    otro = next((x for x in Partido.query.filter_by(competencia_id=comp.id, fecha_hora=nuevo, cancha=cancha).all()
                 if x.id != p.id and x.estado != "anulado"), None)
    if otro:
        return _volver(comp, dia, error="Ese turno ya tiene un partido. Elegí uno libre.")
    if p.fecha_hora != nuevo:
        p.recordado = False
    p.fecha_hora, p.cancha = nuevo, cancha
    db.session.commit()
    return _volver(comp, dia)


@bp.route("/panel/<int:comp_id>/grilla/quitar", methods=["POST"])
@organizador_requerido
def grilla_quitar(comp_id):
    comp = _mi_competencia(comp_id)
    dia, _ = _dia_elegido(comp, request.form.get("dia"))
    p = _mi_partido(comp, request.form.get("partido_id", type=int))
    if not grl.se_puede_mover(p):
        return _volver(comp, dia, error="Ese partido ya tiene resultado: no se puede sacar de la grilla.")
    p.fecha_hora, p.cancha, p.recordado = None, None, False
    db.session.commit()
    return _volver(comp, dia)


@bp.route("/panel/<int:comp_id>/grilla/ordenar", methods=["POST"])
@organizador_requerido
def grilla_ordenar(comp_id):
    comp = _mi_competencia(comp_id)
    dia, _ = _dia_elegido(comp, request.form.get("dia"))
    puestos, quedaron = grl.ordenar(comp, dia)
    db.session.commit()
    if not puestos and not quedaron:
        return _volver(comp, dia, ok="No hay partidos sin horario para ordenar.")
    texto = f"Se ordenaron {puestos} partido{'s' if puestos != 1 else ''}." if puestos else "No se pudo ordenar ningún partido."
    if quedaron:
        texto += (f" {quedaron} no entra{'n' if quedaron != 1 else ''} este día"
                  " (no hay turnos libres, una pareja no llega a descansar o su ronda va otro día).")
    return _volver(comp, dia, ok=texto)


@bp.route("/panel/<int:comp_id>/grilla/config", methods=["POST"])
@organizador_requerido
def grilla_config(comp_id):
    comp = _mi_competencia(comp_id)
    dia, _ = _dia_elegido(comp, request.form.get("dia"))
    reglas, error = grl.leer_config(request.form, comp)
    if error:
        return _volver(comp, dia, error=error, config=1)
    comp.reglas = reglas
    db.session.commit()
    return _volver(comp, dia, ok="Guardamos las canchas y los turnos.")


@bp.route("/panel/<int:comp_id>/grilla/avisar", methods=["POST"])
@organizador_requerido
def grilla_avisar(comp_id):
    comp = _mi_competencia(comp_id)
    dia, _ = _dia_elegido(comp, request.form.get("dia"))
    ps = [p for p in Partido.query.filter(Partido.competencia_id == comp.id, Partido.fecha_hora.isnot(None)).all()
          if p.fecha_hora.date() == dia and p.estado == "agendado"]
    mails = sum(avisos.horario(p) or 0 for p in ps)
    if not ps:
        return _volver(comp, dia, ok="Este día no tiene partidos para avisar.")
    return _volver(comp, dia, ok=f"Avisamos el horario de {len(ps)} partido{'s' if len(ps) != 1 else ''}"
                                 f" ({mails} mail{'s' if mails != 1 else ''} enviado{'s' if mails != 1 else ''}).")


@bp.route("/<slug>/horarios")
def grilla_publica(slug):
    from .publico import _competencia_publica
    comp = _competencia_publica(slug, vista_previa=True)
    if comp.tipo != TIPO_CUADRO:
        abort(404)
    dia, dias = _dia_elegido(comp, request.args.get("dia"))
    g, _conflictos, tono, ahora = _datos_dia(comp, dia)
    # vista por turno: solo las celdas con partido, para el celular
    turnos = [{"hora": fila["hora"], "partidos": [dict(c["t"], cancha=c["cancha"]) for c in fila["celdas"] if c.get("t")]}
              for fila in g["filas"]]
    turnos = [t for t in turnos if t["partidos"]]
    return render_template(
        "torneos/grilla_publica.html",
        **contexto(comp=comp, dia=dia, dias=dias, g=g, turnos=turnos, nombres_dia=NOMBRES_DIA, tono=tono,
                   en_juego=[p for t in turnos for p in t["partidos"] if p["en_juego"]], ahora=ahora),
    )
