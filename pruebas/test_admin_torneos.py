"""Prueba del tablero de Sopi en /admin/torneos, sobre una copia de la base.

Arma clubes de ejemplo (uno esperando aprobación con un torneo para publicar, uno
de plan pago que debe, uno de plan pago a $0 y uno desactivado) y revisa:
lo que hay para hacer hoy, los números del negocio, los torneos en marcha, la
ficha de cada club, aprobar, marcar un cobro como pagado y que los cobros de $0
no cuenten como deuda ni bloqueen al club.

Con DEJAR=1 deja la base armada para mirarla en el navegador.
"""
import os, re, shutil, sys, tempfile
from datetime import datetime, timedelta
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = os.path.join(tempfile.mkdtemp(), "prueba.db")
shutil.copy(os.path.join(RAIZ, "instance", "tienda.db"), tmp)
os.environ["DATABASE_URL"] = "sqlite:///" + tmp.replace("\\", "/")
os.environ["TORNEOS_PUBLICO"] = "1"
os.chdir(RAIZ); sys.path.insert(0, RAIZ)

import app as m
from models import db
from torneos.models import (Organizador, Competencia, Categoria, Inscripcion, Jugador, Cobro,
                            TIPO_CUADRO, EST_BORRADOR, EST_INSCRIPCION, PAGO_CONFIRMADO)
from torneos.cobros import crear_cobro, impagos, bloqueado_por_deuda
from werkzeug.security import generate_password_hash

a = m.app
a.config["WTF_CSRF_ENABLED"] = False
FALLAS = []
N = [0]


def ok(cond, que):
    print(("  ok  " if cond else "  FALLA ") + que)
    if not cond:
        FALLAS.append(que)


def org(slug, nombre, **kw):
    o = Organizador(nombre=nombre, slug=slug, email=f"{slug}@example.test", whatsapp=kw.pop("wa", "1155550001"),
                    clave_hash=generate_password_hash("x"), **kw)
    db.session.add(o); db.session.flush()
    return o


def torneo(o, nombre, estado, jugadores=0, deporte="Pádel", **kw):
    c = Competencia(organizador_id=o.id, tipo=TIPO_CUADRO, nombre=nombre, slug=re.sub(r"\W+", "-", nombre.lower()),
                    deporte=deporte, estado=estado, fecha_inicio=datetime.now().date() + timedelta(days=5), **kw)
    db.session.add(c); db.session.flush()
    cat = Categoria(competencia_id=c.id, nombre="Libre", modalidad="singles", orden=0)
    db.session.add(cat); db.session.flush()
    for _ in range(jugadores):
        N[0] += 1
        j = Jugador(dni=f"9{N[0]:07d}", nombre="Jugador", apellido=f"N{N[0]}", celular="1155550000")
        db.session.add(j); db.session.flush()
        db.session.add(Inscripcion(categoria_id=cat.id, jugador1_id=j.id, estado_pago=PAGO_CONFIRMADO))
    db.session.flush()
    return c


with a.app_context():
    # lo que ya traía la copia de la base queda saldado y aprobado (pagado el año pasado), así se mide solo lo nuestro
    for c in Cobro.query.filter_by(pagado=False).all():
        c.pagado, c.pagado_en = True, datetime(2000, 1, 1)
    for o in Organizador.query.filter_by(aprobado=False).all():
        o.aprobado = True
    db.session.commit()
    nuevo = org("club-nuevo-adm", "Club Nuevo Admin", aprobado=False, wa="1155551111")
    torneo(nuevo, "Torneo para publicar adm", EST_BORRADOR, pide_publicar=True)
    paga = org("club-paga-adm", "Club Paga Admin", aprobado=True, plan="pago", precio_por_inscripto=2000, wa="1155552222")
    t1 = torneo(paga, "Abierto que debe adm", EST_INSCRIPCION, jugadores=12)
    t2 = torneo(paga, "Pickle en juego adm", "en_curso", jugadores=8, deporte="Pickleball")
    cero = org("club-cero-adm", "Club Cero Admin", aprobado=True, plan="pago", precio_por_inscripto=0, wa="1155553333")
    t3 = torneo(cero, "Torneo sin cargo adm", "en_curso", jugadores=6)
    t4 = torneo(cero, "Otro sin cargo adm", "en_curso", jugadores=4)
    apagado = org("club-apagado-adm", "Club Apagado Admin", aprobado=False, activo=False, wa="1155554444")
    db.session.commit()
    deuda = crear_cobro(t1); crear_cobro(t3); crear_cobro(t4)
    db.session.commit()
    ids = {"nuevo": nuevo.id, "paga": paga.id, "cero": cero.id, "deuda": deuda.id}

    print("\n1. Cobros de $0")
    cero = db.session.get(Organizador, ids["cero"])
    cobros_cero = Cobro.query.filter_by(organizador_id=cero.id).all()
    ok(len(cobros_cero) == 2 and all(c.pagado for c in cobros_cero), "plan pago a $0: el cobro queda registrado y ya pagado")
    ok(impagos(cero) == [] and not bloqueado_por_deuda(cero), "a $0 no debe nada y no queda bloqueado para crear torneos")
    # uno viejo de $0 que quedó impago (como en la web) tampoco cuenta
    viejo = cobros_cero[0]; viejo.pagado, viejo.pagado_en = False, None; db.session.commit()
    ok(impagos(cero) == [], "un cobro viejo de $0 sin marcar no cuenta como deuda")
    ok(deuda.monto == 24000 and not deuda.pagado, "plan pago a $2.000: 12 jugadores = $24.000 por cobrar")

adm = a.test_client()
with adm.session_transaction() as s:
    s["admin"] = True

print("\n2. Tablero")
r = a.test_client().get("/admin/torneos/")
ok(r.status_code == 302, "sin entrar como admin no se ve")
r = adm.get("/admin/torneos/")
h = r.get_data(as_text=True)
ok(r.status_code == 200, "abre")
hoy = h[h.index('id="hoy"'):h.index("Cómo va el negocio")]
ok("Club Nuevo Admin" in hoy and "Quiere publicar: Torneo para publicar adm" in hoy, "para hacer hoy: el club nuevo y el torneo que quiere publicar")
ok("Club Paga Admin" in hoy and "$24.000" in hoy and "Pedirle el pago" in hoy, "para hacer hoy: el cobro de $24.000 con el botón de WhatsApp")
ok("Club Cero Admin" not in hoy and "$0" not in hoy, "los cobros de $0 no aparecen para cobrar")
ok("Club Apagado Admin" not in hoy, "un club desactivado no aparece para aprobar")
ok(re.search(r"Por cobrar</span><strong[^>]*>\$24\.000", h) is not None, "número: por cobrar $24.000")
marcha = h[h.index("Torneos en marcha"):h.index('id="organizadores"')]
ok(all(x in marcha for x in ("Abierto que debe adm", "Pickle en juego adm", "Torneo sin cargo adm")) and "Torneo para publicar adm" not in marcha,
   "torneos en marcha: los abiertos y en juego, no los borradores")
ok("Pickleball" in marcha and "12 jugadores" in marcha, "torneos en marcha: deporte y jugadores")
ok(f'id="org-{ids["nuevo"]}"' in h and 'data-etiquetas="pago deuda "' in h, "fichas de clubes con sus etiquetas para filtrar")
ok("Debe $24.000" in h, "la ficha del club muestra lo que debe")

print("\n3. Acciones")
r = adm.post(f"/admin/torneos/organizador/{ids['nuevo']}", data={"accion": "aprobar"})
ok(r.status_code == 302 and r.headers["Location"].endswith("#hoy"), "aprobar vuelve arriba")
h = adm.get(r.headers["Location"]).get_data(as_text=True)
ok("Aprobaste a <strong>Club Nuevo Admin</strong>" in h and "Avisale también por WhatsApp" in h, "aviso de aprobado con botón para avisarle por WhatsApp")
ok("Todo al día" not in h and "Club Nuevo Admin" not in h[h.index('id="hoy"'):h.index("Cómo va el negocio")].split("Aprobaste")[-1].split("Para hacer hoy")[-1],
   "el club aprobado sale de la lista para hacer hoy")
with a.app_context():
    ok(db.session.get(Competencia, Competencia.query.filter_by(nombre="Torneo para publicar adm").first().id).estado == EST_INSCRIPCION,
       "al aprobar se publicó su torneo")
r = adm.post(f"/admin/torneos/cobro/{ids['deuda']}", data={"accion": "pagado"})
h = adm.get(r.headers["Location"]).get_data(as_text=True)
ok("marcado como pagado" in h and "Todo al día" in h, "marcar pagado: queda todo al día")
ok(re.search(r"Cobrado en [a-z]+</span><strong>\$24\.000", h) is not None, "número: cobrado este mes $24.000")
r = adm.post(f"/admin/torneos/organizador/{ids['paga']}", data={"accion": "cobro", "plan": "pago", "precio": "1500"})
h = adm.get(r.headers["Location"]).get_data(as_text=True)
ok("le cobrás $1.500 por jugador" in h and re.search(rf'id="org-{ids["paga"]}"[^>]*\sopen', h) is not None,
   "guardar el precio deja abierta la ficha de ese club con el aviso")

print("\n4. Borrar una cuenta de prueba")
r = adm.post(f"/admin/torneos/organizador/{ids['cero']}/borrar", data={"confirmar": "otro nombre"})
h = adm.get(r.headers["Location"]).get_data(as_text=True)
with a.app_context():
    ok(db.session.get(Organizador, ids["cero"]) is not None and "escribí el nombre del club tal cual" in h,
       "con el nombre mal escrito no borra y avisa")
r = adm.post(f"/admin/torneos/organizador/{ids['paga']}/borrar", data={"confirmar": "Club Paga Admin"})
h = adm.get(r.headers["Location"]).get_data(as_text=True)
with a.app_context():
    ok(db.session.get(Organizador, ids["paga"]) is not None and "ya te pagó torneos" in h, "un club que ya pagó no se puede borrar")
r = adm.post(f"/admin/torneos/organizador/{ids['cero']}/borrar", data={"confirmar": "  club cero admin "})
h = adm.get(r.headers["Location"]).get_data(as_text=True)
with a.app_context():
    ok(db.session.get(Organizador, ids["cero"]) is None and "Borraste la cuenta de Club Cero Admin" in h,
       "con el nombre bien escrito borra la cuenta")
    ok(not Competencia.query.filter(Competencia.nombre.in_(["Torneo sin cargo adm", "Otro sin cargo adm"])).first()
       and not Cobro.query.filter_by(organizador_id=ids["cero"]).first(), "se borraron sus torneos y sus cobros")
    ok(Jugador.query.filter(Jugador.apellido.like("N%")).count() >= 30, "los jugadores no se borran")
r = a.test_client().post("/torneos/organizar", data={"nombre": "Club Cero De Nuevo", "email": "club-cero-adm@example.test",
                                                    "whatsapp": "1155553333", "clave": "clave-larga-1", "clave2": "clave-larga-1"})
ok(r.status_code == 302, "el mismo mail y WhatsApp sirven para crear la cuenta de nuevo")
ok(a.test_client().get("/torneos/").status_code == 200 and adm.get("/admin/torneos/").status_code == 200,
   "después de borrar, la portada y el admin siguen andando")

if os.environ.get("DEJAR"):
    print("BASE", tmp)
print("\nRESUMEN:", "todo bien" if not FALLAS else f"{len(FALLAS)} fallas")
