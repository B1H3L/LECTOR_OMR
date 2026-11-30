# Lector OMR

API REST para la lectura automática de hojas de respuestas OMR (Optical Mark Recognition). A partir de una imagen o un PDF escaneado, devuelve las respuestas marcadas y el código del estudiante en formato JSON.

## Características

- Lectura de 120 preguntas con 5 alternativas y un código de 8 dígitos.
- Entrada en imagen (JPG, PNG, BMP, TIFF, WEBP) o PDF de varias páginas.
- Procesamiento síncrono o asíncrono, con progreso y cancelación.
- Calibración manual de la posición de lectura, global o por bloque.
- Interfaz de línea de comandos para uso sin servidor.

## Requisitos

- Python 3.9 o superior
- Dependencias de [requirements.txt](requirements.txt): OpenCV, NumPy, Flask, PyMuPDF

## Instalación

```bash
git clone https://github.com/B1H3L/LECTOR_OMR.git
cd LECTOR_OMR
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

## Uso

Inicie el servidor:

```bash
python app/api.py --host 127.0.0.1 --port 5000
```

Envíe un examen:

```bash
curl -X POST http://localhost:5000/procesar -F "imagenes[]=@examen.jpg"
```

Respuesta (abreviada):

```json
{
  "ok": true,
  "total_imagenes": 1,
  "total_ok": 1,
  "total_error": 0,
  "resultados": [
    {
      "archivo": "examen.jpg",
      "ok": true,
      "codigo": "20241234",
      "total_preguntas": 120,
      "marcadas": 118,
      "en_blanco": 2,
      "respuestas": { "1": "3", "2": "1", "3": null }
    }
  ]
}
```

Las alternativas `"1"` a `"5"` corresponden a las burbujas A a E de la hoja.

## Documentación

Sitio web: <https://b1h3l.github.io/LECTOR_OMR/>

| Página | Contenido |
|---|---|
| [Instalación](https://b1h3l.github.io/LECTOR_OMR/instalacion/) | Entorno, producción, logs y actualización |
| [Uso](https://b1h3l.github.io/LECTOR_OMR/uso/) | API y línea de comandos |
| [Referencia API](https://b1h3l.github.io/LECTOR_OMR/api/) | Endpoints, calibración y respuestas |
| [Arquitectura](https://b1h3l.github.io/LECTOR_OMR/arquitectura/) | Módulos, flujo de lectura y ajuste del motor |

## Estructura del proyecto

```text
app/
  api.py          Servidor Flask y gestión de trabajos
  main.py         Motor de lectura OMR
  pdf_utils.py    Conversión de PDF a imágenes
  pdf_lector.py   Lector de PDF por línea de comandos
img/
  base.png        Plantilla de la hoja en blanco
docs/             Documentación
```

## Seguridad

La API **no incluye autenticación** ni límite de peticiones, y por defecto escucha en todas las interfaces (`0.0.0.0`). No la exponga directamente a Internet: publíquela detrás de un proxy inverso que aplique autenticación, HTTPS y un tamaño máximo de petición. No use `--debug` en un entorno accesible por red.

## Licencia

Copyright © 2026 Billy Penaran.

Este proyecto se distribuye bajo la [GNU Affero General Public License v3.0](LICENSE), sin garantía de ningún tipo. Si modifica el código y lo distribuye u ofrece como servicio en red, debe poner el código fuente de su versión a disposición de los usuarios bajo la misma licencia.

La licencia no concede derechos sobre los nombres, logotipos o marcas de terceros que aparecen en `img/base.png`.
