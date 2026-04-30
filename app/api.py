import sys
import argparse
import io
import threading
import concurrent.futures
import cv2
import numpy as np
from flask import Flask, request, jsonify
from pathlib import Path

# Agregar el directorio app al path para importar 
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


def _procesar_archivo(archivo):
    """Procesa un FileStorage (imagen o PDF) y devuelve una lista de resultados."""
    nombre = archivo.filename or "sin_nombre"
    ext = Path(nombre).suffix.lower()

    if ext not in EXTENSIONES_PERMITIDAS | EXTENSIONES_PDF:
        return [{"archivo": nombre, "ok": False,
                 "error": f"Tipo de archivo no soportado: '{ext}'"}]

    try:
        datos = archivo.read()
    except Exception as e:
        return [{"archivo": nombre, "ok": False, "error": f"No se pudo leer el archivo: {e}"}]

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


@app.post("/procesar")
def procesar():
    archivos = request.files.getlist("imagenes[]")
    if not archivos:
        archivo_unico = request.files.get("imagen")
        if archivo_unico:
            archivos = [archivo_unico]

    if not archivos:
        return jsonify({
            "ok": False,
            "error": "Falta el campo 'imagenes[]' (o 'imagen') en el formulario"
        }), 400

    # Procesar cada archivo en paralelo (imagen o PDF)
    with concurrent.futures.ThreadPoolExecutor(max_workers=MAX_WORKERS) as ex:
        futuros = [(a, ex.submit(_procesar_archivo, a)) for a in archivos]

    resultados = []
    for archivo, fut in futuros:
        try:
            resultados.extend(fut.result())
        except Exception as e:
            resultados.append({
                "archivo": archivo.filename or "sin_nombre",
                "ok": False,
                "error": f"Error inesperado: {e}"
            })

    # Resumen de éxito / fallo
    total_ok = sum(1 for r in resultados if r.get("ok"))
    total_err = len(resultados) - total_ok
    hay_exito = total_ok > 0

    return jsonify({
        "ok": hay_exito,
        "total_imagenes": len(resultados),
        "total_ok": total_ok,
        "total_error": total_err,
        "resultados": resultados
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
