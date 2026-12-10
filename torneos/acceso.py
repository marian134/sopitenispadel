"""Acceso privado a Torneos mientras está en prueba.

Se entra de tres maneras:
- con la palabra secreta en /torneos/llave (o /torneos/llave/<palabra>?ir=/torneos/...);
- con la sesión del admin de la tienda;
- con un link que compartió un club: los links para jugadores (página del torneo,
  horarios, enlace personal, mails) llevan ?acceso=<firma>. La firma sale de la
  palabra secreta pero no la deja ver, y cambiar TORNEOS_LLAVE anula todos esos links.
Quien entra una vez queda habilitado un año en ese navegador (cookie).
"""
import hashlib
import hmac
import os
from urllib.parse import parse_qsl, urlencode, urlsplit, urlunsplit

from flask import has_request_context, request, session

COOKIE_LLAVE = "torneos_llave"
PARAM_ACCESO = "acceso"


def es_privado():
    """En el servidor los torneos son privados hasta que se ponga TORNEOS_PUBLICO=1."""
    if os.environ.get("TORNEOS_PUBLICO") == "1":
        return False
    # RENDER la pone Render en todos sus servidores: así queda privado aunque falte otra variable
    return bool(os.environ.get("RENDER") or os.environ.get("DATABASE_URL") or os.environ.get("TORNEOS_LLAVE"))


def llave():
    return os.environ.get("TORNEOS_LLAVE", "").strip()


def firma(texto=None):
    return hashlib.sha256(("sopi-torneos:" + (llave() if texto is None else texto)).encode()).hexdigest()[:40]


def firma_valida(dada):
    return bool(dada and llave()) and hmac.compare_digest(dada, firma())


def tiene_acceso():
    """True si los torneos son públicos o si este navegador ya entró."""
    if not es_privado():
        return True
    if has_request_context() and session.get("admin"):
        return True   # el administrador de la tienda (logueado en /admin) entra siempre
    if not llave() or not has_request_context():
        return False
    return firma_valida(request.cookies.get(COOKIE_LLAVE, ""))


def ve_pickleball():
    """Pickleball está en prueba: lo ve quien entró con la palabra secreta (o el admin),
    aunque el resto de Torneos sea público. Con TORNEOS_PICKLEBALL=1 lo ven todos.
    En la compu, sin palabra secreta cargada, se ve siempre (para probar)."""
    if os.environ.get("TORNEOS_PICKLEBALL") == "1":
        return True
    if not llave():
        return not os.environ.get("RENDER")
    if not has_request_context():
        return False
    if session.get("admin"):
        return True
    return firma_valida(request.cookies.get(COOKIE_LLAVE, ""))


def guardar_cookie(resp):
    resp.set_cookie(COOKIE_LLAVE, firma(), max_age=365 * 24 * 3600, httponly=True,
                    secure=request.is_secure or bool(os.environ.get("RENDER")), samesite="Lax")
    return resp


def con_acceso(url):
    """Agrega el acceso a un link de torneos para jugadores (si Torneos está en privado)."""
    if not es_privado() or not llave():
        return url
    partes = urlsplit(url)
    pares = [(k, v) for k, v in parse_qsl(partes.query, keep_blank_values=True) if k != PARAM_ACCESO]
    pares.append((PARAM_ACCESO, firma()))
    return urlunsplit(partes._replace(query=urlencode(pares)))


def sin_acceso(ruta, args):
    """La misma dirección sin el parámetro de acceso (para no dejarlo a la vista)."""
    pares = [(k, v) for k, v in args.items(multi=True) if k != PARAM_ACCESO]
    return ruta + ("?" + urlencode(pares) if pares else "")


def destino_seguro(valor, por_defecto):
    """Solo deja ir a páginas de torneos (evita mandar a otro sitio)."""
    if valor and valor.startswith("/torneos/") and not valor.startswith("//") and "\\" not in valor:
        return valor
    return por_defecto
