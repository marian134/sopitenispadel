"""La entrega gratis se cumple en toda la zona anunciada y no se promete en ningún otro lado.
Correr: venv\\Scripts\\python.exe pruebas\\test_envio_zona_sur.py"""
import os
import sys
import tempfile

base = os.path.join(tempfile.mkdtemp(), "prueba.db").replace(os.sep, "/")
os.environ["DATABASE_URL"] = "sqlite:///" + base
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


COBRADO = [{"codigo": "CP", "nombre": "Correo Argentino Clasico", "precio": 13505, "plazo_min": "2", "plazo_max": "5"}]
tienda.micorreo.cotizar_envio = lambda cp, dim: COBRADO   # nunca llama al correo de verdad

ZONA = {"Bernal": "1876", "Quilmes": "1878", "Quilmes Oeste": "1879", "San Francisco Solano": "1881",
        "Ezpeleta": "1882", "Berazategui": "1884", "Hudson": "1885", "Florencio Varela": "1888"}

with tienda.app.app_context():
    db.create_all()
    foto = sorted(tienda.fotos_disponibles())[0]
    for nombre, precio in (("Barato", 8100), ("Caro", 469000)):
        db.session.add(Producto(deporte="Pádel", categoria="Paletas", nombre=nombre, marca="Prueba", precio=precio,
                                descripcion="x", imagen=foto, stock=5, slug=nombre.lower()))
    db.session.commit()
    ids = {p.nombre: p.id for p in Producto.query.all()}

for nombre, pid in ids.items():
    c = tienda.app.test_client()
    c.post(f"/carrito/agregar/{pid}", data={"cantidad": "1"})
    for loc, cp in ZONA.items():
        op = c.post("/envio/cotizar", json={"cp": cp}).get_json()["opciones"]
        ok(len(op) == 1 and op[0]["precio"] == 0, f"{nombre}: gratis en {loc} ({cp})")
    for cp in ("1425", "1900", "5000"):
        op = c.post("/envio/cotizar", json={"cp": cp}).get_json()["opciones"]
        ok(op[0]["precio"] == 13505, f"{nombre}: fuera de la zona se cobra ({cp})")
    for ruta in ("/", "/carrito", "/carrito/pagar", f"/producto/{nombre.lower()}", "/envios", "/catalogo/padel",
                 "/catalogo/tenis", "/ig"):
        r = c.get(ruta)
        h = r.get_data(as_text=True).lower()
        ok(r.status_code == 200 and "envío gratis" not in h and "gratis desde" not in h, f"{nombre}: {ruta} no promete de más")

with tienda.app.app_context():
    precio, _ = tienda.resolver_envio([], 8100, "B1878ABC", "CP")
    ok(precio == 0, "al confirmar el pedido en zona, el envío queda en $0")
    ok(tienda.es_zona_sur_gratis("Bernal Oeste", "Buenos Aires"), "sin código postal vale la localidad")
    from lista_precios import armar_excel
    from openpyxl import load_workbook
    import datetime
    x = armar_excel(Producto.query.all(), precio_transferencia=lambda p: None, url_producto=lambda p: "https://x",
                    hoy=datetime.date.today(), negocio={}, zona_gratis=tienda.ZONA_GRATIS_TEXTO)
    ok("Entrega gratis en Quilmes" in load_workbook(x).active["A2"].value, "el Excel de precios dice lo mismo")

print("TODO BIEN" if not fallas else f"{fallas} FALLAS")
sys.exit(bool(fallas))
