import sys
import argparse
import io
import threading
import concurrent.futures
import time
import uuid
import cv2
import numpy as np
from flask import Flask, request, jsonify
from pathlib import Path

 
sys.path.insert(0, str(Path(__file__).resolve().parent))
import main as omr
import pdf_utils

app = Flask(__name__)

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
    except Exception as e:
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


def _procesar_archivo(nombre, datos):
    """Procesa los bytes de un archivo (imagen o PDF) y devuelve lista de resultados."""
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
        try:
            imagenes = pdf_utils.pdf_a_imagenes(datos)
        except Exception as e:
            return [{"archivo": nombre, "ok": False, "error": f"Error al leer PDF: {e}"}]

        if not imagenes:
            return [{"archivo": nombre, "ok": False, "error": "El PDF no contiene páginas"}]

        # Procesar páginas del PDF en paralelo, capturando errores por página
        paginas = [None] * len(imagenes)
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            tareas = {ex.submit(_resultado_imagen, img, nombre, i + 1): i
                      for i, img in enumerate(imagenes)}
            for fut in concurrent.futures.as_completed(tareas):
                idx = tareas[fut]
                try:
                    paginas[idx] = fut.result()
                except Exception as e:
                    paginas[idx] = {
                        "archivo": nombre,
                        "pagina": idx + 1,
                        "ok": False,
                        "error": f"Error inesperado: {e}"
                    }
        return paginas

    # --- Imagen normal ---
    arr = np.frombuffer(datos, dtype=np.uint8)
    img = cv2.imdecode(arr, cv2.IMREAD_COLOR)
    if img is None:
        return [{"archivo": nombre, "ok": False, "error": "No se pudo decodificar la imagen"}]

    return [_resultado_imagen(img, nombre)]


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


def _ejecutar_lote(pares):
    """Procesa una lista de (nombre, datos, err_lectura) y arma la respuesta final."""
    resultados = []
    pendientes = []

    for nombre, datos, err in pares:
        if err is not None:
            resultados.append({"archivo": nombre, "ok": False, "error": err})
        else:
            pendientes.append((nombre, datos))

    if pendientes:
        with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
            futuros = [(n, ex.submit(_procesar_archivo, n, d)) for n, d in pendientes]
            for nombre, fut in futuros:
                try:
                    resultados.extend(fut.result())
                except Exception as e:
                    resultados.append({
                        "archivo": nombre,
                        "ok": False,
                        "error": f"Error inesperado: {e}"
                    })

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

    return jsonify(_ejecutar_lote(pares)), 200


_jobs = {}           
_jobs_lock = threading.Lock()
JOB_TTL_SEG = 60 * 60  # los jobs terminados expiran tras 1 hora


def _purgar_jobs():
    """Elimina jobs terminados que ya pasaron el TTL."""
    ahora = time.time()
    with _jobs_lock:
        muertos = [jid for jid, j in _jobs.items()
                   if j.get("estado") in ("listo", "error")
                   and ahora - j.get("fin", ahora) > JOB_TTL_SEG]
        for jid in muertos:
            _jobs.pop(jid, None)


def _correr_job(job_id, pares):
    try:
        respuesta = _ejecutar_lote(pares)
        with _jobs_lock:
            _jobs[job_id].update({
                "estado": "listo",
                "fin": time.time(),
                "respuesta": respuesta,
            })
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
            "total_archivos": snapshot.get("total_archivos"),
        }), 200

    if estado == "error":
        return jsonify({
            "ok": False,
            "job_id": job_id,
            "estado": "error",
            "error": snapshot.get("error"),
        }), 200

    # estado == "listo"
    respuesta = dict(snapshot.get("respuesta") or {})
    respuesta["job_id"] = job_id
    respuesta["estado"] = "listo"
    return jsonify(respuesta), 200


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
