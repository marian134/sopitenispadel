"""Secciones de la tienda por necesidad: Livianas y cómodas, Para empezar, Cuidá tu codo.

Arma una base de prueba con paletas de data/fichas_paletas.json y revisa:
- que cada regla tome lo que debe (peso, nivel, goma y balance),
- que el catálogo de pádel muestre los accesos y que cada sección filtre bien,
- que tenis no los muestre y que una sección inventada no rompa nada.
Uso: venv/Scripts/python.exe pruebas/test_secciones_tienda.py
"""
import json, os, re, sys, tempfile

AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(AQUI); sys.path.insert(0, AQUI)
BASE = os.path.join(tempfile.mkdtemp(), "secciones.db")
os.environ["DATABASE_URL"] = "sqlite:///" + BASE.replace("\\", "/")

import app as tienda
from models import db, Producto
from fichas import es_liviana, es_para_empezar, cuida_el_codo, datos_ficha, COLECCIONES

fallas = []
def chequear(cond, texto):
    print(("  ok   " if cond else "  MAL  ") + texto)
    if not cond:
        fallas.append(texto)

class P:
    def __init__(self, nombre, categoria="Paletas"):
        self.nombre, self.categoria = nombre, categoria

print("1. Reglas con fichas inventadas")
chequear(es_liviana(P("X"), {"peso": "345-360 g"}), "345-360 g es liviana")
chequear(not es_liviana(P("X"), {"peso": "360-375 g"}), "360-375 g no es liviana")
chequear(es_liviana(P("Marca Team Light"), {"peso": "360-375 g"}), "si se llama Light, entra")
chequear(es_para_empezar(P("X"), {"nivel": "Principiante / Intermedio"}), "principiante entra en Para empezar")
chequear(es_para_empezar(P("X"), {"nivel": "Intermedio", "forma": "Redonda"}), "intermedia redonda entra")
chequear(not es_para_empezar(P("X"), {"nivel": "Avanzado", "forma": "Redonda"}), "avanzada no entra")
codo = {"peso": "345-360 g", "nucleo": "EVA Soft", "balance": "Bajo"}
chequear(cuida_el_codo(P("X"), codo), "liviana + goma blanda + balance bajo cuida el codo")
chequear(not cuida_el_codo(P("X"), dict(codo, nucleo="EVA Hard")), "goma dura no")
chequear(not cuida_el_codo(P("X"), dict(codo, balance="Alto")), "balance alto no")
chequear(not cuida_el_codo(P("X"), dict(codo, peso="365-375 g")), "pesada no")
chequear(not es_liviana(P("X", "Bolsos"), None), "algo que no es paleta no entra")

print("2. Catálogo")
fichas = [x for x in json.load(open("data/fichas_paletas.json", encoding="utf-8"))
          if str(x.get("confianza", "")).lower() != "no es paleta"]
fotos = sorted(f for f in os.listdir("static/img") if f.lower().endswith((".jpg", ".png", ".webp")))
with tienda.app.app_context():
    db.create_all()
    for i, f in enumerate(fichas[:80]):
        db.session.add(Producto(deporte="Pádel", categoria="Paletas", nombre=f["nombre"], marca=f["nombre"].split()[0],
                                precio=100000 + i, imagen=fotos[i % len(fotos)], stock=2, descripcion=""))
    db.session.add(Producto(deporte="Pádel", categoria="Bolsos", nombre="Bolso de prueba", marca="Prueba",
                            precio=50000, imagen=fotos[0], stock=2, descripcion=""))
    db.session.add(Producto(deporte="Tenis", categoria="Raquetas", nombre="Raqueta de prueba", marca="Prueba",
                            precio=50000, imagen=fotos[1], stock=2, descripcion=""))
    db.session.commit()
    paletas = Producto.query.filter_by(categoria="Paletas").all()
    esperado = {slug: {p.nombre for p in paletas if c["regla"](p, datos_ficha(p))} for slug, c in COLECCIONES.items()}

cli = tienda.app.test_client()
html = cli.get("/catalogo/padel").get_data(as_text=True)
chequear("Elegí tu paleta por lo que buscás" in html, "pádel muestra 'Elegí tu paleta por lo que buscás'")
for slug, c in COLECCIONES.items():
    if esperado[slug]:
        chequear(f"coleccion={slug}" in html, f"hay acceso a {c['titulo']}")
for slug, c in COLECCIONES.items():
    r = cli.get(f"/catalogo/padel?coleccion={slug}")
    h = r.get_data(as_text=True)
    chequear(r.status_code == 200, f"{c['titulo']}: abre")
    chequear(f"<h1>{c['h1']}</h1>" in h, f"{c['titulo']}: título '{c['h1']}'")
    chequear("Bolso de prueba" not in h, f"{c['titulo']}: no mete bolsos")
    chequear(all(f">{n}<" in h for n in esperado[slug]), f"{c['titulo']}: muestra todas las que corresponden")
    nombres_fuera = [p.nombre for p in paletas if p.nombre not in esperado[slug]]
    chequear(not any(f">{n}<" in h for n in nombres_fuera), f"{c['titulo']}: no muestra paletas que no corresponden")
    chequear('aria-current="page"' in h, f"{c['titulo']}: marca la sección actual")
    print(f"       ({len(esperado[slug])} paletas)")
r = cli.get("/catalogo/padel?coleccion=inventada")
chequear(r.status_code == 200 and "Bolso de prueba" in r.get_data(as_text=True), "una sección inventada muestra el catálogo normal")
chequear("shop-necesidad-item" not in cli.get("/catalogo/tenis").get_data(as_text=True), "tenis no muestra las secciones")
chequear("shop-necesidad-item" not in cli.get("/catalogo/padel?categoria=Bolsos").get_data(as_text=True), "en Bolsos no aparecen")

print()
print("RESUMEN:", "todo bien" if not fallas else f"{len(fallas)} fallas")
sys.exit(1 if fallas else 0)
