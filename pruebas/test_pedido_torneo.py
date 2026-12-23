"""Prueba del pedido corto de Torneos (nombre, WhatsApp y deporte) y del alta completa.

Usa una base vacía y temporal, sin mails: no toca la tienda real.
"""
import os, re, sys, tempfile, time
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = os.path.join(tempfile.mkdtemp(), "prueba.db")
os.environ["DATABASE_URL"] = "sqlite:///" + tmp.replace("\\", "/")
os.environ["TORNEOS_PUBLICO"] = "1"
os.environ["TORNEOS_PICKLEBALL"] = "1"
os.chdir(RAIZ); sys.path.insert(0, RAIZ)
T0 = time.time()
import app as m
print(f"app lista en {time.time() - T0:.0f} s", flush=True)
from models import db
from visitas import Visita
from torneos import control
from torneos.models import Contacto, Organizador

a = m.app
a.config.update(WTF_CSRF_ENABLED=False, MAIL_USERNAME=None, MAIL_PASSWORD=None)
MAILS = []
control.enviar_mail = lambda destino, asunto, cuerpo: MAILS.append((asunto, cuerpo)) or True
CEL = {"User-Agent": "Mozilla/5.0 (iPhone; CPU iPhone OS 18_0) Mobile Safari"}
FALLAS = []


def ok(cond, que):
    print(("  ok  " if cond else "  FALLA ") + que, flush=True)
    if not cond:
        FALLAS.append(que)


def cuantos(modelo):
    with a.app_context():
        return db.session.query(modelo).count()


PEDIDO = {"nombre": "Ana Prueba", "whatsapp": "011 15 2345-6789", "deporte": "pickleball"}

print("Portada")
c = a.test_client()
for dep, nombre in (("padel", "pádel"), ("tenis", "tenis"), ("pickleball", "pickleball")):
    h = c.get(f"/torneos/?deporte={dep}", headers=CEL).get_data(as_text=True)
    ok(f'data-elegido="{dep}"' in h and h.count(f'name="deporte" value="{dep}"') == 2, f"abre en {nombre} y los dos formularios lo saben")
ok("Tu primer torneo de" in h and h.index('id="pedido"') < h.index('id="cuenta"'), "el título promete el torneo gratis y el pedido va primero")
ok(c.get("/torneos/organizar", headers=CEL).status_code == 200, "la página /organizar sigue abriendo")

print("Pedido corto")
r = c.post("/torneos/contacto", data={**PEDIDO, "whatsapp": "2345-6789"}, headers=CEL)
h = r.get_data(as_text=True)
ok("Revisá el WhatsApp" in h and 'value="Ana Prueba"' in h and cuantos(Contacto) == 0, "sin código de área avisa y no borra lo escrito")
ok("Decinos tu nombre" in c.post("/torneos/contacto", data={**PEDIDO, "nombre": " "}, headers=CEL).get_data(as_text=True), "sin nombre avisa")
c.post("/torneos/contacto", data={**PEDIDO, "sitio": "x"}, headers=CEL)
ok(cuantos(Contacto) == 0 and not MAILS, "un robot no deja pedidos")
r = c.post("/torneos/contacto", data=PEDIDO, headers=CEL)
ok(r.status_code == 302 and "deporte=pickleball" in r.location and cuantos(Contacto) == 1, "el pedido se guarda")
ok(len(MAILS) == 1 and "wa.me/549112345" in MAILS[0][1], "llega un aviso con el enlace para escribirle")
h = c.get("/torneos/?deporte=pickleball", headers=CEL).get_data(as_text=True)
ok("¡Listo, Ana Prueba!" in h and "generate_lead" in h, "le confirma y se mide como contacto")
h = c.get("/torneos/?deporte=pickleball", headers=CEL).get_data(as_text=True)
ok("¡Listo, Ana Prueba!" not in h, "si recarga no se cuenta dos veces")
c.post("/torneos/contacto", data={**PEDIDO, "whatsapp": "+54 9 11 2345 6789"}, headers=CEL)
ok(cuantos(Contacto) == 1 and len(MAILS) == 1, "el mismo número el mismo día no se repite")
h = c.post("/torneos/contacto", data={**PEDIDO, "nombre": "<b>x</b>", "whatsapp": "1"}, headers=CEL).get_data(as_text=True)
ok("<b>x</b>" not in h, "lo que escriben no se mete como código en la página")

print("Damas y mixtos")
c = a.test_client()   # visitante nuevo, sin el "¡Listo!" del pedido anterior
h = c.get("/torneos/?deporte=padel&para=damas", headers=CEL).get_data(as_text=True)
ok("damas o mixto</span>" in h and 'name="para" value="damas"' in h, "la portada le habla a quien organiza damas y mixtos")
r = c.post("/torneos/contacto", data={"nombre": "Eva Prueba", "whatsapp": "376 412-3456", "deporte": "padel", "para": "damas"}, headers=CEL)
with a.app_context():
    ok(Contacto.query.filter_by(deporte="damas").count() == 1, "el pedido queda marcado como damas, también desde Posadas")
ok("para=damas" in r.location and "pádel de damas o mixto" in MAILS[-1][0], "vuelve a su versión y el aviso lo aclara")
c.get("/torneos/?deporte=padel&para=damas", headers=CEL)
h = c.get("/torneos/?deporte=tenis&para=damas", headers=CEL).get_data(as_text=True)
ok('name="para"' not in h, "si elige tenis no queda marcado como damas")
ok("damas o mixto</span>" not in c.get("/torneos/?deporte=padel", headers=CEL).get_data(as_text=True), "la portada de siempre no cambia")

print("Medición")
for ev in ("torneo_boton", "torneo_form_inicio"):
    c.post("/evento", json={"nombre": ev, "datos": {"origen": "fijo tenis", "pagina": "/torneos/"}}, headers=CEL)
with a.app_context():
    ok({v.tipo for v in Visita.query.all()} >= {"torneo_boton", "torneo_form_inicio"}, "los toques quedan anotados")

print("Panel de Sopi")
ok(a.test_client().post("/admin/torneos/contacto/1").status_code == 302 and
   "Quiere un torneo" not in a.test_client().get("/admin/torneos/").get_data(as_text=True), "sin ingresar no se ve")
with a.app_context():
    ok(not db.session.get(Contacto, 1).atendido, "sin ingresar no se puede marcar")
ad = a.test_client()
with ad.session_transaction() as s:
    s["admin"] = True
h = ad.get("/admin/torneos/").get_data(as_text=True)
ok("Quiere un torneo gratis de pickleball" in h and "Ana Prueba" in h, "el pedido aparece en 'Para hacer hoy'")
ad.post("/admin/torneos/contacto/1")
ok("Ana Prueba" not in ad.get("/admin/torneos/").get_data(as_text=True), "'Ya le escribí' lo saca de la lista")

print("Alta completa")
o = a.test_client()
ALTA = dict(nombre="Club Ejemplo", whatsapp="11 2345-6780", email="club@example.test", clave="prueba-local-1", deporte="tenis")
r = o.post("/torneos/organizar", data={**ALTA, "clave": "corta"}, headers=CEL)
ok("al menos 8 caracteres" in r.get_data(as_text=True), "contraseña corta: avisa")
r = o.post("/torneos/organizar", data=ALTA, headers=CEL)
ok(r.status_code == 302 and cuantos(Organizador) == 1, "crea la cuenta")
r2 = o.get(r.location, headers=CEL)
ok(r2.status_code == 200 and "Ya tenés tu cuenta" in r2.get_data(as_text=True), "entra a su panel")
ok(o.get("/torneos/panel/nueva", headers=CEL).status_code == 200, "puede empezar a armar el torneo")
h = o.get("/torneos/", headers=CEL)
ok(h.status_code == 200 and "Ir a mi panel" in h.get_data(as_text=True), "con cuenta, la portada lo lleva a su panel")

print(f"\n{'TODO BIEN' if not FALLAS else 'FALLAS: ' + '; '.join(FALLAS)} ({time.time() - T0:.0f} s)")
sys.exit(1 if FALLAS else 0)
