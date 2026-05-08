# Referencia de la API

Base URL: `http://localhost:5000`

---

## POST `/procesar`

Procesa uno o más archivos (imágenes o PDFs) de forma **síncrona** y devuelve los resultados inmediatamente.

### Request

| Campo | Tipo | Requerido | Descripción |
|---|---|---|---|
| `imagenes[]` | file | Sí* | Uno o más archivos a procesar |
| `imagen` | file | Sí* | Archivo único alternativo |

*Al menos uno de los dos campos es obligatorio.

**Formatos soportados:** `.jpg`, `.jpeg`, `.png`, `.bmp`, `.tiff`, `.tif`, `.webp`, `.pdf`  
**Tamaño máximo:** 20 MB por archivo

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
      "total_preguntas": 30,
      "marcadas": 29,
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
| `codigo` | string | Código del alumno detectado |
| `total_preguntas` | int | Total de preguntas en el formulario |
| `marcadas` | int | Preguntas con respuesta marcada |
| `en_blanco` | int | Preguntas sin respuesta |
| `respuestas` | object | Mapa `"N" → "opción"` o `null` si en blanco |
| `error` | string | Mensaje de error (solo si `ok: false`) |

---

## POST `/procesar_async`

Encola el procesamiento en segundo plano y devuelve un `job_id` para consultar el progreso después.

### Request

Idéntico a `POST /procesar`.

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

## GET `/resultado/{job_id}`

Consulta el estado y progreso de un trabajo asíncrono.

### Parámetros de ruta

| Parámetro | Descripción |
|---|---|
| `job_id` | ID devuelto por `POST /procesar_async` |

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

## DELETE `/resultado/{job_id}`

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

Cuando consultes `GET /resultado/{job_id}` después de cancelar:

```json
{
  "ok": false,
  "job_id": "a3f9c1b2...",
  "estado": "cancelado",
  "error": "El job fue cancelado por el cliente"
}
```

---

## GET `/ping`

Verifica que el servidor esté activo.

### Response `200 OK`

```json
{ "ok": true, "mensaje": "OMR API activa" }
```

---

## Errores de imagen

Cuando una imagen no puede procesarse, su entrada en `resultados` tendrá `ok: false` con un mensaje descriptivo:

| Error | Causa |
|---|---|
| `"No se detecto un formulario valido"` | La imagen no contiene una hoja OMR reconocible |
| `"ALINEACION ERRONEA — suba la imagen correctamente (rotada N°)"` | El formulario está girado; súbelo en la orientación correcta |
| `"No se pudo decodificar la imagen"` | El archivo está corrupto o no es una imagen válida |
| `"Archivo demasiado grande (max 20 MB)"` | El archivo supera el límite de 20 MB |
| `"El PDF no contiene páginas"` | El PDF está vacío o dañado |

---

## Códigos de estado HTTP

| Código | Significado |
|---|---|
| `200` | Procesamiento completado o estado del job devuelto |
| `202` | Job asíncrono encolado correctamente |
| `400` | Petición inválida (falta archivo, tipo no soportado, etc.) |
| `404` | Job no encontrado |
| `409` | Operación no aplicable al estado actual del job |
| `500` | Error interno del servidor (ver logs para detalles) |
