import sys
import argparse
import io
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
from flask import Flask, request, jsonify
from werkzeug.exceptions import HTTPException
from pathlib import Path


sys.path.insert(0, str(Path(__file__).resolve().parent))
import main as omr
import pdf_utils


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


# Captura excepciones que matan el proceso (crashes inesperados)
def _hook_excepciones(tipo, valor, tb):
    log.critical("PROCESO CAÍDO — excepción no capturada:\n%s",
                 "".join(traceback.format_exception(tipo, valor, tb)))

sys.excepthook = _hook_excepciones


# Captura señales de apagado (Ctrl+C, kill, systemd stop)
def _hook_senal(sig, frame):
    log.warning("Servidor detenido por señal %s", signal.Signals(sig).name)
    sys.exit(0)

for _sig in (signal.SIGINT, signal.SIGTERM):
    try:
        signal.signal(_sig, _hook_senal)
    except (OSError, ValueError):
        pass  
# ---------------------------------------------------------------------------

app = Flask(__name__)


# Registra todos los errores HTTP 4xx y 5xx en el log
@app.after_request
def _log_respuesta(response):
    if response.status_code >= 400:
        nivel = logging.ERROR if response.status_code >= 500 else logging.WARNING
        log.log(nivel, "HTTP %s %s → %d",
                request.method, request.path, response.status_code)
    return response


# Captura cualquier excepción no manejada dentro de Flask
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
MAX_WORKERS = 5

_omr_lock = threading.Lock()


def _resultado_imagen(img, nombre_base, pagina=None):
    """Ejecuta el OMR sobre una imagen OpenCV y devuelve el dict de resultado."""
    base = {"archivo": nombre_base}
    if pagina is not None:
        base["pagina"] = pagina

    if img is None:
        return {**base, "ok": False, "error": "Imagen vacía o no decodificable"}

    try:
        with _omr_lock:
            respuestas, codigo = omr.process(img, _plantilla)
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


def _procesar_archivo(nombre, datos, cancel_flag, reg_executor, on_progress=None):
    """Procesa los bytes de un archivo (imagen o PDF) y devuelve lista de resultados."""
    if cancel_flag.is_set():
        raise _JobCancelado()

    ext = Path(nombre).suffix.lower()

    if ext not in EXTENSIONES_PERMITIDAS | EXTENSIONES_PDF:
        return [{"archivo": nombre, "ok": False,
                 "error": f"Tipo de archivo no soportado: '{ext}'"}]

    if not datos:
        return [{"archivo": nombre, "ok": False, "error": "Archivo vacío"}]

    if len(datos) > TAMANO_MAX_BYTES:
        return [{"archivo": nombre, "ok": False, "error": "Archivo demasiado grande (max 20 MB)"}]

    # --- PDF: convertir cada página y procesar por separado ---
    if ext in EXTENSIONES_PDF:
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
            res = _resultado_imagen(img, nombre, i + 1)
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
    resultado = _resultado_imagen(img, nombre)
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


def _ejecutar_lote(pares, cancel_flag, reg_executor, on_progress=None):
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
            futuros = [(n, ex_outer.submit(_procesar_archivo, n, d, cancel_flag, reg_executor, on_progress))
                       for n, d in pendientes]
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


@app.post("/procesar")
def procesar():
    pares = _leer_archivos_request()
    if not pares:
        return jsonify({
            "ok": False,
            "error": "Falta el campo 'imagenes[]' (o 'imagen') en el formulario"
        }), 400

    _no_cancel = threading.Event()
    return jsonify(_ejecutar_lote(pares, _no_cancel, lambda _: None)), 200


_jobs = {}           
_jobs_lock = threading.Lock()
JOB_TTL_SEG = 60 * 60  # los jobs terminados expiran tras 1 hora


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


def _correr_job(job_id, pares):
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
        respuesta = _ejecutar_lote(pares, cancel_flag, reg_executor, on_progress=on_progress)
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


@app.post("/procesar_async")
def procesar_async():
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

    hilo = threading.Thread(target=_correr_job, args=(job_id, pares), daemon=True)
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

    # estado == "listo"
    respuesta = dict(snapshot.get("respuesta") or {})
    respuesta["job_id"] = job_id
    respuesta["estado"] = "listo"
    return jsonify(respuesta), 200


@app.delete("/resultado/<job_id>")
def cancelar_job(job_id):
    """Cancela un job: señaliza el flag y mata todos los futuros pendientes al instante."""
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

    #  Avisar a todos los workers activos que deben abortar
    if cancel_flag:
        cancel_flag.set()

    # Cancelar todos los futuros en cola y cerrar los executors inmediatamente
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
