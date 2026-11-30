"""Pantalla /ui: hoja base, zonas, plantillas y lectura de escaneos.

Solo atiende peticiones del propio equipo hasta que la API pida clave.
"""
import ipaddress
import json
import logging
import re
import threading
import uuid
from collections import OrderedDict
from pathlib import Path
from urllib.parse import urlsplit

import cv2
import numpy as np
from flask import Blueprint, Response, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

import main as motor
import pdf_utils

from . import detector, lector

APP = Path(__file__).resolve().parent.parent
UI = APP / "ui"
PLANTILLAS = APP.parent / "img" / "plantillas"
MAX_BYTES = 20 * 1024 * 1024
MAX_BYTES_PDF = 150 * 1024 * 1024
MAX_PAGINAS = 60
MAX_HOJAS = 5
MAX_ALINEADAS = 300
MAX_TRABAJOS = 20
LADO_MINIMO = 20
EXTENSIONES = {".png", ".jpg", ".jpeg", ".bmp", ".tif", ".tiff", ".webp", ".pdf"}

log = logging.getLogger(__name__)
vista = Blueprint("vista", __name__)

_hojas = OrderedDict()      # hojas base en memoria
_alineadas = OrderedDict()  # escaneos alineados, como JPEG
_bases = OrderedDict()      # lector.Base ya preparadas
_trabajos = OrderedDict()   # lecturas en curso y terminadas
_candado = threading.Lock()
_lectura = threading.Lock()
_preparacion = threading.Lock()
_pdf = threading.Lock()     # PyMuPDF no admite uso desde varios hilos


class Aviso(Exception):
    """Error con un mensaje pensado para quien usa la vista."""

    def __init__(self, mensaje, codigo=400):
        super().__init__(mensaje)
        self.codigo = codigo


@vista.errorhandler(Aviso)
def _aviso(error):
    return jsonify(ok=False, error=str(error)), error.codigo


@vista.errorhandler(Exception)
def _inesperado(error):
    if isinstance(error, HTTPException):
        return error
    log.exception("Error inesperado en %s %s", request.method, request.path)
    return jsonify(ok=False, error="El programa falló al procesar. Revisa la terminal."), 500


def _es_local():
    """Descarta otros equipos, otros nombres de host y peticiones reenviadas."""
    try:
        directo = ipaddress.ip_address(request.remote_addr or "").is_loopback
    except ValueError:
        directo = False
    return (directo
            and urlsplit("//" + request.host).hostname in ("localhost", "127.0.0.1", "::1")
            and "X-Forwarded-For" not in request.headers
            and "Forwarded" not in request.headers)


@vista.before_request
def _proteger():
    if not _es_local():
        raise Aviso("Esta pantalla solo se puede usar desde el mismo equipo.", 403)
    origen = request.headers.get("Origin")
    if origen and urlsplit(origen).netloc != request.host:
        raise Aviso("Petición rechazada: viene de otra página.", 403)
    if (request.content_length or 0) > MAX_BYTES_PDF + 1024 * 1024:
        raise Aviso("El archivo supera los 150 MB. Divídelo en partes.", 413)


def _guardar(almacen, clave, valor, maximo):
    with _candado:
        almacen[clave] = valor
        while len(almacen) > maximo:
            almacen.popitem(last=False)


def _validar_archivo(nombre, datos):
    extension = Path(nombre).suffix.lower()
    if extension not in EXTENSIONES:
        raise Aviso("Formato no admitido. Usa PNG, JPG, BMP, TIFF, WEBP o PDF.")
    limite = MAX_BYTES_PDF if extension == ".pdf" else MAX_BYTES
    if len(datos) > limite:
        raise Aviso(f"El archivo supera los {limite // 1048576} MB.", 413)
    return extension


def _paginas(nombre, datos, maximo):
    """Imágenes de un archivo: una por página si es PDF."""
    extension = _validar_archivo(nombre, datos)
    try:
        if extension == ".pdf":
            with _pdf:
                imagenes = pdf_utils.pdf_a_imagenes(datos, max_pages=maximo)
        else:
            img = cv2.imdecode(np.frombuffer(datos, np.uint8), cv2.IMREAD_COLOR)
            imagenes = [] if img is None else [img]
    except Exception:
        imagenes = []
    if not imagenes:
        raise Aviso("No se pudo abrir el archivo. Puede estar dañado o vacío.")
    return imagenes


# ---------- hoja base y plantillas ----------

def _ejemplos():
    return {"Hoja actual": motor.PLANTILLA}


def _plantillas():
    resultado = {}
    for ruta in sorted(PLANTILLAS.glob("*/config.json")):
        try:
            config = json.loads(ruta.read_text(encoding="utf-8"))
            resultado[config["nombre"]] = (ruta.parent, config)
        except (OSError, ValueError, KeyError):
            log.warning("Plantilla ilegible: %s", ruta)
    return resultado


@vista.get("/")
def inicio():
    return send_from_directory(UI, "index.html")


@vista.get("/<any('app.js', 'estilo.css'):archivo>")
def estatico(archivo):
    return send_from_directory(UI, archivo)


@vista.get("/ejemplos")
def ejemplos():
    return jsonify(ok=True, ejemplos=list(_ejemplos()), plantillas=list(_plantillas()))


@vista.post("/hoja")
def cargar_hoja():
    zonas, plantilla = [], request.form.get("plantilla")
    if plantilla:
        if plantilla not in _plantillas():
            raise Aviso("Esa plantilla ya no existe. Recarga la página.", 404)
        carpeta, config = _plantillas()[plantilla]
        nombre, datos, zonas = "base.png", (carpeta / "base.png").read_bytes(), config["zonas"]
    elif request.form.get("ejemplo"):
        ruta = _ejemplos().get(request.form["ejemplo"])
        if ruta is None:
            raise Aviso("Ese ejemplo ya no existe. Recarga la página.", 404)
        nombre, datos = ruta.name, ruta.read_bytes()
    else:
        archivo = request.files.get("archivo")
        if archivo is None:
            raise Aviso("No llegó ningún archivo.")
        nombre, datos = archivo.filename or "", archivo.read()
    img = motor._redim(_paginas(nombre, datos, 1)[0])
    clave = uuid.uuid4().hex
    _guardar(_hojas, clave, img, MAX_HOJAS)
    alto, ancho = img.shape[:2]
    visible = plantilla or request.form.get("ejemplo") or nombre
    return jsonify(ok=True, id=clave, nombre=visible, ancho=ancho, alto=alto,
                   zonas=zonas, plantilla=plantilla)


def _hoja(clave):
    with _candado:
        img = _hojas.get(clave)
    if img is None:
        raise Aviso("La hoja base ya no está disponible. Vuelve a cargarla.", 404)
    return img


@vista.get("/hoja/<clave>.png")
def imagen(clave):
    _, png = cv2.imencode(".png", _hoja(clave))
    return Response(png.tobytes(), mimetype="image/png")


def _caja(valor, img):
    alto, ancho = img.shape[:2]
    try:
        x0, y0, x1, y1 = (int(v) for v in valor)
    except (TypeError, ValueError):
        raise Aviso("Una zona no es válida. Vuelve a dibujarla.")
    x0, x1 = max(0, x0), min(ancho, x1)
    y0, y1 = max(0, y0), min(alto, y1)
    if x1 - x0 < LADO_MINIMO or y1 - y0 < LADO_MINIMO:
        raise Aviso("Una zona es demasiado pequeña.")
    return [x0, y0, x1, y1]


def _zonas(valor, img):
    """Valida la configuración de zonas enviada por la vista."""
    if not isinstance(valor, list) or not 1 <= len(valor) <= 30:
        raise Aviso("Marca entre 1 y 30 zonas.")
    zonas = []
    for z in valor:
        if not isinstance(z, dict) or z.get("tipo") not in ("respuestas", "digitos"):
            raise Aviso("Una zona no tiene un tipo válido.")
        zona = {"caja": _caja(z.get("caja"), img), "tipo": z["tipo"]}
        if zona["tipo"] == "respuestas":
            primera, opciones = z.get("primera"), z.get("opciones")
            if not isinstance(primera, int) or not 1 <= primera <= 10000:
                raise Aviso("La primera pregunta debe ser un número entre 1 y 10000.")
            if (not isinstance(opciones, list) or not 2 <= len(opciones) <= 26
                    or not all(isinstance(o, str) and 1 <= len(o) <= 5 for o in opciones)
                    or len(set(opciones)) != len(opciones)):
                raise Aviso("Escribe entre 2 y 26 opciones distintas, separadas por comas.")
            zona.update(primera=primera, opciones=opciones)
        zonas.append(zona)
    return zonas


@vista.post("/analizar")
def analizar():
    datos = request.get_json(silent=True) or {}
    img = _hoja(str(datos.get("id")))
    gris = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    r = detector.analizar_zona(gris, _caja(datos.get("zona"), img))
    if r is None:
        return jsonify(ok=True, vacia=True)

    burbujas = np.array(r["burbujas"], float)
    grilla = np.array(r["grilla"], float).reshape(-1, 2)
    distancias = np.linalg.norm(grilla[:, None] - burbujas[None], axis=2)
    usadas = distancias.min(axis=0) <= r["radio"] if len(grilla) else np.zeros(len(burbujas), bool)
    sin_circulo = int(np.sum(distancias.min(axis=1) > r["radio"]))

    return jsonify(
        ok=True,
        vacia=False,
        circulos=np.round(burbujas[usadas], 1).tolist(),
        ignorados=np.round(burbujas[~usadas], 1).tolist(),
        grilla=grilla.astype(int).tolist(),
        columnas=[len(b) for b in r["bloques"]],
        filas=len(r["filas"]),
        radio=round(r["radio"], 1),
        angulo=round(r["angulo"], 1) + 0.0,  # evita "-0"
        sin_circulo=sin_circulo,
    )


@vista.post("/plantillas")
def guardar_plantilla():
    datos = request.get_json(silent=True) or {}
    img = _hoja(str(datos.get("id")))
    nombre = str(datos.get("nombre", "")).strip()
    carpeta = re.sub(r"[^a-z0-9áéíóúñ]+", "-", nombre.lower()).strip("-")
    if not carpeta or len(nombre) > 60:
        raise Aviso("Escribe un nombre de 1 a 60 caracteres, con letras o números.")
    zonas = _zonas(datos.get("zonas"), img)
    destino = PLANTILLAS / carpeta
    if destino.exists() and not datos.get("sobrescribir"):
        raise Aviso("Ya existe una plantilla con ese nombre.", 409)
    destino.mkdir(parents=True, exist_ok=True)
    cv2.imencode(".png", img)[1].tofile(destino / "base.png")
    alto, ancho = img.shape[:2]
    config = {"version_formato": 1, "nombre": nombre,
              "imagen": {"ancho": ancho, "alto": alto}, "zonas": zonas}
    (destino / "config.json").write_text(
        json.dumps(config, indent=2, ensure_ascii=False), encoding="utf-8")
    return jsonify(ok=True, nombre=nombre)


# ---------- lectura de escaneos ----------

def _base(clave, zonas):
    firma = clave + json.dumps(zonas, sort_keys=True)
    with _preparacion:
        base = _bases.get(firma)
        if base is None:
            gris = cv2.cvtColor(_hoja(clave), cv2.COLOR_BGR2GRAY)
            try:
                base = lector.Base(gris, zonas)
            except lector.ZonaNoValida as error:
                raise Aviso(str(error))
            _guardar(_bases, firma, base, MAX_HOJAS)
    return base


def _escaneos(extension, nombre, datos):
    """(total de páginas, iterador en gris). Los PDF se convierten página a página."""
    if extension != ".pdf":
        img = _paginas(nombre, datos, 1)[0]
        return 1, iter([cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)])
    try:
        import fitz  # PyMuPDF
        with _pdf:
            documento = fitz.open(stream=datos, filetype="pdf")
            total = documento.page_count
    except Exception:
        total = 0
    if not total:
        raise Aviso("No se pudo abrir el archivo. Puede estar dañado o vacío.")

    def convertir():
        # Misma resolución que pdf_utils: se dibuja al triple y se reduce
        ancho = pdf_utils.ANCHO_OBJ
        for i in range(min(total, MAX_PAGINAS)):
            with _pdf:
                pagina = documento[i]
                escala = ancho * 3 / (pagina.rect.width or 612.0)
                pix = pagina.get_pixmap(matrix=fitz.Matrix(escala, escala),
                                        colorspace=fitz.csGRAY, alpha=False)
                gris = np.frombuffer(pix.samples, np.uint8).reshape(pix.height, pix.width)
            alto = round(pix.height * ancho / pix.width)
            yield cv2.resize(gris, (ancho, alto), interpolation=cv2.INTER_AREA)

    return total, convertir()


def _anotar(trabajo, **cambios):
    with _candado:
        trabajo.update(cambios)


def _procesar(trabajo, clave, zonas, extension, nombre, datos):
    """Lee un archivo en segundo plano y deja anotado el avance."""
    try:
        with _lectura:
            _anotar(trabajo, paso="abriendo")
            total, imagenes = _escaneos(extension, nombre, datos)
            _anotar(trabajo, total=min(total, MAX_PAGINAS), recortado=total > MAX_PAGINAS)
            base = _base(clave, zonas)
            for numero in range(1, trabajo["total"] + 1):
                if trabajo["cancelar"].is_set():
                    _anotar(trabajo, estado="cancelado")
                    return
                _anotar(trabajo, pagina=numero, paso="abriendo", detalle="")
                gris = next(imagenes)
                resultado, alineada = lector.leer(
                    base, gris,
                    lambda paso, detalle="": _anotar(trabajo, paso=paso, detalle=detalle))
                if alineada is not None:
                    identificador = uuid.uuid4().hex
                    jpg = cv2.imencode(".jpg", alineada, [cv2.IMWRITE_JPEG_QUALITY, 85])[1]
                    _guardar(_alineadas, identificador, jpg.tobytes(), MAX_ALINEADAS)
                    resultado["imagen"] = identificador
                with _candado:
                    trabajo["paginas"].append({"pagina": numero, **resultado})
        _anotar(trabajo, estado="terminado")
    except Aviso as error:
        _anotar(trabajo, estado="error", error=str(error))
    except Exception:
        log.exception("Error al leer %s", nombre)
        _anotar(trabajo, estado="error",
                error="El programa falló al leer este archivo. Revisa la terminal.")


@vista.post("/leer")
def leer():
    """Valida la petición y lee en segundo plano; el avance se consulta aparte."""
    clave = request.form.get("id", "")
    try:
        enviadas = json.loads(request.form.get("zonas", ""))
    except ValueError:
        raise Aviso("No llegaron las zonas. Vuelve a la pantalla de zonas.")
    zonas = _zonas(enviadas, _hoja(clave))
    archivo = request.files.get("archivo")
    if archivo is None:
        raise Aviso("No llegó ningún archivo.")
    nombre, datos = archivo.filename or "", archivo.read()
    extension = _validar_archivo(nombre, datos)
    _base(clave, zonas)  # los errores de las zonas se avisan de inmediato

    identificador = uuid.uuid4().hex
    trabajo = {"estado": "procesando", "paso": "espera", "detalle": "", "pagina": 1,
               "total": 0, "paginas": [], "recortado": False, "error": None,
               "cancelar": threading.Event()}
    _guardar(_trabajos, identificador, trabajo, MAX_TRABAJOS)
    threading.Thread(target=_procesar, daemon=True,
                     args=(trabajo, clave, zonas, extension, nombre, datos)).start()
    return jsonify(ok=True, trabajo=identificador)


def _trabajo(clave):
    with _candado:
        trabajo = _trabajos.get(clave)
    if trabajo is None:
        raise Aviso("La lectura ya no está disponible. Sube el archivo otra vez.", 404)
    return trabajo


@vista.get("/leer/<clave>")
def avance(clave):
    """Estado de una lectura y las páginas nuevas a partir de «desde»."""
    trabajo = _trabajo(clave)
    desde = max(0, request.args.get("desde", 0, type=int))
    with _candado:
        respuesta = {k: v for k, v in trabajo.items() if k != "cancelar"}
        respuesta["paginas"] = trabajo["paginas"][desde:]
    return jsonify(ok=True, maximo=MAX_PAGINAS, **respuesta)


@vista.delete("/leer/<clave>")
def cancelar(clave):
    _trabajo(clave)["cancelar"].set()
    return jsonify(ok=True)


@vista.get("/alineada/<clave>.jpg")
def alineada(clave):
    with _candado:
        jpg = _alineadas.get(clave)
    if jpg is None:
        raise Aviso("La imagen ya no está disponible. Vuelve a leer la hoja.", 404)
    return Response(jpg, mimetype="image/jpeg")
