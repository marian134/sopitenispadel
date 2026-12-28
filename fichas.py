"""Fichas técnicas de las paletas (forma, peso, balance, materiales, nivel...).

Los datos están en data/fichas_paletas.json: una lista de objetos con el
nombre EXACTO del producto en la tienda y sus datos. Se buscaron en las webs
oficiales de cada marca y en tiendas/reviews confiables. Si un dato no se
encontró queda en null y no se muestra.

Para agregar o corregir una paleta, editá ese archivo (no hace falta tocar
código). El nombre se compara sin mayúsculas, tildes ni espacios de más.
"""
import json
import os
import re
import unicodedata

ARCHIVO = os.path.join(os.path.dirname(os.path.abspath(__file__)), "data", "fichas_paletas.json")

# (clave en el JSON, cómo se muestra) en el orden de la tabla
CAMPOS = [
    ("forma", "Forma"),
    ("balance", "Balance"),
    ("peso", "Peso"),
    ("cara", "Caras"),
    ("nucleo", "Núcleo"),
    ("marco", "Marco"),
    ("espesor", "Espesor"),
    ("nivel", "Nivel"),
    ("juego", "Tipo de juego"),
    ("jugador", "Jugador"),
]
# Los que van como etiquetas rápidas al lado del precio
RAPIDOS = ("forma", "balance", "peso", "nivel")


def _clave(nombre):
    t = unicodedata.normalize("NFKD", nombre or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"\s+", " ", t).strip()


def _cargar():
    try:
        with open(ARCHIVO, encoding="utf-8") as f:
            datos = json.load(f)
    except (OSError, ValueError):
        return {}
    fichas = {}
    for d in datos:
        if not isinstance(d, dict) or not d.get("nombre"):
            continue
        if str(d.get("confianza", "")).lower() == "no es paleta":
            continue
        limpio = {k: str(d[k]).strip() for k, _ in CAMPOS
                  if d.get(k) not in (None, "", "null") and str(d[k]).strip()}
        if limpio:
            fichas[_clave(d["nombre"])] = limpio
    return fichas


FICHAS = _cargar()


def datos_ficha(producto):
    """{'forma': 'Lágrima', ...} o {} si no hay ficha para ese producto."""
    if (producto.categoria or "").lower() not in ("paletas", "palas"):
        return {}
    return FICHAS.get(_clave(producto.nombre), {})


# Filtros del catálogo de paletas: (clave de la ficha, parámetro de la URL, título, opciones)
FILTROS = [
    ("forma", "Forma", ["Redonda", "Lágrima", "Diamante", "Híbrida"]),
    ("nivel", "Nivel", ["Principiante", "Intermedio", "Avanzado", "Profesional"]),
    ("balance", "Balance", ["Bajo", "Medio", "Alto"]),
    ("juego", "Tipo de juego", ["Control", "Polivalente", "Potencia"]),
]
AYUDA_FILTROS = {
    "Redonda": "más control y fácil de manejar",
    "Lágrima": "equilibrio entre control y potencia",
    "Diamante": "más potencia, para jugadores con técnica",
    "Híbrida": "mezcla de formas, juego versátil",
}


def _contiene(valor_ficha, opcion):
    """'Intermedio / Avanzado' contiene 'Avanzado'; compara sin tildes ni mayúsculas."""
    partes = [_clave(x) for x in re.split(r"[/,]| y ", valor_ficha or "")]
    return _clave(opcion) in partes


def filtros_de_pedido(args):
    """Los filtros de ficha que vienen en la URL, solo con valores válidos."""
    elegidos = {}
    for clave, _, opciones in FILTROS:
        valor = (args.get(clave) or "").strip()
        match = next((o for o in opciones if _clave(o) == _clave(valor)), None)
        if match:
            elegidos[clave] = match
    return elegidos


def filtrar_paletas(productos, elegidos):
    """Deja las paletas cuya ficha cumple todos los filtros elegidos."""
    if not elegidos:
        return productos
    return [p for p in productos
            if (d := datos_ficha(p)) and all(_contiene(d.get(k), v) for k, v in elegidos.items())]


def opciones_con_cantidad(productos, elegidos):
    """Para cada filtro, sus opciones con cuántas paletas quedarían si se elige
    (teniendo en cuenta los otros filtros ya elegidos)."""
    resultado = []
    for clave, titulo, opciones in FILTROS:
        otros = {k: v for k, v in elegidos.items() if k != clave}
        base = filtrar_paletas(productos, otros)
        items = []
        for o in opciones:
            n = sum(1 for p in base if _contiene(datos_ficha(p).get(clave), o))
            if n or elegidos.get(clave) == o:
                items.append({"valor": o, "cantidad": n, "activo": elegidos.get(clave) == o,
                              "ayuda": AYUDA_FILTROS.get(o) if clave == "forma" else None})
        if items:
            resultado.append({"clave": clave, "titulo": titulo, "opciones": items})
    return resultado


def ficha_tecnica(producto):
    """Lista de (etiqueta, valor) para la tabla de la página del producto."""
    d = datos_ficha(producto)
    return [(etiqueta, d[k]) for k, etiqueta in CAMPOS if k in d]


def ficha_rapida(producto):
    """Las 3 o 4 características principales, para mostrar junto al precio."""
    d = datos_ficha(producto)
    return [(etiqueta, d[k]) for k, etiqueta in CAMPOS if k in RAPIDOS and k in d]


def frase_ficha(producto):
    """Un párrafo con la ficha en palabras, para la descripción y para Google."""
    d = datos_ficha(producto)
    if not d:
        return None
    partes = []
    forma = d.get("forma")
    if forma:
        partes.append(f"Tiene forma {('de ' + forma.lower()) if forma.lower() in ('lágrima', 'diamante') else forma.lower()}")
    if d.get("balance"):
        partes.append(f"balance {d['balance'].lower()}")
    if d.get("peso"):
        partes.append(f"un peso de {d['peso']}")
    frase = ""
    if partes:
        frase = (", ".join(partes[:-1]) + " y " + partes[-1]) if len(partes) > 1 else partes[0]
        if not frase.startswith("Tiene"):
            frase = "Tiene " + frase
        frase += "."
    mat = []
    if d.get("cara"):
        mat.append(f"caras de {d['cara']}")
    if d.get("nucleo"):
        mat.append(f"núcleo {d['nucleo']}")
    if mat:
        frase += f" Está fabricada con {' y '.join(mat)}."
    uso = []
    if d.get("nivel"):
        uso.append(f"jugadores de nivel {d['nivel'].lower()}")
    if d.get("juego"):
        j = d["juego"].lower()
        uso.append("un juego polivalente" if j == "polivalente" else f"un juego de {j}")
    if uso:
        frase += f" Recomendada para {' que buscan '.join(uso)}."
    if d.get("jugador"):
        frase += f" Es la paleta de {d['jugador']}."
    return frase.strip() or None


# ---------------------------------------------------------
# SECCIONES POR NECESIDAD ("Livianas y cómodas", "Para empezar", "Cuidá tu codo")
# Se arman solas con la ficha de cada paleta. Le hablan a quien busca comodidad
# (sobre todo jugadoras y principiantes) sin separar por género.
# ---------------------------------------------------------
def _gramos(d):
    n = [int(v) for v in re.findall(r"\d{3}", d.get("peso") or "")]
    return (min(n), max(n)) if n else None


def es_liviana(producto, d=None):
    """Hasta ~360 g (rango que termina en 365 g o menos, o que arranca en 345 g o menos),
    o que la marca la llame Light/Lite."""
    d = datos_ficha(producto) if d is None else d
    if not d:
        return False
    g = _gramos(d)
    if g and (g[1] <= 365 or g[0] <= 345):
        return True
    return bool(re.search(r"\b(light|lite|ligera|superlight)\b", producto.nombre or "", re.I))


def _goma_blanda(d):
    n = d.get("nucleo") or ""
    return bool(re.search(r"soft|foam|memory|comfort|flex", n, re.I)) and not re.search(r"hard|power", n, re.I)


def es_para_empezar(producto, d=None):
    d = datos_ficha(producto) if d is None else d
    if not d:
        return False
    nivel = (d.get("nivel") or "").lower()
    return "principiante" in nivel or (nivel == "intermedio" and _clave(d.get("forma")) == "redonda")


def cuida_el_codo(producto, d=None):
    """Liviana, de goma blanda y con balance bajo o medio: absorbe más la vibración
    y carga menos el brazo. (No promete curar nada: lo aclara la página.)"""
    d = datos_ficha(producto) if d is None else d
    if not d or not _goma_blanda(d):
        return False
    balance = _clave(d.get("balance"))
    return balance in ("bajo", "medio", "bajo / medio") and es_liviana(producto, d)


COLECCIONES = {
    "livianas": {
        "titulo": "Livianas y cómodas",
        "h1": "Paletas livianas y cómodas",
        "seo": "Paletas de pádel livianas y cómodas",
        "corto": "Livianas",
        "bajada": "Paletas de hasta unos 360 g: se mueven fácil, llegás mejor a la volea y el brazo se cansa menos.",
        "regla": es_liviana,
    },
    "para-empezar": {
        "titulo": "Para empezar",
        "h1": "Paletas para empezar",
        "seo": "Paletas de pádel para empezar",
        "corto": "Para empezar",
        "bajada": "Fáciles de manejar y con punto dulce amplio: perdonan los errores mientras le agarrás la mano.",
        "regla": es_para_empezar,
    },
    "cuida-tu-codo": {
        "titulo": "Cuidá tu codo",
        "h1": "Paletas que cuidan tu codo",
        "seo": "Paletas de pádel que cuidan el codo",
        "corto": "Cuidá tu codo",
        "bajada": "Livianas, de goma blanda y balance bajo o medio: absorben más la vibración y cargan menos el brazo. "
                  "Si ya tenés dolor, consultá también con un profesional.",
        "regla": cuida_el_codo,
    },
}


def coleccion_valida(slug):
    return slug if slug in COLECCIONES else ""


def filtrar_coleccion(productos, slug):
    """Las paletas de la sección (solo paletas con ficha)."""
    regla = COLECCIONES[slug]["regla"]
    return [p for p in productos if (d := datos_ficha(p)) and regla(p, d)]


def resumen_colecciones(productos):
    """Para mostrar los accesos: [{'slug','titulo','bajada','cantidad'}], solo las que tienen paletas.
    La cantidad cuenta solo las paletas con stock: es lo que la clienta puede comprar."""
    salida = []
    con_stock = [p for p in productos if (p.stock or 0) > 0]
    for slug, c in COLECCIONES.items():
        n = len(filtrar_coleccion(con_stock, slug))
        if n:
            salida.append({"slug": slug, "titulo": c["titulo"], "corto": c["corto"], "bajada": c["bajada"], "cantidad": n})
    return salida
