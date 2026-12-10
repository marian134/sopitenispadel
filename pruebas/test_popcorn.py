"""Round robin popcorn de pickleball sobre una copia de la base: cada uno se anota
solo, se sortean rondas sin repetir compañero, descansos por turno, carga de
games a 11 y tabla individual."""
import os, random, re, shutil, sys, tempfile
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = os.path.join(tempfile.mkdtemp(), "prueba.db")
shutil.copy(os.path.join(RAIZ, "instance", "tienda.db"), tmp)
os.environ["DATABASE_URL"] = "sqlite:///" + tmp.replace("\\", "/")
os.environ["TORNEOS_PUBLICO"] = "1"
os.chdir(RAIZ); sys.path.insert(0, RAIZ)

import app as m
from models import db
from torneos.models import Organizador, Competencia, Categoria
from torneos import popcorn
from werkzeug.security import generate_password_hash

a = m.app
a.config["WTF_CSRF_ENABLED"] = False
FALLAS = []


def ok(cond, que):
    print(("  ok  " if cond else "  FALLA ") + que)
    if not cond:
        FALLAS.append(que)


def errores(r):
    return re.findall(r'tn-error"[^>]*>([^<]*)', r.get_data(as_text=True))


print("\n1. Sorteo (sin base)")
ids = list(range(1, 11))          # 10 jugadores, 2 canchas: juegan 8, descansan 2
anteriores, compas = [], {}
for n in range(5):
    r = popcorn.armar_ronda(ids, anteriores, 2, random.Random(n))
    anteriores.append(r)
    for c in r["canchas"]:
        for lado in (c["a"], c["b"]):
            compas[frozenset(lado)] = compas.get(frozenset(lado), 0) + 1
ok(all(len(r["canchas"]) == 2 and len(r["descansan"]) == 2 for r in anteriores), "10 jugadores y 2 canchas: juegan 8, descansan 2")
ok(all(not set(anteriores[k]["descansan"]) & set(anteriores[k + 1]["descansan"]) for k in range(4)),
   "nadie descansa dos rondas seguidas")
desc = {}
for r in anteriores:
    for i in r["descansan"]:
        desc[i] = desc.get(i, 0) + 1
ok(len(desc) == 10 and set(desc.values()) == {1}, f"en 5 rondas descansan todos una vez ({sorted(desc.values())})")
ok(max(compas.values()) == 1, "en 5 rondas nadie repite compañero")
r = popcorn.armar_ronda(list(range(1, 14)), [], 10, random.Random(1))
ok(len(r["canchas"]) == 3 and len(r["descansan"]) == 1, "13 jugadores y 10 canchas: 3 canchas, 1 descansa")
try:
    popcorn.armar_ronda([1, 2, 3], [], 2)
    ok(False, "con 3 jugadores no sortea")
except ValueError:
    ok(True, "con 3 jugadores no sortea")

print("\n2. Crear desde el formulario")
with a.app_context():
    o = Organizador(nombre="Club Popcorn", slug="club-popcorn-x", email="popcorn@example.test",
                    clave_hash=generate_password_hash("x"), aprobado=True, datos_bancarios="alias.club", plan="pago")
    db.session.add(o); db.session.commit()
    org = o.id
c = a.test_client()
with c.session_transaction() as s:
    s["torneo_org_id"] = org
r = c.post("/torneos/panel/nueva", data={"deporte": "Tenis", "tipo": "popcorn", "nombre": "Popcorn de tenis",
                                         "cat_elegida_0": "Libre", "cat_modalidad_0": "dobles", "cat_cupo_0": "sin"})
ok(r.status_code == 200 and errores(r), f"popcorn de tenis no ({errores(r)})")
# sin elegir modalidad (en popcorn queda oculta): se guarda como singles
r = c.post("/torneos/panel/nueva", data={"deporte": "Pickleball", "tipo": "popcorn", "nombre": "Popcorn del Jueves",
                                         "precio": "0", "cat_elegida_0": "Mixto 3.5", "cat_cupo_0": "sin"})
ok(r.status_code == 302, f"crear popcorn ({r.status_code} {errores(r)})")
with a.app_context():
    comp = Competencia.query.filter_by(nombre="Popcorn del Jueves").first()
    cid, slug, cat = comp.id, comp.slug, comp.categorias[0].id
    ok(comp.tipo == "popcorn" and comp.categorias[0].modalidad == "singles", "tipo popcorn y categoría individual")
c.post(f"/torneos/panel/{cid}/estado", data={"accion": "abrir"})
for n in range(9):
    d = {"categoria": str(cat), "dni": f"3400{n:04d}", "celular": f"115300{n:04d}", "nombre": f"Jugador{n}",
         "apellido": f"Pop{n}", "email": f"pop{n}@example.test", "acepto": "1"}
    r = a.test_client().post(f"/torneos/{slug}/inscripcion", data=d, content_type="multipart/form-data")
    if r.status_code != 302:
        ok(False, f"inscribir {n}: {errores(r)}")
        break
else:
    ok(True, "9 jugadores se anotan solos")

print("\n3. Rondas y resultados")
r = c.get(f"/torneos/panel/{cid}")
html = r.get_data(as_text=True)
ok(r.status_code == 200 and "Sortear la primera ronda" in html, "el panel ofrece sortear la primera ronda")
r = c.post(f"/torneos/panel/{cid}/popcorn/{cat}/sortear", data={"canchas": "2"})
with a.app_context():
    rs = popcorn.rondas(db.session.get(Categoria, cat))
ok(len(rs) == 1 and len(rs[0]["canchas"]) == 2 and len(rs[0]["descansan"]) == 1, "ronda 1: 2 canchas y 1 descansa")
antes = rs[0]
c.post(f"/torneos/panel/{cid}/popcorn/{cat}/sortear", data={"canchas": "2", "mezclar": "1"})
with a.app_context():
    rs = popcorn.rondas(db.session.get(Categoria, cat))
ok(len(rs) == 1, "volver a sortear reemplaza la ronda (no agrega otra)")
r = c.post(f"/torneos/panel/{cid}/popcorn/{cat}/sortear", data={"canchas": "2"})
ok("error=" in r.headers.get("Location", ""), "no sortea la siguiente con games sin cargar")
r = c.post(f"/torneos/panel/{cid}/popcorn/{cat}/resultado", data={"ronda": "1", "cancha": "1", "res": "11-7 11-5"})
ok("error=" in r.headers.get("Location", ""), "rechaza más de un game")
r = c.post(f"/torneos/panel/{cid}/popcorn/{cat}/resultado", data={"ronda": "1", "cancha": "1", "res": "11-10"})
ok("error=" in r.headers.get("Location", ""), "rechaza 11-10")
c.post(f"/torneos/panel/{cid}/popcorn/{cat}/resultado", data={"ronda": "1", "cancha": "1", "res": "11-7"})
c.post(f"/torneos/panel/{cid}/popcorn/{cat}/resultado", data={"ronda": "1", "cancha": "2", "res": "9-11"})
r = c.post(f"/torneos/panel/{cid}/popcorn/{cat}/sortear", data={"canchas": "2"})
with a.app_context():
    categoria = db.session.get(Categoria, cat)
    rs = popcorn.rondas(categoria)
    ok(len(rs) == 2, "con todo cargado sortea la ronda 2")
    ok(not set(rs[0]["descansan"]) & set(rs[1]["descansan"]), "el que descansó juega la ronda 2")
    t = popcorn.tabla(categoria)
    g1 = set(rs[0]["canchas"][0]["a"])
    arriba = [f for f in t if f["insc"].id in g1]
    ok(len(t) == 9 and all(f["pg"] == 1 and f["dif"] == 4 for f in arriba), "los que ganaron 11-7 suman 1 y +4")
    ok(t[0]["pg"] == 1 and t[0]["dif"] == 4, f"la tabla arranca con un ganador 11-7 ({t[0]['pg']}, {t[0]['dif']})")

print("\n4. Páginas")
r = c.get(f"/torneos/panel/{cid}")
html = r.get_data(as_text=True)
ok(r.status_code == 200 and "Ronda 2" in html and "Rondas anteriores" in html and "±P" in html, "panel con ronda 2, anteriores y tabla")
r = a.test_client().get(f"/torneos/{slug}")
html = r.get_data(as_text=True)
ok(r.status_code == 200 and "Ronda 2" in html and "Cancha 1" in html and "±P" in html, "página pública con la ronda y la tabla")
r = c.post(f"/torneos/panel/{cid}/estado", data={"accion": "finalizar"})
with a.app_context():
    ok(db.session.get(Competencia, cid).estado == "finalizada", "terminar el round robin")

print("\nRESUMEN:", "todo bien" if not FALLAS else f"{len(FALLAS)} fallas")
for f in FALLAS:
    print("  -", f)
print("DB", tmp)
