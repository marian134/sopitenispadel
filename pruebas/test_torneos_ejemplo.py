"""Torneos de ejemplo (/torneos/ejemplo/padel y /tenis): se crean solos, siempre están al día
y no se mezclan con lo real. También prueba la hora argentina.
Correr: venv\\Scripts\\python.exe pruebas\\test_torneos_ejemplo.py"""
import os
import re
import sys
import tempfile
from datetime import datetime, timedelta

os.environ["DATABASE_URL"] = "sqlite:///" + os.path.join(tempfile.mkdtemp(), "prueba.db").replace(os.sep, "/")
os.environ["TORNEOS_PUBLICO"] = "1"
os.chdir(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, os.getcwd())
sys.stdout.reconfigure(encoding="utf-8")
import app as tienda  # noqa: E402
from models import db  # noqa: E402
from torneos import ejemplo, grilla as grl, hora, rutas_sitemap  # noqa: E402
from torneos.models import Competencia, Inscripcion, Jugador, Organizador, Partido  # noqa: E402

fallas = 0


def ok(cond, texto):
    global fallas
    fallas += not cond
    print("ok   " if cond else "FALLA", texto)


with tienda.app.app_context():
    db.create_all()
ok(abs((datetime.utcnow() - timedelta(hours=3)) - hora.ahora()) < timedelta(seconds=5), "la hora es la argentina")

c = tienda.app.test_client()
for cual in ("padel", "tenis"):
    for vez in (1, 2):
        r = c.get(f"/torneos/ejemplo/{cual}")
        h = r.get_data(as_text=True)
        ok(r.status_code == 200, f"{cual}: abre ({vez}ª vez)")
    ok("Torneo de ejemplo." in h and "inventados" in h, f"{cual}: avisa que es de ejemplo")
    ok(re.search(r'name="robots" content="noindex', h) is not None, f"{cual}: no se ofrece a Google")
    ok("Inscribirme" not in h, f"{cual}: no se puede anotar nadie")
    r = c.get(f"/torneos/ejemplo-{cual}/horarios")
    ok(r.status_code == 200 and "Torneo de ejemplo." in r.get_data(as_text=True), f"{cual}: página de horarios")
    r = c.post(f"/torneos/ejemplo-{cual}/inscripcion", data={"nombre1": "X"})
    ok(Inscripcion is not None and r.status_code != 500, f"{cual}: la inscripción no rompe ({r.status_code})")
ok(c.get("/torneos/ejemplo/otro").status_code == 404, "otro ejemplo no existe")

with tienda.app.app_context():
    ok(Competencia.query.count() == 2 and Organizador.query.count() == 1, "no se duplican")
    ok(Inscripcion.query.count() == 12 + 6 + 8, "12 parejas de damas, 6 mixtas y 8 alumnos")
    ok(all(not j.email for j in Jugador.query), "ningún jugador inventado tiene mail")
    ok(all(re.search("[A-Z]", j.dni) for j in Jugador.query), "los DNI no pueden ser de nadie")
    padel = Competencia.query.filter_by(slug="ejemplo-padel").first()
    for dia in (0, 5):
        for h_, m_ in ((0, 5), (3, 0), (9, 0), (10, 5), (11, 20), (16, 0), (20, 40), (23, 50)):
            ahora = datetime.combine(hora.hoy() + timedelta(days=dia), datetime.min.time()).replace(hour=h_, minute=m_)
            comp = ejemplo.al_dia("padel", ahora)
            ps = [p for p in Partido.query.filter_by(competencia_id=comp.id) if p.estado not in ("bye", "anulado")]
            vivos = [p for p in ps if grl.en_juego(p, ahora, comp)]
            hoy = [p for p in ps if p.fecha_hora and p.fecha_hora.date() == ahora.date()]
            jugados_futuros = [p for p in ps if p.estado == "jugado" and p.fecha_hora > ahora]
            de_dia = 10 * 60 <= h_ * 60 + m_ < 22 * 60 + 30
            ok(len(hoy) == 6 and all(p.fecha_hora for p in ps), f"día +{dia} {h_:02}:{m_:02}: 6 partidos hoy, todos con horario")
            if de_dia:
                ok(len(vivos) == 2 and not jugados_futuros, f"día +{dia} {h_:02}:{m_:02}: 2 en juego ahora")
            choques = {}
            for p in ps:
                choques.setdefault((p.fecha_hora, p.cancha), []).append(p)
            ok(all(len(v) == 1 for v in choques.values()), f"día +{dia} {h_:02}:{m_:02}: ninguna cancha repetida")
    ejemplo.al_dia("padel")
    tenis = ejemplo.al_dia("tenis")
    pend = [p for p in Partido.query.filter_by(competencia_id=tenis.id) if p.estado == "agendado"]
    ok(len(pend) == 4 and all(p.fecha_hora.date() > hora.hoy() for p in pend), "tenis: 4 partidos por jugar esta semana")
    with tienda.app.test_request_context():
        ok(not any("ejemplo" in x for x in rutas_sitemap()), "no están en el mapa del sitio")

ok("ejemplo-padel" not in c.get("/torneos/").get_data(as_text=True), "no salen en la portada de Torneos")
with c.session_transaction() as s:
    s["admin"] = True
for ruta in ("/admin/torneos/", "/admin/torneos/inscriptos"):
    r = c.get(ruta)
    h = r.get_data(as_text=True)
    ok(r.status_code == 200 and "Benítez" not in h and "Americano de verano" not in h.split("<select")[0], f"{ruta}: sin datos inventados")

print("TODO BIEN" if not fallas else f"{fallas} FALLAS")
sys.exit(bool(fallas))
