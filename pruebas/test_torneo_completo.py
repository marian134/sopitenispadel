"""Torneo de pádel completo, de la creación al podio, sobre una copia de la base.
Simula lo que pasa de verdad: inscripciones con comprobante, pagos rechazados, bajas,
cupo lleno, DNI repetido, zonas, grilla, resultados del organizador y de las parejas,
W.O., abandono, disputa, cuadro hasta la final y podio."""
import io, os, re, shutil, sys, tempfile
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = os.path.join(tempfile.mkdtemp(), "prueba.db")
shutil.copy(os.path.join(RAIZ, "instance", "tienda.db"), tmp)
os.environ["DATABASE_URL"] = "sqlite:///" + tmp.replace("\\", "/")
os.environ["TORNEOS_PUBLICO"] = "1"
os.chdir(RAIZ); sys.path.insert(0, RAIZ)

import app as m
from models import db
from torneos.models import (Organizador, Competencia, Partido, Inscripcion, Jugador,
                            PAGO_CONFIRMADO, PAGO_RECHAZADO)
from torneos import grilla as grl, cuadro as cdr, zonas as zns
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


def crear_torneo(c, nombre, precio, cats):
    datos = {"tipo": "cuadro", "nombre": nombre, "sede": "Club de prueba", "localidad": "Mar del Plata",
             "precio": str(precio), "fecha_inicio": "2026-12-12", "fecha_fin": "2026-12-14"}
    for k, (cat, cupo) in enumerate(cats):
        datos[f"cat_elegida_{k}"] = cat
        datos[f"cat_cupo_{k}"] = cupo
    r = c.post("/torneos/panel/nueva", data=datos)
    ok(r.status_code == 302, f"crear '{nombre}' ({r.status_code} {errores(r)})")
    with a.app_context():
        comp = Competencia.query.filter_by(nombre=nombre).first()
        return comp.id, comp.slug, [x.id for x in sorted(comp.categorias, key=lambda x: x.orden)]


N = [0]


def inscribir(slug, cat, comprobante=True, dni=None):
    N[0] += 1
    n = N[0]
    d = {"categoria": str(cat), "dni": dni or f"3200{n:04d}", "celular": f"115100{n:04d}", "nombre": "Juan",
         "apellido": f"Perez{n}", "email": f"j{n}@example.test", "dni2": f"4200{n:04d}", "celular2": f"116100{n:04d}",
         "nombre2": "Pedro", "apellido2": f"Gomez{n}", "email2": f"p{n}@example.test", "acepto": "1"}
    if comprobante:
        d["comprobante"] = (io.BytesIO(b"\x89PNG\r\n\x1a\n" + b"0" * 200), "comprobante.png")
    r = a.test_client().post(f"/torneos/{slug}/inscripcion", data=d, content_type="multipart/form-data")
    return r


def resultado(c, p_id, sets):
    return c.post(f"/torneos/panel/partido/{p_id}", data={"accion": "resultado", "sets": sets})


def partidos(cid, **filtro):
    with a.app_context():
        return [(p.id, p.lado_a_id, p.lado_b_id, p.estado) for p in
                Partido.query.filter_by(competencia_id=cid, **filtro).order_by(Partido.id).all()]


# ---------------------------------------------------------------- torneo principal
print("\n1. Crear y publicar")
org = nuevo_org("club-completo-x", "pago")
c = cliente(org)
cid, slug, (c6, d7) = crear_torneo(c, "Torneo de Verano Prueba", 20000, [("Caballeros 6ta", "sin"), ("Damas 7ma", "4")])
r = c.post(f"/torneos/panel/{cid}/estado", data={"accion": "abrir"})
ok(r.status_code == 302, "publicar")
r = a.test_client().get(f"/torneos/{slug}")
ok(r.status_code == 200 and "Caballeros 6ta" in r.get_data(as_text=True), "página pública con categorías")

print("\n2. Inscripciones")
for _ in range(11):
    r = inscribir(slug, c6)
    if r.status_code != 302:
        ok(False, f"inscribir en 6ta: {errores(r)}")
        break
else:
    ok(True, "11 parejas en Caballeros 6ta")
for _ in range(4):
    inscribir(slug, d7)
r = inscribir(slug, d7)
ok(r.status_code == 200 and any("lugar" in e.lower() or "cupo" in e.lower() for e in errores(r)),
   f"cupo lleno en Damas 7ma ({errores(r)})")
r = inscribir(slug, c6, dni="32000001")
ok(r.status_code == 200, f"DNI ya anotado en la categoría ({errores(r)})")
r = inscribir(slug, c6, comprobante=False)
ok(r.status_code == 200, f"sin comprobante en torneo pago ({errores(r)})")

print("\n3. Pagos, rechazo y baja")
with a.app_context():
    ins6 = [i.id for i in Inscripcion.query.filter_by(categoria_id=c6).order_by(Inscripcion.id).all()]
    ins7 = [i.id for i in Inscripcion.query.filter_by(categoria_id=d7).order_by(Inscripcion.id).all()]
ok(len(ins6) == 11 and len(ins7) == 4, f"inscriptas 6ta={len(ins6)} 7ma={len(ins7)}")
r = c.get(f"/torneos/panel/{cid}")
ok("15 pagos para revisar" in r.get_data(as_text=True), "aviso de 15 pagos para revisar")
for i in ins6[:9] + ins7:
    c.post(f"/torneos/panel/inscripcion/{i}", data={"accion": "confirmar"})
c.post(f"/torneos/panel/inscripcion/{ins6[9]}", data={"accion": "rechazar"})
c.post(f"/torneos/panel/inscripcion/{ins6[10]}", data={"accion": "baja"})
c.post(f"/torneos/panel/inscripcion/{ins6[0]}", data={"accion": "siembra", "siembra": "1"})
c.post(f"/torneos/panel/inscripcion/{ins6[1]}", data={"accion": "siembra", "siembra": "2"})
with a.app_context():
    ok(db.session.get(Inscripcion, ins6[9]).estado_pago == PAGO_RECHAZADO, "pago rechazado")
    ok(db.session.get(Inscripcion, ins6[10]).baja, "baja")
    enlace_rechazado = db.session.get(Inscripcion, ins6[9]).jugador1.enlace
r = a.test_client().get(f"/torneos/jugador/{enlace_rechazado}")
ok(r.status_code == 200, "la pareja con pago rechazado ve su página")

print("\n4. Cerrar inscripción y armar zonas")
r = c.post(f"/torneos/panel/{cid}/estado", data={"accion": "cerrar"})
ok(r.status_code == 302, "cerrar inscripción")
r = a.test_client().get(f"/torneos/{slug}/inscripcion")
ok(r.status_code in (200, 302, 404), f"inscripción cerrada responde ({r.status_code})")
for cat in (c6, d7):
    r = c.post(f"/torneos/panel/{cid}/zonas/{cat}/armar")
    loc = r.headers.get("Location", "")
    ok(r.status_code == 302 and "error" not in loc, f"armar zonas cat {cat} ({loc[:120]})")
with a.app_context():
    z6 = [i for i in Inscripcion.query.filter_by(categoria_id=c6).all() if i.zona]
    ok(len(z6) == 9, f"en zonas solo las 9 con pago confirmado ({len(z6)})")
    ok(all(i.id not in (ins6[9], ins6[10]) for i in z6), "ni la rechazada ni la baja entran")
    zonas7 = sorted({i.zona for i in Inscripcion.query.filter_by(categoria_id=d7).all() if i.zona})
    print("     zonas Damas 7ma:", zonas7)

print("\n5. Grilla de canchas")
c.post(f"/torneos/panel/{cid}/grilla/config", data={"dia": "2026-12-12", "canchas": "4", "turno": "90",
                                                   "desde": "09:00", "hasta": "23:30", "descanso": "30"})
for dia in ("2026-12-12", "2026-12-13"):
    r = c.post(f"/torneos/panel/{cid}/grilla/ordenar", data={"dia": dia})
    print("    ", dia, re.sub(r"\+", " ", r.headers["Location"].split("ok=")[-1])[:90])
with a.app_context():
    comp = db.session.get(Competencia, cid)
    zona = Partido.query.filter_by(competencia_id=cid, cuadro="zona").all()
    ok(all(p.fecha_hora for p in zona), f"todos los partidos de zona con horario ({sum(1 for p in zona if p.fecha_hora)}/{len(zona)})")
    ok(not grl.conflictos(comp), f"sin choques ({grl.conflictos(comp)})")
r = c.get(f"/torneos/panel/{cid}/grilla?dia=2026-12-12")
ok(r.status_code == 200, "grilla del sábado")
r = a.test_client().get(f"/torneos/{slug}/horarios?dia=2026-12-12")
ok(r.status_code == 200 and "data-item" in r.get_data(as_text=True), "horarios públicos del sábado")

print("\n6. Resultados de zonas")
zona_ids = partidos(cid, cuadro="zona")
# a) una pareja carga y la rival confirma (jugador 2 de cada pareja, el compañero)
pid, la, lb, _ = zona_ids[0]
with a.app_context():
    ea = db.session.get(Inscripcion, la).jugador2.enlace
    eb = db.session.get(Inscripcion, lb).jugador1.enlace
r = a.test_client().post(f"/torneos/jugador/{ea}/resultado", data={"partido": pid, "s1a": "6", "s1b": "3", "s2a": "6", "s2b": "4"})
ok("msj=resultado" in r.headers.get("Location", ""), f"el compañero carga el resultado ({r.headers.get('Location', '')[:100]})")
r = a.test_client().post(f"/torneos/jugador/{eb}/confirmar", data={"partido": pid, "accion": "confirmar"})
ok("confirmado" in r.headers.get("Location", ""), "la rival confirma")
with a.app_context():
    p = db.session.get(Partido, pid)
    ok(p.estado == "jugado" and p.ganador_id == la, "queda jugado con el ganador correcto")
# b) disputa: cargan distinto, decide el organizador
pid, la, lb, _ = zona_ids[1]
with a.app_context():
    ea = db.session.get(Inscripcion, la).jugador1.enlace
    eb = db.session.get(Inscripcion, lb).jugador1.enlace
a.test_client().post(f"/torneos/jugador/{ea}/resultado", data={"partido": pid, "s1a": "6", "s1b": "4", "s2a": "6", "s2b": "4"})
a.test_client().post(f"/torneos/jugador/{eb}/resultado", data={"partido": pid, "s1a": "6", "s1b": "4", "s2a": "6", "s2b": "4"})
with a.app_context():
    ok(db.session.get(Partido, pid).estado == "en_disputa", "dos cargas distintas quedan en disputa")
r = resultado(c, pid, "6-4 4-6 10-8")
with a.app_context():
    ok(db.session.get(Partido, pid).estado == "jugado", "el organizador resuelve la disputa con súper tie-break")
# c) W.O.
pid, la, lb, _ = zona_ids[2]
c.post(f"/torneos/panel/partido/{pid}", data={"accion": "wo_b"})
with a.app_context():
    p = db.session.get(Partido, pid)
    ok(p.estado == "wo" and p.ganador_id == la, "W.O. (no se presentó la pareja B)")
# d) resultado mal escrito
pid = zona_ids[3][0]
r = resultado(c, pid, "6-4 5")
ok("error_resultado" in r.headers.get("Location", ""), "resultado mal escrito muestra error")
# e) el resto lo carga el organizador
for pid, la, lb, est in zona_ids[3:]:
    r = resultado(c, pid, "6-2 6-3" if pid % 2 else "3-6 7-5 10-6")
with a.app_context():
    pend = [p.id for p in Partido.query.filter_by(competencia_id=cid, cuadro="zona").all() if p.estado not in ("jugado", "wo")]
    ok(not pend, f"todas las zonas jugadas (faltan {pend})")
r = a.test_client().get(f"/torneos/{slug}")
ok(r.status_code == 200 and "Zona 1" in r.get_data(as_text=True), "tablas de zona en la página pública")

print("\n7. Pasar al cuadro y jugarlo")
for cat in (c6, d7):
    r = c.post(f"/torneos/panel/{cid}/zonas/{cat}/pasar")
    loc = r.headers.get("Location", "")
    ok("error" not in loc, f"pasar clasificados cat {cat} ({loc[:120]})")
for cat in (c6, d7):
    for vuelta in range(8):
        with a.app_context():
            abiertos = [p.id for p in Partido.query.filter_by(categoria_id=cat, cuadro="principal").all()
                        if p.estado == "agendado" and p.lado_a_id and p.lado_b_id]
        if not abiertos:
            break
        for k, pid in enumerate(abiertos):
            if vuelta == 0 and k == 0 and cat == c6:   # un abandono en la primera ronda
                c.post(f"/torneos/panel/partido/{pid}", data={"accion": "abandono_b", "parcial": "6-2 1-0"})
            else:
                resultado(c, pid, "6-4 6-4")
with a.app_context():
    from torneos.models import Categoria
    for cat in (c6, d7):
        co = db.session.get(Categoria, cat)
        camp = cdr.campeon(co)
        ok(camp is not None, f"campeón en {co.nombre}: {camp.jugador1.apellido + ' / ' + camp.jugador2.apellido if camp else '-'}")
r = a.test_client().get(f"/torneos/{slug}")
h = r.get_data(as_text=True)
ok(r.status_code == 200 and ("Campe" in h or "🏆" in h), "podio en la página pública")
r = c.get(f"/torneos/panel/{cid}")
h = r.get_data(as_text=True)
ok(r.status_code == 200, "panel al terminar")
ok("Terminó" in h or "wa.me" in h, "botón para compartir el podio")
with a.app_context():
    enlaces = [i.jugador1.enlace for i in Inscripcion.query.filter_by(categoria_id=c6).all()]
ok(all(a.test_client().get(f"/torneos/jugador/{e}").status_code == 200 for e in enlaces), "páginas de todas las parejas")
r = c.get(f"/torneos/panel/{cid}/grilla?dia=2026-12-14")
ok(r.status_code == 200, "grilla del lunes con el cuadro")

# ---------------------------------------------------------------- torneo gratis y plan gratis
print("\n8. Torneo sin costo, cuenta gratis")
org2 = nuevo_org("club-gratis-x", "gratis")
c2 = cliente(org2)
cid2, slug2, (cg,) = crear_torneo(c2, "Torneo Gratis Prueba", 0, [("Libre", "sin")])
c2.post(f"/torneos/panel/{cid2}/estado", data={"accion": "abrir"})
hechas = 0
for k in range(17):
    r = inscribir(slug2, cg, comprobante=False)
    if r.status_code == 302:
        hechas += 1
    else:
        print("     se cortó en la", k + 1, errores(r))
        break
ok(hechas == 16, f"cuenta gratis: entran 16 parejas y la 17ª no ({hechas})")
r = c2.get(f"/torneos/panel/{cid2}")
ok("pagos para revisar" not in r.get_data(as_text=True), "torneo sin costo no pide revisar pagos")
c2.post(f"/torneos/panel/{cid2}/estado", data={"accion": "cerrar"})
r = c2.post(f"/torneos/panel/{cid2}/zonas/{cg}/armar")
ok("error" not in r.headers.get("Location", ""), "torneo sin costo arma zonas sin confirmar pagos")

print("\nRESUMEN:", "todo bien" if not FALLAS else f"{len(FALLAS)} fallas")
for f in FALLAS:
    print("  -", f)
print("DB", tmp)
