from flask import Flask, render_template, request, redirect, url_for, session, abort, Response, has_request_context
import os
import re
import csv
import io
import hmac
import secrets
import unicodedata
import mercadopago
import correo_argentino as micorreo
from descripciones import descripcion_producto, descripcion_corta
from fichas import (ficha_tecnica, ficha_rapida, filtros_de_pedido, filtrar_paletas,
                    opciones_con_cantidad, COLECCIONES, coleccion_valida, filtrar_coleccion,
                    resumen_colecciones, datos_ficha, es_liviana, es_para_empezar)
from templates import legales
import torneos  # módulo de torneos (registra sus tablas antes de db.create_all)
from torneos.util import link_whatsapp  # arma el link wa.me con el celular argentino
from datetime import timedelta, datetime, date, timezone
from functools import wraps
from flask_mail import Mail, Message
from sqlalchemy import inspect, text
from urllib.parse import urlencode, quote
from xml.sax.saxutils import escape
from models import (
    db, Producto, Pedido, LineaPedido, Cupon, CuponUso, parsear_talles,
    ESTADO_PENDIENTE, ESTADO_PAGADO, ESTADO_FALLIDO,
)

# =========================================================
# APP
# =========================================================

app = Flask(__name__)

POPUP = {
    "id": "cajas-profes-oct26",
    "titulo": "Cajas x24 para profes y clubes",
    # Un texto por deporte; solo se muestra si hay cajas con stock (popup_cajas)
    "textos": {
        "tenis": "Head Pro, Head Championship y Penn Premier. Entrega gratis en Quilmes y Zona Sur.",
        "padel": "Penn Padel, NIU Padel y NIU Pro. Entrega gratis en Quilmes y Zona Sur.",
    },
    "cta": "Consultar por WhatsApp",
    "url": "https://wa.me/5491128321531?text=Hola%20SOPI!%20Quiero%20info%20de%20las%20cajas",
}
ES_PRODUCCION = os.environ.get("URL_BASE", "").startswith("https://")
BANNERS = [
    # Los banners "Ya trabajamos con HEAD" (sopi-head) y "Paletas 2026" (sopi-paletas) se sacaron
    # del carrusel el 15/12/2026; las imágenes quedan en static/img/banners por si se quieren volver a poner.
    {
        "etiqueta": "Para vos y tus amigas",
        "titulo": "Paletas livianas que no cansan",
        "subtitulo": "De hasta unos 360 g. Te asesoramos por WhatsApp.",
        "cta": "Encontrá la tuya",
        "url": "/catalogo/padel?categoria=Paletas&coleccion=livianas",
        "imagen": "sopi-ellas.jpg",
        "imagen_movil": "sopi-ellas-movil.jpg",
        "ancho": 1600, "alto": 500,
        "fondo": "#060d1c",
    },
]

# Va primero en el carrusel solo mientras dura NAVIDAD (navidad_activa()).
# El overgrip de regalo se agrega a mano al armar cada pedido que tenga una paleta.
BANNER_NAVIDAD = {
    "etiqueta": "Navidad",
    "titulo": "Tu paleta con overgrip de regalo",
    "subtitulo": "Llega antes de Navidad. Gratis en Quilmes y Zona Sur.",
    "cta": "Ver paletas",
    "url": "/catalogo/padel?categoria=Paletas",
    "imagen": "sopi-navidad.jpg",
    "imagen_movil": "sopi-navidad-movil.jpg",
    "ancho": 1600, "alto": 500,
    "fondo": "#060d1c",
}

TILES = [
    {"titulo": "Pelotas de tenis", "subtitulo": "Head y Penn", "url": "/catalogo/tenis?categoria=Pelotas", "imagen": "tile-pelotas.jpg"},
    {"titulo": "Paletas de pádel", "subtitulo": "Nuevos ingresos", "url": "/catalogo/padel?categoria=Palas", "imagen": "tile-paletas.jpg"},
    {"titulo": "Overgrips", "subtitulo": "Tourna, Solinco y más", "url": "/catalogo/tenis?categoria=Accesorios", "imagen": "tile-grips.jpg"},
]
SECRET_KEY = os.environ.get("SECRET_KEY")


@app.route("/health", methods=["GET", "HEAD"])
def health():
    return "ok", 200


@app.route("/quienes-somos")
def quienes_somos():
    return render_template(
        "quienes_somos.html",
        **obtener_contexto_base()
    )


@app.route("/clubes")
def torneos_clubes():
    """Enlace corto para clubes (anuncios, QR, WhatsApp): lleva a la página de SOPI Torneos."""
    return redirect(url_for("torneos.calendario", **request.args), code=301)


@app.route("/padel-tenis-quilmes-zona-sur")
def zona_sur():
    """Página para las búsquedas por zona: tienda de pádel y tenis en Quilmes y Zona Sur."""
    return render_template("zona_sur.html", **obtener_contexto_base())


@app.route("/ig")
def enlaces_instagram():
    """Página del enlace de la bio de Instagram: botones grandes a lo que más se busca.
    Las visitas cuentan como llegadas desde Instagram aunque el enlace no traiga utm."""
    return render_template(
        "ig.html",
        navidad=NAVIDAD if navidad_activa() else None,
        utm_por_defecto="instagram",
        **obtener_contexto_base()
    )


if not SECRET_KEY:
    if ES_PRODUCCION:
        # La clave por defecto es pública (está en el repo): con ella cualquiera
        # podría falsificar la sesión, incluida la de administrador.
        raise RuntimeError("Falta la variable de entorno SECRET_KEY")
    SECRET_KEY = "clave-desarrollo-tienda-tenis"

app.secret_key = SECRET_KEY

app.config.update(
    SESSION_COOKIE_HTTPONLY=True,
    SESSION_COOKIE_SAMESITE="Lax",   # frena CSRF en los formularios del admin
    SESSION_COOKIE_SECURE=ES_PRODUCCION,
)

# =========================================================
# AVISOS DE VENTA POR GMAIL
# =========================================================

app.config.update(
    MAIL_SERVER=os.environ.get("MAIL_SERVER", "smtp.gmail.com"),
    MAIL_PORT=int(os.environ.get("MAIL_PORT", "587")),
    MAIL_USE_TLS=os.environ.get("MAIL_USE_TLS", "true").lower() == "true",
    MAIL_USERNAME=os.environ.get("MAIL_USERNAME"),
    MAIL_PASSWORD=os.environ.get("MAIL_PASSWORD"),
    MAIL_DEFAULT_SENDER=os.environ.get("MAIL_DEFAULT_SENDER"),
)

mail = Mail(app)


# Puede tener varios mails separados por coma: "sopisports@gmail.com, otro@gmail.com"
VENTAS_EMAILS = [m.strip() for m in (os.environ.get("VENTAS_EMAIL") or "").split(",") if m.strip()]
VENTAS_EMAIL = VENTAS_EMAILS[0] if VENTAS_EMAILS else None   # el principal (para "responder a")
ULTIMO_ERROR_MAIL = {"cuando": None, "error": None}


def _registrar_error_mail(exc):
    ULTIMO_ERROR_MAIL["cuando"] = datetime.utcnow()
    ULTIMO_ERROR_MAIL["error"] = f"{type(exc).__name__}: {exc}"[:300]


def mandar_mail(mensaje, en_segundo_plano=False):
    """Manda el mail. En segundo plano el cliente no espera a Gmail (tarda 1 o 2
    segundos): se devuelve True enseguida y si falla queda en el registro."""
    if not en_segundo_plano:
        mail.send(mensaje)
        return True

    def mandar():
        with app.app_context():
            try:
                mail.send(mensaje)
            except Exception as exc:
                _registrar_error_mail(exc)
                app.logger.exception("Error enviando mail en segundo plano: %s", mensaje.subject)

    import threading
    threading.Thread(target=mandar).start()
    return True


def enviar_aviso_venta(asunto, cuerpo, en_segundo_plano=False):
    """Envía un aviso por correo sin interrumpir la compra si falla."""
    if not VENTAS_EMAILS:
        app.logger.warning("Falta configurar VENTAS_EMAIL")
        return False

    if not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
        app.logger.warning("Falta configurar las credenciales de Gmail")
        return False

    try:
        mensaje = Message(
            subject=asunto,
            recipients=VENTAS_EMAILS,
            body=cuerpo,
        )
        return mandar_mail(mensaje, en_segundo_plano)
    except Exception as exc:
        _registrar_error_mail(exc)
        app.logger.exception("Error enviando aviso de venta")
        return False



def avisar_pedido_nuevo(pedido, en_segundo_plano=False):
    """Avisa a SOPI de un pedido con los datos del comprador. Con transferencia sale
    al hacer el pedido; con Mercado Pago, recién cuando se pagó (un solo mail)."""
    detalle = [
        (
            f"- {nombre_con_talle(linea.nombre_producto, linea.talle)} x {linea.cantidad}: "
            f"${linea.precio_unitario * linea.cantidad:,.0f}"
        )
        for linea in pedido.lineas
    ]

    uso = CuponUso.query.filter_by(pedido_id=pedido.id).first()
    linea_cupon = []

    if uso:
        c = db.session.get(Cupon, uso.cupon_id)
        if c:
            linea_cupon = [
                f"Cupón: {c.codigo} (-${uso.descuento:,.0f})"
            ]

    if pedido.modalidad_entrega == "envio":
        datos_entrega = [
            f"Dirección: {pedido.direccion or 'No informada'}",
            f"Localidad: {pedido.localidad or 'No informada'}",
            f"Provincia: {pedido.provincia or 'No informada'}",
            f"Código postal: {pedido.codigo_postal or 'No informado'}",
            f"Envío: {pedido.servicio_envio or 'A coordinar'} (${(pedido.costo_envio or 0):,.0f})",
        ]
    else:
        datos_entrega = ["Entrega: Retiro en Quilmes"]

    pagado = pedido.estado == ESTADO_PAGADO
    cuerpo = "\n".join([
        f"{'Venta pagada' if pagado else 'Nuevo pedido'} #{pedido.id} en SOPI Tenis•Pádel",
        "",
        f"Estado: {pedido.estado}",
        f"Cliente: {pedido.nombre_cliente or 'No informado'}",
        f"Email: {pedido.email_cliente or 'No informado'}",
        f"Teléfono: {pedido.telefono_cliente or 'No informado'}",
        f"Entrega: {pedido.modalidad_entrega or 'No informada'}",
        *datos_entrega,
        f"Medio de pago: {pedido.medio_pago}",
        f"Total: ${pedido.total:,.0f}",
        *linea_cupon,
        *([f"ID de pago de Mercado Pago: {pedido.mp_payment_id}"] if pedido.mp_payment_id else []),
        "",
        "Productos:",
        *detalle,
        "",
        f"Panel de administración: {URL_PUBLICA}/admin/pedidos",
    ])

    if pagado:
        asunto = f"SOPI: venta pagada #{pedido.id} ({pedido.nombre_cliente or 'cliente'})"
    else:
        asunto = f"SOPI: nuevo pedido #{pedido.id}"
    enviar_aviso_venta(asunto, cuerpo, en_segundo_plano)



def avisar_pago_confirmado(pedido):
    """Avisa que se confirmó el cobro (Mercado Pago o transferencia marcada en el panel)."""
    lineas = [
        f"Pago confirmado para el pedido #{pedido.id}",
        "",
        f"Cliente: {pedido.nombre_cliente or 'No informado'}",
        f"Medio de pago: {pedido.medio_pago}",
        f"Total cobrado: ${pedido.total:,.0f}",
    ]
    if pedido.mp_payment_id:
        lineas.append(f"ID de pago de Mercado Pago: {pedido.mp_payment_id}")
    lineas += ["", f"Panel de administración: {URL_PUBLICA}/admin/pedidos"]

    enviar_aviso_venta(
        f"SOPI: pago confirmado del pedido #{pedido.id}",
        "\n".join(lineas),
    )


# =========================================================
# MAILS AL CLIENTE
# =========================================================

def link_pedido(pedido):
    """Link privado para que el cliente vea su pedido desde cualquier lado."""
    if not pedido.token:
        pedido.token = secrets.token_urlsafe(16)
        db.session.commit()
    return f"{URL_PUBLICA}/pedido/{pedido.id}/{pedido.token}"


def resumen_pedido(pedido):
    """Números del pedido para mostrarle al cliente (página y mails)."""
    subtotal = sum(l.precio_unitario * l.cantidad for l in pedido.lineas)
    envio = pedido.costo_envio or 0
    descuento = max(0, subtotal + envio - pedido.total)
    return {"subtotal": subtotal, "envio": envio, "descuento": descuento}


def texto_entrega(pedido):
    if pedido.modalidad_entrega == "envio":
        if pedido.servicio_envio and pedido.servicio_envio != "A coordinar":
            servicio = pedido.servicio_envio
            if "correo" not in servicio.lower():
                servicio = f"Correo Argentino ({servicio})"
            return (f"Envío por {servicio} a "
                    f"{pedido.direccion}, {pedido.localidad}, {pedido.provincia} "
                    f"(CP {pedido.codigo_postal}). Te mandamos el número de seguimiento "
                    "cuando lo despachemos.")
        return (f"Envío por Correo Argentino a {pedido.direccion}, {pedido.localidad}, "
                f"{pedido.provincia} (CP {pedido.codigo_postal}). Te escribimos para "
                "confirmar el costo del envío.")
    return "Retiro en Quilmes. Te escribimos para coordinar día y horario."


def avisar_cliente(pedido, motivo, en_segundo_plano=False):
    """Mail al comprador. motivo: 'recibido' (transferencia, con los datos para
    pagar) o 'pagado' (pago confirmado). Si falla, la compra sigue igual."""
    if not pedido.email_cliente:
        return False
    if not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
        app.logger.warning("Falta configurar las credenciales de Gmail")
        return False

    if motivo == "pagado":
        asunto = f"SOPI Sports: confirmamos el pago de tu pedido #{pedido.id}"
    elif motivo == "enviado":
        asunto = f"SOPI Sports: tu pedido #{pedido.id} está en camino"
    elif motivo == "listo":
        asunto = f"SOPI Sports: tu pedido #{pedido.id} está listo para retirar"
    elif motivo == "recordatorio":
        asunto = f"Tu pedido #{pedido.id} en SOPI sigue reservado"
    else:
        asunto = f"SOPI Sports: recibimos tu pedido #{pedido.id}"

    datos = dict(
        pedido=pedido,
        motivo=motivo,
        resumen=resumen_pedido(pedido),
        entrega=texto_entrega(pedido),
        link=link_pedido(pedido),
        transferencia=DATOS_TRANSFERENCIA,
        whatsapp=WHATSAPP_VENDEDOR,
        url_seguimiento=URL_SEGUIMIENTO_CORREO,
        link_pagar=f"{link_pedido(pedido)}/pagar",
        vence=(pedido.creado_en + timedelta(hours=HORAS_VENCIMIENTO) - timedelta(hours=3)),  # hora argentina
    )
    try:
        mensaje = Message(
            subject=asunto,
            recipients=[pedido.email_cliente],
            reply_to=VENTAS_EMAIL or None,
            body=render_template("email_pedido.txt", **datos),
            html=render_template("email_pedido.html", **datos),
        )
        return mandar_mail(mensaje, en_segundo_plano)
    except Exception as exc:
        _registrar_error_mail(exc)
        app.logger.exception("Error enviando mail al cliente del pedido %s", pedido.id)
        return False

# =========================================================
# BASE DE DATOS
# =========================================================

basedir = os.path.abspath(
    os.path.dirname(__file__)
)

DATABASE_URL = os.environ.get("DATABASE_URL")

if DATABASE_URL:
    # Render entrega postgres://, SQLAlchemy 2 necesita postgresql://
    if DATABASE_URL.startswith("postgres://"):
        DATABASE_URL = DATABASE_URL.replace("postgres://", "postgresql://", 1)
    app.config["SQLALCHEMY_DATABASE_URI"] = DATABASE_URL
else:
    app.config["SQLALCHEMY_DATABASE_URI"] = (
        "sqlite:///" + os.path.join(basedir, "instance", "tienda.db")
    )

app.config["SQLALCHEMY_TRACK_MODIFICATIONS"] = False

db.init_app(app)


# =========================================================
# SLUGS (URLs amigables de producto)
# Tienen que estar definidos ANTES del bloque de migración,
# porque la migración los usa al arrancar.
# =========================================================

def slugify(texto):
    texto = unicodedata.normalize("NFKD", texto or "")
    texto = texto.encode("ascii", "ignore").decode("ascii").lower()
    texto = re.sub(r"[^a-z0-9]+", "-", texto).strip("-")
    return texto[:150] or "producto"


def generar_slug(nombre):
    """Slug único: 'bullpadel-vertex-04', y si ya existe '-2', '-3'..."""
    base = slugify(nombre)
    slug, n = base, 2
    while Producto.query.filter_by(slug=slug).first():
        slug = f"{base}-{n}"
        n += 1
    return slug


# =========================================================
# CREAR BASE DE DATOS Y TABLAS
# =========================================================
with app.app_context():

    os.makedirs(
        os.path.join(
            basedir,
            "instance"
        ),
        exist_ok=True
    )

    db.create_all()

    # Migración liviana: agrega medio_pago si la tabla pedidos ya existía sin esa columna
    columnas_pedidos = [c["name"] for c in inspect(db.engine).get_columns("pedidos")]
    if "medio_pago" not in columnas_pedidos:
        db.session.execute(text("ALTER TABLE pedidos ADD COLUMN medio_pago VARCHAR(20)"))
        db.session.commit()

    # Migración: datos del cliente, modalidad de entrega y envío
    columnas_pedidos = [
        c["name"] for c in inspect(db.engine).get_columns("pedidos")
    ]

    nuevas_columnas_pedidos = {
        "nombre_cliente": "VARCHAR(120)",
        "email_cliente": "VARCHAR(120)",
        "telefono_cliente": "VARCHAR(40)",
        "modalidad_entrega": "VARCHAR(20)",
        "direccion": "VARCHAR(200)",
        "localidad": "VARCHAR(100)",
        "provincia": "VARCHAR(100)",
        "codigo_postal": "VARCHAR(20)",
        "costo_envio": "INTEGER",
        "servicio_envio": "VARCHAR(80)",
        "token": "VARCHAR(40)",
        "entrega_estado": "VARCHAR(20)",
        "seguimiento": "VARCHAR(60)",
        "recordatorio_en": "TIMESTAMP",
        "aviso_vendedor_en": "TIMESTAMP",
    }

    for nombre_columna, tipo_columna in nuevas_columnas_pedidos.items():
        if nombre_columna not in columnas_pedidos:
            db.session.execute(
                text(
                    f"ALTER TABLE pedidos ADD COLUMN "
                    f"{nombre_columna} {tipo_columna}"
                )
            )
            db.session.commit()



    # Migración liviana: agrega costo si la tabla productos ya existía sin esa columna
    columnas_productos = [c["name"] for c in inspect(db.engine).get_columns("productos")]
    if "costo" not in columnas_productos:
        db.session.execute(text("ALTER TABLE productos ADD COLUMN costo INTEGER"))
        db.session.commit()

    # Migración liviana: stock por talle (productos) y talle comprado (líneas de pedido)
    columnas_productos = [c["name"] for c in inspect(db.engine).get_columns("productos")]
    if "talles" not in columnas_productos:
        db.session.execute(text("ALTER TABLE productos ADD COLUMN talles VARCHAR(200)"))
        db.session.commit()

    columnas_lineas = [c["name"] for c in inspect(db.engine).get_columns("lineas_pedido")]
    if "talle" not in columnas_lineas:
        db.session.execute(text("ALTER TABLE lineas_pedido ADD COLUMN talle VARCHAR(10)"))
        db.session.commit()

    # Migración liviana: agrega slug y lo rellena en los productos existentes
    columnas_productos = [c["name"] for c in inspect(db.engine).get_columns("productos")]
    if "slug" not in columnas_productos:
        db.session.execute(text("ALTER TABLE productos ADD COLUMN slug VARCHAR(200)"))
        db.session.commit()

    for p in Producto.query.filter(
        (Producto.slug == None) | (Producto.slug == "")   # noqa: E711
    ).all():
        p.slug = generar_slug(p.nombre)
        db.session.commit()

    db.session.execute(text(
        "CREATE UNIQUE INDEX IF NOT EXISTS ix_productos_slug ON productos (slug)"
    ))
    db.session.commit()

    # Cupón de los jugadores del Varela Open (se crea una sola vez)
    if not Cupon.query.filter_by(codigo="VARELA5").first():
        db.session.add(Cupon(
            codigo="VARELA5",
            porcentaje=5,
            vence=date(2026, 11, 30),
            deporte="Tenis",
            excluir_nombre="Pack",
            usos_maximos=100,
        ))
        db.session.commit()

    # Los productos se cargan desde /admin/precios (CSV).

# =========================================================
# MERCADO PAGO
# =========================================================

MP_ACCESS_TOKEN = os.environ.get(
    "MP_ACCESS_TOKEN"
)

if MP_ACCESS_TOKEN:
    mp = mercadopago.SDK(
        MP_ACCESS_TOKEN
    )
else:
    mp = None

# =========================================================
# URL PÚBLICA PARA MERCADO PAGO
# =========================================================

# En Render definir URL_BASE=https://sopitenispadel.com.ar (sin barra final)
URL_PUBLICA = os.environ.get("URL_BASE", "http://127.0.0.1:5000").rstrip("/")

# Descuento de la tienda: 5% pagando por transferencia bancaria
# (en Black Friday las paletas pasan a 10%, ver BLACK_FRIDAY)
DESCUENTO_TRANSFERENCIA = 0.05

# ---------------------------------------------------------
# BLACK FRIDAY: se prende y se apaga solo según las fechas (hora argentina).
# Desde "aviso_desde" se muestra el anuncio ("se viene") y entre "inicio" y
# "fin" las paletas tienen 10% pagando por transferencia. Después del "fin"
# todo vuelve a la normalidad sin tocar nada.
# Para probar en la compu: BLACK_FRIDAY_FECHA=2026-11-28T10:00 simula esa fecha.
# ---------------------------------------------------------
HORA_ARGENTINA = timezone(timedelta(hours=-3))
DIAS_SEMANA = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
BLACK_FRIDAY = {
    "aviso_desde": datetime(2026, 11, 19, 0, 0, tzinfo=HORA_ARGENTINA),
    "inicio": datetime(2026, 11, 23, 0, 0, tzinfo=HORA_ARGENTINA),  # lunes 23/11
    "fin": datetime(2026, 12, 1, 0, 0, tzinfo=HORA_ARGENTINA),  # termina el lunes 30/11 a las 23:59
    "descuento_paletas": 0.10,
    "categoria": "Paletas",
}


# Navidad: la sección de regalos se muestra sola entre estas fechas.
# Las fechas límite son las sugeridas en el calendario: confirmarlas con el Correo y el reparto.
NAVIDAD = {
    "desde": datetime(2026, 12, 1, 0, 0, tzinfo=HORA_ARGENTINA),
    "hasta": datetime(2026, 12, 23, 0, 0, tzinfo=HORA_ARGENTINA),  # se sacó el 23/12
    "limite_zona": "lunes 22 de diciembre",
    "limite_correo": "viernes 18 de diciembre",
}


def navidad_activa():
    return NAVIDAD["desde"] <= ahora_argentina() < NAVIDAD["hasta"]


def ahora_argentina():
    simulada = os.environ.get("BLACK_FRIDAY_FECHA", "").strip()
    if simulada and not ES_PRODUCCION:
        try:
            return datetime.fromisoformat(simulada).replace(tzinfo=HORA_ARGENTINA)
        except ValueError:
            pass
    return datetime.now(HORA_ARGENTINA)


def estado_black_friday():
    """'activo' durante la promo, 'pronto' en los días de aviso, None el resto."""
    ahora = ahora_argentina()
    if BLACK_FRIDAY["inicio"] <= ahora < BLACK_FRIDAY["fin"]:
        return "activo"
    if BLACK_FRIDAY["aviso_desde"] <= ahora < BLACK_FRIDAY["inicio"]:
        return "pronto"
    return None


def es_paleta(producto):
    return (producto.categoria or "") == BLACK_FRIDAY["categoria"]


def es_pack(producto):
    """Los packs ya traen su propio descuento en el precio."""
    return "pack" in (producto.nombre or "").lower()


def descuento_transferencia_de(producto):
    """Qué parte se descuenta pagando por transferencia (0.05 = 5%)."""
    if es_pack(producto):
        return 0
    if es_paleta(producto) and estado_black_friday() == "activo":
        return BLACK_FRIDAY["descuento_paletas"]
    return DESCUENTO_TRANSFERENCIA


def precio_transferencia_de(producto):
    d = descuento_transferencia_de(producto)
    return round(producto.precio * (1 - d)) if d else None


def total_con_transferencia(items):
    """Descuento por transferencia: 5% en todo (10% en paletas durante Black
    Friday), menos en los packs y en las unidades que ya van en un combo."""
    total = 0
    for item in items:
        en_combo = item.get("combo_cant", 0)
        normales = item["cantidad"] - en_combo
        d = descuento_transferencia_de(item["producto"])
        total += round(normales * item["producto"].precio * (1 - d)) + en_combo * item.get("precio_combo", 0)
    return total


# ---------------------------------------------------------
# COMBOS: descuento automático en el carrito cuando el cliente lleva todos los
# productos del combo. Cada parte tiene su precio dentro del combo, así el
# total cierra exacto y el stock se descuenta de cada producto como siempre.
# Los productos se buscan por nombre (sin mayúsculas). El combo no se suma al
# descuento por transferencia ni a los cupones: se aplica el mejor precio.
# Para apagarlo: "activo": False (o poner una fecha en "hasta").
# ---------------------------------------------------------
COMBOS = [
    {
        "id": "head-pro-wilson",
        "activo": True,
        "hasta": None,   # ej: date(2026, 12, 31)
        "titulo": "Combo 2 tubos Head Pro + 2 overgrips Wilson",
        "precio": 34900,
        "partes": [
            # (nombres que cuentan, cantidad por combo, precio de cada unidad en el combo)
            {"nombres": ["pelotas head pro - tubo x3", "head pro tubo x3"], "cantidad": 2, "precio": 10900},
            {"nombres": ["overgrip wilson"], "cantidad": 2, "precio": 6550},
        ],
    },
]


def combos_activos():
    hoy = hoy_argentina()
    return [c for c in COMBOS if c["activo"] and (not c["hasta"] or hoy <= c["hasta"])]


def _parte_de(combo, producto):
    nombre = (producto.nombre or "").strip().lower()
    return next((parte for parte in combo["partes"] if nombre in parte["nombres"]), None)


def combo_de_producto(producto):
    """El combo activo en el que entra este producto (para mostrarlo en su página)."""
    for combo in combos_activos():
        if _parte_de(combo, producto):
            return combo
    return None


def precio_normal_combo(combo):
    """Lo que salen las partes del combo compradas por separado."""
    total = 0
    for parte in combo["partes"]:
        p = (Producto.query.filter(db.func.lower(Producto.nombre).in_(parte["nombres"]), Producto.stock > 0)
             .order_by(Producto.stock.desc()).first())
        if not p:
            return None
        total += p.precio * parte["cantidad"]
    return total


def aplicar_combos(items):
    """Marca en los ítems del carrito cuántas unidades van dentro de un combo y
    recalcula su subtotal. Devuelve la lista de combos aplicados con su ahorro."""
    aplicados = []
    for item in items:
        item.pop("combo_cant", None)
        item.pop("precio_combo", None)
    for combo in combos_activos():
        disponibles = []
        for parte in combo["partes"]:
            unidades = sum(i["cantidad"] - i.get("combo_cant", 0) for i in items
                           if _parte_de(combo, i["producto"]) is parte)
            disponibles.append(unidades // parte["cantidad"])
        veces = min(disponibles) if disponibles else 0
        if veces <= 0:
            continue
        ahorro = 0
        for parte in combo["partes"]:
            faltan = veces * parte["cantidad"]
            for i in items:
                if faltan <= 0:
                    break
                if _parte_de(combo, i["producto"]) is not parte:
                    continue
                libres = i["cantidad"] - i.get("combo_cant", 0)
                usar = min(libres, faltan)
                if usar <= 0:
                    continue
                i["combo_cant"] = i.get("combo_cant", 0) + usar
                i["precio_combo"] = parte["precio"]
                i["combo_titulo"] = combo["titulo"]
                ahorro += usar * (i["producto"].precio - parte["precio"])
                faltan -= usar
        aplicados.append({"titulo": combo["titulo"], "veces": veces, "ahorro": ahorro})
    for item in items:
        n = item.get("combo_cant", 0)
        item["subtotal"] = n * item.get("precio_combo", 0) + (item["cantidad"] - n) * item["producto"].precio
    return aplicados


def hay_pelotas(deporte_slug, solo_cajas=False):
    """¿Queda alguna pelota de ese deporte a la venta? (para no ofrecer lo que no hay)"""
    q = Producto.query.filter(Producto.deporte == NAV_DEPORTES[deporte_slug], Producto.categoria == "Pelotas",
                              Producto.stock > 0).filter(con_foto())
    if solo_cajas:
        q = q.filter(db.func.lower(Producto.nombre).like("caja%"))
    return q.first() is not None


def popup_cajas(deporte_slug):
    """El cartel de cajas x24, con las marcas de ese deporte y solo si hay stock."""
    if estado_black_friday() or not hay_pelotas(deporte_slug, solo_cajas=True):
        return None
    return dict({k: v for k, v in POPUP.items() if k != "textos"}, texto=POPUP["textos"][deporte_slug])


def _se_puede_completar(parte, faltan):
    return Producto.query.filter(db.func.lower(Producto.nombre).in_(parte["nombres"]),
                                 Producto.stock >= faltan).first() is not None


def combos_casi(items):
    """Combos a los que al cliente le falta poco (para sugerirle que los complete).
    Si no hay stock de lo que falta, no se sugiere."""
    sugerencias = []
    for combo in combos_activos():
        tiene = {id(parte): 0 for parte in combo["partes"]}
        for i in items:
            parte = _parte_de(combo, i["producto"])
            if parte:
                tiene[id(parte)] += i["cantidad"] - i.get("combo_cant", 0)
        faltan = [(p, p["cantidad"] - tiene[id(p)]) for p in combo["partes"] if tiene[id(p)] < p["cantidad"]]
        if any(tiene.values()) and faltan and all(_se_puede_completar(p, n) for p, n in faltan):
            sugerencias.append(combo)
    return sugerencias


def lineas_de(item):
    """Una o dos líneas (unidades en combo y normales) con su precio, para el
    pedido y para Mercado Pago. Si hay cupón, el ítem trae su precio_unitario."""
    p = item["producto"]
    if "precio_unitario" in item:
        return [(p.nombre, item["cantidad"], item["precio_unitario"])]
    n = item.get("combo_cant", 0)
    lineas = []
    if n:
        lineas.append((f"{p.nombre} (combo)", n, item["precio_combo"]))
    if item["cantidad"] - n:
        lineas.append((p.nombre, item["cantidad"] - n, p.precio))
    return lineas


# =========================================================
# ENVÍO POR CORREO ARGENTINO (MiCorreo)
# =========================================================

# (peso por unidad en g, largo, ancho, alto en cm). Son estimaciones: ajustalas.
EMBALAJE = {
    "Palas":        (600, 50, 30, 12),
    "Raquetas":     (350, 70, 30, 10),
    "Pelotas":      (220, 25, 8, 8),     # un tubo
    "Calzado":      (1100, 35, 25, 15),
    "Indumentaria": (400, 30, 25, 5),
    "Accesorios":   (80, 20, 15, 3),
}
EMBALAJE_DEFECTO = (500, 30, 20, 10)


def embalaje_de(producto):
    categoria = producto.categoria or ""
    for clave, valores in EMBALAJE.items():
        if categoria.startswith(clave):
            return valores
    return EMBALAJE_DEFECTO


def dimensiones_carrito(items):
    """Peso total y medidas del bulto estimadas a partir del carrito."""
    peso, largo, ancho, alto = 300, 0, 0, 0  # 300 g de embalaje
    for item in items:
        p, l, a, h = embalaje_de(item["producto"])
        unidades = item["cantidad"] * (3 if es_pack(item["producto"]) else 1)
        peso += p * unidades
        largo, ancho = max(largo, l), max(ancho, a)
        alto += h * unidades
    return {
        "weight": int(peso),
        "length": int(largo),
        "width": int(ancho),
        "height": int(min(alto, 40)),
    }


def normalizar_cp(texto):
    """Extrae los 4 dígitos del código postal (acepta 'B1878ABC', '1878', etc.)."""
    m = re.search(r"\d{4}", texto or "")
    return m.group(0) if m else None


# Localidades con entrega propia gratuita (Zona Sur cercana a Quilmes).
# La validación se hace en el servidor usando localidad y provincia.
def normalizar_localidad(texto):
    texto = unicodedata.normalize("NFKD", (texto or "").strip().lower())
    texto = "".join(c for c in texto if not unicodedata.combining(c))
    texto = re.sub(r"[^a-z0-9]+", " ", texto)
    return " ".join(texto.split())


# Solo estas localidades (pedido del dueño, 30/11/2026). Para sumar o sacar una,
# editá esta lista y el texto ZONA_GRATIS_TEXTO.
LOCALIDADES_ZONA_SUR_GRATIS = {
    "quilmes", "quilmes oeste", "quilmes este", "quilmes centro",
    "bernal", "bernal oeste", "bernal este",
    "ezpeleta", "ezpeleta oeste", "ezpeleta este",
    "hudson",
    "berazategui", "berazategui oeste", "berazategui este", "berazategui centro",
    "san francisco solano", "solano", "san fco solano",
    "florencio varela", "varela", "f varela",
}
ZONA_GRATIS_TEXTO = "Quilmes, Bernal, Ezpeleta, Hudson, Berazategui, San Francisco Solano y Florencio Varela"


# Códigos postales de la zona gratis: 1876 a 1888 (Bernal, Quilmes, Solano,
# Ezpeleta, Berazategui, Hudson y Florencio Varela).
CP_ZONA_GRATIS = {str(n) for n in range(1876, 1889)}


def es_zona_sur_gratis(localidad, provincia, cp=""):
    """Entrega gratis si el código postal está en la zona o, si no hay código
    postal válido, si la localidad de Buenos Aires está en la lista."""
    cp4 = normalizar_cp(cp)
    if cp4:
        return cp4 in CP_ZONA_GRATIS
    prov = normalizar_localidad(provincia)
    loc = normalizar_localidad(localidad)
    if prov not in {
        "buenos aires", "provincia de buenos aires", "pcia buenos aires",
        "bs as", "gba", "gran buenos aires",
    }:
        return False
    return loc in {normalizar_localidad(x) for x in LOCALIDADES_ZONA_SUR_GRATIS}


def tarifas_envio(items, subtotal, cp):
    """Fuera de Zona Sur, el envío siempre se cobra según Correo Argentino."""
    return micorreo.cotizar_envio(cp, dimensiones_carrito(items))


def resolver_envio(items, subtotal, cp_texto, codigo, localidad="", provincia=""):
    """Recalcula el envío en servidor; nunca confía en el precio enviado por el navegador."""
    if es_zona_sur_gratis(localidad, provincia, cp_texto):
        return 0, "Entrega gratis a domicilio"
    try:
        opciones = tarifas_envio(items, subtotal, normalizar_cp(cp_texto))
    except micorreo.MiCorreoError:
        app.logger.exception("No se pudo cotizar el envío")
        raise
    if not opciones:
        raise micorreo.MiCorreoError("Correo Argentino no devolvió tarifas para ese destino.")
    elegida = next((o for o in opciones if o["codigo"] == codigo), opciones[0])
    return elegida["precio"], elegida["nombre"]


# Datos que se muestran al cliente que paga por transferencia
DATOS_TRANSFERENCIA = {
    "titular": os.environ.get("TRANSFER_TITULAR", ""),
    "cbu": os.environ.get("TRANSFER_CBU", ""),
    "alias": os.environ.get("TRANSFER_ALIAS", ""),
}
WHATSAPP_VENDEDOR = os.environ.get("WHATSAPP_VENDEDOR", "")

# =========================================================
# FILTROS Y HELPERS DE PLANTILLA
# =========================================================

@app.template_filter("pesos")
def filtro_pesos(valor):
    return "$" + "{:,.0f}".format(valor or 0).replace(",", ".")


@app.template_filter("hora_ar")
def filtro_hora_ar(fecha):
    # Las fechas se guardan en UTC; Argentina es UTC-3 todo el año
    return (fecha - timedelta(hours=3)).strftime("%d/%m/%Y %H:%M")


# Parámetros de la URL que sí merecen canonical propio (el resto apunta a la URL limpia)
PARAMS_CANONICOS = ("categoria", "sub", "marca")


def url_abs(ruta):
    """Ruta relativa -> URL absoluta (si ya es absoluta, queda igual)."""
    return ruta if ruta.startswith("http") else f"{URL_PUBLICA}{ruta}"


# Medición de visitas. Se activan solo si están cargadas en Render:
#   GA4_ID          -> Google Analytics 4 (ej: G-ABC123XYZ)
#   META_PIXEL_ID   -> píxel de Meta / Facebook-Instagram (ej: 123456789012345)
#   GOOGLE_VERIFICACION -> código de verificación de Google Search Console
MEDICION = {
    "ga4": os.environ.get("GA4_ID", "").strip(),
    "pixel": os.environ.get("META_PIXEL_ID", "").strip(),
    "google_verificacion": os.environ.get("GOOGLE_VERIFICACION", "").strip(),
    # PostHog (grabaciones de visitas, mapas de calor, embudos). La clave es pública;
    # solo se activa en la tienda publicada para no mezclar las pruebas locales.
    "posthog": (os.environ.get("POSTHOG_KEY", "").strip()
                or ("phc_rya7vzNbbm3JRcCusT2JuUTLGqgc9AJV3RrSMjuFraHZ" if ES_PRODUCCION else "")),
    "posthog_host": os.environ.get("POSTHOG_HOST", "https://us.i.posthog.com").strip(),
}


@app.context_processor
def medicion():
    return {"medicion": MEDICION}


@app.template_global()
def url_filtro(clave=None, valor=None, limpiar=()):
    """URL de la página actual prendiendo/apagando un filtro y conservando el resto.
    url_filtro('forma', 'Redonda') -> agrega o saca ?forma=Redonda."""
    args = request.args.to_dict()
    for k in limpiar:
        args.pop(k, None)
    if clave:
        if args.get(clave) == valor:
            args.pop(clave)
        else:
            args[clave] = valor
    return request.path + (("?" + urlencode(args)) if args else "")


@app.context_processor
def zona_gratis_ctx():
    return {"zona_gratis": ZONA_GRATIS_TEXTO}


@app.context_processor
def aviso_agregado_ctx():
    """Lo que se acaba de agregar al carrito (se muestra una sola vez)."""
    if request.endpoint in ("carrito_ver", "carrito_pagar"):
        session.pop("agregado", None)   # en el carrito ya se ve
        return {"aviso_agregado": None}
    return {"aviso_agregado": session.pop("agregado", None)}


@app.context_processor
def whatsapp_ctx():
    """Mensaje del botón flotante de WhatsApp según la página en la que está el
    cliente (así ya sabemos de qué producto habla), y el texto de la burbujita
    de invitación (None = no se muestra, por ejemplo en el carrito o el pago)."""
    endpoint = request.endpoint or ""
    args = request.view_args or {}
    mensaje = "Hola SOPI! Quiero hacer una consulta."
    burbuja = "¿Te ayudamos a elegir tu paleta? Escribinos por WhatsApp."
    if endpoint == "producto_detalle" and args.get("slug"):
        p = Producto.query.filter_by(slug=args["slug"]).first()
        if p:
            mensaje = f"Hola SOPI! Quiero consultar por {p.nombre}: {url_abs(url_for('producto_detalle', slug=p.slug))}"
            burbuja = ("¿Dudas con esta paleta? Te ayudamos a elegir según tu nivel."
                       if es_paleta(p) else "¿Tenés dudas con este producto? Escribinos.")
    elif endpoint in ("carrito_ver", "carrito_pagar"):
        mensaje, burbuja = "Hola SOPI! Tengo una duda con mi compra.", None
    elif endpoint.startswith("pedido") or endpoint == "resultado_pago":
        mensaje, burbuja = "Hola SOPI! Tengo una consulta sobre mi pedido.", None
    elif endpoint == "black_friday_pagina":
        mensaje = "Hola SOPI! Quiero consultar por la promo de Black Friday."
        burbuja = "¿No sabés qué paleta elegir? Te ayudamos por WhatsApp."
    elif endpoint in ("catalogo", "catalogo_tenis", "catalogo_padel"):
        slug = args.get("deporte_slug") or endpoint.replace("catalogo_", "")
        deporte = NAV_DEPORTES.get(slug, "")
        categoria = request.args.get("categoria") or ""
        que = f"{categoria.lower()} de {deporte.lower()}" if categoria else f"algo de {deporte.lower()}"
        mensaje = f"Hola SOPI! Estoy buscando {que}.".replace("  ", " ")
        if deporte == "Tenis":
            burbuja = "¿Buscás raqueta, pelotas o grips? Te ayudamos por WhatsApp."
    elif endpoint.startswith("admin") or endpoint.startswith("legales.admin"):
        burbuja = None
    return {"wa_mensaje": mensaje, "wa_burbuja": burbuja}


@app.context_processor
def black_friday_ctx():
    estado = estado_black_friday()
    ultimo_dia = BLACK_FRIDAY["fin"] - timedelta(minutes=1)
    return {
        "black_friday": {
            "estado": estado,
            "inicio_iso": BLACK_FRIDAY["inicio"].isoformat(),
            "fin_iso": BLACK_FRIDAY["fin"].isoformat(),
            "pct": round(BLACK_FRIDAY["descuento_paletas"] * 100),
            # textos de fechas armados desde la configuración (ej: "23 al 30/11")
            "fechas": f"{BLACK_FRIDAY['inicio'].day} al {ultimo_dia.day}/{ultimo_dia.month}",
            "dia_inicio": f"{DIAS_SEMANA[BLACK_FRIDAY['inicio'].weekday()]} {BLACK_FRIDAY['inicio'].day}",
            "dia_fin": f"{DIAS_SEMANA[ultimo_dia.weekday()]} {ultimo_dia.day}",
            "inicio_txt": BLACK_FRIDAY["inicio"].strftime("%d/%m/%Y"),
            "fin_txt": ultimo_dia.strftime("%d/%m/%Y"),
        } if estado else None,
        "precio_transferencia_de": precio_transferencia_de,
        "es_paleta": es_paleta,
    }


def compra_para_medir(pedido):
    """Datos de la compra para Analytics y Meta, una sola vez por pedido
    (si el cliente recarga la página no se cuenta dos veces)."""
    if not pedido or pedido.estado == ESTADO_FALLIDO:
        return None
    medidos = session.get("compras_medidas", [])
    if pedido.id in medidos:
        return None
    session["compras_medidas"] = (medidos + [pedido.id])[-20:]
    return {
        "id": pedido.id,
        "total": pedido.total,
        "envio": pedido.costo_envio or 0,
        "items": [
            {"item_id": str(l.producto_id or ""), "item_name": l.nombre_producto,
             "price": l.precio_unitario, "quantity": l.cantidad}
            for l in pedido.lineas
        ],
    }


@app.context_processor
def seo_helpers():
    """Helpers de SEO disponibles en todas las plantillas."""
    qs = {k: request.args[k] for k in PARAMS_CANONICOS if request.args.get(k)}
    canonical = f"{URL_PUBLICA}{request.path}" + (f"?{urlencode(qs)}" if qs else "")
    return {"url_abs": url_abs, "canonical_default": canonical}


@app.template_global()
def url_producto(p):
    """URL del producto: con slug si lo tiene, si no la vieja por id (que redirige)."""
    if p.slug:
        return url_for("producto_detalle", slug=p.slug)
    return url_for("producto", producto_id=p.id)


# =========================================================
# NAVEGACIÓN
# =========================================================

NAV_DEPORTES = {
    "tenis": "Tenis",
    "padel": "Pádel",
}
@app.context_processor
def inyectar_nav_categorias():
    try:
        nav, nav_grupos = {}, {}
        for slug, nombre in NAV_DEPORTES.items():
            filas = (db.session.query(Producto.categoria)
                     .filter(Producto.deporte == nombre, con_foto())
                     .distinct()
                     .all())
            nav[slug] = sorted({c for (c,) in filas if c}, key=clave_categoria)
            nav_grupos[slug] = agrupar_categorias(nav[slug])
        return {"nav_categorias": nav, "nav_grupos": nav_grupos, "nav_arbol": arbol_por_deporte()}
    except Exception:
        app.logger.exception("No se pudieron cargar las categorías del menú")
        db.session.rollback()
        return {"nav_categorias": {}, "nav_grupos": {}, "nav_arbol": {}}


def arbol_por_deporte():
    """Menú del celular, por deporte:
    [{'nombre': 'Raquetas', 'hijos': [{'genero': None, 'categoria': 'Raquetas', 'subs': ['Babolat', 'Head']}]},
     {'nombre': 'Indumentaria', 'hijos': [{'genero': 'Hombre', 'categoria': 'Indumentaria Hombre', 'subs': [...]},
                                          {'genero': 'Mujer', ...}]},
     {'nombre': 'Grips', 'hijos': [{'genero': None, 'categoria': 'Grips', 'subs': []}]}, ...]"""
    filas = (db.session.query(Producto.deporte, Producto.categoria, Producto.nombre, Producto.marca)
             .filter(con_foto()).all())
    resultado = {}
    for slug, deporte in NAV_DEPORTES.items():
        productos = [
            Producto(deporte=d, categoria=c, nombre=n, marca=m)
            for d, c, n, m in filas if d == deporte and c
        ]
        subs = subcategorias_de(productos)
        grupos = {}
        for categoria in sorted({p.categoria for p in productos}, key=clave_categoria):
            grupo, genero = grupo_y_sub(categoria)
            grupos.setdefault(grupo, []).append(
                {"genero": genero, "categoria": categoria, "subs": subs.get(categoria, [])}
            )
        resultado[slug] = [{"nombre": g, "hijos": h} for g, h in grupos.items()]
    return resultado

# =========================================================
# CONTEXTO BASE
# =========================================================

def fotos_disponibles():
    """Nombres (en minúscula) de las fotos que hay en static/img."""
    carpeta = os.path.join(app.static_folder, "img")
    try:
        return [f.lower() for f in os.listdir(carpeta)]
    except OSError:
        return []


def con_foto():
    """Condición para mostrar solo productos cuya foto existe de verdad.
    Un producto sin foto, o con una foto que no está en static/img, no se
    muestra en la tienda (catálogo, menú, inicio, ficha, sitemap y feed)."""
    return db.func.lower(db.func.coalesce(Producto.imagen, "")).in_(fotos_disponibles())


def productos_destacados(deporte=None, cantidad=4):
    """Últimos productos cargados, con stock y con foto."""
    query = Producto.query.filter(
        Producto.stock > 0,
        con_foto(),
    )
    if deporte:
        query = query.filter_by(deporte=deporte)
    return query.order_by(Producto.id.desc()).limit(cantidad).all()


# Productos que se muestran en "Lo más vendido" del inicio mientras la tienda
# tiene pocas ventas propias. Elegidos por lo que más se vende en Mercado Libre
# (nov. 2026). Se buscan por nombre exacto; si alguno no está o no tiene stock,
# se saltea.
MAS_VENDIDOS_BASE = {
    "Pádel": [
        "Nox AT10 Genius 18k Alum 2026",
        "Adidas Metalbone HRD 3.5",
        "Bullpadel Vertex 05 2026",
        "Nox AT10 Pro Cup Soft 2026",
        "Bullpadel Next x3",
        "Head Padel Pro+ Tubo x3",
    ],
    "Tenis": [
        "Pelotas Head Pro - Tubo x3",
        "Pelotas Penn Premiere - Tubo x3",
        "Head Speed Pro 2026",
        "Raqueta Wilson Ultra 100 V5",
        "Overgrip Tourna Grip XL x3",
        "Raqueta Babolat Pure Drive 98 Gen11",
    ],
}


def _visibles(deporte):
    return Producto.query.filter(
        Producto.deporte == deporte, Producto.stock > 0, con_foto()
    )


def mas_vendidos(deporte, cantidad=4):
    """Lo más vendido de un deporte: primero lo que más unidades se vendió en
    pedidos pagos de los últimos 90 días; si no alcanza, se completa con
    MAS_VENDIDOS_BASE."""
    desde = datetime.utcnow() - timedelta(days=90)
    filas = (
        db.session.query(LineaPedido.producto_id, db.func.sum(LineaPedido.cantidad))
        .join(Pedido, Pedido.id == LineaPedido.pedido_id)
        .filter(Pedido.estado == ESTADO_PAGADO, Pedido.creado_en >= desde,
                LineaPedido.producto_id != None)   # noqa: E711
        .group_by(LineaPedido.producto_id)
        .order_by(db.func.sum(LineaPedido.cantidad).desc())
        .limit(cantidad * 3)
        .all()
    )
    visibles = {p.id: p for p in _visibles(deporte).filter(
        Producto.id.in_([pid for pid, _ in filas] or [0])
    )}
    elegidos = [visibles[pid] for pid, _ in filas if pid in visibles][:cantidad]

    for nombre in MAS_VENDIDOS_BASE.get(deporte, []):
        if len(elegidos) >= cantidad:
            break
        p = _visibles(deporte).filter(db.func.lower(Producto.nombre) == nombre.lower()).first()
        if p and p not in elegidos:
            elegidos.append(p)
    return elegidos


def recien_llegados(deporte, cantidad=4, excluir=()):
    """Lo último que entró de un deporte, con stock y foto: el producto más nuevo
    de cada categoría, en el orden del menú (paletas y raquetas primero), para
    que no salgan 4 gorras seguidas. Si hay menos categorías que lugares, se
    completa con los siguientes más nuevos."""
    nuevos = [p for p in _visibles(deporte).order_by(Producto.id.desc()).limit(400)
              if p not in excluir]
    primero_de_cada = {}
    for p in nuevos:
        primero_de_cada.setdefault(p.categoria, p)
    elegidos = sorted(primero_de_cada.values(), key=lambda p: clave_categoria(p.categoria))[:cantidad]
    for p in nuevos:
        if len(elegidos) >= cantidad:
            break
        if p not in elegidos:
            elegidos.append(p)
    return elegidos


def bloques_portada():
    """Un bloque por deporte para el inicio: lo más vendido y lo recién llegado."""
    bloques = []
    for slug, deporte in NAV_DEPORTES.items():
        top = mas_vendidos(deporte)
        bloques.append({
            "slug": slug,
            "deporte": deporte,
            "mas_vendidos": top,
            "nuevos": recien_llegados(deporte, excluir=top),
        })
    return bloques


def obtener_contexto_base(
    deporte_slug=None
):

    carrito = session.get(
        "carrito",
        {}
    )

    total_items = sum(
        carrito.values()
    )

    destacados = productos_destacados()

    return {
        "nav_deportes": NAV_DEPORTES,
        "deporte_slug": deporte_slug,
        "total_items_carrito": total_items,
        "destacados": destacados,
    }


# =========================================================
# PRODUCTOS
# =========================================================

def obtener_productos_por_deporte(
    deporte_slug,
    filtros
):

    query = Producto.query.filter_by(
        deporte=NAV_DEPORTES[deporte_slug]
    ).filter(con_foto())

    # Búsqueda
    if filtros.get("q"):

        q = f"%{filtros['q']}%"

        query = query.filter(
            (Producto.nombre.ilike(q))
            | (Producto.marca.ilike(q))
        )

    # Categoría
    if filtros.get("categoria"):
        cat = filtros["categoria"]
        if cat == "Indumentaria":
            # el grupo completo: Hombre + Mujer
            query = query.filter(Producto.categoria.like("Indumentaria%"))
        else:
            query = query.filter_by(categoria=cat)

    # Marca
    if filtros.get("marca"):

        query = query.filter_by(
            marca=filtros["marca"]
        )

    # Precio máximo
    if filtros.get("max_precio"):

        try:

            max_precio = int(
                filtros["max_precio"]
            )

            query = query.filter(
                Producto.precio <= max_precio
            )

        except ValueError:
            pass

    # Orden
    orden = filtros.get(
        "orden",
        "relevancia"
    )

    if orden == "precio_asc":

        query = query.order_by(
            Producto.precio.asc()
        )

    elif orden == "precio_desc":

        query = query.order_by(
            Producto.precio.desc()
        )

    elif orden == "nombre":

        query = query.order_by(
            Producto.nombre.asc()
        )

    elif orden == "stock":

        query = query.order_by(
            Producto.stock.desc()
        )

    return query.all()


# Orden en que se muestran las categorías en el catálogo.
# Las que no estén acá van después, por orden alfabético.
ORDEN_CATEGORIAS = [
    "Paletas", "Raquetas",   # lo primero que busca el cliente
    "Palas", "Pelotas",
    "Indumentaria Hombre", "Indumentaria Mujer",
    "Accesorios",
]


def clave_categoria(categoria):
    if categoria in ORDEN_CATEGORIAS:
        return (0, ORDEN_CATEGORIAS.index(categoria), "")
    return (1, 0, categoria.lower())


# ---------------------------------------------------------
# SUBCATEGORÍAS: salen solas del nombre o de la marca de cada producto.
#   "por": "tipo"  -> se busca alguna de las palabras en el nombre
#                     (con "primera": True, solo en la primera palabra)
#   "por": "marca" -> una subcategoría por marca (si hay más de una)
#   "resto"        -> dónde van los que no coinciden con ningún tipo
#   "titulo"       -> título de la página filtrada ({sub}, {sub_min})
# La clave es (deporte, categoría) o solo la categoría (vale para los dos deportes).
# El orden de "tipos" es el orden en que se muestran.
# ---------------------------------------------------------
REGLAS_SUB = {
    "Indumentaria Hombre": {
        "por": "tipo", "primera": True, "resto": "Otros", "titulo": "{sub} de hombre",
        "tipos": [
            ("Remeras", ("remera", "camiseta")),
            ("Chombas", ("chomba", "polo")),
            ("Camperas y buzos", ("campera", "buzo")),
            ("Shorts y bermudas", ("short", "bermuda")),
            ("Pantalones", ("pantalon",)),
        ],
    },
    "Indumentaria Mujer": {
        "por": "tipo", "primera": True, "resto": "Otros", "titulo": "{sub} de mujer",
        "tipos": [
            ("Musculosas, remeras y tops", ("musculosa", "remera", "top", "camiseta")),
            ("Camperas y buzos", ("campera", "buzo")),
            ("Calzas y shorts", ("calza", "short")),
            ("Polleras y vestidos", ("pollera", "vestido", "skort")),
            ("Pantalones", ("pantalon",)),
        ],
    },
    ("Tenis", "Raquetas"): {"por": "marca", "titulo": "Raquetas {sub}"},
    ("Tenis", "Pelotas"): {"por": "marca", "titulo": "Pelotas {sub}"},
    ("Tenis", "Overgrips"): {"por": "marca", "titulo": "Overgrips {sub}"},
    ("Tenis", "Calzado"): {
        "por": "tipo", "resto": "Unisex", "titulo": "Calzado {sub_min}",
        "tipos": [
            ("Hombre", ("men", "man", "hombre")),
            ("Mujer", ("women", "woman", "mujer")),
        ],
    },
    ("Pádel", "Paletas"): {"por": "marca", "titulo": "Paletas {sub}"},
    ("Pádel", "Pelotas"): {"por": "marca", "titulo": "Pelotas {sub}"},
    ("Pádel", "Overgrips"): {
        "por": "tipo", "resto": "Overgrips sueltos", "titulo": "{sub}",
        "tipos": [
            ("Overgrips x3", ("x3", "blister")),
            ("Cajas y carameleras", ("caramelera", "caja", re.compile(r"^x\d{2,}$"))),
        ],
    },
    ("Pádel", "Accesorios"): {
        "por": "tipo", "resto": "Otros accesorios", "titulo": "{sub}",
        "tipos": [
            ("Mochilas", ("mochila", "mochilas")),
            ("Bandoleras", ("bandolera", "bandoleras")),
            ("Paleteros", ("paletera", "paletero", "paleteros")),
            ("Bolsos", ("bolso", "bolsos")),
        ],
    },
    ("Pádel", "Accesorios Textil"): {
        "por": "tipo", "resto": "Otros textiles", "titulo": "{sub}",
        "tipos": [
            ("Medias", ("medias", "media")),
            ("Muñequeras", ("munequera", "munequeras")),
            ("Gorras y viseras", ("gorra", "gorras", "visera", "viseras")),
        ],
    },
}
SEPARADOR_SUB = " · "


def regla_de(deporte, categoria):
    return REGLAS_SUB.get((deporte, categoria)) or REGLAS_SUB.get(categoria)


# Marcas que se escriben en mayúsculas (siglas): no se pasan a "Niu" / "Ama"
MARCAS_EN_MAYUSCULAS = {"NIU", "AMA"}


def normalizar_marca(marca):
    """'HEAD' -> 'Head', 'PRO GO' -> 'Pro Go'; las que ya tienen minúsculas quedan igual.
    Las de MARCAS_EN_MAYUSCULAS quedan en mayúsculas ('Niu' -> 'NIU')."""
    marca = (marca or "").strip()
    if marca.upper() in MARCAS_EN_MAYUSCULAS:
        return marca.upper()
    return marca.title() if marca.isupper() else marca


def subcategoria_de(deporte, categoria, nombre, marca):
    """Subcategoría de un producto, o None si su categoría no tiene subcategorías."""
    regla = regla_de(deporte, categoria)
    if not regla:
        return None
    if regla["por"] == "marca":
        return normalizar_marca(marca) or "Otras marcas"
    palabras = slugify(nombre).split("-")
    if regla.get("primera"):
        palabras = palabras[:1]
    for tipo, claves in regla["tipos"]:
        for clave in claves:
            if any((clave.match(p) if hasattr(clave, "match") else p == clave) for p in palabras):
                return tipo
    return regla["resto"]


def subcategoria(producto):
    return subcategoria_de(producto.deporte, producto.categoria, producto.nombre, producto.marca)


def orden_sub(deporte, categoria, sub):
    """Para ordenar: los tipos en el orden de la regla (el resto al final); las marcas por nombre."""
    regla = regla_de(deporte, categoria) or {}
    tipos = [t for t, _ in regla.get("tipos", [])]
    if sub in tipos:
        return (0, tipos.index(sub), "")
    return (1 if regla.get("por") == "marca" else 2, 0, (sub or "").lower())


def subcategorias_de(productos):
    """{categoria: [subs ordenadas]} solo para categorías con más de una subcategoría.
    (Una categoría con una sola marca o un solo tipo no se divide.)"""
    subs = {}
    for p in productos:
        s = subcategoria(p)
        if s:
            subs.setdefault((p.deporte, p.categoria), set()).add(s)
    return {
        cat: sorted(ss, key=lambda s, d=dep, c=cat: orden_sub(d, c, s))
        for (dep, cat), ss in subs.items() if len(ss) > 1
    }


def seccion_de(producto, divididas):
    """Sección del catálogo: 'Raquetas · Head', 'Indumentaria Hombre · Remeras' o solo la categoría."""
    categoria = producto.categoria or "Otros"
    if categoria in divididas:
        return f"{categoria}{SEPARADOR_SUB}{subcategoria(producto)}"
    return categoria


def agrupar_por_categoria(productos):
    """[(seccion, [productos...]), ...] respetando el orden de ORDEN_CATEGORIAS
    y, dentro de cada categoría, el orden de sus subcategorías."""
    divididas = subcategorias_de(productos)
    deporte = productos[0].deporte if productos else ""
    grupos = {}
    for p in productos:
        grupos.setdefault(seccion_de(p, divididas), []).append(p)

    def clave(seccion):
        categoria, _, sub = seccion.partition(SEPARADOR_SUB)
        return (*clave_categoria(categoria), orden_sub(deporte, categoria, sub) if sub else (-1, 0, ""))

    return sorted(grupos.items(), key=lambda g: clave(g[0]))


@app.template_global()
def partes_seccion(seccion):
    """'Indumentaria Hombre · Remeras' -> ('Indumentaria', 'Hombre · Remeras');
    'Raquetas · Head' -> ('Raquetas', 'Head'); 'Pelotas' -> ('Pelotas', None)."""
    categoria, _, sub = seccion.partition(SEPARADOR_SUB)
    grupo, genero = grupo_y_sub(categoria)
    detalle = SEPARADOR_SUB.join(x for x in (genero, sub) if x)
    return grupo, (detalle or None)

def grupo_y_sub(categoria):
    """'Indumentaria Hombre' -> ('Indumentaria', 'Hombre'); 'Palas' -> ('Palas', None)"""
    if (categoria or "").startswith("Indumentaria "):
        return "Indumentaria", categoria.split(" ", 1)[1]
    return categoria, None


def agrupar_categorias(categorias):
    """Arma el menú: [{'nombre', 'valor', 'subs': [{'nombre', 'valor'}]}]"""
    grupos = {}
    for c in categorias:
        grupo, sub = grupo_y_sub(c)
        g = grupos.setdefault(grupo, {"nombre": grupo, "valor": grupo, "subs": []})
        if sub:
            g["subs"].append({"nombre": sub, "valor": c})
    return list(grupos.values())

def obtener_categorias_y_marcas(
    deporte_slug
):

    productos = Producto.query.filter_by(
        deporte=NAV_DEPORTES[deporte_slug]
    ).filter(con_foto()).all()

    categorias = sorted(
        {p.categoria for p in productos if p.categoria},
        key=clave_categoria
    )

    marcas = sorted(
        list(
            set(
                p.marca
                for p in productos
                if p.marca
            )
        )
    )

    return categorias, marcas


# =========================================================
# SEO POR PÁGINA (título, descripción, JSON-LD)
# =========================================================

SEO_CATALOGO = {
    "padel": {
        "title": "Paletas, pelotas y accesorios de pádel | SOPI Sports",
        "desc": "Paletas de pádel Adidas, Bullpadel, Nox, Siux y más, pelotas, grips e indumentaria. Envíos a todo el país.",
        "h1": "Pádel: paletas, pelotas y accesorios",
        "intro": "Encontrá paletas de pádel de las mejores marcas, pelotas, grips, bolsos e indumentaria. Enviamos a todo el país y, si pagás por transferencia, tenés 5% de descuento.",
    },
    "tenis": {
        "title": "Raquetas, pelotas y accesorios de tenis | SOPI Sports",
        "desc": "Raquetas de tenis Head, Wilson, Babolat y Dunlop, pelotas, overgrips, calzado e indumentaria. Envíos a todo el país.",
        "h1": "Tenis: raquetas, pelotas y accesorios",
        "intro": "Raquetas, pelotas, overgrips, calzado e indumentaria de tenis. Equipamiento para jugar, entrenar y dar clases, con envíos a todo el país.",
    },
}


# Textos propios de las categorías más buscadas (título, descripción e introducción).
# La entrega gratis en Zona Sur sale de ZONA_GRATIS_TEXTO para no quedar desactualizada.
SEO_CATEGORIAS = {
    ("padel", "Paletas"): {
        "title": "Paletas de pádel Nox, Adidas, Bullpadel y más | SOPI Sports",
        "desc": "Paletas de pádel Nox, Adidas, Bullpadel, Siux y más, con ficha técnica de cada una. Entrega gratis en Quilmes y Zona Sur y envíos a todo el país.",
        "intro": "Paletas de pádel de las mejores marcas, con la ficha técnica de cada una para que compares forma, peso, balance y núcleo antes de elegir. Si no sabés cuál te conviene, filtrá por nivel y tipo de juego o escribinos por WhatsApp.",
    },
    ("padel", "Pelotas"): {
        "title": "Pelotas de pádel: tubos, packs y cajas | SOPI Sports",
        "desc": "Pelotas de pádel Head, Bullpadel y más: tubos sueltos, packs y cajas para profes y clubes. Entrega gratis en Quilmes y Zona Sur.",
        "intro": "Tubos de pelotas de pádel sueltos, packs de 3 tubos con descuento y cajas para profes, clubes y torneos.",
    },
    ("padel", "Overgrips"): {
        "title": "Overgrips de pádel | SOPI Sports",
        "desc": "Overgrips de pádel sueltos, en packs y en cajas. Entrega gratis en Quilmes y Zona Sur y envíos a todo el país.",
        "intro": "Overgrips sueltos, en packs de 3 y en cajas. Si jugás seguido, conviene cambiarlo cada pocas semanas: cuando se pone liso, la paleta se resbala.",
    },
    ("padel", "Accesorios"): {
        "title": "Paleteros, bolsos y accesorios de pádel | SOPI Sports",
        "desc": "Paleteros, bolsos, mochilas y accesorios de pádel. Entrega gratis en Quilmes y Zona Sur y envíos a todo el país.",
        "intro": "Paleteros, bolsos, mochilas y bandoleras para llevar todo a la cancha, y accesorios para cuidar la paleta.",
    },
    ("tenis", "Raquetas"): {
        "title": "Raquetas de tenis Head, Wilson, Babolat y más | SOPI Sports",
        "desc": "Raquetas de tenis Head, Wilson, Babolat y más. Entrega gratis en Quilmes y Zona Sur y envíos a todo el país.",
        "intro": "Raquetas de tenis para empezar, entrenar y competir. Si no sabés cuál elegir, escribinos por WhatsApp y te ayudamos según tu nivel.",
    },
    ("tenis", "Pelotas"): {
        "title": "Pelotas de tenis: tubos, packs y cajas | SOPI Sports",
        "desc": "Pelotas de tenis Head, Wilson y más: tubos, packs y cajas para profes y clubes. Entrega gratis en Quilmes y Zona Sur.",
        "intro": "Tubos de pelotas de tenis para jugar y entrenar, packs de 3 tubos con descuento y cajas para profes, clubes y torneos.",
    },
}

# Marcas de paletas y raquetas: título y texto armados con la marca
SEO_MARCA = {
    "Paletas": {
        "title": "Paletas {sub} de pádel | Precios y envío | SOPI Sports",
        "intro": "Todas las paletas {sub} que tenemos, con su ficha técnica: forma, peso, balance y núcleo. Elegí por nivel y tipo de juego, y pagá por transferencia con descuento.",
    },
    "Raquetas": {
        "title": "Raquetas {sub} de tenis | Precios y envío | SOPI Sports",
        "intro": "Las raquetas {sub} que tenemos para jugar y entrenar. Si dudás entre modelos, escribinos por WhatsApp.",
    },
}

# Direcciones que la gente escribe y no existen: llevan a la categoría
ALIAS_CATALOGO = {
    "paletas": ("padel", "Paletas"),
    "palas": ("padel", "Paletas"),
    "raquetas": ("tenis", "Raquetas"),
}


def _zona_corta():
    return "Entrega gratis en Quilmes y Zona Sur"


def seo_catalogo(deporte_slug, categoria="", marca="", categorias=(), marcas=(), sub=""):
    seo = dict(SEO_CATALOGO[deporte_slug])
    deporte = "pádel" if deporte_slug == "padel" else "tenis"
    categoria_original = categoria if categoria in categorias else ""

    # Solo se personaliza con valores que existen: evita títulos con texto arbitrario de la URL
    categoria = categoria if (categoria in categorias or categoria == "Indumentaria") else ""
    marca = marca if marca in marcas else ""

    if categoria and sub:
        # "Remeras de hombre de tenis", "Raquetas Head de tenis" (sub ya viene validada en catalogo())
        regla = regla_de(NAV_DEPORTES[deporte_slug], categoria) or {}
        categoria = regla.get("titulo", "{sub}").format(sub=sub, sub_min=sub.lower())

    if categoria or marca:
        nombre = f"{categoria or 'Productos'}{(' ' + marca) if marca else ''} de {deporte}"
        seo["title"] = f"{nombre} | SOPI Sports"
        seo["h1"] = nombre
        seo["desc"] = f"{nombre} en SOPI Sports. {_zona_corta()} y envíos a todo el país."
        seo["intro"] = ""

        propio = SEO_CATEGORIAS.get((deporte_slug, categoria_original)) if not marca else None
        if propio and not sub:
            seo.update(propio)
        elif propio and sub and categoria_original in SEO_MARCA:
            plantilla = SEO_MARCA[categoria_original]
            seo["title"] = plantilla["title"].format(sub=sub)
            seo["intro"] = plantilla["intro"].format(sub=sub)
    return seo


def seo_producto(p):
    precio_visible = bool(p.precio)

    desc = f"Comprá {p.nombre}"
    desc += f" ({p.marca})" if p.marca else ""
    desc += " en SOPI Sports."
    if precio_visible:
        desc += f" Precio {filtro_pesos(p.precio)}."
    else:
        desc += " Consultá precio y disponibilidad por WhatsApp."
    desc += " Envíos a todo el país."

    img = (p.imagen or "").strip().lower() or "og-default.png"
    imagen = url_abs(url_for("static", filename=f"img/{img}"))
    url = url_abs(url_for("producto_detalle", slug=p.slug))

    ld = {
        "@context": "https://schema.org",
        "@type": "Product",
        "name": p.nombre,
        "image": [imagen],
        "description": (descripcion_corta(p) or desc)[:300],
        "url": url,
    }
    if p.marca:
        ld["brand"] = {"@type": "Brand", "name": p.marca}
    ficha = ficha_tecnica(p)
    if ficha:
        ld["additionalProperty"] = [
            {"@type": "PropertyValue", "name": etiqueta, "value": valor} for etiqueta, valor in ficha
        ]
    if precio_visible:
        ld["offers"] = {
            "@type": "Offer",
            "url": url,
            "priceCurrency": "ARS",
            "price": str(int(p.precio)),
            "availability": "https://schema.org/InStock" if (p.stock or 0) > 0
                            else "https://schema.org/OutOfStock",
            "itemCondition": "https://schema.org/NewCondition",
        }

    return {
        "title": f"{p.nombre} | {p.marca} | SOPI Sports" if p.marca else f"{p.nombre} | SOPI Sports",
        "desc": desc[:155],
        "image": imagen,
        "jsonld": ld,
    }


# =========================================================
# PORTADA
# =========================================================

@app.route("/")
def portada():
    contexto = obtener_contexto_base()

    return render_template(
        "portada.html",
        # El cartel de cajas x24 (para profes y clubes) ya no sale en la portada: sale en el catálogo de pelotas.
        colecciones=colecciones_portada(),
        banners=(([BANNER_BLACK_FRIDAY] if estado_black_friday() else [])
                 + ([BANNER_NAVIDAD] if navidad_activa() else []) + BANNERS),
        tiles=TILES,
        bloques=bloques_portada(),
        paletas_bf=paletas_black_friday(8) if estado_black_friday() else [],
        combos=combos_para_mostrar(),
        navidad=NAVIDAD if navidad_activa() else None,
        **contexto
    )


def unir_paletas(secciones, sub="", orden=()):
    """Junta las pestañas "Paletas · Adidas", "Paletas · Nox"... en una sola "Paletas" (en su lugar),
    para que la lista no arranque siempre por la misma marca. Si se eligió una marca (sub), no se toca."""
    if sub:
        return secciones
    salida, paletas, lugar = [], [], None
    for nombre, prods in secciones:
        if nombre.lower().startswith(("paletas · ", "palas · ")):
            if lugar is None:
                lugar = len(salida)
                salida.append(None)
            paletas.extend(prods)
        else:
            salida.append((nombre, prods))
    if lugar is not None:
        posicion = {p.id: i for i, p in enumerate(orden)}   # mismo orden que "Recomendados", sin agrupar por marca
        salida[lugar] = ("Paletas", sorted(paletas, key=lambda p: posicion.get(p.id, 0)))
    return salida


def colecciones_portada():
    """Accesos "Elegí tu paleta por lo que buscás" (Livianas, Para empezar, Cuidá tu codo) para la portada."""
    paletas = [p for p in Producto.query.filter_by(deporte=NAV_DEPORTES["padel"]).filter(con_foto()).all()
               if (p.categoria or "").lower() in ("paletas", "palas")]
    return resumen_colecciones(paletas)


def combos_para_mostrar():
    """Combos activos con stock, con su precio normal y el ahorro (para la portada)."""
    lista = []
    for c in combos_activos():
        normal = precio_normal_combo(c)
        if normal:
            fotos = []
            for parte in c["partes"]:
                p = (Producto.query.filter(db.func.lower(Producto.nombre).in_(parte["nombres"]), Producto.stock > 0)
                     .order_by(Producto.stock.desc()).first())
                if p and p.imagen:
                    fotos.append(p.imagen.lower())
            lista.append(dict(c, normal=normal, ahorro=normal - c["precio"], fotos=fotos))
    return lista


BANNER_BLACK_FRIDAY = {
    "titulo": "Black Friday: 10% OFF en paletas pagando por transferencia",
    "subtitulo": "Del 23 al 30 de noviembre",
    "cta": "Ver paletas",
    "url": "/black-friday",
    "imagen": "sopi-black-friday.jpg",
    "imagen_movil": "sopi-black-friday-movil.jpg",
    "ancho": 1600, "alto": 500,
    "fondo": "#000000",
}


def paletas_black_friday(cantidad=None):
    """Paletas para la vidriera de Black Friday: primero las más buscadas
    (MAS_VENDIDOS_BASE), después las 2026/2027 de mayor precio (donde más se
    nota el 10%), y al final el resto."""
    todas = (_visibles("Pádel").filter(Producto.categoria == BLACK_FRIDAY["categoria"])
             .order_by(Producto.precio.desc()).all())
    por_nombre = {p.nombre.lower(): p for p in todas}
    elegidas = [por_nombre[n.lower()] for n in MAS_VENDIDOS_BASE["Pádel"] if n.lower() in por_nombre]
    nuevas = [p for p in todas if re.search(r"202[67]", p.nombre) and p not in elegidas]
    resto = [p for p in todas if p not in elegidas and p not in nuevas]
    lista = elegidas + nuevas + resto
    return lista[:cantidad] if cantidad else lista


@app.route("/black-friday")
def black_friday_pagina():
    if not estado_black_friday():
        return redirect(url_for("catalogo", deporte_slug="padel", categoria=BLACK_FRIDAY["categoria"]))
    contexto = obtener_contexto_base()
    paletas = paletas_black_friday()
    marca = request.args.get("marca", "").strip()
    marcas = sorted({p.marca for p in paletas if p.marca})
    if marca:
        paletas = [p for p in paletas if (p.marca or "").lower() == marca.lower()]
    return render_template("black_friday.html", paletas=paletas, marcas=marcas,
                           marca_elegida=marca, **contexto)

# =========================================================
# CATÁLOGO
# =========================================================

@app.route(
    "/catalogo/<deporte_slug>"
)
def catalogo(deporte_slug):

    if deporte_slug not in NAV_DEPORTES:
        alias = ALIAS_CATALOGO.get(deporte_slug.lower())
        if alias:
            return redirect(url_for("catalogo", deporte_slug=alias[0], categoria=alias[1]), 301)
        abort(404)

    filtros = {

        "q": request.args.get(
            "q",
            ""
        ),

        "categoria": request.args.get(
            "categoria",
            ""
        ),

        "marca": request.args.get(
            "marca",
            ""
        ),

        "max_precio": request.args.get(
            "max_precio",
            ""
        ),

        "orden": request.args.get(
            "orden",
            "relevancia"
        ),

        "sub": request.args.get(
            "sub",
            ""
        ),
    }

    productos = (
        obtener_productos_por_deporte(
            deporte_slug,
            filtros
        )
    )

    # Subcategoría (marca o tipo): sale del nombre/marca, por eso se filtra acá.
    # Solo vale si existe dentro de la categoría elegida.
    if filtros["sub"] and filtros["sub"] in subcategorias_de(productos).get(filtros["categoria"], []):
        productos = [p for p in productos if subcategoria(p) == filtros["sub"]]
    else:
        filtros["sub"] = ""

    # Secciones por necesidad (Livianas y cómodas, Para empezar, Cuidá tu codo): solo pádel.
    # Se arman con la ficha de cada paleta (fichas.py).
    coleccion, colecciones = "", []
    if deporte_slug == "padel":
        paletas_todas = [p for p in Producto.query.filter_by(deporte=NAV_DEPORTES[deporte_slug]).filter(con_foto()).all()
                         if (p.categoria or "").lower() in ("paletas", "palas")]
        colecciones = resumen_colecciones(paletas_todas)
        coleccion = coleccion_valida(request.args.get("coleccion", ""))
        if coleccion:
            productos = filtrar_coleccion([p for p in productos if (p.categoria or "").lower() in ("paletas", "palas")],
                                          coleccion)
    filtros["coleccion"] = coleccion

    # Filtros por ficha técnica (forma, nivel, balance, juego): solo en paletas
    filtros_ficha, opciones_ficha, total_paletas = {}, [], 0
    if (filtros["categoria"] or "").lower() in ("paletas", "palas"):
        filtros_ficha = filtros_de_pedido(request.args)
        opciones_ficha = opciones_con_cantidad(productos, filtros_ficha)
        total_paletas = len(productos)
        productos = filtrar_paletas(productos, filtros_ficha)

    categorias, marcas = (
        obtener_categorias_y_marcas(
            deporte_slug
        )
    )

    destacados = productos_destacados(NAV_DEPORTES[deporte_slug])

    contexto = obtener_contexto_base(
        deporte_slug
    )

    contexto.update({

        "deporte": NAV_DEPORTES[
            deporte_slug
        ],

        "destacados": destacados,

        "productos": productos,

        # En paletas va un solo listado (no una pestaña por marca, que arrancaba siempre por Adidas).
        "secciones": ([(COLECCIONES[coleccion]["titulo"], productos)] if coleccion and productos
                      else unir_paletas(agrupar_por_categoria(productos), filtros["sub"], productos)),
        # El cartel de cajas x24 para profes y clubes, solo en pelotas
        "popup": popup_cajas(deporte_slug) if (filtros["categoria"] or "").lower().startswith("pelota") else None,
        "hay_pelotas": hay_pelotas(deporte_slug),   # banner de pelotas (index.html)

        "categorias": categorias,
        "categorias_agrupadas": agrupar_categorias(categorias),
        "marcas": marcas,

        "filtros": filtros,

        "filtros_ficha": filtros_ficha,
        "opciones_ficha": opciones_ficha,
        "colecciones": colecciones,
        "coleccion": COLECCIONES.get(coleccion) and {"slug": coleccion, **{k: v for k, v in COLECCIONES[coleccion].items() if k != "regla"}},
        "total_paletas": total_paletas,

        "seo": seo_catalogo(
            deporte_slug,
            filtros["categoria"],
            filtros["marca"],
            categorias,
            marcas,
            filtros["sub"],
        ),
    })

    if coleccion:
        c = COLECCIONES[coleccion]
        contexto["seo"] = dict(contexto["seo"], title=f"{c['seo']} | SOPI Sports", h1=c["h1"],
                               desc=f"{c['seo']}. {c['bajada']}", intro=c["bajada"])

    return render_template(
        "index.html",
        **contexto
    )


@app.route("/catalogo/tenis")
def catalogo_tenis():

    return catalogo(
        "tenis"
    )


@app.route("/catalogo/padel")
def catalogo_padel():

    return catalogo(
        "padel"
    )


# =========================================================
# DETALLE DE PRODUCTO
# =========================================================

# Palabras de una dirección vieja que dicen a qué categoría va, si no hay un producto parecido
CATEGORIA_POR_PALABRA = [
    ("raqueta", "tenis", "Raquetas"),
    ("paleta", "padel", "Paletas"),
    ("crown", "padel", "Paletas"),          # Black Crown: paletas
    ("vertex", "padel", "Paletas"),
    ("metalbone", "padel", "Paletas"),
    ("overgrip", "padel", "Overgrips"),
    ("munequera", "padel", "Accesorios Textil"),
    ("munequeras", "padel", "Accesorios Textil"),
    ("pelotas", "padel", "Pelotas"),
]
PALABRAS_GENERICAS = {"raqueta", "paleta", "pala", "pelotas", "pack", "tubo", "x3", "de", "con", "y"}


def destino_producto_perdido(slug):
    """Adónde mandar una dirección de producto que ya no se muestra (para no dar error):
    el mismo producto si sigue pero oculto -> su categoría; si no, el producto más parecido;
    si no, la categoría que dicen sus palabras. None = no hay nada razonable (404)."""
    slug = (slug or "").lower()
    if not re.fullmatch(r"[a-z0-9-]{3,160}", slug):
        return None
    slug_por_deporte = {nombre: s for s, nombre in NAV_DEPORTES.items()}

    oculto = Producto.query.filter_by(slug=slug).first()
    if oculto and slug_por_deporte.get(oculto.deporte) and oculto.categoria:
        return url_for("catalogo", deporte_slug=slug_por_deporte[oculto.deporte], categoria=oculto.categoria)

    palabras = [p for p in slug.split("-") if p]
    clave = set(palabras)
    primera = next((p for p in palabras if p not in PALABRAS_GENERICAS), "")
    mejor, puntos = None, 0
    for (otro,) in db.session.query(Producto.slug).filter(Producto.slug != None, con_foto()):   # noqa: E711
        suyas = set(otro.split("-"))
        if primera and primera not in suyas:
            continue                           # otra marca: no se parece
        comunes = len(clave & suyas)
        if comunes > puntos:
            mejor, puntos = otro, comunes
    if mejor and puntos >= 2 and puntos / len(clave) >= 0.6:
        return url_for("producto_detalle", slug=mejor)

    for palabra, deporte, categoria in CATEGORIA_POR_PALABRA:
        if palabra in clave:
            return url_for("catalogo", deporte_slug=deporte, categoria=categoria)
    return None


@app.route("/producto/<slug>")
def producto_detalle(slug):

    producto = Producto.query.filter_by(slug=slug).filter(con_foto()).first()
    if not producto:
        destino = destino_producto_perdido(slug)
        if destino:
            return redirect(destino, 301)
        abort(404)

    contexto = obtener_contexto_base()

    contexto["producto"] = producto

    contexto["seo"] = seo_producto(producto)

    contexto["descripcion_auto"] = descripcion_producto(producto)
    contexto["ficha"] = ficha_tecnica(producto)
    contexto["ficha_rapida"] = ficha_rapida(producto)
    combo = combo_de_producto(producto)
    normal = precio_normal_combo(combo) if combo else None
    contexto["combo"] = dict(combo, normal=normal, ahorro=normal - combo["precio"]) if combo and normal else None
    contexto["relacionados"] = productos_relacionados(producto)
    contexto["precio_transferencia"] = precio_transferencia_de(producto)
    contexto["pct_transferencia"] = round(descuento_transferencia_de(producto) * 100)

    if producto.deporte == "Pádel":

        contexto["deporte_slug"] = "padel"

    else:

        contexto["deporte_slug"] = "tenis"

    return render_template(
        "product.html",
        **contexto
    )


# =========================================================
# BUSCADOR
# =========================================================

# Palabras que el cliente escribe distinto de como están cargadas
SINONIMOS = {"pala": "paleta", "palas": "paleta", "paleta": "paleta", "raqueta": "raqueta",
             "cubregrip": "overgrip", "cubregrips": "overgrip", "grip": "grip",
             "zapatilla": "calzado", "zapatillas": "calzado", "padel": "padel", "tenis": "tenis"}


def _normalizar(texto):
    texto = unicodedata.normalize("NFKD", texto or "").encode("ascii", "ignore").decode().lower()
    return re.sub(r"[^a-z0-9+]+", " ", texto).strip()


def _raiz(palabra):
    """'paletas' -> 'paleta', 'pelotas' -> 'pelota' (para que plural y singular coincidan)."""
    palabra = SINONIMOS.get(palabra, palabra)
    return palabra[:-1] if len(palabra) > 3 and palabra.endswith("s") else palabra


def buscar_productos(consulta, limite=120):
    """Productos visibles que tienen todas las palabras buscadas en el nombre,
    la marca, la categoría o el deporte (sin importar tildes ni plurales)."""
    palabras = [_raiz(p) for p in _normalizar(consulta).split()][:8]
    if not palabras:
        return []
    resultados = []
    for p in Producto.query.filter(Producto.stock > 0, con_foto()).all():
        nombre = _normalizar(p.nombre)
        texto = f"{nombre} {_normalizar(p.marca)} {_normalizar(p.categoria)} {_normalizar(p.deporte)} {_normalizar(p.categoria).replace('paletas', 'paleta pala')}"
        if all(w in texto for w in palabras):
            en_nombre = sum(w in nombre for w in palabras)
            resultados.append((-en_nombre, clave_categoria(p.categoria), -p.id, p))
    resultados.sort(key=lambda r: r[:3])
    return [r[3] for r in resultados[:limite]]


@app.route("/buscar")
def buscar():
    consulta = (request.args.get("q") or "").strip()[:80]
    productos = buscar_productos(consulta) if consulta else []
    contexto = obtener_contexto_base()
    return render_template("buscar.html", **contexto, consulta=consulta, productos=productos)


def productos_relacionados(producto, cantidad=4):
    """Otros productos de la misma categoría y deporte, primero de la misma marca."""
    base = Producto.query.filter(
        Producto.deporte == producto.deporte, Producto.categoria == producto.categoria,
        Producto.id != producto.id, Producto.stock > 0, con_foto(),
    )
    misma_marca = base.filter(Producto.marca == producto.marca).order_by(Producto.id.desc()).limit(cantidad).all()
    otras = base.filter(Producto.marca != producto.marca).order_by(Producto.id.desc()).limit(cantidad).all()
    # mitad de la misma marca y mitad de otras, para dar opciones
    elegidos = misma_marca[:cantidad // 2] + otras[:cantidad // 2]
    for p in misma_marca[cantidad // 2:] + otras[cantidad // 2:]:
        if len(elegidos) >= cantidad:
            break
        elegidos.append(p)
    return elegidos[:cantidad]


# URL vieja (/producto/10): redirige a la nueva con 301
@app.route("/producto/<int:producto_id>")
def producto(producto_id):

    p = Producto.query.get_or_404(producto_id)

    if not p.slug:
        p.slug = generar_slug(p.nombre)
        db.session.commit()

    return redirect(url_for("producto_detalle", slug=p.slug), code=301)


# =========================================================
# CARRITO
# =========================================================

@app.route("/carrito")
def carrito_ver():

    items, total, _ = armar_items_carrito()

    contexto = obtener_contexto_base()

    contexto.update({

        "items": items,

        "total": total,

        "ahorro_combos": ahorro_combos(items),

        "combos_sugeridos": combos_casi(items),

        "total_transferencia": total_con_transferencia(items) if items else 0,

    })

    return render_template(
        "carrito.html",
        **contexto
    )


@app.route("/carrito/combo/<combo_id>", methods=["POST"])
def carrito_agregar_combo(combo_id):
    """Agrega al carrito lo que falta para completar un combo (respeta el stock)."""
    combo = next((c for c in combos_activos() if c["id"] == combo_id), None)
    if not combo:
        return redirect(url_for("carrito_ver"))
    carrito = session.get("carrito", {})
    items, _, _ = armar_items_carrito()
    for parte in combo["partes"]:
        tiene = sum(i["cantidad"] for i in items if (i["producto"].nombre or "").strip().lower() in parte["nombres"])
        faltan = max(0, parte["cantidad"] - tiene)
        if not faltan:
            continue
        p = (Producto.query.filter(db.func.lower(Producto.nombre).in_(parte["nombres"]), Producto.stock > 0)
             .order_by(Producto.stock.desc()).first())
        if not p or p.tiene_talles:
            continue
        clave = clave_carrito(p.id)
        carrito[clave] = min(p.stock, carrito.get(clave, 0) + faltan)
    session["carrito"] = carrito
    session["agregado"] = {"nombre": combo["titulo"], "imagen": "", "precio": combo["precio"]}
    session.modified = True
    return redirect(url_for("carrito_ver"))


@app.route(
    "/carrito/agregar/<int:producto_id>",
    methods=["POST"]
)
def carrito_agregar(producto_id):

    producto = Producto.query.get_or_404(
        producto_id
    )

    talle = talle_del_form(producto)
    disponible = producto.stock_de(talle)

    # Sin stock, o falta elegir talle: vuelve a la ficha sin agregar nada
    if disponible <= 0:

        return redirect(
            request.referrer
            or url_for(
                "producto",
                producto_id=producto_id
            )
        )

    carrito = session.get(
        "carrito",
        {}
    )

    clave = clave_carrito(producto_id, talle)

    cantidad_actual = carrito.get(
        clave,
        0
    )

    # cantidad elegida en la ficha del producto (si no viene, suma 1)
    try:
        cantidad_pedida = int(request.form.get("cantidad", 1))
    except ValueError:
        cantidad_pedida = 1
    cantidad_pedida = max(cantidad_pedida, 1)

    carrito[clave] = min(
        cantidad_actual + cantidad_pedida,
        disponible
    )

    session["carrito"] = carrito

    # Aviso "✓ Agregaste ..." que se muestra una vez en la página siguiente
    session["agregado"] = {
        "nombre": nombre_con_talle(producto.nombre, talle),
        "imagen": (producto.imagen or "").lower(),
        "precio": producto.precio,
    }

    session.modified = True

    return redirect(
        request.referrer
        or url_for(
            "producto",
            producto_id=producto_id
        )
    )


@app.route(
    "/carrito/actualizar/<int:producto_id>",
    methods=["POST"]
)
def carrito_actualizar(producto_id):

    producto = Producto.query.get_or_404(
        producto_id
    )

    try:

        cantidad = int(
            request.form.get(
                "cantidad",
                1
            )
        )

    except ValueError:

        cantidad = 1

    carrito = session.get(
        "carrito",
        {}
    )

    talle = talle_del_form(producto)

    clave = clave_carrito(producto_id, talle)

    if cantidad <= 0:

        carrito.pop(
            clave,
            None
        )

    else:

        cantidad = min(
            cantidad,
            producto.stock_de(talle)
        )

        carrito[clave] = cantidad

    session["carrito"] = carrito

    session.modified = True

    return redirect(
        url_for(
            "carrito_ver"
        )
    )


@app.route(
    "/carrito/eliminar/<int:producto_id>",
    methods=["POST"]
)
def carrito_eliminar(producto_id):

    carrito = session.get(
        "carrito",
        {}
    )

    talle = (request.form.get("talle") or "").strip().upper() or None

    carrito.pop(
        clave_carrito(producto_id, talle),
        None
    )

    session["carrito"] = carrito

    session.modified = True

    return redirect(
        url_for(
            "carrito_ver"
        )
    )


@app.route(
    "/carrito/vaciar",
    methods=["POST"]
)
def carrito_vaciar():

    session["carrito"] = {}

    session.modified = True

    return redirect(
        url_for(
            "carrito_ver"
        )
    )


# =========================================================
# CUPONES
# =========================================================

def hoy_argentina():
    return (datetime.utcnow() - timedelta(hours=3)).date()


def validar_cupon(codigo):
    """Devuelve (cupon, None) si sirve, o (None, mensaje_de_error)."""
    codigo = re.sub(r"\s+", "", codigo or "").upper()
    if not codigo:
        return None, "Ingresá un código."

    cupon = Cupon.query.filter_by(codigo=codigo).first()
    if not cupon or not cupon.activo:
        return None, "El código no es válido."
    if cupon.vence and hoy_argentina() > cupon.vence:
        return None, "El código venció."

    # Los usos en pedidos fallidos/cancelados no cuentan
    usos = (
        CuponUso.query
        .join(Pedido, Pedido.id == CuponUso.pedido_id)
        .filter(CuponUso.cupon_id == cupon.id, Pedido.estado != ESTADO_FALLIDO)
    )
    if cupon.usos_maximos and usos.count() >= cupon.usos_maximos:
        return None, "El código ya alcanzó su límite de usos."

    mis_pedidos = session.get("pedidos", [])
    if mis_pedidos and usos.filter(CuponUso.pedido_id.in_(mis_pedidos)).count() > 0:
        return None, "Ya usaste este código en una compra."

    return cupon, None


def cupon_de_sesion():
    codigo = session.get("cupon")
    if not codigo:
        return None, None
    cupon, error = validar_cupon(codigo)
    if not cupon:
        session.pop("cupon", None)
    return cupon, error


def precio_con_cupon(cupon, producto):
    if cupon.deporte and producto.deporte != cupon.deporte:
        return producto.precio
    if cupon.excluir_nombre and cupon.excluir_nombre.lower() in (producto.nombre or "").lower():
        return producto.precio
    return int(round(producto.precio * (100 - cupon.porcentaje) / 100))

def cumple_condiciones_varela(items):
    tubos = 0
    overgrips_wilson = 0

    for item in items:
        producto = item["producto"]
        cantidad = item["cantidad"]

        nombre = (producto.nombre or "").lower()
        marca = (producto.marca or "").lower()
        categoria = (producto.categoria or "").lower()
        deporte = (producto.deporte or "").lower()

        if deporte != "tenis":
            continue

        # Cuenta tubos: un tubo suelto suma 1 y un pack x3 suma 3.
        if "pelota" in categoria and "tubo" in nombre:
            tubos += cantidad * (3 if "pack" in nombre else 1)

        # Cuenta overgrips Wilson vendidos por unidad.
        if marca == "wilson" and "overgrip" in nombre:
            overgrips_wilson += cantidad

    return tubos >= 3 or (tubos >= 2 and overgrips_wilson >= 2)

@app.route("/carrito/cupon", methods=["POST"])
def cupon_aplicar():
    cupon, error = validar_cupon(request.form.get("codigo"))
    if cupon:
        session["cupon"] = cupon.codigo
        session.pop("error_cupon", None)
    else:
        session.pop("cupon", None)
        session["error_cupon"] = error
    return redirect(url_for("carrito_pagar"))


@app.route("/carrito/cupon/quitar", methods=["POST"])
def cupon_quitar():
    session.pop("cupon", None)
    return redirect(url_for("carrito_pagar"))


# =========================================================
# PEDIDOS: HELPERS
# =========================================================

def clave_carrito(producto_id, talle=None):
    """Clave del ítem en el carrito: '12' o, si tiene talle, '12|M'."""
    return f"{producto_id}|{talle}" if talle else str(producto_id)


def separar_clave(clave):
    """'12|M' -> (12, 'M'); '12' -> (12, None)."""
    producto_id, _, talle = str(clave).partition("|")
    return int(producto_id), (talle or None)


def talle_del_form(producto):
    """Talle elegido por el cliente, solo si el producto lo tiene. None si no aplica."""
    if not producto.tiene_talles:
        return None
    talle = (request.form.get("talle") or "").strip().upper()
    return talle if talle in producto.stock_talles else None


def armar_items_carrito():
    """Lee el carrito de la sesión y devuelve (items, total, total_items).
    Los precios salen SIEMPRE de la base de datos, nunca del navegador."""
    carrito = session.get("carrito", {})
    items, total, total_items = [], 0, 0

    for clave, cantidad in carrito.items():
        try:
            producto_id, talle = separar_clave(clave)
        except ValueError:
            continue
        producto = db.session.get(Producto, producto_id)
        if not producto or cantidad <= 0:
            continue
        # Si el producto tiene talles, el ítem tiene que tener uno válido (y al revés)
        if producto.tiene_talles != bool(talle) or (talle and talle not in producto.stock_talles):
            continue
        subtotal = producto.precio * cantidad
        items.append({
            "producto": producto,
            "talle": talle,
            "cantidad": cantidad,
            "stock_disponible": producto.stock_de(talle),
            "subtotal": subtotal,
        })
        total += subtotal
        total_items += cantidad

    # Combos: si lleva todas las partes, baja el subtotal de esas unidades
    if aplicar_combos(items):
        total = sum(i["subtotal"] for i in items)

    return items, total, total_items


def ahorro_combos(items):
    return sum(i.get("combo_cant", 0) * (i["producto"].precio - i.get("precio_combo", 0)) for i in items)


@app.template_global()
def palabra_talle(talle=None, producto=None):
    """'Grip' para raquetas (4 3/8), 'Talle' para ropa (M)."""
    if (producto is not None and (producto.categoria or "") == "Raquetas") or "/" in (talle or ""):
        return "Grip"
    return "Talle"


@app.template_global()
def nombre_con_talle(nombre, talle):
    return f"{nombre} ({palabra_talle(talle).lower()} {talle})" if talle else nombre



def crear_pedido(
    items,
    medio_pago,
    total,
    cupon=None,
    descuento=0,
    datos_cliente=None,
    costo_envio=0,
    servicio_envio=None,
):
    """Registra el pedido con los datos del comprador y sus productos.
    `total` ya incluye el costo de envío."""
    datos_cliente = datos_cliente or {}

    pedido = Pedido(
        estado=ESTADO_PENDIENTE,
        medio_pago=medio_pago,
        total=int(total),
        nombre_cliente=datos_cliente.get("nombre_cliente"),
        email_cliente=datos_cliente.get("email_cliente"),
        telefono_cliente=datos_cliente.get("telefono_cliente"),
        modalidad_entrega=datos_cliente.get("modalidad_entrega"),
        direccion=datos_cliente.get("direccion"),
        localidad=datos_cliente.get("localidad"),
        provincia=datos_cliente.get("provincia"),
        codigo_postal=datos_cliente.get("codigo_postal"),
        costo_envio=int(costo_envio or 0),
        servicio_envio=servicio_envio,
        token=secrets.token_urlsafe(16),
    )

    for item in items:
        p = item["producto"]
        for nombre, cantidad, precio in lineas_de(item):
            pedido.lineas.append(
                LineaPedido(
                    producto_id=p.id,
                    nombre_producto=nombre,
                    precio_unitario=int(precio),
                    cantidad=int(cantidad),
                    talle=item.get("talle"),
                )
            )

    db.session.add(pedido)

    if cupon and descuento > 0:
        db.session.flush()
        db.session.add(
            CuponUso(
                cupon_id=cupon.id,
                pedido_id=pedido.id,
                descuento=int(descuento),
            )
        )

    db.session.commit()

    # El cliente solo puede ver los pedidos creados en su sesión.
    pedidos = session.get("pedidos", [])
    pedidos.append(pedido.id)
    session["pedidos"] = pedidos
    session.modified = True

    # Con Mercado Pago el aviso sale cuando se paga (registrar_pago): así no llega
    # un mail por cada persona que entra a pagar y después no paga.
    if medio_pago != "mercadopago":
        avisar_pedido_nuevo(pedido, en_segundo_plano=True)
    return pedido



def confirmar_pago(pedido):
    """Marca el pedido como pagado y descuenta el stock (una sola vez)."""
    if pedido.estado == ESTADO_PAGADO:
        return
    for linea in pedido.lineas:
        producto = db.session.get(Producto, linea.producto_id) if linea.producto_id else None
        if not producto:
            continue
        talles = producto.stock_talles
        if linea.talle and linea.talle in talles:
            # descuenta del talle comprado; `stock` queda como la suma
            talles[linea.talle] = max(0, talles[linea.talle] - linea.cantidad)
            producto.guardar_talles(talles)
        else:
            producto.stock = max(0, producto.stock - linea.cantidad)
    pedido.estado = ESTADO_PAGADO
    db.session.commit()


def registrar_pago(pedido):
    """Confirma el pago (una sola vez) y avisa a la tienda y al cliente.
    Devuelve True si el pedido recién pasó a pagado."""
    if pedido.estado == ESTADO_PAGADO:
        return False
    confirmar_pago(pedido)
    if pedido.medio_pago == "mercadopago":
        avisar_pedido_nuevo(pedido, en_segundo_plano=True)    # un solo mail, con todos los datos
    else:
        avisar_pago_confirmado(pedido)
    avisar_cliente(pedido, "pagado", en_segundo_plano=True)
    return True


def procesar_pago_mp(payment_id):
    """Consulta un pago a la API de Mercado Pago (no se confía en lo que manda el
    navegador ni el aviso) y actualiza su pedido. Devuelve el pedido o None."""
    if mp is None or not payment_id:
        return None
    r = mp.payment().get(payment_id)
    if r.get("status") != 200:
        raise RuntimeError(f"Mercado Pago respondió {r.get('status')}")
    pago = r["response"]
    try:
        pedido = db.session.get(Pedido, int(pago.get("external_reference") or 0))
    except ValueError:
        return None
    if not pedido or pedido.medio_pago != "mercadopago":
        return None

    pedido.mp_payment_id = str(payment_id)
    estado_mp = pago.get("status")
    if estado_mp == "approved":
        if float(pago.get("transaction_amount") or 0) >= pedido.total:
            registrar_pago(pedido)
        else:
            app.logger.error("Monto pagado menor al del pedido %s", pedido.id)
    elif estado_mp in ("rejected", "cancelled") and pedido.estado != ESTADO_PAGADO:
        pedido.estado = ESTADO_FALLIDO
    db.session.commit()
    return pedido


def pagar_con_mercadopago(
    items,
    total,
    cupon=None,
    descuento=0,
    datos_cliente=None,
    costo_envio=0,
    servicio_envio=None,
):
    """`total` ya incluye el costo de envío (el webhook lo compara con lo cobrado)."""
    if mp is None:
        return "Mercado Pago no está configurado. Falta MP_ACCESS_TOKEN.", 500

    pedido = crear_pedido(
        items,
        "mercadopago",
        total,
        cupon,
        descuento,
        datos_cliente=datos_cliente,
        costo_envio=costo_envio,
        servicio_envio=servicio_envio,
    )

    preference_data = {
        "items": [
            {
                "title": nombre_con_talle(nombre, i.get("talle")),
                "quantity": int(cantidad),
                "unit_price": float(precio),
                "currency_id": "ARS",
            }
            for i in items
            for nombre, cantidad, precio in lineas_de(i)
        ],
        "external_reference": str(pedido.id),
        "payer": {
            "name": pedido.nombre_cliente or "",
            "email": pedido.email_cliente or "",
        },
        "statement_descriptor": "SOPI SPORTS",
        "back_urls": {
            "success": f"{URL_PUBLICA}/pago/exitoso",
            "failure": f"{URL_PUBLICA}/pago/fallido",
            "pending": f"{URL_PUBLICA}/pago/pendiente",
        },
    }

    # El envío va como un ítem más para que lo cobrado coincida con pedido.total
    if costo_envio and costo_envio > 0:
        preference_data["items"].append({
            "title": f"Envío {servicio_envio or 'Correo Argentino'}",
            "quantity": 1,
            "unit_price": float(costo_envio),
            "currency_id": "ARS",
        })

    # auto_return y webhook exigen una URL pública con https
    if URL_PUBLICA.startswith("https://"):
        preference_data["auto_return"] = "approved"
        preference_data["notification_url"] = f"{URL_PUBLICA}/mp/webhook"

    try:
        resultado = mp.preference().create(preference_data)
    except Exception:
        app.logger.exception("Error al crear la preferencia de Mercado Pago")
        pedido.estado = ESTADO_FALLIDO
        db.session.commit()
        return "No se pudo crear el pago con Mercado Pago.", 500

    respuesta = resultado.get("response", {})
    if resultado.get("status") != 201 or not respuesta.get("init_point"):
        app.logger.error("Mercado Pago rechazó la preferencia: %s", resultado)
        pedido.estado = ESTADO_FALLIDO
        db.session.commit()
        return "Mercado Pago no pudo iniciar el pago.", 500

    pedido.mp_preference_id = respuesta.get("id")
    db.session.commit()
    return redirect(respuesta["init_point"])


# =========================================================
# COTIZAR ENVÍO (lo llama el checkout cuando se escribe el CP)
# =========================================================

@app.route("/envio/cotizar", methods=["POST"])
def envio_cotizar():
    items, total, _ = armar_items_carrito()
    if not items:
        return {"error": "Tu carrito está vacío."}, 400

    datos = request.get_json(silent=True) or {}
    cp = normalizar_cp(datos.get("cp"))
    localidad = (datos.get("localidad") or "").strip()
    provincia = (datos.get("provincia") or "").strip()
    if not cp:
        return {"error": "Ingresá un código postal de 4 números."}, 400
    if es_zona_sur_gratis(localidad, provincia, cp):
        return {"opciones": [{
            "codigo": "zona-sur-gratis",
            "nombre": "Entrega gratis a domicilio",
            "precio": 0,
            "plazo_min": None,
            "plazo_max": None,
        }]}

    try:
        opciones = tarifas_envio(items, total, cp)
    except micorreo.MiCorreoError:
        app.logger.exception("Error cotizando envío")
        return {
            "error": "No pudimos cotizar el envío ahora. Podés continuar y te lo informamos."
        }, 502

    return {"opciones": opciones}


# =========================================================
# PAGAR - ELEGIR MEDIO DE PAGO
# =========================================================

@app.route("/carrito/pagar", methods=["GET", "POST"])
def carrito_pagar():

    items, total, total_items = armar_items_carrito()

    if not items:
        return redirect(url_for("carrito_ver"))

    contexto = obtener_contexto_base()

    # -----------------------------------------------------
    # CUPÓN
    # -----------------------------------------------------

    cupon, error_cupon = cupon_de_sesion()
    error_cupon = session.pop("error_cupon", None) or error_cupon
    total_cupon = total

    if cupon and cupon.codigo.upper() == "VARELA5":
        if not cumple_condiciones_varela(items):
            cupon = None
            session.pop("cupon", None)
            error_cupon = (
                "VARELA5 requiere 3 tubos de pelotas (sueltos o en pack) "
                "o 2 tubos y 2 overgrips Wilson."
            )

    if cupon:
        for item in items:
            item["precio_unitario"] = precio_con_cupon(cupon, item["producto"])

        total_cupon = sum(
            item["precio_unitario"] * item["cantidad"] for item in items
        )

        if total_cupon >= total:
            cupon = None
            total_cupon = total
            for item in items:   # vuelve a los precios normales (y a los combos)
                item.pop("precio_unitario", None)
            hay_pack = any(
                "pack" in (i["producto"].nombre or "").lower() for i in items
            )
            error_cupon = (
                "Los packs ya incluyen 5% de descuento y no se acumulan con VARELA5."
                if hay_pack else
                "El código no aplica a los productos de tu carrito."
            )

    descuento_cupon = total - total_cupon

    # Detalle para mostrarle al cliente cómo se aplicó el descuento
    detalle_cupon = []
    if cupon:
        for item in items:
            p = item["producto"]
            ahorro = (p.precio - item["precio_unitario"]) * item["cantidad"]
            if ahorro > 0:
                motivo = ""
            elif cupon.excluir_nombre and cupon.excluir_nombre.lower() in (p.nombre or "").lower():
                motivo = "ya incluye su descuento de pack"
            else:
                motivo = "no incluido en este cupón"
            detalle_cupon.append({
                "nombre": p.nombre,
                "cantidad": item["cantidad"],
                "ahorro": ahorro,
                "motivo": motivo,
            })

    # Lo que paga por transferencia (no se acumula con el cupón: gana el precio más bajo)
    total_transferencia = total_con_transferencia(items)
    transferencia_con_cupon = bool(cupon) and total_cupon < total_transferencia
    total_transferencia_final = total_cupon if transferencia_con_cupon else total_transferencia

    # -----------------------------------------------------
    # MOSTRAR PANTALLA DE PAGO
    # -----------------------------------------------------

    def mostrar_pago(error_form=None):
        return render_template(
            "pago.html",
            error_form=error_form,
            **contexto,
            items=items,
            total=total,
            total_final=total_cupon,
            cupon=cupon,
            descuento_cupon=descuento_cupon,
            detalle_cupon=detalle_cupon,
            total_transferencia_final=total_transferencia_final,
            transferencia_con_cupon=transferencia_con_cupon,
            hay_pack=any(es_pack(i["producto"]) for i in items),
            error_cupon=error_cupon,
            descuento_transferencia=DESCUENTO_TRANSFERENCIA * 100,
            bf_en_carrito=estado_black_friday() == "activo"
                          and any(es_paleta(i["producto"]) for i in items),
            ahorro_combos=0 if cupon else ahorro_combos(items),
        ), (400 if error_form else 200)

    if request.method == "GET":
        return mostrar_pago()

    # -----------------------------------------------------
    # DATOS DEL FORMULARIO
    # -----------------------------------------------------
    medio_pago = request.form.get("medio_pago")
    modalidad_entrega = request.form.get("modalidad_entrega")

    if medio_pago not in ("mercadopago", "transferencia"):
        return mostrar_pago("Elegí cómo querés pagar.")

    if modalidad_entrega not in ("retiro", "envio"):
        return mostrar_pago("Elegí cómo querés recibir tu pedido.")

    # Leer los datos del comprador.
    datos_cliente = {
        "nombre_cliente": request.form.get("nombre_cliente", "").strip(),
        "email_cliente": request.form.get("email_cliente", "").strip(),
        "telefono_cliente": request.form.get("telefono_cliente", "").strip(),
        "modalidad_entrega": modalidad_entrega,
        "direccion": request.form.get("direccion", "").strip(),
        "localidad": request.form.get("localidad", "").strip(),
        "provincia": request.form.get("provincia", "").strip(),
        "codigo_postal": request.form.get("codigo_postal", "").strip(),
    }

    # Validar los datos obligatorios.
    if not all((
        datos_cliente["nombre_cliente"],
        datos_cliente["email_cliente"],
        datos_cliente["telefono_cliente"],
    )):
        return mostrar_pago("Completá tu nombre, email y teléfono para continuar.")

    email = datos_cliente["email_cliente"]
    if "@" not in email or "." not in email.rsplit("@", 1)[-1]:
        return mostrar_pago("Revisá tu email: parece que tiene un error.")

    if modalidad_entrega == "envio":
        if not all((
            datos_cliente["direccion"],
            datos_cliente["localidad"],
            datos_cliente["provincia"],
            datos_cliente["codigo_postal"],
        )):
            return mostrar_pago(
                "Para el envío, completá dirección, localidad, provincia y código postal."
            )

        if not normalizar_cp(datos_cliente["codigo_postal"]):
            return mostrar_pago("Ingresá un código postal válido (4 números).")


    # -----------------------------------------------------
    # CONTROLAR STOCK
    # -----------------------------------------------------

    for item in items:
        if item["cantidad"] > item["stock_disponible"]:
            return mostrar_pago(
                f"Ya no queda stock suficiente de "
                f"{nombre_con_talle(item['producto'].nombre, item['talle'])}. "
                "Ajustá la cantidad en el carrito."
            )

    session["modalidad_entrega"] = modalidad_entrega

    # -----------------------------------------------------
    # COSTO DE ENVÍO (se recalcula en el servidor)
    # -----------------------------------------------------

    costo_envio, servicio_envio = 0, None
    if modalidad_entrega == "envio":
        try:
            costo_envio, servicio_envio = resolver_envio(
                items,
                total,
                datos_cliente["codigo_postal"],
                request.form.get("servicio_envio"),
                datos_cliente["localidad"],
                datos_cliente["provincia"],
            )
        except micorreo.MiCorreoError:
            return mostrar_pago(
                "No pudimos calcular el envío con Correo Argentino. "
                "Revisá el código postal o intentá nuevamente más tarde."
            )

    # -----------------------------------------------------
    # MERCADO PAGO
    # -----------------------------------------------------

    if medio_pago == "mercadopago":
        respuesta = pagar_con_mercadopago(
            items,
            total_cupon + costo_envio,
            cupon,
            descuento_cupon,
            datos_cliente=datos_cliente,
            costo_envio=costo_envio,
            servicio_envio=servicio_envio,
        )
        if isinstance(respuesta, tuple):  # no se pudo iniciar el pago
            return mostrar_pago(
                "No pudimos conectar con Mercado Pago. Probá de nuevo en un momento "
                "o elegí pagar por transferencia."
            )
        session.pop("cupon", None)
        return respuesta

   # -----------------------------------------------------
    # TRANSFERENCIA (5% OFF, NO ACUMULABLE CON CUPÓN)
    # -----------------------------------------------------

    total_transferencia = total_con_transferencia(items)

    # Se conserva el descuento que deja el precio más bajo.
    if cupon and total_cupon < total_transferencia:
        total_final = total_cupon
    else:
        total_final = total_transferencia
        cupon, descuento_cupon = None, 0
        for item in items:   # precios normales (y combos) sin el cupón
            item.pop("precio_unitario", None)

    # -----------------------------------------------------
    # CREAR PEDIDO (el 5% va solo sobre los productos, no sobre el envío)
    # -----------------------------------------------------

    pedido = crear_pedido(
        items,
        medio_pago,
        total_final + costo_envio,
        cupon,
        descuento_cupon,
        datos_cliente=datos_cliente,
        costo_envio=costo_envio,
        servicio_envio=servicio_envio,
    )
    session.pop("cupon", None)
    avisar_cliente(pedido, "recibido", en_segundo_plano=True)

    # -----------------------------------------------------
    # GUARDAR DATOS DE ENTREGA
    # -----------------------------------------------------

    pedidos_entrega = session.get("pedidos_entrega", {})
    pedidos_entrega[str(pedido.id)] = {
        "modalidad": modalidad_entrega,
        "costo_envio": costo_envio,
    }
    session["pedidos_entrega"] = pedidos_entrega

    # -----------------------------------------------------
    # VACIAR CARRITO
    # -----------------------------------------------------

    session["carrito"] = {}
    session.modified = True

    return redirect(url_for("pedido_detalle", pedido_id=pedido.id))


# =========================================================
# DETALLE DE PEDIDO
# =========================================================

@app.route("/pedido/<int:pedido_id>/<token>")
def pedido_con_link(pedido_id, token):
    """Link privado del mail: deja ver el pedido desde cualquier dispositivo."""
    pedido = db.session.get(Pedido, pedido_id)
    if not pedido or not pedido.token or not hmac.compare_digest(pedido.token, token):
        abort(404)
    pedidos = session.get("pedidos", [])
    if pedido_id not in pedidos:
        pedidos.append(pedido_id)
        session["pedidos"] = pedidos
    return redirect(url_for("pedido_detalle", pedido_id=pedido_id))


@app.route("/pedido/<int:pedido_id>")
def pedido_detalle(pedido_id):

    if pedido_id not in session.get("pedidos", []):
        abort(404)

    pedido = db.session.get(Pedido, pedido_id)

    if not pedido:
        abort(404)

    # -----------------------------------------------------
    # OBTENER MODALIDAD DE ENTREGA
    # -----------------------------------------------------

    pedidos_entrega = session.get("pedidos_entrega", {})
    datos_entrega = pedidos_entrega.get(str(pedido.id), {})
    modalidad_entrega = pedido.modalidad_entrega or datos_entrega.get("modalidad", "retiro")
    costo_envio = pedido.costo_envio or 0

    # -----------------------------------------------------
    # INFORMACIÓN DE ENTREGA
    # -----------------------------------------------------

    if modalidad_entrega == "retiro":

        entrega_titulo = "Retiro en Quilmes"

        entrega_descripcion = (
            "Podés retirar tu pedido en Quilmes. "
            "Te vamos a contactar para coordinar día y horario."
        )

    else:

        entrega_titulo = "Envío a domicilio"

        if pedido.servicio_envio and pedido.servicio_envio != "A coordinar":
            entrega_descripcion = (
                f"Enviamos tu pedido por Correo Argentino ({pedido.servicio_envio}). "
                "El costo del envío ya está incluido en el total."
            )
        else:
            entrega_descripcion = (
                "Enviamos tu pedido por Correo Argentino. "
                "Te vamos a informar el costo del envío según destino y tamaño del paquete."
            )

    # -----------------------------------------------------
    # INFORMACIÓN DEL MEDIO DE PAGO
    # -----------------------------------------------------

    if pedido.medio_pago == "transferencia":
        medio_pago_titulo = "Transferencia bancaria"
        medio_pago_descripcion = (
            "Al pagar por transferencia aplicamos el 5% de descuento "
            "(no incluye packs) o tu cupón, si te conviene más."
        )

    elif pedido.medio_pago == "mercadopago":
        medio_pago_titulo = "Mercado Pago"
        medio_pago_descripcion = (
            "El pago se realiza mediante Mercado Pago."
        )

    else:
        medio_pago_titulo = pedido.medio_pago
        medio_pago_descripcion = ""

    # -----------------------------------------------------
    # WHATSAPP
    # -----------------------------------------------------

    texto_whatsapp = (
        f"Hola! Te escribo por el pedido "
        f"#{pedido.id} "
        f"(total ${pedido.total:,.0f})"
    ).replace(",", ".")

    # -----------------------------------------------------
    # CONTEXTO
    # -----------------------------------------------------

    contexto = obtener_contexto_base()

    contexto.update({

        "pedido": pedido,

        "modalidad_entrega": modalidad_entrega,

        "entrega_titulo": entrega_titulo,

        "entrega_descripcion": entrega_descripcion,

        "costo_envio": costo_envio,

        "medio_pago_titulo": medio_pago_titulo,

        "medio_pago_descripcion": medio_pago_descripcion,

        "resumen": resumen_pedido(pedido),

        "entrega": texto_entrega(pedido),

        "url_seguimiento": URL_SEGUIMIENTO_CORREO,

        "compra_medir": compra_para_medir(pedido) if (pedido.medio_pago == "transferencia" or pedido.estado == ESTADO_PAGADO) else None,

    })

    return render_template(
        "pedido.html",
        **contexto,  # ya incluye "pedido"
        transferencia=DATOS_TRANSFERENCIA,
        whatsapp=WHATSAPP_VENDEDOR,
        texto_whatsapp=texto_whatsapp,
    )


# =========================================================
# RESULTADO DEL PAGO (vuelta desde Mercado Pago)
# Solo informativo: el estado real lo confirma el webhook.
# =========================================================

def resultado_pago(estado):

    if estado in ("exito", "pendiente"):
        session["carrito"] = {}
        session.modified = True

    # Mercado Pago vuelve con el número de pedido (external_reference) y el pago.
    # Solo se muestra si el pedido se creó en este navegador.
    pedido = None
    try:
        pedido_id = int(request.args.get("external_reference") or 0)
    except ValueError:
        pedido_id = 0
    if pedido_id and pedido_id in session.get("pedidos", []):
        pedido = db.session.get(Pedido, pedido_id)

    # Si volvió aprobado y el aviso de MP todavía no llegó, se confirma ya
    # consultando el pago a Mercado Pago (nunca con lo que dice la URL).
    if pedido and estado == "exito" and pedido.estado != ESTADO_PAGADO:
        try:
            procesar_pago_mp(request.args.get("payment_id"))
        except Exception:
            app.logger.exception("No se pudo confirmar el pago al volver de MP")
        db.session.refresh(pedido)

    contexto = obtener_contexto_base()

    return render_template(
        "pago_resultado.html", **contexto,
        estado=estado,
        pedido=pedido,
        resumen=resumen_pedido(pedido) if pedido else None,
        entrega=texto_entrega(pedido) if pedido else None,
        url_seguimiento=URL_SEGUIMIENTO_CORREO,
        compra_medir=compra_para_medir(pedido) if (pedido and pedido.estado == ESTADO_PAGADO) else None,
        payment_id=request.args.get("payment_id"),
        status=request.args.get("status"),
    )


@app.route("/pago/exitoso")
def pago_exitoso():
    return resultado_pago("exito")


@app.route("/pago/pendiente")
def pago_pendiente():
    return resultado_pago("pendiente")


@app.route("/pago/fallido")
def pago_fallido():
    return resultado_pago("fallo")


# =========================================================
# WEBHOOK MERCADO PAGO
# =========================================================

# Clave secreta de los avisos: panel de Mercado Pago > Tus integraciones >
# Webhooks > "Clave secreta". Sin ella cargada en Render no se controla la firma.
MP_WEBHOOK_SECRET = os.environ.get("MP_WEBHOOK_SECRET", "").strip()


def firma_mp_valida(data_id):
    """Controla la firma x-signature que Mercado Pago pone en cada aviso:
    HMAC-SHA256 de "id:<data.id>;request-id:<x-request-id>;ts:<ts>;"."""
    if not MP_WEBHOOK_SECRET:
        return True
    partes = {}
    for trozo in request.headers.get("x-signature", "").split(","):
        clave, _, valor = trozo.partition("=")
        partes[clave.strip()] = valor.strip()
    ts, v1 = partes.get("ts"), partes.get("v1")
    if not ts or not v1 or not data_id:
        return False
    plantilla = f"id:{str(data_id).lower()};"
    request_id = request.headers.get("x-request-id")
    if request_id:
        plantilla += f"request-id:{request_id};"
    plantilla += f"ts:{ts};"
    esperada = hmac.new(MP_WEBHOOK_SECRET.encode(), plantilla.encode(), "sha256").hexdigest()
    return hmac.compare_digest(esperada, v1)


@app.route("/mp/webhook", methods=["POST"])
def mp_webhook():

    if mp is None:
        return "", 200

    data = request.get_json(silent=True) or {}
    # Formato nuevo (type / data.id) y el viejo de IPN (topic / id)
    tipo = request.args.get("type") or request.args.get("topic") or data.get("type")
    payment_id = (request.args.get("data.id") or (data.get("data") or {}).get("id")
                  or (request.args.get("id") if tipo == "payment" else None))

    if tipo != "payment" or not payment_id:
        return "", 200

    # El aviso viejo (IPN, con ?topic=) no viene firmado: con la clave cargada se
    # ignora, porque Mercado Pago manda además el nuevo, que sí viene firmado.
    if MP_WEBHOOK_SECRET and request.args.get("topic"):
        return "", 200
    if not firma_mp_valida(request.args.get("data.id") or payment_id):
        app.logger.warning("Aviso de Mercado Pago con firma inválida (pago %s)", payment_id)
        return "", 401

    try:
        procesar_pago_mp(payment_id)
    except RuntimeError:
        app.logger.exception("No se pudo consultar el pago %s", payment_id)
        return "", 500  # MP reintenta
    return "", 200

# =========================================================
# FEED DE GOOGLE MERCHANT CENTER
# =========================================================

def feed_titulo(p):
    t = (p.nombre or "").strip()
    cat = (p.categoria or "").lower()
    marca = (p.marca or "").strip()

    # Google rechaza textos promocionales en el título ("Texto adicional
    # encontrado"): se saca "(5% off)", "oferta", "promo", etc.
    t = re.sub(r"\s*\((?=[^)]*(%|\boff\b|descuento|oferta|promo))[^)]*\)", "", t, flags=re.I)
    t = re.sub(r"\s*[-–]\s*\d+\s*%\s*(off)?\s*$", "", t, flags=re.I).strip()

    # Títulos en MAYÚSCULAS (zapatillas Head): pasar a formato normal
    if t.isupper():
        t = t.title()

    # Las zapatillas tienen que decir que son zapatillas
    if cat.startswith("calzado") and "zapatilla" not in t.lower():
        t = f"Zapatillas {marca.title()} {t}".replace("  ", " ")

    # Google muestra mejor los productos cuyo título dice qué son
    # (la gente busca "paleta de pádel Bullpadel", no solo "Bullpadel Vertex")
    if cat in ("paletas", "palas") and not re.search(r"paleta|pala\b", t, re.I):
        t = f"Paleta de pádel {t}"
    elif cat == "raquetas" and "raqueta" not in t.lower():
        t = f"Raqueta de tenis {t}"
    elif cat == "pelotas" and "pelota" not in t.lower():
        deporte = "pádel" if (p.deporte or "").lower().startswith("p") else "tenis"
        t = f"Pelotas de {deporte} {t}"
    elif cat == "overgrips" and not re.search(r"grip", t, re.I):
        t = f"Overgrip {t}"

    # Paletas: sumar forma, peso y para quién es, que es lo que la gente busca
    # ("paleta de pádel liviana", "paleta lágrima", "paleta para principiantes")
    d = datos_ficha(p)
    if d:
        extras = []
        forma = (d.get("forma") or "").split("/")[0].strip()
        if forma and forma.lower() not in t.lower():
            extras.append(forma.lower())
        peso = (d.get("peso") or "").strip()
        if re.fullmatch(r"\d{3}(\s*-\s*\d{3})?\s*g", peso):
            extras.append(re.sub(r"\s*-\s*", "-", peso))
        if es_liviana(p, d) and not re.search(r"light|lite|liviana", t, re.I):
            extras.append("liviana")
        if es_para_empezar(p, d):
            extras.append("para principiantes")
        if extras:
            t = f"{t}, " + ", ".join(extras)

    # Que el título diga el deporte (la gente busca "bolso de pádel", "calza de tenis")
    elif not re.search(r"\bp[aá]del\b|\btenis\b", t, re.I):
        if cat.startswith("indumentaria"):
            t = f"{t} para tenis y pádel"
        elif p.deporte:
            t = f"{t} para {p.deporte.lower()}"

    return t[:150]


def feed_tipo_producto(p):
    """Categoría propia de la tienda, ej: 'Pádel > Paletas'."""
    return " > ".join(x for x in (p.deporte, p.categoria) if x)


def feed_categoria_google(p):
    """Solo categorías generales de la taxonomía de Google, para evitar rechazos."""
    cat = (p.categoria or "").lower()
    if cat.startswith("calzado"):
        return "Apparel & Accessories > Shoes"
    if cat.startswith("indumentaria"):
        return "Apparel & Accessories > Clothing"
    return "Sporting Goods"


@app.route("/feed/google.xml")
def feed_google():
    productos = (
        Producto.query
        .filter(
            Producto.stock > 0,
            Producto.precio > 0,
            Producto.slug != None,                      # noqa: E711
            con_foto(),
        )
        .order_by(Producto.id)
        .all()
    )

    items = []
    for p in productos:
        titulo = feed_titulo(p)
        marca = (p.marca or "SOPI").strip()
        descripcion = descripcion_corta(p) or f"{titulo} - {marca}"
        imagen = (p.imagen or "").strip().lower()       # corrige el 404 por mayúsculas

        link = url_abs(url_for("producto_detalle", slug=p.slug))
        image_link = url_abs(url_for("static", filename=f"img/{imagen}"))
        # Ficha técnica de las paletas como "detalles del producto" para Google
        detalles = "".join(
            "\n<g:product_detail><g:section_name>Ficha técnica</g:section_name>"
            f"<g:attribute_name>{escape(etiqueta)}</g:attribute_name>"
            f"<g:attribute_value>{escape(valor)}</g:attribute_value></g:product_detail>"
            for etiqueta, valor in ficha_tecnica(p)
        )

        items.append(f"""<item>
<g:id>{p.id}</g:id>
<g:title>{escape(titulo)}</g:title>
<g:description>{escape(descripcion)}</g:description>
<g:link>{escape(link)}</g:link>
<g:image_link>{escape(image_link)}</g:image_link>
<g:availability>in_stock</g:availability>
<g:price>{int(p.precio)}.00 ARS</g:price>
<g:brand>{escape(marca)}</g:brand>
<g:condition>new</g:condition>
<g:google_product_category>{escape(feed_categoria_google(p))}</g:google_product_category>
<g:product_type>{escape(feed_tipo_producto(p))}</g:product_type>
<g:identifier_exists>no</g:identifier_exists>{detalles}
</item>""")

    xml = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        '<rss xmlns:g="http://base.google.com/ns/1.0" version="2.0">\n'
        "<channel>\n"
        "<title>SOPI Sports</title>\n"
        f"<link>{URL_PUBLICA}</link>\n"
        "<description>Productos de pádel y tenis</description>\n"
        + "\n".join(items)
        + "\n</channel>\n</rss>"
    )
    return Response(xml, mimetype="application/xml")

# =========================================================
# SEO: ROBOTS.TXT Y SITEMAP.XML
# =========================================================

@app.after_request
def encabezados_seguridad(respuesta):
    """Encabezados de seguridad estándar para todas las páginas."""
    respuesta.headers.setdefault("X-Content-Type-Options", "nosniff")
    respuesta.headers.setdefault("X-Frame-Options", "SAMEORIGIN")
    respuesta.headers.setdefault("Referrer-Policy", "strict-origin-when-cross-origin")
    respuesta.headers.setdefault("Permissions-Policy", "camera=(), microphone=(), geolocation=()")
    if ES_PRODUCCION:
        respuesta.headers.setdefault("Strict-Transport-Security", "max-age=31536000; includeSubDomains")
    return respuesta


@app.route("/favicon.ico")
def favicon():
    # Google y los navegadores piden el ícono en la raíz del sitio
    return app.send_static_file("favicon.ico")


@app.route("/googlef61a9eeb6356c771.html")
def verificacion_search_console():
    # Archivo que pide Google Search Console para confirmar que la web es nuestra
    return Response("google-site-verification: googlef61a9eeb6356c771.html",
                    mimetype="text/html")


@app.errorhandler(404)
def pagina_no_encontrada(error):
    return render_template("404.html", sin_medir_vista=True, **obtener_contexto_base()), 404


@app.errorhandler(500)
def error_interno(error):
    app.logger.exception("Error 500")
    try:
        return render_template("500.html", sin_medir_vista=True, **obtener_contexto_base()), 500
    except Exception:
        return "Tuvimos un problema. Probá de nuevo en un momento.", 500


@app.route("/robots.txt")
def robots():
    lineas = [
        "User-agent: *",
        "Disallow: /admin",
        "Disallow: /carrito",
        "Disallow: /pedido",
        "Disallow: /pago",
        "Disallow: /mp/",
        "Disallow: /envio/",
        "Disallow: /health",
        "Disallow: /*?*q=",
        "Disallow: /*?*orden=",
        "Disallow: /*?*max_precio=",
        # Torneos: paneles privados y enlaces personales
        "Disallow: /torneos/panel",
        "Disallow: /torneos/jugador/",
        "Disallow: /torneos/ingresar",
        "Disallow: /torneos/resultado/",
        "",
        f"Sitemap: {URL_PUBLICA}/sitemap.xml",
    ]
    return Response("\n".join(lineas), mimetype="text/plain")


@app.route("/sitemap.xml")
def sitemap():
    rutas = ["/", "/catalogo/tenis", "/catalogo/padel", url_for("quienes_somos"), url_for("zona_sur")]

    # Una URL por categoría que tenga productos (ej: /catalogo/padel?categoria=Palas)
    slug_por_deporte = {nombre: slug for slug, nombre in NAV_DEPORTES.items()}
    filas = (
        db.session.query(Producto.deporte, Producto.categoria)
        .filter(Producto.categoria != "", con_foto())
        .distinct()
        .order_by(Producto.deporte, Producto.categoria)
    )
    for deporte, categoria in filas:
        slug = slug_por_deporte.get(deporte)
        if slug and categoria:
            rutas.append(f"/catalogo/{slug}?categoria={quote(categoria)}")

    # Marcas de paletas y raquetas (ej: /catalogo/padel?categoria=Paletas&sub=Nox)
    for categoria in SEO_MARCA:
        productos_cat = Producto.query.filter(Producto.categoria == categoria, Producto.stock > 0, con_foto()).all()
        por_deporte = {}
        for p in productos_cat:
            por_deporte.setdefault(p.deporte, []).append(p)
        for deporte, lista in por_deporte.items():
            slug = slug_por_deporte.get(deporte)
            for sub in subcategorias_de(lista).get(categoria, []):
                rutas.append(f"/catalogo/{slug}?categoria={quote(categoria)}&sub={quote(sub)}")

    rutas += [
        url_for("producto_detalle", slug=slug)
        for (slug,) in db.session.query(Producto.slug)
        .filter(Producto.slug != None, con_foto())   # noqa: E711
        .order_by(Producto.id)
    ]

    if torneos.torneos_visible():
        rutas += torneos.rutas_sitemap()

    xml = ['<?xml version="1.0" encoding="UTF-8"?>',
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for ruta in rutas:
        xml.append(f"  <url><loc>{escape(URL_PUBLICA + ruta)}</loc></url>")
    xml.append("</urlset>")

    return Response("\n".join(xml), mimetype="application/xml")


# =========================================================
# ADMIN
# =========================================================

ADMIN_PASSWORD = os.environ.get("ADMIN_PASSWORD")


def admin_requerido(vista):
    @wraps(vista)
    def envoltura(*args, **kwargs):
        if not session.get("admin"):
            if request.method == "GET":
                return redirect(url_for("admin_login", volver=request.full_path.rstrip("?")))
            return redirect(url_for("admin_login"))
        return vista(*args, **kwargs)
    return envoltura


def destino_admin(valor):
    """Solo deja volver a páginas del admin de este sitio (nada de //otro-sitio)."""
    valor = (valor or "").strip()
    if valor.startswith("/admin/") and "//" not in valor and "\\" not in valor:
        return valor
    return None


@app.route("/admin/login", methods=["GET", "POST"])
def admin_login():

    error = None

    if request.method == "POST":
        # Tolera distintos nombres de campo para no obligarte a tocar tu template
        clave = ""
        for nombre in ("password", "clave", "contrasena", "contraseña", "pass"):
            if request.form.get(nombre):
                clave = request.form[nombre]
                break
        else:
            clave = next(iter(request.form.values()), "")
        if ADMIN_PASSWORD and hmac.compare_digest(clave.encode(), ADMIN_PASSWORD.encode()):
            session["admin"] = True
            return redirect(destino_admin(request.args.get("volver")) or url_for("admin_pedidos"))
        error = "Contraseña incorrecta."

    contexto = obtener_contexto_base()

    return render_template("admin_login.html", **contexto, error=error)


@app.route("/admin/logout", methods=["POST"])
def admin_logout():
    session.pop("admin", None)
    return redirect(url_for("portada"))


# Un pedido sin pagar se cancela solo después de este tiempo (Mercado Pago
# puede tardar hasta 3 días con pagos en efectivo; la transferencia, lo mismo).
HORAS_VENCIMIENTO = 72

# Página de seguimiento de Correo Argentino (el cliente pega ahí su código)
URL_SEGUIMIENTO_CORREO = "https://www.correoargentino.com.ar/formularios/e-commerce"


def vencer_pedidos_viejos():
    """Cancela los pedidos pendientes de pago más viejos que HORAS_VENCIMIENTO."""
    limite = datetime.utcnow() - timedelta(hours=HORAS_VENCIMIENTO)
    viejos = Pedido.query.filter(Pedido.estado == ESTADO_PENDIENTE, Pedido.creado_en < limite).all()
    for p in viejos:
        p.estado = ESTADO_FALLIDO
    if viejos:
        db.session.commit()
    return len(viejos)


# Recordatorio de pago: a las HORAS_RECORDATORIO del pedido, si sigue sin pagar,
# le llega UN mail al cliente con el botón para pagar. No se manda si al pedido
# le quedan menos de 6 horas (ya casi vence) ni si no dejó mail.
HORAS_RECORDATORIO = 3

# Aviso a SOPI: a los MINUTOS_AVISO_VENDEDOR de un pedido sin pagar llega UN mail
# a VENTAS_EMAIL con el link de WhatsApp listo para escribirle al cliente.
MINUTOS_AVISO_VENDEDOR = 60
_ultimo_chequeo_recordatorios = {"t": None}


def enviar_recordatorios_pago():
    """Manda los recordatorios pendientes. Devuelve cuántos mandó."""
    ahora = datetime.utcnow()
    candidatos = (Pedido.query
                  .filter(Pedido.estado == ESTADO_PENDIENTE,
                          Pedido.recordatorio_en == None,                               # noqa: E711
                          Pedido.email_cliente != None, Pedido.email_cliente != "",      # noqa: E711
                          Pedido.creado_en <= ahora - timedelta(hours=HORAS_RECORDATORIO),
                          Pedido.creado_en > ahora - timedelta(hours=HORAS_VENCIMIENTO - 6))
                  .all())
    enviados = 0
    for p in candidatos:
        # Se "reserva" el pedido con un UPDATE condicional: si dos procesos lo
        # agarran a la vez, solo uno lo manda.
        tomado = db.session.execute(
            db.update(Pedido).where(Pedido.id == p.id, Pedido.recordatorio_en == None)  # noqa: E711
            .values(recordatorio_en=ahora)
        ).rowcount
        db.session.commit()
        if not tomado:
            continue
        pedido = db.session.get(Pedido, p.id)
        if has_request_context():
            mandado = avisar_cliente(pedido, "recordatorio")
        else:
            # En segundo plano no hay una visita en curso: se arma una "de mentira"
            # para que las plantillas del mail funcionen igual.
            with app.test_request_context("/", base_url=URL_PUBLICA):
                mandado = avisar_cliente(pedido, "recordatorio")
        if mandado:
            enviados += 1
    return enviados


def avisar_vendedor_sin_pagar():
    """Avisa a SOPI de los pedidos que siguen sin pagar, con el WhatsApp del cliente
    listo para escribirle. Uno por pedido. Devuelve cuántos avisó."""
    ahora = datetime.utcnow()
    candidatos = (Pedido.query
                  .filter(Pedido.estado == ESTADO_PENDIENTE,
                          Pedido.aviso_vendedor_en == None,                              # noqa: E711
                          Pedido.creado_en <= ahora - timedelta(minutes=MINUTOS_AVISO_VENDEDOR),
                          Pedido.creado_en > ahora - timedelta(hours=HORAS_VENCIMIENTO))
                  .all())
    avisados = 0
    for p in candidatos:
        tomado = db.session.execute(
            db.update(Pedido).where(Pedido.id == p.id, Pedido.aviso_vendedor_en == None)  # noqa: E711
            .values(aviso_vendedor_en=ahora)
        ).rowcount
        db.session.commit()
        if not tomado:
            continue
        pedido = db.session.get(Pedido, p.id)
        productos = ", ".join(f"{nombre_con_talle(l.nombre_producto, l.talle)} x{l.cantidad}" for l in pedido.lineas)
        nombre = (pedido.nombre_cliente or "").split(" ")[0]
        texto = (f"Hola {nombre}! Te escribo de SOPI Sports 🎾 Vi que te quedó pendiente el pedido "
                 f"#{pedido.id} ({productos}). ¿Te ayudo a terminarlo? Te lo guardo al mismo precio.")
        wa = link_whatsapp(pedido.telefono_cliente, texto) if pedido.telefono_cliente else ""
        horas = max(1, round((ahora - pedido.creado_en).total_seconds() / 3600))
        cuerpo = "\n".join([
            f"El pedido #{pedido.id} sigue sin pagar desde hace {horas} h. ¡Escribile ahora que está caliente!",
            "",
            f"Cliente: {pedido.nombre_cliente or 'No informado'}",
            f"Teléfono: {pedido.telefono_cliente or 'No informado'}",
            f"Email: {pedido.email_cliente or 'No informado'}",
            f"Medio de pago elegido: {pedido.medio_pago}",
            f"Total: ${pedido.total:,.0f}",
            f"Productos: {productos}",
            "",
            (f"Escribirle por WhatsApp (el mensaje ya va escrito): {wa}" if wa else "No dejó teléfono: escribile por mail."),
            "",
            f"Panel de administración: {URL_PUBLICA}/admin/pedidos",
        ])
        if enviar_aviso_venta(f"SOPI: pedido #{pedido.id} sin pagar ({pedido.nombre_cliente or 'cliente'})", cuerpo):
            avisados += 1
    return avisados


def _chequear_recordatorios():
    try:
        with app.app_context():
            vencer_pedidos_viejos()
            avisar_vendedor_sin_pagar()
            enviar_recordatorios_pago()
    except Exception:
        app.logger.exception("Error mandando recordatorios de pago")


@app.before_request
def revisar_pedidos_pendientes():
    """Como no hay tareas programadas, cada 15 minutos (con la primera visita
    que llegue) se revisan en segundo plano los pedidos sin pagar."""
    if request.endpoint in (None, "static") or app.config.get("TESTING"):
        return
    ahora = datetime.utcnow()
    ultimo = _ultimo_chequeo_recordatorios["t"]
    if ultimo and ahora - ultimo < timedelta(minutes=15):
        return
    _ultimo_chequeo_recordatorios["t"] = ahora
    import threading
    threading.Thread(target=_chequear_recordatorios, daemon=True).start()


@app.route("/pedido/<int:pedido_id>/<token>/pagar")
def pedido_pagar_de_nuevo(pedido_id, token):
    """Botón del recordatorio: vuelve a abrir el pago de Mercado Pago de un
    pedido que quedó sin pagar (mismos productos y precios del pedido)."""
    pedido = db.session.get(Pedido, pedido_id)
    if not pedido or not pedido.token or not hmac.compare_digest(pedido.token, token):
        abort(404)
    pedidos = session.get("pedidos", [])
    if pedido_id not in pedidos:
        session["pedidos"] = pedidos + [pedido_id]
    if pedido.estado != ESTADO_PENDIENTE or pedido.medio_pago != "mercadopago" or mp is None:
        return redirect(url_for("pedido_detalle", pedido_id=pedido_id))
    items = [{"title": nombre_con_talle(l.nombre_producto, l.talle), "quantity": int(l.cantidad),
              "unit_price": float(l.precio_unitario), "currency_id": "ARS"} for l in pedido.lineas]
    if pedido.costo_envio:
        items.append({"title": f"Envío {pedido.servicio_envio or 'Correo Argentino'}", "quantity": 1,
                      "unit_price": float(pedido.costo_envio), "currency_id": "ARS"})
    datos = {
        "items": items,
        "external_reference": str(pedido.id),
        "payer": {"name": pedido.nombre_cliente or "", "email": pedido.email_cliente or ""},
        "statement_descriptor": "SOPI SPORTS",
        "back_urls": {
            "success": f"{URL_PUBLICA}/pago/exitoso",
            "failure": f"{URL_PUBLICA}/pago/fallido",
            "pending": f"{URL_PUBLICA}/pago/pendiente",
        },
    }
    if URL_PUBLICA.startswith("https://"):
        datos["auto_return"] = "approved"
        datos["notification_url"] = f"{URL_PUBLICA}/mp/webhook"
    try:
        r = mp.preference().create(datos)
        destino = r.get("response", {}).get("init_point") if r.get("status") == 201 else None
    except Exception:
        app.logger.exception("No se pudo volver a abrir el pago del pedido %s", pedido.id)
        destino = None
    if not destino:
        return redirect(url_for("pedido_detalle", pedido_id=pedido_id))
    pedido.mp_preference_id = r["response"].get("id")
    db.session.commit()
    return redirect(destino)


@app.template_filter("vence_en")
def filtro_vence_en(creado_en):
    """Horas que le quedan a un pedido pendiente antes de cancelarse solo."""
    resto = creado_en + timedelta(hours=HORAS_VENCIMIENTO) - datetime.utcnow()
    return max(0, int(resto.total_seconds() // 3600))


# Filtros del panel: nombre -> (título, condición)
FILTROS_PEDIDOS = {
    "preparar": "Para preparar",
    "pendiente": "Esperando pago",
    "enviados": "Enviados / para retirar",
    "entregados": "Entregados",
    "fallido": "Cancelados",
    "todos": "Todos",
}


@app.route("/admin/pedidos")
@admin_requerido
def admin_pedidos():

    vencidos = vencer_pedidos_viejos()
    filtro = request.args.get("estado", "preparar")
    if filtro not in FILTROS_PEDIDOS:
        filtro = "todos"

    pagado = Pedido.estado == ESTADO_PAGADO
    condiciones = {
        "preparar": pagado & (db.func.coalesce(Pedido.entrega_estado, "").in_(["", "preparando"])),
        "pendiente": Pedido.estado == ESTADO_PENDIENTE,
        "enviados": pagado & Pedido.entrega_estado.in_(["enviado", "listo"]),
        "entregados": pagado & (Pedido.entrega_estado == "entregado"),
        "fallido": Pedido.estado == ESTADO_FALLIDO,
    }
    cantidades = {k: Pedido.query.filter(c).count() for k, c in condiciones.items()}

    query = Pedido.query
    if filtro in condiciones:
        query = query.filter(condiciones[filtro])
    pedidos = query.order_by(Pedido.creado_en.desc()).limit(200).all()

    contexto = obtener_contexto_base()

    return render_template(
        "admin_pedidos.html", **contexto,
        pedidos=pedidos, estado=filtro, filtros=FILTROS_PEDIDOS,
        cantidades=cantidades, vencidos=vencidos, horas_vencimiento=HORAS_VENCIMIENTO,
        resumen_pedido=resumen_pedido, url_seguimiento=URL_SEGUIMIENTO_CORREO,
        prueba_mail=session.pop("prueba_mail", None),
        error_mail=ULTIMO_ERROR_MAIL if ULTIMO_ERROR_MAIL["error"] else None,
        avisos_a=VENTAS_EMAILS,
    )


@app.route("/admin/pedidos/<int:pedido_id>/entrega", methods=["POST"])
@admin_requerido
def admin_pedido_entrega(pedido_id):
    """Avanza la entrega de un pedido pagado y le avisa al cliente cuando
    sale el envío o queda listo para retirar."""
    pedido = db.get_or_404(Pedido, pedido_id)
    paso = request.form.get("paso")
    if pedido.estado != ESTADO_PAGADO or paso not in ("preparando", "enviado", "listo", "entregado"):
        return redirect(url_for("admin_pedidos", estado=request.form.get("volver", "")))

    if paso == "enviado":
        codigo = re.sub(r"\s+", "", request.form.get("seguimiento") or "").upper()[:60]
        pedido.seguimiento = codigo or pedido.seguimiento
    anterior = pedido.entrega_estado
    pedido.entrega_estado = paso
    db.session.commit()

    if paso in ("enviado", "listo") and anterior != paso:
        avisar_cliente(pedido, paso)
    return redirect(url_for("admin_pedidos", estado=request.form.get("volver", "")))


@app.route("/admin/pedidos/<int:pedido_id>/pagado", methods=["POST"])
@admin_requerido
def admin_pedido_pagado(pedido_id):
    pedido = db.get_or_404(Pedido, pedido_id)
    registrar_pago(pedido)  # descuenta stock una sola vez y avisa al cliente
    return redirect(url_for("admin_pedidos", estado=request.form.get("volver", "")))


@app.route("/admin/pedidos/<int:pedido_id>/cancelar", methods=["POST"])
@admin_requerido
def admin_pedido_cancelar(pedido_id):
    pedido = db.get_or_404(Pedido, pedido_id)
    if pedido.estado == ESTADO_PENDIENTE:
        pedido.estado = ESTADO_FALLIDO
        db.session.commit()
    return redirect(url_for("admin_pedidos", estado=request.form.get("volver", "")))


# =========================================================
# ADMIN: CARGA DE PRECIOS, COSTOS Y STOCK POR CSV
# =========================================================

# Margen sobre el costo. Se puede cambiar con la variable de entorno MARGEN (ej: 0.35)
MARGEN = float(os.environ.get("MARGEN", "0.40"))


def precio_desde_costo(costo):
    """Costo + margen, redondeado al múltiplo de $100 más cercano."""
    return int(round(costo * (1 + MARGEN) / 100.0)) * 100


def a_entero(valor):
    valor = (valor or "").strip()
    return int(float(valor)) if valor else None


@app.route("/admin/precios", methods=["GET", "POST"])
@admin_requerido
def admin_precios():

    resultado = None

    if request.method == "POST":
        archivo = request.files.get("csv")
        creados, actualizados, errores = 0, 0, []

        if archivo:
            datos = archivo.read()
            try:
                texto = datos.decode("utf-8-sig")
            except UnicodeDecodeError:
                texto = datos.decode("cp1252")   # CSV guardado por Excel

            try:
                dialecto = csv.Sniffer().sniff(texto[:2048], delimiters=",;")
            except csv.Error:
                dialecto = csv.excel

            for n, fila in enumerate(csv.DictReader(io.StringIO(texto), dialect=dialecto), start=2):
                nombre = (fila.get("nombre") or "").strip()
                if not nombre:
                    continue

                try:
                    costo = a_entero(fila.get("costo"))
                    precio = a_entero(fila.get("precio"))
                    stock = a_entero(fila.get("stock"))
                except ValueError:
                    errores.append(f"Fila {n} ({nombre}): número inválido")
                    continue

                imagen = (fila.get("imagen") or "").strip().lower()

                # Columna opcional "talles", ej: "S:2 M:3 L:0" (si viene, manda sobre "stock")
                talles_csv = parsear_talles(fila.get("talles"))
                if (fila.get("talles") or "").strip() and not talles_csv:
                    errores.append(f"Fila {n} ({nombre}): talles inválidos (formato: S:2 M:3 L:0)")
                    continue

                if precio is None and costo is not None:
                    precio = precio_desde_costo(costo)

                # Se busca por slug (columna opcional), luego por nombre y,
                # por último, por el slug que sale del nombre.
                slug_csv = (fila.get("slug") or "").strip()
                p = None
                if slug_csv:
                    p = Producto.query.filter_by(slug=slug_csv).first()
                if not p:
                    p = Producto.query.filter(
                        db.func.lower(db.func.trim(Producto.nombre)) == nombre.lower()
                    ).first()
                if not p:
                    p = Producto.query.filter_by(slug=generar_slug(nombre)).first()

                if p:
                    if costo is not None:
                        p.costo = costo
                    if precio is not None:
                        p.precio = precio
                    if talles_csv:
                        p.guardar_talles(talles_csv)
                    elif stock is not None and not p.tiene_talles:
                        p.stock = stock
                    if imagen:
                        p.imagen = imagen
                    descripcion = (fila.get("descripcion") or "").strip()
                    if descripcion:
                        p.descripcion = descripcion
                    categoria = (fila.get("categoria") or "").strip()
                    marca = (fila.get("marca") or "").strip()
                    deporte = (fila.get("deporte") or "").strip()
                    if categoria:
                        p.categoria = categoria
                    if marca:
                        p.marca = marca
                    if deporte in ("Tenis", "Pádel"):
                        p.deporte = deporte
                    actualizados += 1
                else:
                    deporte = (fila.get("deporte") or "").strip()
                    if deporte not in ("Tenis", "Pádel") or precio is None:
                        errores.append(
                            f"Fila {n} ({nombre}): producto nuevo, falta deporte (Tenis/Pádel) o precio/costo"
                        )
                        continue
                    nuevo = Producto(
                        nombre=nombre,
                        slug=generar_slug(nombre),
                        marca=(fila.get("marca") or "").strip(),
                        deporte=deporte,
                        categoria=(fila.get("categoria") or "").strip(),
                        descripcion=(fila.get("descripcion") or "").strip(),
                        imagen=imagen,
                        costo=costo,
                        precio=precio,
                        stock=stock or 0,
                    )
                    if talles_csv:
                        nuevo.guardar_talles(talles_csv)
                    db.session.add(nuevo)
                    creados += 1

            db.session.commit()

        resultado = {"creados": creados, "actualizados": actualizados, "errores": errores}

    contexto = obtener_contexto_base()

    return render_template(
        "admin_precios.html", **contexto,
        resultado=resultado, margen=MARGEN,
    )


# =========================================================
# ADMIN: INICIO Y LISTADO DE PRODUCTOS
# =========================================================

@app.route("/admin/")
@admin_requerido
def admin_inicio():
    return redirect(url_for("admin_pedidos"))


@app.route("/admin/productos")
@admin_requerido
def admin_productos():

    productos = (
        Producto.query
        .order_by(Producto.deporte, Producto.categoria, Producto.nombre)
        .all()
    )

    contexto = obtener_contexto_base()

    return render_template("admin_productos.html", **contexto, productos=productos)


@app.route("/admin/probar-mail", methods=["POST"])
@admin_requerido
def admin_probar_mail():
    """Manda un mail de prueba a los avisos de venta y muestra si salió o el error."""
    if not VENTAS_EMAILS:
        resultado = {"ok": False, "texto": "Falta cargar VENTAS_EMAIL en Render."}
    elif not app.config.get("MAIL_USERNAME") or not app.config.get("MAIL_PASSWORD"):
        resultado = {"ok": False, "texto": "Faltan MAIL_USERNAME o MAIL_PASSWORD en Render."}
    else:
        try:
            mail.send(Message(
                subject="SOPI: prueba de avisos de venta",
                recipients=VENTAS_EMAILS,
                body="Si te llegó este mail, los avisos de pedidos nuevos funcionan bien.",
            ))
            resultado = {"ok": True, "texto": "Mail de prueba enviado a " + ", ".join(VENTAS_EMAILS)
                         + ". Fijate en la bandeja de entrada (y en Spam)."}
        except Exception as exc:
            _registrar_error_mail(exc)
            texto = str(exc)
            if "535" in texto or "Username and Password" in texto or "BadCredentials" in texto:
                causa = ("Gmail rechazó el usuario o la contraseña de aplicación. Generá una contraseña "
                         "de aplicación nueva en la cuenta de Gmail y cargala en MAIL_PASSWORD en Render.")
            else:
                causa = "Gmail no aceptó el envío."
            resultado = {"ok": False, "texto": f"{causa} Detalle: {type(exc).__name__}: {texto[:200]}"}
    session["prueba_mail"] = resultado
    return redirect(url_for("admin_pedidos"))


@app.route("/admin/lista-precios.xlsx")
@admin_requerido
def admin_lista_precios():
    """Excel con todos los productos publicados con stock, para mandar a clientes.
    Solo precios públicos (nunca costos)."""
    from lista_precios import armar_excel
    productos = (Producto.query
                 .filter(Producto.stock > 0, Producto.precio > 0, Producto.slug != None, con_foto())  # noqa: E711
                 .all())
    aviso = None
    if estado_black_friday() == "activo":
        fin = BLACK_FRIDAY["fin"] - timedelta(minutes=1)
        aviso = (f"Black Friday hasta el {fin:%d/%m/%Y}: {round(BLACK_FRIDAY['descuento_paletas'] * 100)}% "
                 "en paletas por transferencia. La columna \"Precio por transferencia\" ya lo incluye.")
    hoy = ahora_argentina().date()
    excel = armar_excel(
        productos,
        precio_transferencia=precio_transferencia_de,
        url_producto=lambda p: url_abs(url_for("producto_detalle", slug=p.slug)),
        hoy=hoy,
        negocio=legales.NEGOCIO,
        zona_gratis=ZONA_GRATIS_TEXTO,
        aviso_promo=aviso,
    )
    nombre = f"Lista de precios SOPI Sports {hoy:%d-%m-%Y}.xlsx"
    return Response(
        excel.getvalue(),
        mimetype="application/vnd.openxmlformats-officedocument.spreadsheetml.sheet",
        headers={"Content-Disposition": f'attachment; filename="{nombre}"'},
    )


@app.route("/admin/productos/<int:producto_id>/talles", methods=["POST"])
@admin_requerido
def admin_producto_talles(producto_id):
    """Carga el stock por talle desde el listado, ej: 'S:2 M:3 L:0'.
    Vacío = el producto deja de usar talles (conserva su stock actual)."""
    producto = db.get_or_404(Producto, producto_id)
    texto = (request.form.get("talles") or "").strip()
    talles = parsear_talles(texto)
    if talles:
        producto.guardar_talles(talles)
    elif not texto:
        producto.talles = None
    db.session.commit()
    return redirect(url_for("admin_productos") + f"#p{producto.id}")


@app.route("/admin/productos/<int:producto_id>/borrar", methods=["POST"])
@admin_requerido
def admin_producto_borrar(producto_id):
    producto = db.get_or_404(Producto, producto_id)

    # Los pedidos conservan nombre y precio (snapshot): solo se suelta la referencia
    LineaPedido.query.filter_by(producto_id=producto.id).update({"producto_id": None})

    db.session.delete(producto)
    db.session.commit()
    return redirect(url_for("admin_productos"))


# =========================================================
# COMPATIBILIDAD
# =========================================================

@app.route(
    "/productos"
)
def productos():

    return redirect(
        url_for(
            "catalogo_tenis"
        )
    )

# =========================================================
# PÁGINAS LEGALES
# =========================================================
legales.init_app(app, obtener_contexto_base)
import dashboard_admin
dashboard_admin.init_app(app, admin_requerido, obtener_contexto_base, vencer_pedidos_viejos)

# =========================================================
# TORNEOS (módulo aparte en torneos/, se ve en /torneos)
# =========================================================
torneos.init_app(app, obtener_contexto_base)
# =========================================================
# INICIO
# =========================================================

if __name__ == '__main__':
    port = int(os.environ.get('PORT', 5000))
    app.run(host='0.0.0.0', port=port)
