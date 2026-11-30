# Referencia de la API

[Volver al inicio](../README.md)

URL base: `http://localhost:5000`. Las peticiones con archivos usan `multipart/form-data`.

## Endpoints

| Método | Ruta | Descripción |
|---|---|---|
| `GET` | [`/ping`](#get-ping) | Estado del servidor |
| `GET` | [`/plantilla`](#get-plantilla) | Imagen de la plantilla |
| `POST` | [`/procesar`](#post-procesar) | Lectura síncrona |
| `POST` | [`/procesar_async`](#post-procesar_async) | Lectura asíncrona |
| `GET` | [`/resultado/{job_id}`](#get-resultadojob_id) | Estado y resultado de un trabajo |
| `DELETE` | [`/resultado/{job_id}`](#delete-resultadojob_id) | Cancelar un trabajo |
| `POST` | [`/calibrar/preview`](#post-calibrarpreview) | Vista previa con la grilla detectada |
| `POST` | [`/calibrar/debug`](#post-calibrardebug) | Imagen anotada con los puntos de lectura |
| `POST` | [`/diagnostico`](#post-diagnostico) | Puntuación de cada burbuja |
| `POST` | [`/pdf/imagenes/async`](#post-pdfimagenesasync) | Convertir un PDF a imágenes |

## Límites

| Concepto | Valor |
|---|---|
| Formatos | `.jpg`, `.jpeg`, `.png`, `.bmp`, `.tiff`, `.tif`, `.webp`, `.pdf` |
| Tamaño máximo por imagen | 20 MB |
| Tamaño máximo por PDF | 150 MB |
| Hilos de procesamiento | 5 |
| Retención de trabajos finalizados | 1 hora |
| Retención de conversiones precargadas | 10 minutos |

## GET `/ping`

```json
{ "ok": true, "mensaje": "OMR API activa" }
```

## GET `/plantilla`

Devuelve la plantilla redimensionada a 1584 px de ancho. Responde 404 si no existe y 500 si no se puede leer.

```json
{ "ok": true, "imagen": "<base64>", "mime": "image/png", "ancho": 1584, "alto": 1120 }
```

## POST `/procesar`

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `imagenes[]` | archivo | Sí, salvo con `conversion_id` | Uno o varios archivos |
| `imagen` | archivo | No | Alternativa para un solo archivo |
| `calibracion` | texto JSON | No | Ver [Calibración](uso.md#calibración). Un JSON no válido se ignora |
| `conversion_id` | texto | No | Conversión creada por `/calibrar/preview` |

Respuesta `200`:

```json
{
  "ok": true,
  "total_imagenes": 1,
  "total_ok": 1,
  "total_error": 0,
  "resultados": [
    {
      "archivo": "examen.pdf",
      "pagina": 1,
      "ok": true,
      "codigo": "20241001",
      "total_preguntas": 120,
      "marcadas": 119,
      "en_blanco": 1,
      "respuestas": { "1": "3", "2": "1", "3": null }
    }
  ]
}
```

`ok` es `true` si al menos un resultado se procesó correctamente. Responde `400` si no se envían archivos o la conversión indicada no está disponible.

### Campos de cada resultado

| Campo | Tipo | Descripción |
|---|---|---|
| `archivo` | string | Nombre del archivo |
| `pagina` | int | Número de página, solo en PDF |
| `ok` | bool | Resultado de la lectura |
| `codigo` | string o null | 8 dígitos; `?` en cada dígito no legible; `null` si no se detecta el bloque |
| `total_preguntas` | int | Preguntas leídas |
| `marcadas` | int | Preguntas con una alternativa detectada |
| `en_blanco` | int | Preguntas sin marca o con marca ambigua |
| `respuestas` | object | Número de pregunta a `"1"`–`"5"` (A–E) o `null` |
| `error` | string | Motivo del fallo, solo si `ok` es `false` |

### Errores por archivo

| Mensaje | Causa |
|---|---|
| `No se detecto un formulario valido` | No se reconoce la hoja |
| `ALINEACION ERRONEA — suba la imagen correctamente (rotada N°)` | La imagen está en vertical |
| `No se pudo decodificar la imagen` | Archivo dañado o no válido |
| `Archivo vacío` | Archivo sin contenido |
| `Archivo demasiado grande (max N MB)` | Supera el límite |
| `El PDF no contiene páginas` | PDF vacío |
| `Error al leer PDF: ...` | PDF dañado |
| `Tipo de archivo no soportado: '.ext'` | Extensión no admitida |

## POST `/procesar_async`

Acepta los mismos campos que `/procesar`. Respuesta `202`:

```json
{ "ok": true, "job_id": "<job_id>", "estado": "procesando", "total_archivos": 1 }
```

Responde `400` si no se envían archivos o la conversión no existe o expiró.

## GET `/resultado/{job_id}`

En curso:

```json
{
  "ok": true,
  "job_id": "<job_id>",
  "estado": "procesando",
  "total_archivos": 1,
  "fase": "lectura",
  "pagina_actual": 4,
  "total_paginas": 10
}
```

`fase` es `conversion` o `lectura`. Los campos de progreso pueden ser `null` al inicio.

| `estado` | Contenido |
|---|---|
| `procesando` | Progreso del trabajo |
| `listo` | Mismos campos que la respuesta de `/procesar` |
| `error` | `ok: false` y `error` |
| `cancelado` | `ok: false` y `error` |

Responde `404` si el trabajo no existe.

## DELETE `/resultado/{job_id}`

Descarta las tareas pendientes. Las páginas que ya están en lectura terminan, pero sus resultados no se devuelven.

```json
{
  "ok": true,
  "job_id": "<job_id>",
  "mensaje": "Cancelación ejecutada. Todo el procesamiento pendiente ha sido abortado."
}
```

Responde `404` si el trabajo no existe y `409` si ya finalizó.

## POST `/calibrar/preview`

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `archivo` o `imagen` | archivo | Sí | Imagen o PDF; se muestra la primera página |

```json
{
  "ok": true,
  "imagen": "<base64>",
  "mime": "image/png",
  "ancho": 1584,
  "alto": 1120,
  "deteccion": "auto",
  "grilla": {
    "respuestas": [[820, 320]],
    "bloques": [[[820, 320]]],
    "codigo": [[289, 341]],
    "radio": 6
  },
  "conversion_id": "<id>"
}
```

| Campo | Descripción |
|---|---|
| `deteccion` | `auto` si la grilla se detectó en la imagen; `plantilla` si se usan las posiciones de referencia |
| `grilla.respuestas` | Coordenadas `[x, y]` de las burbujas de respuesta |
| `grilla.bloques` | Las mismas coordenadas, agrupadas por bloque |
| `grilla.codigo` | Coordenadas del código; vacío si no se detecta |
| `grilla.radio` | Radio de lectura en píxeles |
| `conversion_id` | Solo para PDF; identifica la conversión de todas las páginas, que continúa en segundo plano |

## POST `/calibrar/debug`

| Campo | Tipo | Obligatorio | Descripción |
|---|---|---|---|
| `archivo` o `imagen` | archivo | Sí | Imagen o PDF; se usa la primera página |
| `calibracion` | texto JSON | No | Calibración a verificar |

Devuelve `imagen`, `mime`, `ancho` y `alto`. Las respuestas se marcan en verde y el código en azul.

## POST `/diagnostico`

Mismos campos que `/calibrar/debug`.

```json
{
  "ok": true,
  "total": 120,
  "marcadas": 115,
  "nulas": 5,
  "thr": { "DIFF_THR": 0.22, "DIFF_DELTA": 0.1 },
  "preguntas": [
    {
      "q": 1,
      "bloque": 0,
      "scores": [0.01, 0.03, 0.45, 0.02, 0.01],
      "top": 0.45,
      "top_opcion": "3",
      "segundo": 0.03,
      "delta": 0.42,
      "detectado": true,
      "respuesta": "3"
    }
  ]
}
```

Una respuesta se considera detectada si `top >= DIFF_THR` y `delta >= DIFF_DELTA`.

> [!NOTE]
> Este endpoint calcula las marcas con un método simplificado, sin ajuste de brillo ni desplazamientos. Sus resultados pueden diferir de los de `/procesar`.

## POST `/pdf/imagenes/async`

Convierte un PDF a imágenes JPEG de 900 px de ancho para previsualización. No ejecuta la lectura OMR.

| Campo | Tipo | Obligatorio |
|---|---|---|
| `archivo` | archivo PDF | Sí |

Responde `202` con un `job_id`. Al finalizar, `/resultado/{job_id}` devuelve:

```json
{
  "ok": true,
  "job_id": "<job_id>",
  "estado": "listo",
  "total_paginas": 1,
  "paginas": [
    { "pagina": 1, "imagen": "<base64>", "mime": "image/jpeg", "ancho": 900, "alto": 636 }
  ]
}
```

## Códigos de estado

| Código | Significado |
|---|---|
| `200` | Petición completada |
| `202` | Trabajo aceptado |
| `400` | Petición no válida |
| `404` | Recurso no encontrado |
| `409` | El trabajo ya finalizó |
| `500` | Error interno; consulte los logs |
