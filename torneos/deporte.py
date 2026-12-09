"""Tenis o pádel: lo que cambia según el deporte del torneo.

- Pádel: todas las categorías son de parejas fijas; los textos dicen "pareja".
- Tenis: cada categoría es de singles o de dobles; los textos dicen "jugador"
  (o "pareja" en una categoría de dobles).
"""

TENIS = "Tenis"
PADEL = "Pádel"
DEPORTES = (TENIS, PADEL)

# Categorías sugeridas en el formulario del torneo
SUGERIDAS = {
    PADEL: ["Caballeros 3ra", "Caballeros 4ta", "Caballeros 5ta", "Caballeros 6ta", "Caballeros 7ma", "Caballeros 8va",
            "Damas 4ta", "Damas 5ta", "Damas 6ta", "Damas 7ma", "Damas 8va",
            "Mixto A", "Mixto B", "Suma 9", "Suma 11", "Suma 13", "+35", "+45", "+55", "Principiantes", "Libre"],
    TENIS: ["Caballeros A", "Caballeros B", "Caballeros C", "Caballeros D", "Damas A", "Damas B", "Damas C",
            "Mixto", "Principiantes", "Libre", "+35", "+45", "+55", "+65", "Menores"],
}


def normal(valor):
    """"tenis", "Tenis", "padel", "Pádel" → TENIS / PADEL (None si no es ninguno)."""
    v = (valor or "").strip().lower().replace("á", "a")
    return {"tenis": TENIS, "padel": PADEL}.get(v)


def es_padel(comp_o_deporte):
    """True si el torneo (o el texto del deporte) es de pádel. Sin dato: pádel."""
    if comp_o_deporte is None:
        return True
    deporte = comp_o_deporte if isinstance(comp_o_deporte, str) else getattr(comp_o_deporte, "deporte", None)
    return normal(deporte) != TENIS


def quien(cosa, plural=False, mayuscula=False):
    """"pareja" o "jugador" para una categoría (por su modalidad) o un torneo
    (pádel: pareja; tenis: jugador, salvo que todas sus categorías sean de dobles)."""
    if hasattr(cosa, "modalidad"):            # una categoría
        dobles = cosa.modalidad == "dobles"
    elif es_padel(cosa):
        dobles = True
    else:
        cats = getattr(cosa, "categorias", None) or []
        dobles = bool(cats) and all(c.modalidad == "dobles" for c in cats)
    palabra = ("parejas" if plural else "pareja") if dobles else ("jugadores" if plural else "jugador")
    return palabra.capitalize() if mayuscula else palabra
