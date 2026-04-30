import sys
import json
import argparse
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cv2
import main as omr
import pdf_utils

BASE_DIR = Path(__file__).resolve().parent.parent
PDF_DIR  = BASE_DIR / "pdf"
DEBUG_DIR = PDF_DIR / "_debug"


def procesar_pdf(pdf_path: Path, plantilla_gray, debug: bool = False) -> list:
    """Procesa un PDF y devuelve una lista de resultados (uno por página)."""
    try:
        imagenes = pdf_utils.pdf_archivo_a_imagenes(pdf_path)
    except Exception as e:
        return [{"archivo": pdf_path.name, "error": str(e)}]

    if debug:
        DEBUG_DIR.mkdir(parents=True, exist_ok=True)

    resultados = []
    for i, img in enumerate(imagenes, start=1):
        if debug:
            salida = DEBUG_DIR / f"{pdf_path.stem}_pag{i}.png"
            cv2.imwrite(str(salida), img)

        respuestas, codigo = omr.process(img, plantilla_gray)
        marcadas = sum(1 for v in respuestas.values() if v is not None)
        nulas    = sum(1 for v in respuestas.values() if v is None)
        resultados.append({
            "archivo": f"{pdf_path.name} (página {i})",
            "codigo": codigo,
            "total_preguntas": len(respuestas),
            "respuestas": respuestas,
            "resumen": {"marcadas": marcadas, "en_blanco": nulas}
        })
    return resultados


def main():
    parser = argparse.ArgumentParser(description="Lector OMR para PDFs")
    parser.add_argument("pdf", nargs="?", help="Ruta a un PDF (opcional, por defecto procesa toda la carpeta pdf/)")
    parser.add_argument("--debug", action="store_true",
                        help="Guarda cada página renderizada en pdf/_debug/ para inspección")
    args = parser.parse_args()

    if args.pdf:
        pdf_paths = [Path(args.pdf)]
    else:
        if not PDF_DIR.is_dir():
            print(f"[ERROR] No existe la carpeta {PDF_DIR}")
            sys.exit(1)
        pdf_paths = sorted(p for p in PDF_DIR.iterdir() if p.suffix.lower() == ".pdf")

    if not pdf_paths:
        print(json.dumps([], indent=2, ensure_ascii=False))
        return

    plantilla_gray = omr.cargar_plantilla()

    resultados = []
    for pdf_path in pdf_paths:
        resultados.extend(procesar_pdf(pdf_path, plantilla_gray, debug=args.debug))

    print(json.dumps(resultados, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
