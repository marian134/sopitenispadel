"""Avisos de pelotas (cartel de cajas, banner y combo): solo se muestran si hay stock.
Correr: venv\\Scripts\\python.exe pruebas\\test_avisos_sin_stock.py"""
import os
import sys
import tempfile

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "prueba.db").replace(os.sep, "/")
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.getcwd())
sys.stdout.reconfigure(encoding="utf-8")
import app as tienda  # noqa: E402
from models import Producto, db  # noqa: E402

fallas = 0


def ok(cond, texto):
    global fallas
    fallas += not cond
    print("ok   " if cond else "FALLA", texto)


PRODUCTOS = (("Tenis", "Pelotas", "Caja Penn Tour x24 tubos"), ("Tenis", "Pelotas", "Head Pro Tubo x3"),
             ("Tenis", "Overgrips", "Overgrip Wilson"), ("Pádel", "Pelotas", "Caja Penn Padel x3 x24 tubos"))
with tienda.app.app_context():
    db.create_all()
    foto = sorted(tienda.fotos_disponibles())[0]
    for i, (dep, cat, nombre) in enumerate(PRODUCTOS):
        db.session.add(Producto(deporte=dep, categoria=cat, nombre=nombre, marca="Prueba", precio=7000 + i,
                                descripcion="x", imagen=foto, stock=5, slug=f"p{i}"))
    db.session.commit()
    grip = Producto.query.filter_by(nombre="Overgrip Wilson").first().id


def poner_stock(n):
    with tienda.app.app_context():
        Producto.query.filter_by(deporte="Tenis", categoria="Pelotas").update({"stock": n})
        db.session.commit()


def mirar():
    c = tienda.app.test_client()
    c.post(f"/carrito/agregar/{grip}", data={"cantidad": "2"})
    r = [c.get(u) for u in ("/catalogo/tenis", "/catalogo/tenis?categoria=Pelotas", "/carrito",
                            "/catalogo/padel?categoria=Pelotas", "/producto/p2", "/")]
    ok(all(x.status_code == 200 for x in r), "todas las páginas abren")
    return [x.get_data(as_text=True) for x in r]


for stock in (5, 0, 1):
    poner_stock(stock)
    tenis, pelotas, carrito, padel, ficha, _ = mirar()
    hay = stock > 0
    ok(("banner_penn" in tenis) == hay, f"stock {stock}: banner de Penn {'sí' if hay else 'no'}")
    ok(('id="sp-popup"' in pelotas) == hay, f"stock {stock}: cartel de cajas de tenis {'sí' if hay else 'no'}")
    ok(("Completar el combo" in carrito) == (stock >= 2), f"stock {stock}: combo sugerido {'sí' if stock >= 2 else 'no'}")
    ok("banner_padel" in padel and 'id="sp-popup"' in padel, f"stock {stock}: en pádel siguen el banner y el cartel")
    ok("NIU Padel y NIU Pro" in padel and "Head Championship" not in padel, f"stock {stock}: el cartel de pádel nombra cajas de pádel")

print("TODO BIEN" if not fallas else f"{fallas} FALLAS")
sys.exit(bool(fallas))
