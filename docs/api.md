# Referencia de la API

Base URL: `http://localhost:5000`

| Método | Ruta | Descripción |
|---|---|---|
| <span class="http http--get">GET</span> | [`/ping`](#get-ping) | Estado del servidor |
| <span class="http http--get">GET</span> | [`/plantilla`](#get-plantilla) | Imagen de la plantilla |
| <span class="http http--get">GET</span> | [`/plantillas`](#get-plantillas) | Plantillas guardadas |
| <span class="http http--post">POST</span> | [`/procesar`](#post-procesar) | Lectura síncrona |
| <span class="http http--post">POST</span> | [`/procesar_async`](#post-procesar_async) | Lectura asíncrona |
| <span class="http http--get">GET</span> | [`/resultado/{job_id}`](#get-resultadojob_id) | Estado y resultado de un trabajo |
| <span class="http http--delete">DELETE</span> | [`/resultado/{job_id}`](#delete-resultadojob_id) | Cancelar un trabajo |
| <span class="http http--post">POST</span> | [`/calibrar/preview`](#post-calibrarpreview) | Vista previa con la grilla detectada |
| <span class="http http--post">POST</span> | [`/calibrar/debug`](#post-calibrardebug) | Imagen anotada con los puntos de lectura |
| <span class="http http--post">POST</span> | [`/diagnostico`](#post-diagnostico) | Puntuación de cada burbuja |
| <span class="http http--post">POST</span> | [`/pdf/imagenes/async`](#post-pdfimagenesasync) | Convertir un PDF a imágenes |

Las rutas bajo `/ui` son internas de la [pantalla web](uso.md#pantalla-web) y no forman parte de esta referencia.

---

## <span class="http http--get">GET</span> `/ping` { #get-ping data-toc-label="/ping" }

Verifica que el servidor esté activo.

### Response `200 OK`

```json
{ "ok": true, "mensaje": "OMR API activa" }
```

---

## <span class="http http--get">GET</span> `/plantilla` { #get-plantilla data-toc-label="/plantilla" }

Devuelve la imagen `base.png` (redimensionada a 1584 px) codificada en base64. Usar en el front-end para mostrar la plantilla de referencia durante la calibración.

### Response `200 OK`

```json
{
  "ok": true,
  "imagen": "<base64 PNG>",
  "mime": "image/png",
  "ancho": 1584,
  "alto": 1120
}
```

### Response `404 / 500`

```json
{ "ok": false, "error": "Plantilla no encontrada" }
```

---

## <span class="http http--get">GET</span> `/plantillas` { #get-plantillas data-toc-label="/plantillas" }

Lista las plantillas guardadas desde la [pantalla web](uso.md#pantalla-web). El valor `id` es el que se envía en el campo `plantilla_id`.

### Response `200 OK`

```json
{
  "ok": true,
  "plantillas": [
    { "id": "admision-demo-120", "nombre": "Admisión demo 120" }
  ]
}
```

Si no hay plantillas guardadas, `plantillas` es una lista vacía.

---

## <span class="http http--post">POST</span> `/calibrar/preview` { #post-calibrarpreview data-toc-label="/calibrar/preview" }

Convierte la primera página de un PDF (o una imagen) a PNG en base64 para previsualización en el editor de calibración. Además, intenta auto-detectar la grilla de burbujas y devuelve las coordenadas de los puntos de respuestas y del grid de código.

### Request

| Campo | Tipo | Requerido | Descripción |
|---|---|---|---|
| `archivo` | file | Sí* | PDF o imagen a previsualizar |
| `imagen` | file | Sí* | Alias alternativo del campo `archivo` |

*Uno de los dos es obligatorio.

**Formatos soportados:** `.jpg`, `.jpeg`, `.png`, `.bmp`, `.tiff`, `.tif`, `.webp`, `.pdf`  
**Tamaño máximo:** 20 MB imágenes, 150 MB PDF

### Response `200 OK`

```json
{
  "ok": true,
  "imagen": "<base64 PNG>",
  "mime": "image/png",
  "ancho": 1584,
  "alto": 1120,
  "deteccion": "auto",
  "grilla": {
    "respuestas": [[cx, cy], "..."],
    "bloques": [[[cx, cy], "..."], "..."],
    "codigo": [[cx, cy], "..."],
    "radio": 6
  },
  "conversion_id": "a3f9c1b2..."
}
```

| Campo | Descripción |
|---|---|
| `deteccion` | `"auto"` si se detectó la grilla realmente en la imagen; `"plantilla"` si se usaron las posiciones de referencia como fallback |
| `grilla.respuestas` | Lista de pares `[x, y]` de cada burbuja de respuesta |
| `grilla.bloques` | Lista de bloques (secciones), cada uno con sus puntos `[x, y]` |
| `grilla.codigo` | Lista de pares `[x, y]` del grid de código del alumno |
| `grilla.radio` | Radio promedio de burbuja en píxeles |
| `conversion_id` | ID de la conversión pre-cargada en background (solo si el archivo es PDF). Úsalo en `/procesar` o `/procesar_async` para evitar convertir el PDF dos veces |

!!! info "Conversión en background"
    Si el archivo es PDF, este endpoint inicia automáticamente la conversión de todas las páginas en segundo plano. El `conversion_id` resultante puede pasarse a `/procesar` o `/procesar_async` para procesar sin volver a convertir el PDF.

---

## <span class="http http--post">POST</span> `/calibrar/debug` { #post-calibrardebug data-toc-label="/calibrar/debug" }

Devuelve la imagen anotada con los círculos exactos donde el sistema leerá cada burbuja (verde = respuestas, azul = código). Útil para verificar visualmente que la calibración es correcta antes de procesar un lote.

### Request

| Campo | Tipo | Requerido | Descripción |
|---|---|---|---|
| `archivo` | file | Sí* | PDF o imagen a depurar |
| `imagen` | file | Sí* | Alias alternativo |
| `calibracion` | string (JSON) | No | Ajuste de posición (ver sección [Calibración](#calibracion)) |

### Response `200 OK`

```json
{
  "ok": true,
  "imagen": "<base64 PNG>",
  "mime": "image/png",
  "ancho": 1584,
  "alto": 1120
}
```

---

## <span class="http http--post">POST</span> `/diagnostico` { #post-diagnostico data-toc-label="/diagnostico" }

Procesa una imagen y devuelve los **scores crudos** de cada burbuja: la fracción de píxeles marcados, la opción ganadora, el margen respecto a la segunda opción y si se considera detectada. Útil para depurar por qué una respuesta no se detecta.

### Request

| Campo | Tipo | Requerido | Descripción |
|---|---|---|---|
| `archivo` | file | Sí* | Imagen o PDF (solo se procesa la página 1) |
| `imagen` | file | Sí* | Alias alternativo |
| `calibracion` | string (JSON) | No | Ajuste de posición (ver sección [Calibración](#calibracion)) |

### Response `200 OK`

```json
{
  "ok": true,
  "total": 120,
  "marcadas": 115,
  "nulas": 5,
  "thr": {
    "DIFF_THR": 0.22,
    "DIFF_DELTA": 0.10
  },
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

| Campo por pregunta | Descripción |
|---|---|
| `q` | Número de pregunta |
| `bloque` | Índice del bloque (sección) donde está la pregunta |
| `scores` | Fracción de píxeles marcados para cada opción (1–5) |
| `top` | Score de la opción más marcada |
| `top_opcion` | Opción con mayor score |
| `segundo` | Score de la segunda opción más marcada |
| `delta` | Diferencia entre `top` y `segundo` |
| `detectado` | `true` si `top >= DIFF_THR` y `delta >= DIFF_DELTA` |
| `respuesta` | Opción detectada o `null` si no se detectó |

!!! note "Diferencia con `/procesar`"
    Este endpoint calcula las marcas con un método simplificado, sin ajuste de brillo
    ni desplazamientos. Sus resultados pueden diferir.

---

## <span class="http http--post">POST</span> `/procesar` { #post-procesar data-toc-label="/procesar" }

Procesa uno o más archivos (imágenes o PDFs) de forma **síncrona** y devuelve los resultados inmediatamente.

### Request

| Campo | Tipo | Requerido | Descripción |
|---|---|---|---|
| `imagenes[]` | file | Sí* | Uno o más archivos a procesar |
| `imagen` | file | Sí* | Archivo único alternativo |
| `calibracion` | string (JSON) | No | Ajuste de posición (ver sección [Calibración](#calibracion)) |
| `conversion_id` | string | No | ID de una conversión pre-cargada via `/calibrar/preview`. Si se pasa, no se requiere el campo `imagenes[]` |
| `plantilla_id` | string | No | ID de una [plantilla guardada](#get-plantillas). No admite `calibracion` (ver [Lectura con plantilla](#lectura-con-plantilla)) |

*Al menos `imagenes[]`/`imagen` o `conversion_id` es obligatorio.

**Formatos soportados:** `.jpg`, `.jpeg`, `.png`, `.bmp`, `.tiff`, `.tif`, `.webp`, `.pdf`  
**Tamaño máximo:** 20 MB por imagen, 150 MB por PDF

### Response `200 OK`

```json
{
  "ok": true,
  "total_imagenes": 2,
  "total_ok": 2,
  "total_error": 0,
  "resultados": [
    {
      "archivo": "examen1.jpg",
      "ok": true,
      "codigo": "20241001",
      "total_preguntas": 120,
      "marcadas": 119,
      "en_blanco": 1,
      "respuestas": {
        "1": "3",
        "2": "1",
        "3": null,
        "...": "..."
      }
    }
  ]
}
```

### Response `400 Bad Request`

```json
{
  "ok": false,
  "error": "Falta el campo 'imagenes[]' (o 'imagen') en el formulario"
}
```

### Resultado por archivo

| Campo | Tipo | Descripción |
|---|---|---|
| `archivo` | string | Nombre del archivo procesado |
| `pagina` | int | Número de página (solo en PDFs) |
| `ok` | bool | `true` si el procesamiento fue exitoso |
| `codigo` | string | Código del alumno detectado (8 dígitos, `?` si alguno no se leyó) |
| `total_preguntas` | int | Total de preguntas en el formulario |
| `marcadas` | int | Preguntas con respuesta marcada |
| `en_blanco` | int | Preguntas sin respuesta |
| `respuestas` | object | Mapa `"N" → "opción"` o `null` si en blanco |
| `error` | string | Mensaje de error (solo si `ok: false`) |

### Lectura con plantilla

Con `plantilla_id`, la hoja se compara con la hoja base de esa plantilla. Cada entrada de `resultados` tiene este formato:

```json
{
  "archivo": "examen.png",
  "plantilla_id": "admision-demo-120",
  "ok": true,
  "estado_lectura": "revisar",
  "motivo": null,
  "confianza": 0.61,
  "codigo": "20260002",
  "total_preguntas": 120,
  "marcadas": 116,
  "en_blanco": 4,
  "respuestas": { "1": "D", "12": null, "57": null, "...": "..." },
  "detalle": { "12": "multiple", "48": "multiple", "57": "en_blanco", "66": "en_blanco" }
}
```

| Campo | Tipo | Descripción |
|---|---|---|
| `plantilla_id` | string | Plantilla usada |
| `estado_lectura` | string | `"ok"`, `"revisar"` o `"rechazada"` |
| `motivo` | string o `null` | Aviso cuando una parte de la hoja no coincide bien con la base |
| `confianza` | número | Coincidencia entre el escaneo y la hoja base |
| `codigo` | string o `null` | Dígitos leídos, con `?` en los no leídos. `null` si la plantilla no tiene zona de código. Con varias zonas, los códigos se separan con un espacio |
| `respuestas` | object | Mapa `"N" → opción`, con las opciones definidas en la plantilla |
| `en_blanco` | int | Preguntas sin respuesta asignada: en blanco, múltiples y dudosas |
| `detalle` | object | Preguntas sin respuesta asignada: `"en_blanco"`, `"multiple"` o `"dudosa"` |

Una hoja rechazada devuelve `ok: false`:

```json
{
  "archivo": "otra.png",
  "plantilla_id": "admision-demo-120",
  "ok": false,
  "estado_lectura": "rechazada",
  "error": "Faltan burbujas en la imagen: está cortada o no es del mismo formato que la hoja base."
}
```

La petición completa se rechaza en estos casos:

| Código | `error` |
|---|---|
| `400` | `"La calibración no se aplica a las plantillas"` |
| `400` | `"No se pudo preparar la plantilla: ..."` |
| `404` | `"Plantilla no encontrada"` |

---

## <span class="http http--post">POST</span> `/procesar_async` { #post-procesar_async data-toc-label="/procesar_async" }

Encola el procesamiento en segundo plano y devuelve un `job_id` para consultar el progreso después.

### Request

Idéntico a `POST /procesar` (acepta `imagenes[]`, `imagen`, `calibracion`, `conversion_id` y `plantilla_id`).

### Response `202 Accepted`

```json
{
  "ok": true,
  "job_id": "a3f9c1b2d4e8f1a0b3c21234567890ab",
  "estado": "procesando",
  "total_archivos": 3
}
```

---

## <span class="http http--get">GET</span> `/resultado/{job_id}` { #get-resultadojob_id data-toc-label="/resultado/:job_id" }

Consulta el estado y progreso de un trabajo asíncrono.

### Parámetros de ruta

| Parámetro | Descripción |
|---|---|
| `job_id` | ID devuelto por `POST /procesar_async` o `POST /pdf/imagenes/async` |

### Responses

=== "Procesando"

    ```json
    {
      "ok": true,
      "job_id": "a3f9c1b2...",
      "estado": "procesando",
      "total_archivos": 3,
      "fase": "lectura",
      "pagina_actual": 4,
      "total_paginas": 10
    }
    ```

    | Campo | Descripción |
    |---|---|
    | `fase` | `"conversion"` (renderizando PDF) o `"lectura"` (pasando por OMR) |
    | `pagina_actual` | Páginas completadas hasta ahora |
    | `total_paginas` | Total de páginas del archivo en proceso (`null` durante la conversión) |

=== "Listo"

    ```json
    {
      "ok": true,
      "job_id": "a3f9c1b2...",
      "estado": "listo",
      "total_imagenes": 10,
      "total_ok": 9,
      "total_error": 1,
      "resultados": [ "..." ]
    }
    ```

=== "Error"

    ```json
    {
      "ok": false,
      "job_id": "a3f9c1b2...",
      "estado": "error",
      "error": "Descripción del error"
    }
    ```

=== "Cancelado"

    ```json
    {
      "ok": false,
      "job_id": "a3f9c1b2...",
      "estado": "cancelado",
      "error": "El job fue cancelado por el cliente"
    }
    ```

=== "No encontrado (404)"

    ```json
    {
      "ok": false,
      "error": "job_id no encontrado"
    }
    ```

!!! info "Expiración de jobs"
    Los jobs finalizados se eliminan automáticamente **1 hora** después de completarse.

---

## <span class="http http--delete">DELETE</span> `/resultado/{job_id}` { #delete-resultadojob_id data-toc-label="/resultado/:job_id" }

Cancela un job asíncrono que está en curso.

### Parámetros de ruta

| Parámetro | Descripción |
|---|---|
| `job_id` | ID devuelto por `POST /procesar_async` |

### Response `200 OK` — Cancelación ejecutada

```json
{
  "ok": true,
  "job_id": "a3f9c1b2...",
  "mensaje": "Cancelación ejecutada. Todo el procesamiento pendiente ha sido abortado."
}
```

!!! note "Comportamiento de la cancelación"
    La cancelación es **inmediata para todo el trabajo pendiente**: todos los futuros que aún no habían empezado son descartados en el acto (`cancel_futures=True`). Las páginas o imágenes que ya estaban en mitad de procesamiento terminan su operación OMR actual (el motor no es interrumpible a mitad de cálculo), pero no se guarda ni devuelve ningún resultado parcial.

### Response `409 Conflict` — Job ya finalizado

```json
{
  "ok": false,
  "error": "El job ya finalizó con estado 'listo'"
}
```

### Response `404 Not Found`

```json
{ "ok": false, "error": "job_id no encontrado" }
```

---

## <span class="http http--post">POST</span> `/pdf/imagenes/async` { #post-pdfimagenesasync data-toc-label="/pdf/imagenes/async" }

Convierte un PDF completo a imágenes JPEG en base64 de forma asíncrona, para previsualizar todas las páginas en el front-end. **No ejecuta OMR.** Las páginas se renderizan a ~900 px de ancho (suficiente para previsualización, no para OMR).

### Request

| Campo | Tipo | Requerido | Descripción |
|---|---|---|---|
| `archivo` | file | Sí | Archivo PDF a convertir |

**Tamaño máximo:** 150 MB

### Response `202 Accepted`

```json
{
  "ok": true,
  "job_id": "a3f9c1b2...",
  "estado": "procesando"
}
```

Usa `GET /resultado/{job_id}` para consultar el progreso. Cuando el job termine:

```json
{
  "ok": true,
  "job_id": "a3f9c1b2...",
  "estado": "listo",
  "total_paginas": 5,
  "paginas": [
    {
      "pagina": 1,
      "imagen": "<base64 JPEG>",
      "mime": "image/jpeg",
      "ancho": 900,
      "alto": 636
    }
  ]
}
```

---

## Calibración

Los endpoints `/procesar`, `/procesar_async`, `/calibrar/debug` y `/diagnostico` aceptan un campo opcional `calibracion` (JSON serializado como string) que permite ajustar la posición de lectura de burbujas cuando el auto-detector no coincide exactamente con la hoja real. La calibración no se combina con `plantilla_id`.

### Formato global (offset uniforme)

Parte de las posiciones de la plantilla, sin detección automática, y aplica el mismo desplazamiento en X e Y a todas las secciones:

```json
{
  "offset_x": 5,
  "offset_y": -3
}
```

### Formato por bloques (offset por sección)

Permite ajustar cada bloque de columnas de forma independiente. La auto-detección siempre se ejecuta como base; el offset del usuario es un ajuste fino sobre las posiciones auto-detectadas:

```json
{
  "bloques": [
    { "offset_x": 2,  "offset_y": 0  },
    { "offset_x": -1, "offset_y": 2  },
    { "offset_x": 0,  "offset_y": -1 },
    { "offset_x": 3,  "offset_y": 1  }
  ],
  "codigo": {
    "offset_x": 1,
    "offset_y": 0
  }
}
```

| Campo | Descripción |
|---|---|
| `bloques` | Array de 4 objetos (uno por sección/bloque de columnas). El índice corresponde al bloque izquierda → derecha |
| `bloques[i].offset_x` | Desplazamiento horizontal en píxeles para el bloque `i` |
| `bloques[i].offset_y` | Desplazamiento vertical en píxeles para el bloque `i` |
| `codigo` | Offset independiente para el grid de código del alumno. Si se omite, el formato por bloques no desplaza el código y el formato global le aplica el mismo desplazamiento |
| `codigo.offset_x` | Desplazamiento horizontal para el grid de código |
| `codigo.offset_y` | Desplazamiento vertical para el grid de código |

!!! tip "Flujo de calibración recomendado"
    1. Sube una imagen de muestra a `POST /calibrar/preview` → obtén los puntos auto-detectados.
    2. Muestra la imagen con los puntos al usuario en el front-end.
    3. El usuario arrastra los puntos para corregir desviaciones → esto genera el JSON de `calibracion`.
    4. Verifica con `POST /calibrar/debug` que los puntos quedan en las burbujas.
    5. Usa el JSON de `calibracion` en `/procesar` o `/procesar_async` para todo el lote.

---

## Errores de imagen

Cuando una imagen no puede procesarse, su entrada en `resultados` tendrá `ok: false` con un mensaje descriptivo:

| Error | Causa |
|---|---|
| `"No se detecto un formulario valido"` | La imagen no contiene una hoja OMR reconocible |
| `"ALINEACION ERRONEA — suba la imagen correctamente (rotada N°)"` | El formulario está girado; súbelo en orientación landscape |
| `"No se pudo decodificar la imagen"` | El archivo está corrupto o no es una imagen válida |
| `"Archivo demasiado grande (max 20 MB)"` / `"(max 150 MB)"` | La imagen supera 20 MB o el PDF supera 150 MB |
| `"El PDF no contiene páginas"` | El PDF está vacío o dañado |
| `"Tipo de archivo no soportado: '.ext'"` | Extensión no soportada |
| `"No se pudo alinear con la hoja base."` | Con plantilla: no se encontró correspondencia con la hoja base |
| `"Faltan burbujas en la imagen: ..."` | Con plantilla: la imagen está cortada o es de otro formato |
| `"La imagen no coincide con la hoja base."` | Con plantilla: la coincidencia es demasiado baja |

---

## Códigos de estado HTTP

| Código | Significado |
|---|---|
| `200` | Procesamiento completado o estado del job devuelto |
| `202` | Job asíncrono encolado correctamente |
| `400` | Petición inválida (falta archivo, tipo no soportado, conversión expirada, etc.) |
| `404` | Job o recurso no encontrado |
| `409` | Operación no aplicable al estado actual del job |
| `500` | Error interno del servidor (ver logs para detalles) |
