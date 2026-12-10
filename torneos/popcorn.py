"""Round robin "popcorn" de pickleball: compañeros que rotan.

Cada jugador se anota solo (categoría de singles) y juega en dobles: en cada
ronda el sistema sortea compañero y rivales, tratando de no repetir compañero
y de que descansen siempre los mismos. Cada partido es un game a 11.
La tabla es individual: partidos ganados y después diferencia de puntos.

Todo vive en comp.reglas["popcorn"] = {"<id categoría>": [ronda, ...]} con
ronda = {"canchas": [{"a": [id, id], "b": [id, id], "res": [11, 7] | None}],
         "descansan": [id, ...]} (ids de inscripción).
"""
import random

from models import db
from .cuadro import participantes
from .escalera import leer_games_pickleball

CANCHAS_POR_DEFECTO = 2
MAX_CANCHAS = 20
INTENTOS = 300          # sorteos que se prueban para elegir el que menos repite


def rondas(cat):
    return list((cat.competencia.reglas.get("popcorn") or {}).get(str(cat.id)) or [])


def _guardar(cat, lista):
    comp = cat.competencia
    reglas = comp.reglas
    datos = dict(reglas.get("popcorn") or {})
    datos[str(cat.id)] = lista
    reglas["popcorn"] = datos
    comp.reglas = reglas
    db.session.flush()


def ronda_completa(ronda):
    return all(c.get("res") for c in ronda["canchas"])


def _historial(lista):
    """Cuántas veces jugó cada par como compañeros y como rivales, y cuántas descansó cada uno."""
    comp_, riv, desc = {}, {}, {}
    for r in lista:
        for c in r["canchas"]:
            for lado in (c["a"], c["b"]):
                par = frozenset(lado)
                comp_[par] = comp_.get(par, 0) + 1
            for x in c["a"]:
                for y in c["b"]:
                    par = frozenset((x, y))
                    riv[par] = riv.get(par, 0) + 1
        for i in r.get("descansan", []):
            desc[i] = desc.get(i, 0) + 1
    return comp_, riv, desc


def _mejor_division(cuatro, comp_, riv):
    """De las 3 formas de armar dos parejas con 4 jugadores, la que menos repite."""
    a, b, c, d = cuatro
    opciones = [((a, b), (c, d)), ((a, c), (b, d)), ((a, d), (b, c))]

    def costo(op):
        (x1, x2), (y1, y2) = op
        return (3 * (comp_.get(frozenset((x1, x2)), 0) + comp_.get(frozenset((y1, y2)), 0))
                + sum(riv.get(frozenset((x, y)), 0) for x in (x1, x2) for y in (y1, y2)))
    mejor = min(opciones, key=costo)
    return mejor, costo(mejor)


def armar_ronda(ids, anteriores, canchas, rng=None):
    """Ronda nueva con los jugadores ids. Descansan los que menos descansaron
    (y nunca dos rondas seguidas si se puede); se prueban varios sorteos y queda
    el que menos repite compañeros y rivales."""
    rng = rng or random.Random()
    if len(ids) < 4:
        raise ValueError("Hacen falta al menos 4 jugadores con el pago confirmado para sortear una ronda.")
    canchas = max(1, min(MAX_CANCHAS, int(canchas or CANCHAS_POR_DEFECTO)))
    comp_, riv, desc = _historial(anteriores)
    juegan_n = min(canchas * 4, len(ids) // 4 * 4)
    ultimos = set(anteriores[-1].get("descansan", [])) if anteriores else set()
    orden = list(ids)
    rng.shuffle(orden)
    # descansa primero el que menos descansó; el que descansó recién, al final de la fila
    orden.sort(key=lambda i: (i in ultimos, desc.get(i, 0)))
    descansan = orden[:len(ids) - juegan_n]
    juegan = orden[len(ids) - juegan_n:]
    mejor, mejor_costo = None, None
    for _ in range(INTENTOS):
        rng.shuffle(juegan)
        canchas_r, total = [], 0
        for k in range(0, len(juegan), 4):
            (a, b), costo = _mejor_division(juegan[k:k + 4], comp_, riv)
            canchas_r.append({"a": list(a), "b": list(b), "res": None})
            total += costo
        if mejor_costo is None or total < mejor_costo:
            mejor, mejor_costo = canchas_r, total
            if total == 0:
                break
    return {"canchas": mejor, "descansan": descansan}


def sortear(cat, canchas, rng=None, mezclar=False):
    """Agrega una ronda (o vuelve a sortear la última si todavía no tiene resultados)."""
    lista = rondas(cat)
    if mezclar:
        if not lista or any(c.get("res") for c in lista[-1]["canchas"]):
            raise ValueError("Solo se puede volver a sortear una ronda sin resultados cargados.")
        lista.pop()
    elif lista and not ronda_completa(lista[-1]):
        raise ValueError("Cargá todos los resultados de la ronda antes de sortear la siguiente.")
    ids = [i.id for i in participantes(cat)]
    lista.append(armar_ronda(ids, lista, canchas, rng))
    _guardar(cat, lista)
    return len(lista)


def cargar(cat, numero, cancha, texto):
    """Resultado de una cancha (texto vacío = borrarlo). numero y cancha empiezan en 1."""
    lista = rondas(cat)
    if not (1 <= numero <= len(lista)) or not (1 <= cancha <= len(lista[numero - 1]["canchas"])):
        raise ValueError("Ese partido ya no existe.")
    c = lista[numero - 1]["canchas"][cancha - 1]
    texto = " ".join((texto or "").replace(",", " ").split())
    if not texto:
        c["res"] = None
    else:
        games = leer_games_pickleball(texto)
        if len(games) != 1:
            raise ValueError("En el round robin cada partido es un solo game (ej. 11-7).")
        c["res"] = list(games[0])
    _guardar(cat, lista)


def tabla(cat):
    """Tabla individual: ganados, diferencia de puntos y puntos a favor.
    El que se fue antes (baja) sigue en la tabla con lo que jugó."""
    filas = {i.id: {"insc": i, "pj": 0, "pg": 0, "pp": 0, "pf": 0, "pc": 0, "descansos": 0}
             for i in cat.inscripciones}
    for r in rondas(cat):
        for i in r.get("descansan", []):
            if i in filas:
                filas[i]["descansos"] += 1
        for c in r["canchas"]:
            if not c.get("res"):
                continue
            pa, pb = c["res"]
            for lado, propio, ajeno in ((c["a"], pa, pb), (c["b"], pb, pa)):
                for i in lado:
                    if i not in filas:
                        continue
                    f = filas[i]
                    f["pj"] += 1
                    f["pg" if propio > ajeno else "pp"] += 1
                    f["pf"] += propio
                    f["pc"] += ajeno
    salida = [f for f in filas.values() if f["pj"] or f["descansos"]]
    for f in salida:
        f["dif"] = f["pf"] - f["pc"]
    salida.sort(key=lambda f: (-f["pg"], -f["dif"], -f["pf"], f["insc"].jugador1.apellido))
    for pos, f in enumerate(salida, start=1):
        f["pos"] = pos
    return salida


def datos(comp):
    """Lo que muestran el panel y la página pública, por categoría."""
    from .models import Inscripcion
    salida = []
    for cat in sorted(comp.categorias, key=lambda c: c.orden):
        lista = rondas(cat)
        ids = {x for r in lista for c in r["canchas"] for x in c["a"] + c["b"]} | \
              {x for r in lista for x in r.get("descansan", [])}
        insc = {i.id: i for i in cat.inscripciones} if ids else {}
        for x in ids - set(insc):
            otra = db.session.get(Inscripcion, x)
            if otra:
                insc[x] = otra
        vistas = []
        for n, r in enumerate(lista, start=1):
            vistas.append({
                "numero": n, "completa": ronda_completa(r),
                "canchas": [{"numero": k, "a": [insc.get(x) for x in c["a"]], "b": [insc.get(x) for x in c["b"]],
                             "res": c.get("res")} for k, c in enumerate(r["canchas"], start=1)],
                "descansan": [insc.get(x) for x in r.get("descansan", [])],
            })
        actual = vistas[-1] if vistas else None
        salida.append({
            "cat": cat, "jugadores": len(participantes(cat)), "rondas": vistas, "actual": actual,
            "tabla": tabla(cat),
            "puede_sortear": not actual or actual["completa"],
            "puede_mezclar": bool(actual) and not any(c["res"] for c in actual["canchas"]),
        })
    return salida


def canchas(comp):
    return int(comp.reglas.get("canchas") or CANCHAS_POR_DEFECTO)
