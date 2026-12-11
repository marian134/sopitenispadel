"""Títulos que se mandan a Google Shopping (/feed/google.xml).

Revisa que las paletas sumen forma, peso y para quién son, que el resto diga el deporte,
que no se repitan datos que el nombre ya trae y que el feed siga siendo XML válido.
Uso: venv/Scripts/python.exe pruebas/test_titulos_google.py
"""
import os, sys, tempfile
import xml.etree.ElementTree as ET

AQUI = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
os.chdir(AQUI); sys.path.insert(0, AQUI)
BASE = os.path.join(tempfile.mkdtemp(), "titulos.db")
os.environ["DATABASE_URL"] = "sqlite:///" + BASE.replace("\\", "/")

import app as tienda
from models import db, Producto

fallas = []
def chequear(cond, texto):
    print(("  ok   " if cond else "  MAL  ") + texto)
    if not cond:
        fallas.append(texto)

class P:
    def __init__(self, nombre, categoria, deporte="Pádel", marca=""):
        self.nombre, self.categoria, self.deporte, self.marca = nombre, categoria, deporte, marca

t = tienda.feed_titulo
print("1. Títulos")
chequear(t(P("Head Speed One 2025", "Paletas")) == "Paleta de pádel Head Speed One 2025, lágrima, 345 g, liviana",
         "paleta liviana: forma, peso y 'liviana'")
chequear(t(P("Head Evo Elite", "Paletas")).endswith("redonda, para principiantes"), "paleta para empezar")
chequear("liviana" not in t(P("Adidas Metalbone Superlight 3.5", "Paletas")), "no repite 'liviana' si dice Superlight")
chequear(t(P("Paleta Inventada XYZ", "Paletas")) == "Paleta Inventada XYZ para pádel", "paleta sin ficha: solo suma el deporte")
chequear(t(P("Calza Head Tech Mujer (negro)", "Indumentaria Mujer", "Tenis")) ==
         "Calza Head Tech Mujer (negro) para tenis y pádel", "ropa: tenis y pádel")
chequear(t(P("Paletero Trexx Premium", "Accesorios")) == "Paletero Trexx Premium para pádel", "accesorio dice el deporte")
chequear(t(P("Pelotas Bullpadel Premium x3", "Pelotas")).endswith("para pádel"), "'Bullpadel' no cuenta como 'pádel'")
chequear(t(P("Bandolera Pádel Oro Softee", "Accesorios")) == "Bandolera Pádel Oro Softee", "no repite el deporte")
chequear(t(P("Pelotas de tenis Head x3", "Pelotas", "Tenis")) == "Pelotas de tenis Head x3", "pelotas de tenis quedan igual")
chequear(t(P("Wilson Pro Overgrip x3", "Overgrips", "Tenis")) == "Wilson Pro Overgrip x3 para tenis", "overgrip de tenis")
chequear(t(P("Head Speed One 2025 (5% off)", "Paletas")).count("%") == 0, "sigue sacando el texto promocional")
chequear(all(len(t(P("X" * 200, c))) <= 150 for c in ("Paletas", "Accesorios")), "máximo 150 letras")

print("2. Feed completo")
fotos = sorted(f for f in os.listdir("static/img") if f.lower().endswith((".jpg", ".png", ".webp")))
with tienda.app.app_context():
    db.create_all()
    db.session.add(Producto(deporte="Pádel", categoria="Paletas", nombre="Head Speed One 2025", marca="Head",
                            precio=489900, imagen="head-speed-one-2025.jpg", stock=3, descripcion="", slug="head-speed-one-2025"))
    db.session.add(Producto(deporte="Tenis", categoria="Indumentaria Mujer", nombre="Calza Head Tech Mujer (negro)",
                            marca="Head", precio=50000, imagen=fotos[0], stock=2, descripcion="", slug="calza-prueba"))
    db.session.commit()
    r = tienda.app.test_client().get("/feed/google.xml")
    chequear(r.status_code == 200, "responde 200")
    raiz = ET.fromstring(r.data)
    g = "{http://base.google.com/ns/1.0}"
    titulos = [i.find(g + "title").text for i in raiz.iter("item")]
    chequear("Paleta de pádel Head Speed One 2025, lágrima, 345 g, liviana" in titulos, "la paleta sale con el título nuevo")
    chequear("Calza Head Tech Mujer (negro) para tenis y pádel" in titulos, "la calza sale con el título nuevo")

print("\nRESUMEN:", "todo bien" if not fallas else f"{len(fallas)} fallas")
sys.exit(1 if fallas else 0)
