import sys
import argparse
import base64
import json
import logging
import logging.handlers
import signal
import threading
import traceback
import concurrent.futures
import time
import uuid
import cv2
import numpy as np
from flask import Flask, abort, request, jsonify
from werkzeug.exceptions import HTTPException
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
import main as omr
import pdf_utils
from plantillas import almacen, lector
from plantillas.web import vista


# Logging: consola + archivo rotativo (10 MB × 5 archivos)

_LOG_DIR = Path(__file__).resolve().parent.parent / "logs"
_LOG_DIR.mkdir(exist_ok=True)
_LOG_FILE = _LOG_DIR / "omr_api.log"

_fmt = logging.Formatter("%(asctime)s [%(levelname)s] %(name)s — %(message)s")

_file_handler = logging.handlers.RotatingFileHandler(
    _LOG_FILE, maxBytes=10 * 1024 * 1024, backupCount=5, encoding="utf-8"
)
_file_handler.setFormatter(_fmt)

_console_handler = logging.StreamHandler(sys.stdout)
_console_handler.setFormatter(_fmt)

logging.basicConfig(level=logging.INFO, handlers=[_file_handler, _console_handler])
log = logging.getLogger(__name__)


def _hook_excepciones(tipo, valor, tb):
    log.critical("PROCESO CAÍDO — excepción no capturada:\n%s",
                 "".join(traceback.format_exception(tipo, valor, tb)))

sys.excepthook = _hook_excepciones


def _hook_senal(sig, frame):
    log.warning("Servidor detenido por señal %s", signal.Signals(sig).name)
    sys.exit(0)

for _sig in (signal.SIGINT, signal.SIGTERM):
    try:
        signal.signal(_sig, _hook_senal)
    except (OSError, ValueError):
        pass

app = Flask(__name__)
app.register_blueprint(vista, url_prefix="/ui")


@app.after_request
def _log_respuesta(response):
    if response.status_code >= 400:
        nivel = logging.ERROR if response.status_code >= 500 else logging.WARNING
        log.log(nivel, "HTTP %s %s → %d",
                request.method, request.path, response.status_code)
    return response


@app.errorhandler(Exception)
def _error_no_manejado(exc):
    if isinstance(exc, HTTPException):
        return jsonify({"ok": False, "error": exc.description}), exc.code
    log.error("Excepción no manejada en %s %s:\n%s",
              request.method, request.path, traceback.format_exc())
    return jsonify({"ok": False, "error": "Error interno del servidor"}), 500

try:
    _plantilla = omr.cargar_plantilla()
except Exception as e:
    print(f"[ERROR] No se pudo cargar la plantilla: {e}")
    sys.exit(1)

EXTENSIONES_PERMITIDAS = {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp"}
EXTENSIONES_PDF = {".pdf"}
TAMANO_MAX_BYTES = 20 * 1024 * 1024  # 20 MB
TAMANO_MAX_BYTES_PDF = 150 * 1024 * 1024  # 150 MB
MAX_WORKERS = 5

_omr_lock = threading.Lock()


def _resultado_plantilla(img, base, plantilla):
    """Lee una imagen con una plantilla guardada."""
    identificador, preparada = plantilla
    base = {**base, "plantilla_id": identificador}
    try:
        with _omr_lock:
            leido, _ = lector.leer(preparada, cv2.cvtColor(img, cv2.COLOR_BGR2GRAY))
    except Exception as e:
        log.error("Error con la plantilla %s [%s pag=%s]: %s\n%s", identificador,
                  base["archivo"], base.get("pagina"), e, traceback.format_exc())
        return {**base, "ok": False, "error": f"Error interno: {e}"}

    if leido["estado"] == "rechazada":
        return {**base, "ok": False, "estado_lectura": "rechazada", "error": leido["motivo"]}

    respuestas = leido["respuestas"]
    return {
        **base,
        "ok": True,
        "estado_lectura": leido["estado"],
        "motivo": leido["motivo"],
        "confianza": leido["confianza"],
        "codigo": leido["codigo"],
        "total_preguntas": len(respuestas),
        "marcadas":  sum(1 for v in respuestas.values() if v is not None),
        "en_blanco": sum(1 for v in respuestas.values() if v is None),
        "respuestas": respuestas,
        "detalle": leido["detalle"],
    }


def _resultado_imagen(img, nombre_base, pagina=None, calib=None, plantilla=None):
    """Ejecuta el OMR sobre una imagen OpenCV y devuelve el dict de resultado."""
    base = {"archivo": nombre_base}
    if pagina is not None:
        base["pagina"] = pagina

    if img is None:
        return {**base, "ok": False, "error": "Imagen vacía o no decodificable"}

    if plantilla is not None:
        return _resultado_plantilla(img, base, plantilla)

    try:
        with _omr_lock:
            respuestas, codigo = omr.process(img, _plantilla, calib=calib)
    except omr.OrientacionErronea as exc:
        log.warning("Orientacion erronea [%s pag=%s]: rotada %d°",
                    nombre_base, pagina, exc.angulo)
        return {
            **base,
            "ok": False,
            "error": f"ALINEACION ERRONEA — suba la imagen correctamente (rotada {exc.angulo}°)",
        }
    except Exception as e:
        log.error("Error en OMR [%s pag=%s]: %s\n%s",
                  nombre_base, pagina, e, traceback.format_exc())
        return {**base, "ok": False, "error": f"Error interno: {e}"}

    if not respuestas:
        return {**base, "ok": False, "error": "No se detecto un formulario valido"}

    return {
        **base,
        "ok": True,
        "codigo": codigo,
        "total_preguntas": len(respuestas),
        "marcadas":  sum(1 for v in respuestas.values() if v is not None),
        "en_blanco": sum(1 for v in respuestas.values() if v is None),
        "respuestas": respuestas
    }


def _procesar_archivo(nombre, datos, cancel_flag, reg_executor, on_progress=None, calib=None,
                      imagenes_pre=None, plantilla=None):
    """Procesa los bytes de un archivo (imagen o PDF) y devuelve lista de resultados."""
    if cancel_flag.is_set():
        raise _JobCancelado()

    ext = Path(nombre).suffix.lower()

    if ext not in EXTENSIONES_PERMITIDAS | EXTENSIONES_PDF:
        return [{"archivo": nombre, "ok": False,
                 "error": f"Tipo de archivo no soportado: '{ext}'"}]

    if ext in EXTENSIONES_PDF:
        if imagenes_pre is not None:
            imagenes = imagenes_pre
        else:
            if not datos:
                return [{"archivo": nombre, "ok": False, "error": "Archivo vacío"}]
            if len(datos) > TAMANO_MAX_BYTES_PDF:
                return [{"archivo": nombre, "ok": False, "error": "Archivo demasiado grande (max 150 MB)"}]
            if on_progress:
                on_progress({"fase": "conversion", "pagina_actual": 0, "total_paginas": None})
            try:
                imagenes = pdf_utils.pdf_a_imagenes(datos)
            except Exception as e:
                return [{"archivo": nombre, "ok": False, "error": f"Error al leer PDF: {e}"}]

        if not imagenes:
            return [{"archivo": nombre, "ok": False, "error": "El PDF no contiene páginas"}]

        if cancel_flag.is_set():
            raise _JobCancelado()

        total_pag = len(imagenes)
        completadas = [0]
        completadas_lock = threading.Lock()

        if on_progress:
            on_progress({"fase": "lectura", "pagina_actual": 0, "total_paginas": total_pag})

        def _procesar_pag(i, img):
            if cancel_flag.is_set():
                raise _JobCancelado()
            res = _resultado_imagen(img, nombre, i + 1, calib=calib, plantilla=plantilla)
            with completadas_lock:
                completadas[0] += 1
                if on_progress:
                    on_progress({"fase": "lectura",
                                 "pagina_actual": completadas[0],
                                 "total_paginas": total_pag})
            return i, res

        paginas = [None] * total_pag
        ex_inner = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS)
        reg_executor(ex_inner)
        try:
            tareas = {ex_inner.submit(_procesar_pag, i, img): i
                      for i, img in enumerate(imagenes)}
            for fut in concurrent.futures.as_completed(tareas):
                idx = tareas[fut]
                try:
                    idx_res, res = fut.result()
                    paginas[idx_res] = res
                except _JobCancelado:
                    raise
                except concurrent.futures.CancelledError:
                    raise _JobCancelado()
                except Exception as e:
                    paginas[idx] = {"archivo": nombre, "pagina": idx + 1,
                                    "ok": False, "error": f"Error inesperado: {e}"}
        finally:
            ex_inner.shutdown(wait=False)
        return paginas

    if not datos:
        return [{"archivo": nombre, "ok": False, "error": "Archivo vacío"}]
    if len(datos) > TAMANO_MAX_BYTES:
        return [{"archivo": nombre, "ok": False, "error": "Archivo demasiado grande (max 20 MB)"}]
    if cancel_flag.is_set():
        raise _JobCancelado()
    if on_progress:
        on_progress({"fase": "lectura", "pagina_actual": 0, "total_paginas": 1})
    arr = np.frombuffer(datos, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return [{"archivo": nombre, "ok": False, "error": "No se pudo decodificar la imagen"}]
    if cancel_flag.is_set():
        raise _JobCancelado()
    resultado = _resultado_imagen(img, nombre, calib=calib, plantilla=plantilla)
    if on_progress:
        on_progress({"fase": "lectura", "pagina_actual": 1, "total_paginas": 1})
    return [resultado]


def _leer_archivos_request():
    """Lee los archivos del request actual y devuelve lista de (nombre, bytes)."""
    archivos = request.files.getlist("imagenes[]")
    if not archivos:
        archivo_unico = request.files.get("imagen")
        if archivo_unico:
            archivos = [archivo_unico]

    pares = []
    for a in archivos:
        nombre = a.filename or "sin_nombre"
        try:
            datos = a.read()
        except Exception as e:
            datos = None
            pares.append((nombre, None, f"No se pudo leer el archivo: {e}"))
            continue
        pares.append((nombre, datos, None))
    return pares


def _ejecutar_lote(pares, cancel_flag, reg_executor, on_progress=None, calib=None,
                   imagenes_pre_map=None, plantilla=None):
    """Procesa una lista de (nombre, datos, err_lectura) y arma la respuesta final."""
    resultados = []
    pendientes = []

    for nombre, datos, err in pares:
        if err is not None:
            resultados.append({"archivo": nombre, "ok": False, "error": err})
        else:
            pendientes.append((nombre, datos))

    if pendientes:
        ex_outer = concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS)
        reg_executor(ex_outer)
        try:
            futuros = [(n, ex_outer.submit(
                _procesar_archivo, n, d, cancel_flag, reg_executor, on_progress, calib,
                imagenes_pre_map.get(n) if imagenes_pre_map else None, plantilla
            )) for n, d in pendientes]
            for nombre, fut in futuros:
                try:
                    resultados.extend(fut.result())
                except _JobCancelado:
                    raise
                except concurrent.futures.CancelledError:
                    raise _JobCancelado()
                except Exception as e:
                    resultados.append({
                        "archivo": nombre,
                        "ok": False,
                        "error": f"Error inesperado: {e}"
                    })
        finally:
            ex_outer.shutdown(wait=False)

    total_ok = sum(1 for r in resultados if r.get("ok"))
    total_err = len(resultados) - total_ok
    return {
        "ok": total_ok > 0,
        "total_imagenes": len(resultados),
        "total_ok": total_ok,
        "total_error": total_err,
        "resultados": resultados,
    }


def _leer_calib_request():
    """Lee el campo 'calibracion' del form (JSON string) y lo devuelve como dict o None."""
    raw = request.form.get("calibracion")
    if not raw:
        return None
    try:
        c = json.loads(raw)
        if not isinstance(c, dict):
            return None
        return c
    except Exception:
        return None


def _leer_plantilla_request():
    """(id, lector.Base) de la plantilla pedida en 'plantilla_id', o None si no se pidió."""
    identificador = request.form.get("plantilla_id")
    if not identificador:
        return None
    if request.form.get("calibracion"):
        abort(400, "La calibración no se aplica a las plantillas")
    try:
        preparada = almacen.preparar(identificador)
    except Exception as e:
        log.error("No se pudo preparar la plantilla %s: %s", identificador, e)
        abort(400, f"No se pudo preparar la plantilla: {e}")
    if preparada is None:
        abort(404, "Plantilla no encontrada")
    return identificador, preparada


@app.get("/plantillas")
def get_plantillas():
    """Lista las plantillas guardadas."""
    return jsonify({"ok": True, "plantillas": [
        {"id": identificador, "nombre": nombre}
        for identificador, (nombre, _, _) in almacen.listar().items()
    ]})


@app.get("/plantilla")
def get_plantilla():
    """Devuelve la plantilla en base64 para la calibración."""
    img_path = Path(__file__).resolve().parent.parent / "img" / "base.png"
    if not img_path.exists():
        return jsonify({"ok": False, "error": "Plantilla no encontrada"}), 404
    img = cv2.imread(str(img_path))
    if img is None:
        return jsonify({"ok": False, "error": "No se pudo leer la plantilla"}), 500
    img = omr._redim(img)
    _, buf = cv2.imencode(".png", img)
    encoded = base64.b64encode(buf.tobytes()).decode()
    h, w = img.shape[:2]
    return jsonify({"ok": True, "imagen": encoded, "mime": "image/png", "ancho": w, "alto": h})


@app.post("/calibrar/preview")
def calibrar_preview():
    """Convierte la primera página del PDF (o imagen) a PNG base64 para previsualización."""
    archivo = request.files.get("archivo") or request.files.get("imagen")
    if archivo is None:
        return jsonify({"ok": False, "error": "Falta el archivo (campo 'archivo' o 'imagen')"}), 400

    nombre = archivo.filename or "sin_nombre"
    ext = Path(nombre).suffix.lower()
    datos = archivo.read()

    if not datos:
        return jsonify({"ok": False, "error": "Archivo vacío"}), 400
    if ext in EXTENSIONES_PDF:
        if len(datos) > TAMANO_MAX_BYTES_PDF:
            return jsonify({"ok": False, "error": "Archivo demasiado grande (max 150 MB)"}), 400
    elif len(datos) > TAMANO_MAX_BYTES:
        return jsonify({"ok": False, "error": "Archivo demasiado grande (max 20 MB)"}), 400

    if ext in EXTENSIONES_PDF:
        try:
            imagenes = pdf_utils.pdf_a_imagenes(datos, max_pages=1)
        except Exception as e:
            return jsonify({"ok": False, "error": f"Error al leer PDF: {e}"}), 400
        if not imagenes:
            return jsonify({"ok": False, "error": "El PDF no contiene páginas"}), 400
        img = imagenes[0]
    elif ext in EXTENSIONES_PERMITIDAS:
        arr = np.frombuffer(datos, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return jsonify({"ok": False, "error": "No se pudo decodificar la imagen"}), 400
    else:
        return jsonify({"ok": False, "error": f"Tipo de archivo no soportado: '{ext}'"}), 400

    img = omr._redim(img)

    _, buf = cv2.imencode(".png", img)
    encoded = base64.b64encode(buf.tobytes()).decode()
    h, w = img.shape[:2]

    # Intentar auto-detección para mostrar posiciones reales del scan
    _, secs_p, ys_p = _plantilla
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    thresh = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, 35, 10
    )
    cal = omr._calibrar_grid(img, thresh)
    if cal is not None:
        _sr, _yr, _ = cal
        _sr, _yr = omr._validar_grid(_sr, _yr, secs_p, ys_p)
        cal = (_sr, _yr, _)

    if cal is not None:
        secs_r, ys_r, _ = cal
        puntos_respuestas = [
            [cx, ry]
            for ry in ys_r
            for sxs in secs_r
            for cx in sxs
        ]
        bloques_pts = [
            [[cx, ry] for ry in ys_r for cx in sxs]
            for sxs in secs_r
        ]
        M = omr._estimar_afin(secs_p, ys_p, secs_r, ys_r)
        hint_ys = [M[1,0]*omr.CODIGO_XS_PLANTILLA[0] + M[1,1]*y + M[1,2]
                   for y in omr.CODIGO_YS_PLANTILLA]
        cod_cal = omr._detectar_codigo_grid(img, hint_ys=hint_ys)
        if cod_cal is not None:
            cod_xs, cod_ys, _ = cod_cal
            puntos_codigo = [[cx, cy] for cx in cod_xs for cy in cod_ys]
        else:
            puntos_codigo = []
        deteccion = "auto"
    else:
        # Fallback: posiciones de la plantilla como referencia
        puntos_respuestas = [
            [cx, ry]
            for ry in ys_p
            for sxs in secs_p
            for cx in sxs
        ]
        bloques_pts = [
            [[cx, ry] for ry in ys_p for cx in sxs]
            for sxs in secs_p
        ]
        puntos_codigo = [
            [cx, cy]
            for cx in omr.CODIGO_XS_PLANTILLA
            for cy in omr.CODIGO_YS_PLANTILLA
        ]
        deteccion = "plantilla"

    conv_id = None
    if ext in EXTENSIONES_PDF:
        _purgar_conversiones()
        conv_id = uuid.uuid4().hex
        with _conv_lock:
            _conversiones[conv_id] = {"inicio": time.time(), "listo": False, "nombre": nombre}
        threading.Thread(target=_convertir_pdf_bg, args=(conv_id, datos), daemon=True).start()

    return jsonify({
        "ok": True,
        "imagen": encoded,
        "mime": "image/png",
        "ancho": w,
        "alto": h,
        "deteccion": deteccion,
        "grilla": {
            "respuestas": puntos_respuestas,
            "bloques": bloques_pts,
            "codigo": puntos_codigo,
            "radio": omr.AVG_R
        },
        "conversion_id": conv_id
    })


@app.post("/calibrar/debug")
def calibrar_debug():
    """Devuelve la imagen anotada con los puntos de lectura."""
    archivo = request.files.get("archivo") or request.files.get("imagen")
    if archivo is None:
        return jsonify({"ok": False, "error": "Falta el archivo"}), 400

    nombre = archivo.filename or "sin_nombre"
    ext = Path(nombre).suffix.lower()
    datos = archivo.read()

    if not datos:
        return jsonify({"ok": False, "error": "Archivo vacío"}), 400

    if ext in EXTENSIONES_PDF:
        try:
            imagenes = pdf_utils.pdf_a_imagenes(datos)
        except Exception as e:
            return jsonify({"ok": False, "error": f"Error al leer PDF: {e}"}), 400
        if not imagenes:
            return jsonify({"ok": False, "error": "PDF sin páginas"}), 400
        img = imagenes[0]
    elif ext in EXTENSIONES_PERMITIDAS:
        arr = np.frombuffer(datos, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return jsonify({"ok": False, "error": "No se pudo decodificar la imagen"}), 400
    else:
        return jsonify({"ok": False, "error": f"Tipo no soportado: '{ext}'"}), 400

    calib = _leer_calib_request()
    plantilla_gray, secs_p, ys_p = _plantilla

    img = omr._redim(img)
    h_tmpl, w_tmpl = plantilla_gray.shape[:2]
    if img.shape[:2] != (h_tmpl, w_tmpl):
        img = cv2.resize(img, (w_tmpl, h_tmpl), interpolation=cv2.INTER_AREA)

    if calib is not None and "bloques" in calib:
        bloques = calib["bloques"]
        secs_r, ys_r_list = [], []
        all_ox, all_oy = [], []
        for i, sec_p in enumerate(secs_p):
            bl = bloques[i] if i < len(bloques) else None
            if bl is not None:
                ox_i = float(bl.get("offset_x", 0))
                oy_i = float(bl.get("offset_y", 0))
                secs_r.append([round(cx + ox_i) for cx in sec_p])
                ys_r_list.append([round(y + oy_i) for y in ys_p])
                all_ox.append(ox_i)
                all_oy.append(oy_i)
            else:
                secs_r.append(sec_p)
                ys_r_list.append(ys_p)
                all_ox.append(0.0)
                all_oy.append(0.0)
        cod_calib = calib.get("codigo") if isinstance(calib.get("codigo"), dict) else None
        if cod_calib is not None:
            c_ox = float(cod_calib.get("offset_x", 0))
            c_oy = float(cod_calib.get("offset_y", 0))
        else:
            c_ox = float(np.median(all_ox)) if all_ox else 0.0
            c_oy = float(np.median(all_oy)) if all_oy else 0.0
        # Mismo criterio que _process_bloques para el grid del código.
        gray_c = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        thresh_c = cv2.adaptiveThreshold(
            gray_c, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
            cv2.THRESH_BINARY_INV, 35, 10
        )
        cal_c = omr._calibrar_grid(img, thresh_c)
        hint_ys = list(omr.CODIGO_YS_PLANTILLA)
        if cal_c is not None:
            sa, ya = omr._validar_grid(cal_c[0], cal_c[1], secs_p, ys_p)
            M_c = omr._estimar_afin(secs_p, ys_p, sa, ya)
            hint_ys = [M_c[1,0]*omr.CODIGO_XS_PLANTILLA[0] + M_c[1,1]*y + M_c[1,2]
                       for y in omr.CODIGO_YS_PLANTILLA]
        cod_det = omr._detectar_codigo_grid(img, hint_ys=hint_ys)
        if cod_det is not None:
            cod_xs = [round(x + c_ox) for x in cod_det[0]]
            cod_ys = [round(y + c_oy) for y in cod_det[1]]
        else:
            cod_xs = [round(x + c_ox) for x in omr.CODIGO_XS_PLANTILLA]
            cod_ys = [round(y + c_oy) for y in omr.CODIGO_YS_PLANTILLA]
    elif calib is not None:
        ox = float(calib.get("offset_x", 0))
        oy = float(calib.get("offset_y", 0))
        secs_r    = [[round(cx + ox) for cx in sec] for sec in secs_p]
        ys_r_list = [[round(y + oy) for y in ys_p]] * len(secs_p)
        cod_calib = calib.get("codigo") if isinstance(calib.get("codigo"), dict) else None
        if cod_calib is not None:
            c_ox = float(cod_calib.get("offset_x", 0))
            c_oy = float(cod_calib.get("offset_y", 0))
        else:
            c_ox, c_oy = ox, oy
        cod_xs = [round(x + c_ox) for x in omr.CODIGO_XS_PLANTILLA]
        cod_ys = [round(y + c_oy) for y in omr.CODIGO_YS_PLANTILLA]
    else:
        secs_r    = secs_p
        ys_r_list = [ys_p] * len(secs_p)
        cod_xs    = omr.CODIGO_XS_PLANTILLA
        cod_ys    = omr.CODIGO_YS_PLANTILLA

    anotada = img.copy()

    # Burbujas de respuestas — verde, numeradas cada 5 filas
    for si, (sxs, ys_r_sec) in enumerate(zip(secs_r, ys_r_list)):
        for ri, ry in enumerate(ys_r_sec):
            for cx in sxs:
                cv2.circle(anotada, (cx, ry), 8, (0, 220, 0), 1)
            if ri % 5 == 0:
                q = si * omr.N_FILAS + ri + 1
                cv2.putText(anotada, str(q), (sxs[0] - 18, ry + 4),
                            cv2.FONT_HERSHEY_SIMPLEX, 0.35, (0, 180, 255), 1)

    # Burbujas de código — azul
    for cx in cod_xs:
        for cy in cod_ys:
            cv2.circle(anotada, (cx, cy), 6, (255, 80, 0), 1)

    _, buf = cv2.imencode(".png", anotada)
    encoded = base64.b64encode(buf.tobytes()).decode()
    h, w = anotada.shape[:2]
    return jsonify({"ok": True, "imagen": encoded, "mime": "image/png", "ancho": w, "alto": h})


@app.post("/diagnostico")
def diagnostico():
    """Devuelve los scores por burbuja para depuración."""
    archivo = request.files.get("archivo") or request.files.get("imagen")
    if archivo is None:
        return jsonify({"ok": False, "error": "Falta el archivo"}), 400

    nombre = archivo.filename or "sin_nombre"
    ext = Path(nombre).suffix.lower()
    datos = archivo.read()

    if not datos:
        return jsonify({"ok": False, "error": "Archivo vacío"}), 400

    if ext in EXTENSIONES_PDF:
        try:
            imagenes = pdf_utils.pdf_a_imagenes(datos, max_pages=1)
        except Exception as e:
            return jsonify({"ok": False, "error": f"Error PDF: {e}"}), 400
        if not imagenes:
            return jsonify({"ok": False, "error": "PDF sin páginas"}), 400
        img = imagenes[0]
    elif ext in EXTENSIONES_PERMITIDAS:
        arr = np.frombuffer(datos, dtype=np.uint8)
        img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
        if img is None:
            return jsonify({"ok": False, "error": "No se pudo decodificar la imagen"}), 400
    else:
        return jsonify({"ok": False, "error": f"Tipo no soportado: '{ext}'"}), 400

    calib = _leer_calib_request()
    plantilla_gray, secs_p, ys_p = _plantilla

    img = omr._redim(img)
    if calib is not None and "bloques" not in calib:
        h_t, w_t = plantilla_gray.shape[:2]
        if img.shape[:2] != (h_t, w_t):
            img = cv2.resize(img, (w_t, h_t), interpolation=cv2.INTER_AREA)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
    gray = omr._normalizar_scan(gray)
    thresh_resp = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 35, 10)

    if calib is not None and "bloques" in calib:
        bloques_raw = calib["bloques"]
        n = len(secs_p)
        cal_auto = omr._calibrar_grid(img, thresh_resp)
        if cal_auto is not None:
            _sa, _ya, _ra = cal_auto
            _sa, _ya = omr._validar_grid(_sa, _ya, secs_p, ys_p)
            cal_auto = (_sa, _ya, _ra)
        base_secs = cal_auto[0] if cal_auto is not None else list(secs_p)
        base_ys   = cal_auto[1] if cal_auto is not None else list(ys_p)
        M_auto = (omr._estimar_afin(secs_p, ys_p, base_secs, base_ys)
                  if cal_auto is not None
                  else np.float32([[1, 0, 0], [0, 1, 0]]))
        secs_r, ys_r_list = [], []
        for i, base_sec in enumerate(base_secs):
            bl = bloques_raw[i] if i < len(bloques_raw) else None
            ox_i = float(bl.get("offset_x", 0)) if isinstance(bl, dict) else 0.0
            oy_i = float(bl.get("offset_y", 0)) if isinstance(bl, dict) else 0.0
            secs_r.append([round(cx + ox_i) for cx in base_sec])
            ys_r_list.append([round(y + oy_i) for y in base_ys])
        h_img, w_img = gray.shape
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        marcas_list = []
        for i in range(n):
            bl = bloques_raw[i] if i < len(bloques_raw) else None
            ox_i = float(bl.get("offset_x", 0)) if isinstance(bl, dict) else 0.0
            oy_i = float(bl.get("offset_y", 0)) if isinstance(bl, dict) else 0.0
            M_i = M_auto.copy()
            M_i[0, 2] += ox_i
            M_i[1, 2] += oy_i
            pa = cv2.warpAffine(plantilla_gray, M_i, (w_img, h_img),
                                flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
            diff = cv2.subtract(pa, gray)
            _, marc = cv2.threshold(diff, 40, 255, cv2.THRESH_BINARY)
            marcas_list.append(cv2.morphologyEx(marc, cv2.MORPH_OPEN, kernel))
        avg_r = omr.AVG_R
    elif calib is not None:
        ox = float(calib.get("offset_x", 0))
        oy = float(calib.get("offset_y", 0))
        secs_r    = [[round(cx + ox) for cx in sec] for sec in secs_p]
        ys_r_list = [[round(y + oy) for y in ys_p]] * len(secs_p)
        M = np.float32([[1, 0, ox], [0, 1, oy]])
        h_img, w_img = gray.shape
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        pa = cv2.warpAffine(plantilla_gray, M, (w_img, h_img),
                            flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        diff = cv2.subtract(pa, gray)
        _, marc = cv2.threshold(diff, 40, 255, cv2.THRESH_BINARY)
        marcas_list = [cv2.morphologyEx(marc, cv2.MORPH_OPEN, kernel)] * len(secs_p)
        avg_r = omr.AVG_R
    else:
        cal = omr._calibrar_grid(img, thresh_resp)
        if cal is None:
            return jsonify({"ok": False, "error": "No se pudo calibrar el grid"}), 400
        secs_r, ys_r, avg_r = cal
        secs_r, ys_r = omr._validar_grid(secs_r, ys_r, secs_p, ys_p)
        ys_r_list = [ys_r] * len(secs_p)
        M = omr._estimar_afin(secs_p, ys_p, secs_r, ys_r)
        h_img, w_img = gray.shape
        kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
        pa = cv2.warpAffine(plantilla_gray, M, (w_img, h_img),
                            flags=cv2.INTER_LINEAR, borderMode=cv2.BORDER_REPLICATE)
        diff = cv2.subtract(pa, gray)
        _, marc = cv2.threshold(diff, 40, 255, cv2.THRESH_BINARY)
        marcas_list = [cv2.morphologyEx(marc, cv2.MORPH_OPEN, kernel)] * len(secs_p)

    preguntas = []
    for si, (sxs, ys_r) in enumerate(zip(secs_r, ys_r_list)):
        marcas = marcas_list[si]
        for ri, ry in enumerate(ys_r):
            q = si * omr.N_FILAS + ri + 1
            scores = []
            for cx in sxs:
                mask = np.zeros(marcas.shape, np.uint8)
                cv2.circle(mask, (cx, ry), max(avg_r, 4), 255, -1)
                filled = cv2.countNonZero(cv2.bitwise_and(marcas, marcas, mask=mask))
                total  = cv2.countNonZero(mask)
                scores.append(round(filled / total, 4) if total else 0.0)
            mejor_oi = int(np.argmax(scores))
            top    = scores[mejor_oi]
            seg    = sorted(scores, reverse=True)[1]
            ok_det = top >= omr.DIFF_THR and (top - seg) >= omr.DIFF_DELTA
            preguntas.append({
                "q": q, "bloque": si,
                "scores": scores,
                "top": round(top, 4), "top_opcion": omr.OPTIONS[mejor_oi],
                "segundo": round(seg, 4),
                "delta": round(top - seg, 4),
                "detectado": ok_det,
                "respuesta": omr.OPTIONS[mejor_oi] if ok_det else None
            })

    nulas   = sum(1 for p in preguntas if not p["detectado"])
    marcadas = len(preguntas) - nulas
    return jsonify({
        "ok": True,
        "total": len(preguntas),
        "marcadas": marcadas,
        "nulas": nulas,
        "thr": {"DIFF_THR": omr.DIFF_THR, "DIFF_DELTA": omr.DIFF_DELTA},
        "preguntas": preguntas
    })


@app.post("/procesar")
def procesar():
    conv_id = request.form.get("conversion_id")
    calib   = _leer_calib_request()
    plantilla = _leer_plantilla_request()

    if conv_id:
        deadline = time.time() + 120
        while time.time() < deadline:
            with _conv_lock:
                c = _conversiones.get(conv_id)
            if c and c.get("listo"):
                break
            time.sleep(0.3)
        with _conv_lock:
            c = _conversiones.get(conv_id)
        if not c or not c.get("listo"):
            return jsonify({"ok": False, "error": "Conversión no disponible"}), 400
        if c.get("error"):
            return jsonify({"ok": False, "error": f"Error en conversión: {c['error']}"}), 400
        nombre = c.get("nombre", "documento.pdf")
        pares  = [(nombre, None, None)]
        _no_cancel = threading.Event()
        return jsonify(_ejecutar_lote(
            pares, _no_cancel, lambda _: None,
            calib=calib, imagenes_pre_map={nombre: c["imagenes"]}, plantilla=plantilla
        )), 200

    pares = _leer_archivos_request()
    if not pares:
        return jsonify({
            "ok": False,
            "error": "Falta el campo 'imagenes[]' (o 'imagen') en el formulario"
        }), 400
    _no_cancel = threading.Event()
    return jsonify(_ejecutar_lote(pares, _no_cancel, lambda _: None,
                                  calib=calib, plantilla=plantilla)), 200


_jobs = {}
_jobs_lock = threading.Lock()
JOB_TTL_SEG = 60 * 60  # los jobs terminados expiran tras 1 hora

_conversiones = {}
_conv_lock    = threading.Lock()
CONV_TTL_SEG  = 600  # conversiones pre-cargadas expiran tras 10 min


class _JobCancelado(BaseException):
    """Señal interna para abortar un job cuando el cliente solicita cancelación."""
    pass


def _purgar_jobs():
    """Elimina jobs terminados que ya pasaron el TTL."""
    ahora = time.time()
    with _jobs_lock:
        muertos = [jid for jid, j in _jobs.items()
                   if j.get("estado") in ("listo", "error", "cancelado")
                   and ahora - j.get("fin", ahora) > JOB_TTL_SEG]
        for jid in muertos:
            _jobs.pop(jid, None)


def _purgar_conversiones():
    ahora = time.time()
    with _conv_lock:
        muertos = [cid for cid, c in _conversiones.items()
                   if ahora - c.get("inicio", ahora) > CONV_TTL_SEG]
        for cid in muertos:
            _conversiones.pop(cid, None)


def _convertir_pdf_bg(conv_id, datos):
    try:
        imgs = pdf_utils.pdf_a_imagenes(datos)
        with _conv_lock:
            if conv_id in _conversiones:
                _conversiones[conv_id].update({"imagenes": imgs, "listo": True})
        log.info("Conv bg %s: %d páginas listas", conv_id[:8], len(imgs))
    except Exception as e:
        log.error("Error conv bg %s: %s", conv_id[:8], e)
        with _conv_lock:
            if conv_id in _conversiones:
                _conversiones[conv_id].update({"error": str(e), "listo": True})


_JPEG_PARAMS = [cv2.IMWRITE_JPEG_QUALITY, 85]
_ANCHO_PREVIEW = 900


def _correr_job_pdf_imagenes(job_id, datos):
    """Convierte un PDF a JPEG en segundo plano."""
    import fitz
    import tempfile, os

    completadas = [0]
    completadas_lock = threading.Lock()

    def _set_progress(n, total):
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job is not None:
                job.update({"fase": "conversion", "pagina_actual": n, "total_paginas": total})

    def _render_lote(ruta_pdf, indices):
        resultados = {}
        with fitz.open(ruta_pdf) as d:
            for idx in indices:
                pag = d[idx]
                ancho_pts = pag.rect.width or 612.0
                esc = _ANCHO_PREVIEW / ancho_pts
                pix = pag.get_pixmap(matrix=fitz.Matrix(esc, esc), alpha=False)
                arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, pix.n)
                if pix.n == 1:
                    bgr = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
                elif pix.n == 4:
                    bgr = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
                else:
                    bgr = arr[:, :, ::-1].copy()
                _, buf = cv2.imencode(".jpg", bgr, _JPEG_PARAMS)
                encoded = base64.b64encode(buf.tobytes()).decode()
                h, w = bgr.shape[:2]
                resultados[idx] = {"pagina": idx + 1, "imagen": encoded,
                                   "mime": "image/jpeg", "ancho": w, "alto": h}
                with completadas_lock:
                    completadas[0] += 1
                    _set_progress(completadas[0], total)
        return resultados

    tmp = None
    try:

        with tempfile.NamedTemporaryFile(delete=False, suffix=".pdf") as f:
            f.write(datos)
            tmp = f.name

        with fitz.open(tmp) as doc:
            total = len(doc)

        if total == 0:
            with _jobs_lock:
                _jobs[job_id].update({"estado": "error", "fin": time.time(),
                                      "error": "El PDF no contiene páginas"})
            return

        _set_progress(0, total)
        paginas = [None] * total

        lotes = [list(range(i, total, MAX_WORKERS)) for i in range(min(MAX_WORKERS, total))]
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futuros = [ex.submit(_render_lote, tmp, lote) for lote in lotes]
            for fut in concurrent.futures.as_completed(futuros):
                with _jobs_lock:
                    if _jobs.get(job_id, {}).get("cancelado"):
                        _jobs[job_id].update({"estado": "cancelado", "fin": time.time()})
                        return
                for idx, entry in fut.result().items():
                    paginas[idx] = entry

        with _jobs_lock:
            if _jobs.get(job_id, {}).get("cancelado"):
                _jobs[job_id].update({"estado": "cancelado", "fin": time.time()})
                return
            fin = time.time()
            duracion = fin - _jobs[job_id].get("inicio", fin)
            _jobs[job_id].update({"estado": "listo", "fin": fin,
                                   "respuesta": {"ok": True, "total_paginas": total, "paginas": paginas}})
        log.info("[PDF] job %s listo — %d páginas en %.1fs", job_id[:8], total, duracion)
    except Exception as e:
        log.error("Error job pdf_imagenes %s: %s", job_id[:8], e)
        with _jobs_lock:
            _jobs[job_id].update({"estado": "error", "fin": time.time(),
                                  "error": f"Error al convertir PDF: {e}"})
    finally:
        if tmp:
            try:
                os.unlink(tmp)
            except OSError:
                pass


def _correr_job(job_id, pares, calib=None, imagenes_pre_map=None, plantilla=None):
    cancel_flag = threading.Event()
    executores = []
    executores_lock = threading.Lock()

    with _jobs_lock:
        _jobs[job_id]["_cancel_flag"] = cancel_flag
        _jobs[job_id]["_executores"] = executores
        _jobs[job_id]["_executores_lock"] = executores_lock

    def reg_executor(ex):
        with executores_lock:
            executores.append(ex)

    def on_progress(info):
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job is not None:
                job.update(info)

    try:
        respuesta = _ejecutar_lote(pares, cancel_flag, reg_executor, on_progress=on_progress,
                                   calib=calib, imagenes_pre_map=imagenes_pre_map,
                                   plantilla=plantilla)
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job and job.get("cancelado"):
                _jobs[job_id].update({"estado": "cancelado", "fin": time.time()})
                return
            _jobs[job_id].update({
                "estado": "listo",
                "fin": time.time(),
                "respuesta": respuesta,
            })
    except _JobCancelado:
        with _jobs_lock:
            if job_id in _jobs:
                _jobs[job_id].update({"estado": "cancelado", "fin": time.time()})
    except Exception as e:
        with _jobs_lock:
            _jobs[job_id].update({
                "estado": "error",
                "fin": time.time(),
                "error": f"Error inesperado: {e}",
            })


def _correr_job_conv(job_id, conv_id, calib=None, plantilla=None):
    """Espera la conversión bg y procesa las imágenes pre-cargadas."""
    cancel_flag = threading.Event()
    executores = []
    executores_lock = threading.Lock()

    with _jobs_lock:
        _jobs[job_id]["_cancel_flag"] = cancel_flag
        _jobs[job_id]["_executores"] = executores
        _jobs[job_id]["_executores_lock"] = executores_lock

    def reg_executor(ex):
        with executores_lock:
            executores.append(ex)

    def on_progress(info):
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job is not None:
                job.update(info)

    on_progress({"fase": "conversion", "pagina_actual": 0, "total_paginas": None})
    deadline = time.time() + 120
    while time.time() < deadline:
        with _conv_lock:
            c = _conversiones.get(conv_id)
        if c and c.get("listo"):
            break
        time.sleep(0.3)

    with _conv_lock:
        c = _conversiones.get(conv_id)

    if not c or not c.get("listo"):
        with _jobs_lock:
            _jobs[job_id].update({"estado": "error", "fin": time.time(),
                                  "error": "Conversión no disponible (timeout)"})
        return
    if c.get("error"):
        with _jobs_lock:
            _jobs[job_id].update({"estado": "error", "fin": time.time(),
                                  "error": f"Error en conversión: {c['error']}"})
        return

    imagenes = c.get("imagenes", [])
    nombre   = c.get("nombre", "documento.pdf")
    pares    = [(nombre, None, None)]

    try:
        respuesta = _ejecutar_lote(
            pares, cancel_flag, reg_executor,
            on_progress=on_progress, calib=calib,
            imagenes_pre_map={nombre: imagenes}, plantilla=plantilla
        )
        with _jobs_lock:
            job = _jobs.get(job_id)
            if job and job.get("cancelado"):
                _jobs[job_id].update({"estado": "cancelado", "fin": time.time()})
                return
            _jobs[job_id].update({"estado": "listo", "fin": time.time(), "respuesta": respuesta})
    except _JobCancelado:
        with _jobs_lock:
            if job_id in _jobs:
                _jobs[job_id].update({"estado": "cancelado", "fin": time.time()})
    except Exception as e:
        with _jobs_lock:
            _jobs[job_id].update({"estado": "error", "fin": time.time(),
                                  "error": f"Error inesperado: {e}"})


@app.post("/procesar_async")
def procesar_async():
    conv_id = request.form.get("conversion_id")
    calib   = _leer_calib_request()
    plantilla = _leer_plantilla_request()

    if conv_id:
        _purgar_jobs()
        _purgar_conversiones()
        with _conv_lock:
            c = _conversiones.get(conv_id)
        if c is None:
            return jsonify({"ok": False, "error": "Conversión no encontrada o expirada"}), 400
        job_id = uuid.uuid4().hex
        with _jobs_lock:
            _jobs[job_id] = {"estado": "procesando", "inicio": time.time(), "total_archivos": 1}
        threading.Thread(target=_correr_job_conv,
                         args=(job_id, conv_id, calib, plantilla), daemon=True).start()
        return jsonify({"ok": True, "job_id": job_id, "estado": "procesando", "total_archivos": 1}), 202

    pares = _leer_archivos_request()
    if not pares:
        return jsonify({
            "ok": False,
            "error": "Falta el campo 'imagenes[]' (o 'imagen') en el formulario"
        }), 400

    _purgar_jobs()
    job_id = uuid.uuid4().hex
    total_archivos = len(pares)

    with _jobs_lock:
        _jobs[job_id] = {
            "estado": "procesando",
            "inicio": time.time(),
            "total_archivos": total_archivos,
        }

    hilo = threading.Thread(target=_correr_job, args=(job_id, pares, calib, None, plantilla),
                            daemon=True)
    hilo.start()

    return jsonify({
        "ok": True,
        "job_id": job_id,
        "estado": "procesando",
        "total_archivos": total_archivos,
    }), 202


@app.get("/resultado/<job_id>")
def resultado(job_id):
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            return jsonify({"ok": False, "error": "job_id no encontrado"}), 404
        # Copia superficial para responder fuera del lock
        snapshot = dict(job)

    estado = snapshot.get("estado")
    if estado == "procesando":
        return jsonify({
            "ok": True,
            "job_id": job_id,
            "estado": "procesando",
            "total_archivos":  snapshot.get("total_archivos"),
            "fase":            snapshot.get("fase"),
            "pagina_actual":   snapshot.get("pagina_actual"),
            "total_paginas":   snapshot.get("total_paginas"),
        }), 200

    if estado == "error":
        return jsonify({
            "ok": False,
            "job_id": job_id,
            "estado": "error",
            "error": snapshot.get("error"),
        }), 200

    if estado == "cancelado":
        return jsonify({
            "ok": False,
            "job_id": job_id,
            "estado": "cancelado",
            "error": "El job fue cancelado por el cliente",
        }), 200

    respuesta = dict(snapshot.get("respuesta") or {})
    respuesta["job_id"] = job_id
    respuesta["estado"] = "listo"
    return jsonify(respuesta), 200


@app.delete("/resultado/<job_id>")
def cancelar_job(job_id):
    """Cancela un job y sus tareas pendientes."""
    with _jobs_lock:
        job = _jobs.get(job_id)
        if job is None:
            return jsonify({"ok": False, "error": "job_id no encontrado"}), 404
        estado_actual = job.get("estado")
        if estado_actual != "procesando":
            return jsonify({
                "ok": False,
                "error": f"El job ya finalizó con estado '{estado_actual}'",
            }), 409
        job["cancelado"] = True
        job["estado"] = "cancelado"
        job["fin"] = time.time()
        cancel_flag = job.get("_cancel_flag")
        executores_lock = job.get("_executores_lock")
        executores_ref = job.get("_executores")

    if cancel_flag:
        cancel_flag.set()

    if executores_lock is not None and executores_ref is not None:
        with executores_lock:
            snapshot = list(executores_ref)
    else:
        snapshot = []

    for ex in snapshot:
        try:
            ex.shutdown(wait=False, cancel_futures=True)
        except Exception:
            pass

    return jsonify({
        "ok": True,
        "job_id": job_id,
        "mensaje": "Cancelación ejecutada. Todo el procesamiento pendiente ha sido abortado.",
    }), 200


@app.post("/pdf/imagenes/async")
def pdf_a_imagenes_async_endpoint():
    archivo = request.files.get("archivo")
    if archivo is None:
        return jsonify({"ok": False, "error": "Falta el campo 'archivo'"}), 400

    nombre = archivo.filename or "sin_nombre"
    ext = Path(nombre).suffix.lower()
    if ext not in EXTENSIONES_PDF:
        return jsonify({"ok": False, "error": f"Solo se aceptan PDFs, recibido: '{ext}'"}), 400

    datos = archivo.read()
    if not datos:
        return jsonify({"ok": False, "error": "Archivo vacío"}), 400
    if len(datos) > TAMANO_MAX_BYTES_PDF:
        return jsonify({"ok": False, "error": "Archivo demasiado grande (max 150 MB)"}), 400

    _purgar_jobs()
    job_id = uuid.uuid4().hex
    with _jobs_lock:
        _jobs[job_id] = {"estado": "procesando", "inicio": time.time(), "total_archivos": 1}
    threading.Thread(target=_correr_job_pdf_imagenes, args=(job_id, datos), daemon=True).start()

    return jsonify({"ok": True, "job_id": job_id, "estado": "procesando"}), 202


@app.get("/ping")
def ping():
    """Verificar que el servidor esta vivo."""
    return jsonify({"ok": True, "mensaje": "OMR API activa"})


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Servidor OMR API")
    parser.add_argument("--host", default="0.0.0.0",
                        help="Host (default: 0.0.0.0)")
    parser.add_argument("--port", type=int, default=5000,
                        help="Puerto (default: 5000)")
    parser.add_argument("--debug", action="store_true",
                        help="Modo debug de Flask")
    args = parser.parse_args()

    print(f"[OMR API] Iniciando en http://{args.host}:{args.port}")
    app.run(host=args.host, port=args.port, debug=args.debug)
