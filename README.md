# Lector OMR

API REST para la lectura automática de hojas de respuestas OMR (Optical Mark Recognition). A partir de una imagen o un PDF escaneado, devuelve las respuestas marcadas y el código del estudiante en formato JSON. Incluye una pantalla web para leer hojas de otros diseños a partir de una hoja en blanco.

![Zonas marcadas sobre una hoja base en la pantalla web](docs/assets/ui-zonas.png)

## Características

- Lectura de la hoja incluida: 120 preguntas con 5 alternativas y un código de 8 dígitos.
- Entrada en imagen (JPG, PNG, BMP, TIFF, WEBP) o PDF de varias páginas.
- Procesamiento síncrono o asíncrono, con progreso y cancelación.
- Pantalla web `/ui`: marcar zonas, guardar plantillas, revisar marcas dudosas y descargar CSV.
- Lectura desde la API con las plantillas guardadas.
- Calibración manual de la posición de lectura de la hoja incluida, global o por bloque.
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

## Pantalla web

Con el servidor iniciado, abra <http://localhost:5000/ui/> en el mismo equipo:

1. Cargue la hoja en blanco como hoja base.
2. Dibuje una zona sobre cada grupo de burbujas e indique si contiene respuestas o un código.
3. Guarde la plantilla para reutilizarla (opcional).
4. Suba las hojas llenas.
5. Revise las hojas señaladas y descargue el CSV.

![Resultados de la lectura en la pantalla web](docs/assets/ui-resultados.png)

## Plantillas desde la API

Las plantillas guardadas en la pantalla web también se pueden usar desde la API:

```bash
curl http://localhost:5000/plantillas
curl -X POST http://localhost:5000/procesar -F "plantilla_id=mi-plantilla" -F "imagenes[]=@examen.jpg"
```

El campo `plantilla_id` es opcional. Sin él, la API lee la hoja incluida.

## Documentación

Sitio web: <https://lector-omr.netlify.app/>

| Página | Contenido |
|---|---|
| [Instalación](https://lector-omr.netlify.app/instalacion/) | Entorno, producción, logs y actualización |
| [Uso](https://lector-omr.netlify.app/uso/) | API, pantalla web y línea de comandos |
| [Referencia API](https://lector-omr.netlify.app/api/) | Endpoints, calibración y respuestas |
| [Arquitectura](https://lector-omr.netlify.app/arquitectura/) | Módulos, flujo de lectura y ajuste del motor |

## Estructura del proyecto

```text
app/
  api.py          Servidor Flask y gestión de trabajos
  main.py         Motor de lectura OMR
  pdf_utils.py    Conversión de PDF a imágenes
  pdf_lector.py   Lector de PDF por línea de comandos
  plantillas/     Detección de zonas, lectura con hoja base y rutas de /ui
  ui/             Pantalla web (HTML, CSS y JavaScript)
img/
  base.png        Plantilla de la hoja en blanco
  plantillas/     Plantillas guardadas (se crea al usarlas; no se versiona)
docs/             Documentación
```

## Seguridad

La API **no incluye autenticación** ni límite de peticiones, y por defecto escucha en todas las interfaces (`0.0.0.0`). No la exponga directamente a Internet: publíquela detrás de un proxy inverso que aplique autenticación, HTTPS y un tamaño máximo de petición. No use `--debug` en un entorno accesible por red.

La pantalla `/ui` está pensada solo para el propio equipo. Un proxy inverso instalado en la misma máquina puede hacer que peticiones externas parezcan locales, así que bloquee la ruta `/ui` en el proxy. `GET /plantillas` y el campo `plantilla_id` sí están disponibles para cualquier cliente de la API.

## Licencia

Copyright © 2026 Billy Penaran.

Este proyecto se distribuye bajo la [GNU Affero General Public License v3.0](LICENSE), sin garantía de ningún tipo. Si modifica el código y lo distribuye u ofrece como servicio en red, debe poner el código fuente de su versión a disposición de los usuarios bajo la misma licencia.

La licencia no concede derechos sobre los nombres, logotipos o marcas de terceros que aparecen en `img/base.png`.
