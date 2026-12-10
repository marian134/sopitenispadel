"""Panel del organizador para el round robin popcorn: sortear rondas y cargar games."""
from flask import abort, redirect, request, url_for

from models import db
from . import popcorn
from .bp import bp
from .models import Categoria, TIPO_POPCORN, EST_CANCELADA, EST_FINALIZADA
from .panel import _mi_competencia
from .util import organizador_requerido


def _mi_categoria(comp_id, cat_id):
    comp = _mi_competencia(comp_id)
    cat = db.session.get(Categoria, cat_id)
    if comp.tipo != TIPO_POPCORN or not cat or cat.competencia_id != comp.id:
        abort(404)
    return comp, cat


def _volver(comp, cat, error=None):
    args = {"comp_id": comp.id}
    if error:
        args["error"], args["error_cat"] = error, cat.id
    return redirect(url_for("torneos.competencia_panel", **args) + f"#popcorn-{cat.id}")


@bp.route("/panel/<int:comp_id>/popcorn/<int:cat_id>/sortear", methods=["POST"])
@organizador_requerido
def popcorn_sortear(comp_id, cat_id):
    comp, cat = _mi_categoria(comp_id, cat_id)
    if comp.estado in (EST_FINALIZADA, EST_CANCELADA):
        return _volver(comp, cat)
    canchas = request.form.get("canchas", type=int) or popcorn.canchas(comp)
    if not 1 <= canchas <= popcorn.MAX_CANCHAS:
        return _volver(comp, cat, f"Las canchas van de 1 a {popcorn.MAX_CANCHAS}.")
    reglas = comp.reglas
    reglas["canchas"] = canchas          # se recuerda para la ronda siguiente
    comp.reglas = reglas
    try:
        popcorn.sortear(cat, canchas, mezclar=request.form.get("mezclar") == "1")
    except ValueError as e:
        db.session.rollback()
        return _volver(comp, cat, str(e))
    db.session.commit()
    return _volver(comp, cat)


@bp.route("/panel/<int:comp_id>/popcorn/<int:cat_id>/resultado", methods=["POST"])
@organizador_requerido
def popcorn_resultado(comp_id, cat_id):
    comp, cat = _mi_categoria(comp_id, cat_id)
    try:
        popcorn.cargar(cat, request.form.get("ronda", type=int) or 0, request.form.get("cancha", type=int) or 0,
                       request.form.get("res"))
    except ValueError as e:
        db.session.rollback()
        return _volver(comp, cat, str(e))
    db.session.commit()
    return _volver(comp, cat)
