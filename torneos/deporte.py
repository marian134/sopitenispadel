"""Tenis, pádel o pickleball: lo que cambia según el deporte del torneo.

- Pádel: todas las categorías son de parejas fijas; los textos dicen "pareja".
- Tenis: cada categoría es de singles o de dobles; los textos dicen "jugador"
  (o "pareja" en una categoría de dobles).
- Pickleball: como el tenis (singles o dobles), pero los partidos se juegan a
  games de 11 puntos con 2 de diferencia, al mejor de 1 o de 3.
"""

TENIS = "Tenis"
PADEL = "Pádel"
PICKLEBALL = "Pickleball"
DEPORTES = (TENIS, PADEL, PICKLEBALL)

# Categorías sugeridas en el formulario del torneo
SUGERIDAS = {
    PADEL: ["Caballeros 3ra", "Caballeros 4ta", "Caballeros 5ta", "Caballeros 6ta", "Caballeros 7ma", "Caballeros 8va",
            "Damas 4ta", "Damas 5ta", "Damas 6ta", "Damas 7ma", "Damas 8va",
            "Mixto A", "Mixto B", "Suma 9", "Suma 11", "Suma 13", "+35", "+45", "+55", "Principiantes", "Libre"],
    TENIS: ["Caballeros A", "Caballeros B", "Caballeros C", "Caballeros D", "Damas A", "Damas B", "Damas C",
            "Mixto", "Principiantes", "Libre", "+35", "+45", "+55", "+65", "Menores"],
    # Por nivel (2.5 a 5.0, como DUPR) y a veces por edad. Casi todo se juega en dobles.
    PICKLEBALL: ["Masculino 2.5", "Masculino 3.0", "Masculino 3.5", "Masculino 4.0", "Masculino 4.5+",
                 "Femenino 2.5", "Femenino 3.0", "Femenino 3.5", "Femenino 4.0+",
                 "Mixto 3.0", "Mixto 3.5", "Mixto 4.0+", "+50", "+60", "Principiantes", "Libre"],
}

# Puntos con los que termina un game de pickleball (a 11; a veces 15 o 21 en la final)
PICKLE_A = (11, 15, 21)


def normal(valor):
    """"tenis", "Pádel", "pickleball"... → TENIS / PADEL / PICKLEBALL (None si no es ninguno)."""
    v = (valor or "").strip().lower().replace("á", "a")
    return {"tenis": TENIS, "padel": PADEL, "pickleball": PICKLEBALL}.get(v)


def _deporte(comp_o_deporte):
    deporte = comp_o_deporte if isinstance(comp_o_deporte, str) else getattr(comp_o_deporte, "deporte", None)
    return normal(deporte)


def es_padel(comp_o_deporte):
    """True si el torneo (o el texto del deporte) es de pádel. Sin dato: pádel."""
    if comp_o_deporte is None:
        return True
    return _deporte(comp_o_deporte) in (PADEL, None)


def es_pickleball(comp_o_deporte):
    """True si el torneo (o el texto del deporte) es de pickleball."""
    return comp_o_deporte is not None and _deporte(comp_o_deporte) == PICKLEBALL


def quien(cosa, plural=False, mayuscula=False):
    """"pareja" o "jugador" para una categoría (por su modalidad) o un torneo
    (pádel: pareja; tenis y pickleball: jugador, salvo que todas sus categorías sean de dobles)."""
    if hasattr(cosa, "modalidad"):            # una categoría
        dobles = cosa.modalidad == "dobles"
    elif es_padel(cosa):
        dobles = True
    else:
        cats = getattr(cosa, "categorias", None) or []
        dobles = bool(cats) and all(c.modalidad == "dobles" for c in cats)
    palabra = ("parejas" if plural else "pareja") if dobles else ("jugadores" if plural else "jugador")
    return palabra.capitalize() if mayuscula else palabra
