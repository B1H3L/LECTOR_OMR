import numpy as np
import cv2

# Debe coincidir con ANCHO_OBJ de main.py para evitar doble redimensionado
# (que es lo que estaba causando inconsistencias entre páginas).
ANCHO_OBJ = 1584


def pdf_a_imagenes(datos: bytes, escala=None) -> list:
    try:
        import fitz  # PyMuPDF
    except ImportError:
        raise RuntimeError(
            "PyMuPDF no está instalado. Ejecuta: pip install pymupdf"
        )

    imagenes = []
    with fitz.open(stream=datos, filetype="pdf") as doc:
        for pagina in doc:
            if escala is None:
                ancho_pts = pagina.rect.width or 612.0
                # Renderizar a 3x el tamaño objetivo y luego reducir con
                # LANCZOS. Imita la salida de conversores online (pdf24)
                # que producen imágenes con antialiasing natural similar
                # al de un escaneo.
                esc = (ANCHO_OBJ * 3) / ancho_pts
            else:
                esc = escala

            matriz = fitz.Matrix(esc, esc)
            pix = pagina.get_pixmap(matrix=matriz, alpha=False)
            arr = np.frombuffer(pix.samples, dtype=np.uint8).reshape(
                pix.height, pix.width, pix.n
            )

            if pix.n == 1:
                bgr = cv2.cvtColor(arr, cv2.COLOR_GRAY2BGR)
            elif pix.n == 4:
                bgr = cv2.cvtColor(arr, cv2.COLOR_RGBA2BGR)
            else:
                # n == 3 -> RGB, convertir a BGR
                bgr = arr[:, :, ::-1].copy()

            if escala is None:
                PAD = 30
                ancho_interno = ANCHO_OBJ - 2 * PAD
                h, w = bgr.shape[:2]
                alto_interno = round(h * ancho_interno / w)
                bgr = cv2.resize(
                    bgr, (ancho_interno, alto_interno),
                    interpolation=cv2.INTER_AREA,
                )
                bgr = cv2.copyMakeBorder(
                    bgr, PAD, PAD, PAD, PAD,
                    cv2.BORDER_CONSTANT, value=(255, 255, 255),
                )

            imagenes.append(bgr)

    return imagenes


def pdf_archivo_a_imagenes(ruta, escala=None) -> list:
    """Variante que recibe la ruta de un PDF en disco."""
    with open(ruta, "rb") as f:
        return pdf_a_imagenes(f.read(), escala=escala)


