"""Torneo de pickleball sobre una copia de la base: games a 11 con 2 de diferencia,
round robin (zonas de 4) + llave, carga del organizador y de los jugadores,
tabla con diferencia de games y de puntos. Y que tenis y pádel sigan igual."""
import io, os, re, shutil, sys, tempfile
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = os.path.join(tempfile.mkdtemp(), "prueba.db")
shutil.copy(os.path.join(RAIZ, "instance", "tienda.db"), tmp)
os.environ["DATABASE_URL"] = "sqlite:///" + tmp.replace("\\", "/")
os.environ["TORNEOS_PUBLICO"] = "1"
os.chdir(RAIZ); sys.path.insert(0, RAIZ)

import app as m
from models import db
from torneos.models import Organizador, Competencia, Partido, Inscripcion
from torneos import zonas as zns, deporte as dep
from torneos.escalera import leer_games_pickleball, leer_resultado, leer_sets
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


def no_vale(texto):
    try:
        leer_games_pickleball(texto)
        return False
    except ValueError:
        return True


print("\n1. Resultados válidos e inválidos")
ok(leer_games_pickleball("11-7 9-11 11-5") == [(11, 7), (9, 11), (11, 5)], "al mejor de 3")
ok(leer_games_pickleball("11-8") == [(11, 8)], "al mejor de 1")
ok(leer_games_pickleball("11-3 13-11") == [(11, 3), (13, 11)], "game alargado por 2 (13-11)")
ok(leer_games_pickleball("15-10 21-19") == [(15, 10), (21, 19)], "games a 15 y a 21")
for malo, que in (("11-10", "sin 2 de diferencia"), ("9-5", "no llega a 11"), ("14-9", "pasado de 11 por más de 2"),
                  ("11-7 5-11", "1 a 1 sin tercero"), ("11-7 11-5 11-3", "tercer game después de un 2-0"),
                  ("11-7 11-5 11-3 11-2", "4 games"), ("6-4 6-3", "score de tenis")):
    ok(no_vale(malo), f"rechaza {malo} ({que})")
ok(leer_sets("6-4 6-3") == [(6, 4), (6, 3)], "tenis sigue igual")
ok(dep.es_padel(None) and dep.es_padel("Pádel") and not dep.es_padel("Pickleball") and not dep.es_padel("Tenis"),
   "es_padel: pádel / sin dato sí, tenis y pickleball no")
ok(dep.normal("pickleball") == dep.PICKLEBALL, "normal('pickleball')")

print("\n2. Crear el torneo desde el formulario")
with a.app_context():
    o = Organizador(nombre="Club Pickle", slug="club-pickle-x", email="pickle@example.test",
                    clave_hash=generate_password_hash("x"), aprobado=True, datos_bancarios="alias.club", plan="pago")
    db.session.add(o); db.session.commit()
    org = o.id
c = a.test_client()
with c.session_transaction() as s:
    s["torneo_org_id"] = org
r = c.get("/torneos/panel/nueva")
html = r.get_data(as_text=True)
ok(r.status_code == 200 and 'value="Pickleball"' in html and "Masculino 3.5" in html, "el formulario ofrece pickleball y sus categorías")
r = c.post("/torneos/panel/nueva", data={"deporte": "Pickleball", "tipo": "escalera", "nombre": "Escalera Pickle",
                                         "cat_elegida_0": "Mixto 3.5", "cat_modalidad_0": "dobles", "cat_cupo_0": "sin"})
ok(r.status_code == 200 and any("pickleball" in e.lower() for e in errores(r)), f"escalera de pickleball no ({errores(r)})")
datos = {"deporte": "Pickleball", "tipo": "cuadro", "nombre": "Open Pickleball Prueba", "sede": "Club", "localidad": "Quilmes",
         "precio": "0", "fecha_inicio": "2026-12-12", "fecha_fin": "2026-12-13",
         "cat_elegida_0": "Mixto 3.5", "cat_modalidad_0": "dobles", "cat_cupo_0": "sin"}
r = c.post("/torneos/panel/nueva", data=datos)
ok(r.status_code == 302, f"crear torneo de pickleball ({r.status_code} {errores(r)})")
with a.app_context():
    comp = Competencia.query.filter_by(nombre="Open Pickleball Prueba").first()
    cid, slug, cat = comp.id, comp.slug, comp.categorias[0].id
    ok(comp.deporte == "Pickleball", "deporte guardado")
    ok(comp.reglas.get("zonas", {}).get("activo") and comp.reglas["zonas"]["tamano"] == 4, "arranca con zonas de 4")
    ok(comp.reglas["zonas"]["puntos"]["bonus_set"] == 0 and comp.reglas["zonas"]["puntos"]["gana"] == 1,
       "tabla por partidos ganados, sin bonus")
    ok(comp.reglas.get("grilla", {}).get("turno") == 45, "turnos de 45 minutos")
    ok(comp.categorias[0].modalidad == "dobles", "categoría de dobles")
c.post(f"/torneos/panel/{cid}/estado", data={"accion": "abrir"})
r = a.test_client().get(f"/torneos/{slug}")
ok(r.status_code == 200 and "Mixto 3.5" in r.get_data(as_text=True), "página pública")

print("\n3. Inscripciones y zonas")
for n in range(8):
    d = {"categoria": str(cat), "dni": f"3300{n:04d}", "celular": f"115200{n:04d}", "nombre": "Ana",
         "apellido": f"Pick{n}", "email": f"pa{n}@example.test", "dni2": f"4300{n:04d}", "celular2": f"116200{n:04d}",
         "nombre2": "Beto", "apellido2": f"Ball{n}", "email2": f"pb{n}@example.test", "acepto": "1"}
    r = a.test_client().post(f"/torneos/{slug}/inscripcion", data=d, content_type="multipart/form-data")
    if r.status_code != 302:
        ok(False, f"inscribir pareja {n}: {errores(r)}")
        break
with a.app_context():
    ins = [i.id for i in Inscripcion.query.filter_by(categoria_id=cat).all()]
ok(len(ins) == 8, f"8 parejas anotadas ({len(ins)})")
c.post(f"/torneos/panel/{cid}/estado", data={"accion": "cerrar"})
r = c.post(f"/torneos/panel/{cid}/zonas/{cat}/armar")
ok(r.status_code == 302 and "error" not in r.headers.get("Location", ""), f"armar zonas ({r.headers.get('Location', '')[:100]})")
with a.app_context():
    zona = [(p.id, p.lado_a_id, p.lado_b_id) for p in
            Partido.query.filter_by(competencia_id=cid, cuadro="zona").order_by(Partido.id).all()]
ok(len(zona) == 12, f"2 zonas de 4: 12 partidos ({len(zona)})")

print("\n4. Resultados")
pid, la, lb = zona[0]
r = c.post(f"/torneos/panel/partido/{pid}", data={"accion": "resultado", "sets": "6-4 6-3"})
ok("error_resultado" in r.headers.get("Location", ""), "el organizador no puede cargar un score de tenis")
r = c.post(f"/torneos/panel/partido/{pid}", data={"accion": "resultado", "sets": "11-7 9-11 11-5"})
with a.app_context():
    p = db.session.get(Partido, pid)
    ok(p.estado == "jugado" and p.ganador_id == la, "11-7 9-11 11-5: gana A")
pid, la, lb = zona[1]
with a.app_context():
    from datetime import datetime
    for x in (zona[1][0], zona[3][0]):   # con horario fijado, los jugadores pueden cargar
        db.session.get(Partido, x).fecha_hora = datetime(2026, 12, 12, 10, 0)
        db.session.get(Partido, x).cancha = "1"
    db.session.commit()
    ea = db.session.get(Inscripcion, la).jugador1.enlace
    eb = db.session.get(Inscripcion, lb).jugador1.enlace
r = a.test_client().post(f"/torneos/jugador/{ea}/resultado", data={"partido": pid, "s1a": "11", "s1b": "4"})
ok("msj=resultado" in r.headers.get("Location", ""), f"el jugador carga un solo game ({r.headers.get('Location', '')[:100]})")
r = a.test_client().post(f"/torneos/jugador/{eb}/confirmar", data={"partido": pid, "accion": "confirmar"})
with a.app_context():
    p = db.session.get(Partido, pid)
    ok(p.estado == "jugado" and p.ganador_id == la, "la rival confirma y queda jugado")
pid, la, lb = zona[2]
c.post(f"/torneos/panel/partido/{pid}", data={"accion": "wo_b"})

print("\n5. Tabla")
with a.app_context():
    comp = db.session.get(Competencia, cid)
    miembros = Inscripcion.query.filter_by(categoria_id=cat).all()
    # cada partido por separado: el tercer game (11-5) no se toma como súper tie-break
    f0 = zns._filas(comp, [db.session.get(Partido, zona[0][0])], miembros)[zona[0][1]]
    ok(f0["sets_g"] == 2 and f0["sets_p"] == 1, f"games ganados/perdidos del 11-7 9-11 11-5 ({f0['sets_g']}-{f0['sets_p']})")
    ok(f0["games_g"] == 31 and f0["games_p"] == 23, f"puntos sin súper tie-break ({f0['games_g']}-{f0['games_p']})")
    fwo = zns._filas(comp, [db.session.get(Partido, zona[2][0])], miembros)[zona[2][1]]
    ok(fwo["sets_g"] == 1 and fwo["games_g"] == 11, f"W.O. cuenta 11-0 ({fwo['sets_g']} games, {fwo['games_g']} puntos)")
    ok(f0["total"] == 1, f"ganar suma 1 y el que pierde no suma bonus ({f0['total']})")
r = c.get(f"/torneos/panel/{cid}")
html = r.get_data(as_text=True)
ok(r.status_code == 200 and "±P" in html and "Torneo de pickleball" in html and 'title="Bonus' not in html,
   "panel con tabla ±G/±P y sin columna de bonus")
r = c.get(f"/torneos/panel/{cid}/opciones")
ok(r.status_code == 200 and "Formato Open" not in r.get_data(as_text=True), f"opciones sin el formato Open de tenis ({r.status_code})")
r = a.test_client().get(f"/torneos/{slug}")
html = r.get_data(as_text=True)
ok(r.status_code == 200 and "±P" in html and "súper tie-break" not in html, "página pública con ±P y sin súper tie-break")
with a.app_context():
    enlace = db.session.get(Inscripcion, zona[3][1]).jugador1.enlace
r = a.test_client().get(f"/torneos/jugador/{enlace}")
ok(r.status_code == 200 and "Game 1" in r.get_data(as_text=True), "el jugador ve Game 1/2/3")

print("\nRESUMEN:", "todo bien" if not FALLAS else f"{len(FALLAS)} fallas")
for f in FALLAS:
    print("  -", f)
print("DB", tmp)
