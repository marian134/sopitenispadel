"""Prueba de la grilla de canchas sobre una copia de la base."""
import io, os, re, shutil, sys, tempfile
RAIZ = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
tmp = os.path.join(tempfile.mkdtemp(), "prueba.db")
shutil.copy(os.path.join(RAIZ, "instance", "tienda.db"), tmp)
os.environ["DATABASE_URL"] = "sqlite:///" + tmp.replace("\\", "/")
os.environ["TORNEOS_PUBLICO"] = "1"
os.chdir(RAIZ); sys.path.insert(0, RAIZ)
import app as m
from models import db
from torneos.models import Organizador, Competencia, Partido, Inscripcion, PAGO_CONFIRMADO
from torneos import grilla as grl
from werkzeug.security import generate_password_hash
a = m.app; a.config["WTF_CSRF_ENABLED"] = False
with a.app_context():
    org = Organizador(nombre="Club Grilla", slug="club-grilla-x", email="grilla@example.test",
                      clave_hash=generate_password_hash("x"), aprobado=True, datos_bancarios="alias", plan="pago")
    db.session.add(org); db.session.commit(); org_id = org.id
c = a.test_client()
with c.session_transaction() as s: s["torneo_org_id"] = org_id
r = c.post("/torneos/panel/nueva", data={"tipo": "cuadro", "nombre": "Torneo Grilla", "sede": "Club", "localidad": "MdP",
    "precio": "0", "fecha_inicio": "2026-12-12", "fecha_fin": "2026-12-14",
    "cat_elegida_0": "Caballeros 6ta", "cat_cupo_0": "sin", "cat_elegida_1": "Damas 7ma", "cat_cupo_1": "sin"})
assert r.status_code == 302, r.status_code
with a.app_context():
    comp = Competencia.query.filter_by(organizador_id=org_id).first(); cid, slug = comp.id, comp.slug
    cats = [x.id for x in sorted(comp.categorias, key=lambda x: x.orden)]
c.post(f"/torneos/panel/{cid}/estado", data={"accion": "abrir"})
apellidos = ["Gomez","Rios","Sosa","Vera","Paz","Luna","Diaz","Romero","Alvarez","Saenz","Pereyra","Coria","Ibarra","Funes","Medina","Toledo","Bustos","Arce"]
n = 0
for cat, cant in ((cats[0], 9), (cats[1], 6)):
    for k in range(cant):
        n += 1
        d = {"categoria": str(cat), "dni": f"3100{n:04d}", "celular": f"115000{n:04d}", "nombre": f"J{n}", "apellido": apellidos[(2*n) % 18] + str(n),
             "email": f"g{n}@example.test", "dni2": f"4100{n:04d}", "celular2": f"116000{n:04d}", "nombre2": f"P{n}", "apellido2": apellidos[(2*n+1) % 18] + str(n), "acepto": "1"}
        r = a.test_client().post(f"/torneos/{slug}/inscripcion", data=d)
        assert r.status_code == 302, (r.status_code, re.findall(r'tn-error">([^<]*)', r.get_data(as_text=True)))
c.post(f"/torneos/panel/{cid}/estado", data={"accion": "cerrar"})
for cat in cats:
    r = c.post(f"/torneos/panel/{cid}/zonas/{cat}/armar"); assert r.status_code == 302
with a.app_context():
    print("partidos", Partido.query.filter_by(competencia_id=cid).count())

r = c.get(f"/torneos/panel/{cid}/grilla?dia=2026-12-12"); h = r.get_data(as_text=True)
print("grilla", r.status_code, "Sin horario" in h, "canchas de ejemplo" in h, h.count('class="gr-libre"'))
r = c.post(f"/torneos/panel/{cid}/grilla/config", data={"dia": "2026-12-12", "canchas": "3", "turno": "90", "desde": "18:00",
           "hasta": "00:00", "descanso": "30", "nombre_1": "Central", "nombre_2": "Techada"})
print("config", r.status_code, r.headers["Location"])
r = c.post(f"/torneos/panel/{cid}/grilla/ordenar", data={"dia": "2026-12-12"}); print("ordenar", r.headers["Location"])
with a.app_context():
    comp = db.session.get(Competencia, cid)
    ps = Partido.query.filter_by(competencia_id=cid).all()
    con = [p for p in ps if p.fecha_hora]
    print("con horario", len(con), "de", len(ps), "conflictos", grl.conflictos(comp))
    usados = [(p.fecha_hora, p.cancha) for p in con]; assert len(usados) == len(set(usados))
    sin = [p for p in ps if not p.fecha_hora]
    otro_dia = sin[0].id if sin else None
r = c.post(f"/torneos/panel/{cid}/grilla/ordenar", data={"dia": "2026-12-13"}); print("ordenar sab", r.headers["Location"])
r = c.get(f"/torneos/panel/{cid}/grilla?dia=2026-12-12"); h = r.get_data(as_text=True)
print("grilla2", r.status_code, "Central" in h, h.count('class="gr-libre"'), "gr-con-aviso" in h)
# mover uno a un turno ocupado -> error; a uno libre -> ok
with a.app_context():
    p = Partido.query.filter(Partido.competencia_id == cid, Partido.fecha_hora.isnot(None)).order_by(Partido.fecha_hora).first()
    q = Partido.query.filter(Partido.competencia_id == cid, Partido.fecha_hora.isnot(None), Partido.id != p.id).order_by(Partido.fecha_hora).first()
    pid, ocupado = p.id, (q.fecha_hora.strftime("%Y-%m-%dT%H:%M"), q.cancha)
r = c.post(f"/torneos/panel/{cid}/grilla/asignar", data={"dia": "2026-12-12", "partido_id": pid, "hora": ocupado[0], "cancha": ocupado[1]})
print("ocupado", "error" in r.headers["Location"])
r = c.post(f"/torneos/panel/{cid}/grilla/asignar", data={"dia": "2026-12-14", "partido_id": pid, "hora": "2026-12-14T22:30", "cancha": "3"})
with a.app_context():
    p = db.session.get(Partido, pid); print("movido", p.fecha_hora, p.cancha)
r = c.post(f"/torneos/panel/{cid}/grilla/quitar", data={"dia": "2026-12-14", "partido_id": pid})
with a.app_context():
    print("quitado", db.session.get(Partido, pid).fecha_hora)
r = c.post(f"/torneos/panel/{cid}/grilla/avisar", data={"dia": "2026-12-12"}); print("avisar", r.headers["Location"][:160])
pub = a.test_client()
r = pub.get(f"/torneos/{slug}/horarios?dia=2026-12-12"); h = r.get_data(as_text=True)
print("publica", r.status_code, "Buscá tu apellido" in h, h.count("data-item"), "Sacar de la grilla" in h)
r = pub.get(f"/torneos/{slug}"); print("torneo link", "Ver la grilla de canchas" in r.get_data(as_text=True))
r = c.get(f"/torneos/panel/{cid}"); print("panel link", "Acomodar en la grilla" in r.get_data(as_text=True))
print("DB", tmp)
