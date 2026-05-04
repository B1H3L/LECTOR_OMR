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
| `respuestas` | object | Mapa `"N" → "opción"` o `null` |
| `error` | string | Mensaje de error (solo si `ok: false`) |

---

## POST `/procesar/async`

Encola el procesamiento en segundo plano y devuelve un `job_id` para consultar después.

### Request

Idéntico a `POST /procesar`.

### Response `202 Accepted`

```json
{
  "job_id": "a3f9c1b2-4e8d-4f1a-b3c2-1234567890ab",
  "estado": "pendiente"
}
```

---

## GET `/procesar/async/{job_id}`

Consulta el estado de un trabajo asíncrono.

### Parámetros de ruta

| Parámetro | Descripción |
|---|---|
| `job_id` | ID devuelto por `POST /procesar/async` |

### Responses

=== "Pendiente / Procesando"

    ```json
    {
      "job_id": "a3f9c1b2-...",
      "estado": "procesando"
    }
    ```

=== "Listo"

    ```json
    {
      "job_id": "a3f9c1b2-...",
      "estado": "listo",
      "resultado": {
        "ok": true,
        "total_imagenes": 5,
        "total_ok": 5,
        "total_error": 0,
        "resultados": [ "..." ]
      }
    }
    ```

=== "Error"

    ```json
    {
      "job_id": "a3f9c1b2-...",
      "estado": "error",
      "error": "Descripción del error"
    }
    ```

=== "No encontrado (404)"

    ```json
    {
      "ok": false,
      "error": "Job no encontrado"
    }
    ```

!!! info "Expiración de jobs"
    Los jobs finalizados se eliminan automáticamente **1 hora** después de completarse.

---

## Códigos de estado HTTP

| Código | Significado |
|---|---|
| `200` | Procesamiento completado exitosamente |
| `202` | Job asíncrono encolado |
| `400` | Petición inválida (falta archivo, tipo no soportado, etc.) |
| `404` | Job no encontrado |
| `500` | Error interno del servidor |
