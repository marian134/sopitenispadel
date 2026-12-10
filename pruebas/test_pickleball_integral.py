"""Prueba integral de pickleball, como la usaría un club, sobre una copia de la base.

A) Torneo con zonas + llave (cuenta paga, con precio): crear desde el formulario,
   publicar, inscripciones con comprobante (dobles y singles), pagos, cerrar,
   zonas, grilla de canchas, resultados (organizador, jugadores, disputa, W.O.,
   abandono), llave al mejor de 3 hasta la final, podio, páginas y Excel.
B) Round robin popcorn (cuenta gratis, sin precio): 13 jugadores, 3 canchas,
   6 rondas, uno que se anota tarde, una baja, tabla y terminar.
"""
import io, os, random, re, shutil, sys, tempfile
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = os.path.join(tempfile.mkdtemp(), "prueba.db")
shutil.copy(os.path.join(RAIZ, "instance", "tienda.db"), tmp)
os.environ["DATABASE_URL"] = "sqlite:///" + tmp.replace("\\", "/")
os.environ["TORNEOS_PUBLICO"] = "1"
os.chdir(RAIZ); sys.path.insert(0, RAIZ)

import app as m
from models import db
from torneos.models import Organizador, Competencia, Categoria, Partido, Inscripcion, Cobro, PAGO_CONFIRMADO
from torneos import cuadro as cdr, grilla as grl, popcorn
from werkzeug.security import generate_password_hash

a = m.app
a.config["WTF_CSRF_ENABLED"] = False
FALLAS = []
N = [0]


def ok(cond, que):
    print(("  ok  " if cond else "  FALLA ") + que)
    if not cond:
        FALLAS.append(que)


def errores(r):
    return re.findall(r'tn-error"[^>]*>([^<]*)', r.get_data(as_text=True))


def loc(r):
    return r.headers.get("Location", "")


def nuevo_org(slug, plan):
    with a.app_context():
        o = Organizador(nombre="Club " + slug, slug=slug, email=f"{slug}@example.test",
                        clave_hash=generate_password_hash("x"), aprobado=True, datos_bancarios="alias.club", plan=plan)
        db.session.add(o); db.session.commit()
        return o.id


def cliente(org_id):
    c = a.test_client()
    with c.session_transaction() as s:
        s["torneo_org_id"] = org_id
    return c


def inscribir(slug, cat, pareja=True, comprobante=True):
    N[0] += 1
    n = N[0]
    d = {"categoria": str(cat), "dni": f"3500{n:04d}", "celular": f"115400{n:04d}", "nombre": "Juan",
         "apellido": f"Pick{n}", "email": f"pk{n}@example.test", "acepto": "1"}
    if pareja:
        d.update({"dni2": f"4500{n:04d}", "celular2": f"116400{n:04d}", "nombre2": "Pedro",
                  "apellido2": f"Ball{n}", "email2": f"pb{n}@example.test"})
    if comprobante:
        d["comprobante"] = (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 200), "comprobante.png")
    return a.test_client().post(f"/torneos/{slug}/inscripcion", data=d, content_type="multipart/form-data")


def partidos(**filtro):
    with a.app_context():
        return [(p.id, p.lado_a_id, p.lado_b_id, p.estado) for p in
                Partido.query.filter_by(**filtro).order_by(Partido.id).all()]


def resultado(c, pid, sets):
    return c.post(f"/torneos/panel/partido/{pid}", data={"accion": "resultado", "sets": sets})


# =====================================================================
print("\nA0. Alta del club")
for u in ("/torneos/", "/torneos/organizar", "/torneos/organizar?deporte=tenis"):
    ok(a.test_client().get(u).status_code == 200, f"{u} abre")
r = a.test_client().post("/torneos/organizar", data={"nombre": "Club Alta Integral", "email": "alta-integral@example.test",
                                                    "whatsapp": "1155559999", "clave": "clave-larga-1", "clave2": "clave-larga-1"})
ok(r.status_code == 302 and "/torneos/panel" in loc(r), f"un club crea su cuenta ({r.status_code} {errores(r)})")

for u in ("/torneos/?deporte=pickleball", "/torneos/organizar?deporte=pickleball"):
    h = a.test_client().get(u).get_data(as_text=True)
    ok('data-elegido="pickleball"' in h and 'data-elegir="pickleball"' in h and "round robin social" in h,
       f"{u}: la página para clubes muestra la versión pickleball")
h = a.test_client().get("/torneos/").get_data(as_text=True)
ok('data-elegir="pickleball"' in h and 'data-elegido="padel"' in h, "la portada ofrece pickleball en el selector")
cp = a.test_client()
r = cp.post("/torneos/organizar", data={"nombre": "Club Pickle Alta", "email": "pickle-alta@example.test", "deporte": "pickleball",
                                       "whatsapp": "1155557777", "clave": "clave-larga-1", "clave2": "clave-larga-1"})
h = cp.get("/torneos/panel/nueva").get_data(as_text=True)
ok(re.search(r'value="Pickleball"\s+checked', h) is not None, "alta desde la versión pickleball: el primer torneo ya viene en Pickleball")

print("\nA1. Crear el torneo desde el formulario")
org = nuevo_org("club-pickle-integral", "pago")
c = cliente(org)
r = c.get("/torneos/panel/nueva")
ok(r.status_code == 200 and 'value="Pickleball"' in r.get_data(as_text=True), "formulario con pickleball")
datos = {"deporte": "Pickleball", "tipo": "cuadro", "nombre": "Open Pickleball Integral", "sede": "Club de prueba",
         "localidad": "Quilmes", "precio": "10000", "fecha_inicio": "2026-12-19", "fecha_fin": "2026-12-20",
         "cat_elegida_0": "Mixto 3.5", "cat_modalidad_0": "dobles", "cat_cupo_0": "16",
         "cat_elegida_1": "Masculino 4.0", "cat_modalidad_1": "singles", "cat_cupo_1": "sin"}
r = c.post("/torneos/panel/nueva", data=datos)
ok(r.status_code == 302, f"crear ({r.status_code} {errores(r)})")
with a.app_context():
    comp = Competencia.query.filter_by(nombre="Open Pickleball Integral").first()
    cid, slug = comp.id, comp.slug
    cats = sorted(comp.categorias, key=lambda x: x.orden)
    mixto, single = cats[0].id, cats[1].id
    ok(comp.tipo == "cuadro" and comp.deporte == "Pickleball", "torneo de pickleball con cuadro")
    ok(cats[0].modalidad == "dobles" and cats[1].modalidad == "singles", "una categoría de dobles y otra de singles")
r = c.get(f"/torneos/panel/{cid}/editar")
ok(r.status_code == 200 and "Mixto 3.5" in r.get_data(as_text=True), "editar datos y categorías")
r = c.post(f"/torneos/panel/{cid}/estado", data={"accion": "abrir"})
ok(r.status_code == 302, "publicar")
r = a.test_client().get(f"/torneos/{slug}")
h = r.get_data(as_text=True)
ok(r.status_code == 200 and "Mixto 3.5" in h and "Masculino 4.0" in h, "página pública con las dos categorías")
r = a.test_client().get("/torneos/")
ok(r.status_code == 200, "listado de torneos")

print("\nA2. Inscripciones y pagos")
hechas = sum(1 for _ in range(10) if inscribir(slug, mixto).status_code == 302)
ok(hechas == 10, f"10 parejas en Mixto 3.5 ({hechas})")
hechas = sum(1 for _ in range(5) if inscribir(slug, single, pareja=False).status_code == 302)
ok(hechas == 5, f"5 jugadores en Masculino 4.0 ({hechas})")
r = inscribir(slug, single, pareja=False, comprobante=False)
ok(r.status_code == 200, f"sin comprobante en un torneo pago no entra ({errores(r)})")
with a.app_context():
    ins_m = [i.id for i in Inscripcion.query.filter_by(categoria_id=mixto).order_by(Inscripcion.id)]
    ins_s = [i.id for i in Inscripcion.query.filter_by(categoria_id=single).order_by(Inscripcion.id)]
    enlace_pendiente = db.session.get(Inscripcion, ins_m[-1]).jugador1.enlace
r = a.test_client().get(f"/torneos/jugador/{enlace_pendiente}")
ok(r.status_code == 200, "el jugador ve su enlace con el pago pendiente")
for i in ins_m[:9] + ins_s:
    c.post(f"/torneos/panel/inscripcion/{i}", data={"accion": "confirmar"})
c.post(f"/torneos/panel/inscripcion/{ins_m[9]}", data={"accion": "rechazar"})
with a.app_context():
    ok(sum(1 for i in Inscripcion.query.filter_by(categoria_id=mixto) if i.estado_pago == PAGO_CONFIRMADO) == 9,
       "9 parejas con pago confirmado, 1 rechazada")

print("\nA3. Cerrar, zonas y grilla")
r = c.post(f"/torneos/panel/{cid}/estado", data={"accion": "cerrar"})
ok(r.status_code == 302, "cerrar la inscripción")
for cat in (mixto, single):
    r = c.post(f"/torneos/panel/{cid}/zonas/{cat}/armar")
    ok(r.status_code == 302 and "error" not in loc(r), f"armar zonas de la categoría {cat} ({loc(r)[:90]})")
with a.app_context():
    zm = sorted({i.zona for i in Inscripcion.query.filter_by(categoria_id=mixto) if i.zona})
    zs = sorted({i.zona for i in Inscripcion.query.filter_by(categoria_id=single) if i.zona})
    print("     zonas Mixto:", zm, " zonas Masculino:", zs)
    ok(len([i for i in Inscripcion.query.filter_by(categoria_id=mixto) if i.zona]) == 9, "solo las 9 pagas entran a las zonas")
r = c.post(f"/torneos/panel/{cid}/grilla/config", data={"dia": "2026-12-19", "canchas": "4", "turno": "45",
                                                       "desde": "09:00", "hasta": "21:00", "descanso": "15"})
ok(r.status_code == 302, "configurar la grilla (4 canchas, turnos de 45')")
r = c.post(f"/torneos/panel/{cid}/grilla/ordenar", data={"dia": "2026-12-19"})
with a.app_context():
    comp = db.session.get(Competencia, cid)
    zona = Partido.query.filter_by(competencia_id=cid, cuadro="zona").all()
    ok(all(p.fecha_hora for p in zona), f"todos los partidos de zona con horario ({sum(1 for p in zona if p.fecha_hora)}/{len(zona)})")
    ok(not grl.conflictos(comp), f"sin choques de horario ({grl.conflictos(comp)})")
ok(c.get(f"/torneos/panel/{cid}/grilla?dia=2026-12-19").status_code == 200, "grilla del organizador")
ok(a.test_client().get(f"/torneos/{slug}/horarios?dia=2026-12-19").status_code == 200, "horarios públicos")

print("\nA4. Resultados de zonas")
zona_ids = partidos(competencia_id=cid, cuadro="zona")
# a) un jugador carga un game y el rival confirma
pid, la, lb, _ = zona_ids[0]
with a.app_context():
    ea, eb = db.session.get(Inscripcion, la).jugador2.enlace, db.session.get(Inscripcion, lb).jugador1.enlace
r = a.test_client().post(f"/torneos/jugador/{ea}/resultado", data={"partido": pid, "s1a": "11", "s1b": "8"})
ok("msj=resultado" in loc(r), f"el compañero carga 11-8 ({loc(r)[:90]})")
r = a.test_client().post(f"/torneos/jugador/{eb}/confirmar", data={"partido": pid, "accion": "confirmar"})
with a.app_context():
    p = db.session.get(Partido, pid)
    ok(p.estado == "jugado" and p.ganador_id == la, "el rival confirma y gana el que cargó")
# b) cargan distinto: disputa y la resuelve el organizador
pid, la, lb, _ = zona_ids[1]
with a.app_context():
    ea, eb = db.session.get(Inscripcion, la).jugador1.enlace, db.session.get(Inscripcion, lb).jugador1.enlace
a.test_client().post(f"/torneos/jugador/{ea}/resultado", data={"partido": pid, "s1a": "11", "s1b": "9"})
a.test_client().post(f"/torneos/jugador/{eb}/resultado", data={"partido": pid, "s1a": "11", "s1b": "9"})
with a.app_context():
    ok(db.session.get(Partido, pid).estado == "en_disputa", "dos cargas distintas quedan en disputa")
resultado(c, pid, "13-11")
with a.app_context():
    ok(db.session.get(Partido, pid).estado == "jugado", "el organizador la resuelve con 13-11")
# c) jugador carga mal: un score de tenis
pid, la, lb, _ = zona_ids[2]
with a.app_context():
    ea = db.session.get(Inscripcion, la).jugador1.enlace
r = a.test_client().post(f"/torneos/jugador/{ea}/resultado", data={"partido": pid, "s1a": "6", "s1b": "4", "s2a": "6", "s2b": "3"})
ok("error_texto" in loc(r), "el jugador no puede cargar un score de tenis")
# d) W.O. y abandono
c.post(f"/torneos/panel/partido/{pid}", data={"accion": "wo_b"})
with a.app_context():
    ok(db.session.get(Partido, pid).estado == "wo", "W.O.")
pid = zona_ids[3][0]
c.post(f"/torneos/panel/partido/{pid}", data={"accion": "abandono_a", "parcial": "7-4"})
with a.app_context():
    ok(db.session.get(Partido, pid).estado == "jugado", "abandono con 7-4")
# e) el resto lo carga el organizador
for k, (pid, la, lb, est) in enumerate(zona_ids[4:]):
    r = resultado(c, pid, ["11-5", "9-11", "11-9", "15-13"][k % 4])
    if "error" in loc(r):
        ok(False, f"cargar zona {pid}: {loc(r)[:120]}")
with a.app_context():
    pend = [p.id for p in Partido.query.filter_by(competencia_id=cid, cuadro="zona") if p.estado not in ("jugado", "wo")]
    ok(not pend, f"todas las zonas jugadas (faltan {pend})")
r = a.test_client().get(f"/torneos/{slug}")
h = r.get_data(as_text=True)
ok(r.status_code == 200 and "±P" in h and "Zona 1" in h, "tablas de zonas públicas con ±P")

print("\nA5. Llave hasta la final")
for cat in (mixto, single):
    r = c.post(f"/torneos/panel/{cid}/zonas/{cat}/pasar")
    ok("error" not in loc(r), f"pasar los clasificados de la categoría {cat} ({loc(r)[:90]})")
for cat in (mixto, single):
    for vuelta in range(8):
        abiertos = [x for x in partidos(categoria_id=cat, cuadro="principal") if x[3] == "agendado" and x[1] and x[2]]
        if not abiertos:
            break
        for k, (pid, la, lb, _) in enumerate(abiertos):
            r = resultado(c, pid, "11-8 8-11 11-6" if k % 2 == 0 else "11-4 11-7")
            if "error" in loc(r):
                ok(False, f"llave {pid}: {loc(r)[:120]}")
with a.app_context():
    for cat in (mixto, single):
        co = db.session.get(Categoria, cat)
        camp = cdr.campeon(co)
        ok(camp is not None, f"campeón en {co.nombre}: {camp.jugador1.apellido if camp else '-'}")
r = a.test_client().get(f"/torneos/{slug}")
h = r.get_data(as_text=True)
ok(r.status_code == 200 and ("Campe" in h or "🏆" in h), "podio en la página pública")
r = c.get(f"/torneos/panel/{cid}")
ok(r.status_code == 200 and "Torneo de pickleball" in r.get_data(as_text=True), "panel al terminar")
r = c.get(f"/torneos/panel/{cid}/excel")
ok(r.status_code == 200 and len(r.data) > 1000, f"bajar en Excel ({r.status_code}, {len(r.data)} bytes)")
with a.app_context():
    enlaces = [i.jugador1.enlace for i in Inscripcion.query.filter(Inscripcion.categoria_id.in_([mixto, single]))]
ok(all(a.test_client().get(f"/torneos/jugador/{e}").status_code == 200 for e in enlaces), "las páginas de todos los jugadores")
with a.app_context():
    ok(Cobro.query.filter_by(competencia_id=cid).first() is not None, "se generó el cobro del plan pago")

# =====================================================================
print("\nB1. Round robin popcorn en una cuenta gratis")
org2 = nuevo_org("club-popcorn-integral", "gratis")
c2 = cliente(org2)
r = c2.post("/torneos/panel/nueva", data={"deporte": "Pickleball", "tipo": "popcorn", "nombre": "Popcorn Integral",
                                          "precio": "0", "fecha_inicio": "2026-12-18",
                                          "cat_elegida_0": "Libre", "cat_cupo_0": "sin"})
ok(r.status_code == 302, f"crear el round robin ({errores(r)})")
with a.app_context():
    comp2 = Competencia.query.filter_by(nombre="Popcorn Integral").first()
    cid2, slug2, cat2 = comp2.id, comp2.slug, comp2.categorias[0].id
c2.post(f"/torneos/panel/{cid2}/estado", data={"accion": "abrir"})
hechas = sum(1 for _ in range(13) if inscribir(slug2, cat2, pareja=False, comprobante=False).status_code == 302)
ok(hechas == 13, f"13 jugadores se anotan solos, sin pagar ({hechas})")
r = c2.get(f"/torneos/panel/{cid2}")
ok("pagos para revisar" not in r.get_data(as_text=True), "sin pagos para revisar")

print("\nB2. Rondas")
random.seed(7)


def jugar_ronda(numero):
    with a.app_context():
        rs = popcorn.rondas(db.session.get(Categoria, cat2))
    for k in range(len(rs[-1]["canchas"])):
        pa = 11
        pb = random.choice([3, 5, 7, 9])
        if random.random() < 0.5:
            pa, pb = pb, pa
        r = c2.post(f"/torneos/panel/{cid2}/popcorn/{cat2}/resultado",
                    data={"ronda": str(numero), "cancha": str(k + 1), "res": f"{pa}-{pb}"})
        if "error" in loc(r):
            ok(False, f"cargar ronda {numero} cancha {k + 1}: {loc(r)[:120]}")


for numero in range(1, 7):
    r = c2.post(f"/torneos/panel/{cid2}/popcorn/{cat2}/sortear", data={"canchas": "3"})
    if "error" in loc(r):
        ok(False, f"sortear ronda {numero}: {loc(r)[:120]}")
    if numero == 2:
        # uno que llega tarde y otro que se va
        r = inscribir(slug2, cat2, pareja=False, comprobante=False)
        ok(r.status_code == 302, "uno se anota con el round robin empezado")
        with a.app_context():
            ultimo = Inscripcion.query.filter_by(categoria_id=cat2).order_by(Inscripcion.id.desc()).first().id
            primero = Inscripcion.query.filter_by(categoria_id=cat2).order_by(Inscripcion.id).first().id
        c2.post(f"/torneos/panel/inscripcion/{primero}", data={"accion": "baja"})
    jugar_ronda(numero)
with a.app_context():
    categoria = db.session.get(Categoria, cat2)
    rs = popcorn.rondas(categoria)
    ok(len(rs) == 6 and all(popcorn.ronda_completa(r) for r in rs), "6 rondas jugadas")
    ok(all(len(r["canchas"]) == 3 for r in rs), "3 canchas en cada ronda")
    en = lambda r, i: i in [x for cc in r["canchas"] for x in cc["a"] + cc["b"]] + r["descansan"]  # noqa: E731
    ok(not en(rs[1], ultimo) and en(rs[2], ultimo), "el que llegó tarde entra en la ronda 3")
    ok(en(rs[1], primero) and not any(en(r, primero) for r in rs[2:]), "el que se dio de baja deja de jugar")
    compas = {}
    for r in rs:
        for cc in r["canchas"]:
            for lado in (cc["a"], cc["b"]):
                compas[frozenset(lado)] = compas.get(frozenset(lado), 0) + 1
    ok(max(compas.values()) == 1, f"nadie repitió compañero en 6 rondas (máximo {max(compas.values())})")
    for r1, r2 in zip(rs, rs[1:]):
        if set(r1["descansan"]) & set(r2["descansan"]):
            ok(False, "alguien descansó dos rondas seguidas")
            break
    else:
        ok(True, "nadie descansó dos rondas seguidas")
    t = popcorn.tabla(categoria)
    ok(sum(f["pg"] for f in t) == 2 * 18 and sum(f["dif"] for f in t) == 0, "la tabla cierra: 36 victorias y ±P suma 0")
    ok(all(t[k]["pg"] >= t[k + 1]["pg"] for k in range(len(t) - 1)), "tabla ordenada por ganados")
    print("     podio:", ", ".join(f"{f['insc'].jugador1.apellido} ({f['pg']}G {f['dif']:+d})" for f in t[:3]))
r = a.test_client().get(f"/torneos/{slug2}")
h = r.get_data(as_text=True)
ok(r.status_code == 200 and "Ronda 6" in h and "±P" in h, "página pública con la última ronda y la tabla")
r = c2.post(f"/torneos/panel/{cid2}/estado", data={"accion": "finalizar"})
with a.app_context():
    ok(db.session.get(Competencia, cid2).estado == "finalizada", "terminar el round robin")
    ok(Cobro.query.filter_by(competencia_id=cid2).first() is None, "cuenta gratis: no se genera cobro")
r = c2.post(f"/torneos/panel/{cid2}/popcorn/{cat2}/sortear", data={"canchas": "3"})
with a.app_context():
    ok(len(popcorn.rondas(db.session.get(Categoria, cat2))) == 6, "terminado, no se sortean más rondas")
r = c2.get(f"/torneos/panel/{cid2}")
ok(r.status_code == 200 and "Sortear" not in r.get_data(as_text=True), "panel terminado sin botón de sortear")

# =====================================================================
print("\nC. Pickleball para cualquier club con cuenta (como en la web: Torneos público y palabra cargada)")
os.environ["TORNEOS_LLAVE"] = "pelotita"
try:
    org3 = nuevo_org("club-sin-llave", "pago")
    r = cliente(org3).get("/torneos/panel/nueva")
    ok('value="Pickleball"' in r.get_data(as_text=True), "un club logueado ve pickleball sin la palabra secreta")
    r = a.test_client().get(f"/torneos/{slug}")
    ok(r.status_code == 200, "la página de un torneo de pickleball se ve para los jugadores")
    os.environ["TORNEOS_PICKLEBALL"] = "0"
    c3 = cliente(org3)
    r = c3.get("/torneos/panel/nueva")
    ok('value="Pickleball"' not in r.get_data(as_text=True), "con TORNEOS_PICKLEBALL=0 se esconde")
    r = c3.post("/torneos/panel/nueva", data={"deporte": "Pickleball", "tipo": "cuadro", "nombre": "Pickle colado",
                                              "cat_elegida_0": "Libre", "cat_modalidad_0": "dobles", "cat_cupo_0": "sin"})
    with a.app_context():
        ok(not Competencia.query.filter_by(nombre="Pickle colado").first(), "escondido, no se puede crear a mano")
finally:
    os.environ.pop("TORNEOS_LLAVE", None)
    os.environ.pop("TORNEOS_PICKLEBALL", None)

print("\nD. Cuenta nueva: aviso a SOPI")
cn = a.test_client()
r = cn.post("/torneos/organizar", data={"nombre": "Club Aviso", "email": "aviso@example.test", "whatsapp": "1155558888",
                                        "clave": "clave-larga-1", "clave2": "clave-larga-1"})
r = cn.get("/torneos/panel?bienvenida=1")
h = r.get_data(as_text=True)
ok(r.status_code == 200 and "Cuenta en revisión" in h and "Avisale a SOPI por WhatsApp" in h and "wa.me/5491128321531" in h,
   "la cuenta nueva ve el botón para avisarle a SOPI por WhatsApp")
ok('value="Pickleball"' in cn.get("/torneos/panel/nueva").get_data(as_text=True), "la cuenta nueva ya ve pickleball")

print("\nRESUMEN:", "todo bien" if not FALLAS else f"{len(FALLAS)} fallas")
for f in FALLAS:
    print("  -", f)
print("DB", tmp)
