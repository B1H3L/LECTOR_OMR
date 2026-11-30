# Guía de uso

## Procesar una imagen

Envía una imagen (JPG, PNG, BMP, TIFF, WEBP) mediante un `POST` multipart al endpoint `/procesar`.

=== "curl"

    ```bash
    curl -X POST http://localhost:5000/procesar \
      -F "imagenes[]=@examen.jpg"
    ```

=== "Python (requests)"

    ```python
    import requests

    with open("examen.jpg", "rb") as f:
        r = requests.post(
            "http://localhost:5000/procesar",
            files={"imagenes[]": f}
        )
    print(r.json())
    ```

=== "JavaScript (fetch)"

    ```javascript
    const form = new FormData();
    form.append("imagenes[]", fileInput.files[0]);

    const res = await fetch("http://localhost:5000/procesar", {
      method: "POST",
      body: form,
    });
    const data = await res.json();
    console.log(data);
    ```

---

## Procesar un PDF

El sistema convierte automáticamente cada página del PDF a imagen y la procesa por separado.

```bash
curl -X POST http://localhost:5000/procesar \
  -F "imagenes[]=@examenes.pdf"
```

!!! info "Resultados por página"
    Cada página del PDF genera un resultado independiente, identificado por el campo `pagina`.

---

## Procesar múltiples archivos a la vez

Puedes enviar varios archivos en una sola petición mezclando imágenes y PDFs:

```bash
curl -X POST http://localhost:5000/procesar \
  -F "imagenes[]=@examen1.jpg" \
  -F "imagenes[]=@examen2.png" \
  -F "imagenes[]=@lote.pdf"
```

---

## Procesamiento asíncrono (jobs)

Para lotes grandes, usa el modo asíncrono para no bloquear al cliente.

### 1. Enviar el trabajo

```bash
curl -X POST http://localhost:5000/procesar_async \
  -F "imagenes[]=@lote_grande.pdf"
```

```json title="Respuesta 202"
{
  "ok": true,
  "job_id": "a3f9c1b2d4e8f1a0b3c21234567890ab",
  "estado": "procesando",
  "total_archivos": 1
}
```

### 2. Consultar el estado y progreso

```bash
curl http://localhost:5000/resultado/a3f9c1b2d4e8f1a0b3c21234567890ab
```

```json title="Mientras procesa"
{
  "ok": true,
  "job_id": "a3f9c1b2...",
  "estado": "procesando",
  "total_archivos": 1,
  "fase": "lectura",
  "pagina_actual": 4,
  "total_paginas": 10
}
```

El campo `fase` indica en qué etapa está:

| Valor | Significado |
|---|---|
| `"conversion"` | Convirtiendo el PDF a imágenes |
| `"lectura"` | Procesando páginas con OMR |

```json title="Cuando termina"
{
  "ok": true,
  "job_id": "a3f9c1b2...",
  "estado": "listo",
  "total_imagenes": 10,
  "total_ok": 10,
  "total_error": 0,
  "resultados": [ "..." ]
}
```

### 3. Cancelar el trabajo

Si el usuario quiere abortar el procesamiento antes de que termine:

```bash
curl -X DELETE http://localhost:5000/resultado/a3f9c1b2d4e8f1a0b3c21234567890ab
```

```json title="Respuesta 200"
{
  "ok": true,
  "job_id": "a3f9c1b2...",
  "mensaje": "Cancelación ejecutada. Todo el procesamiento pendiente ha sido abortado."
}
```

Tras cancelar, cualquier consulta a `GET /resultado/{job_id}` devuelve:

```json
{
  "ok": false,
  "job_id": "a3f9c1b2...",
  "estado": "cancelado",
  "error": "El job fue cancelado por el cliente"
}
```

!!! info "Cancelación inmediata"
    Los archivos que aún no habían empezado a procesarse se descartan en el acto. La imagen o página que ya estaba siendo analizada por el motor OMR termina su operación actual, pero el resultado se descarta y no se devuelve.

---

## Pantalla web

La pantalla web permite leer hojas de cualquier diseño usando una hoja en blanco como referencia. Con la API iniciada, abre <http://localhost:5000/ui/>.

!!! warning "Solo en el mismo equipo"
    La pantalla responde `403` a las peticiones de otros equipos, a las que usan otro nombre de host y a las reenviadas con `X-Forwarded-For` o `Forwarded`.

### 1. Cargar la hoja base

Sube la hoja **en blanco**, derecha y completa (imagen PNG, JPG, BMP, TIFF o WEBP de hasta 20 MB, o un PDF de hasta 150 MB, del que se usa la primera página). También puedes partir de una plantilla guardada o del ejemplo incluido.

### 2. Marcar las zonas

Arrastra el ratón sobre cada grupo de burbujas, incluyendo los círculos completos. En cada zona indica su contenido:

| Contenido | Configuración |
|---|---|
| Respuestas | Primera pregunta y entre 2 y 26 opciones separadas por comas |
| Código numérico | Una columna por dígito, del 0 (arriba) al 9 |

Compara los bloques, filas y columnas detectados con tu hoja. Se admiten hasta 30 zonas.

![Zonas marcadas sobre una hoja base](assets/ui-zonas.png)

### 3. Guardar la plantilla (opcional)

**Guardar plantilla** almacena la hoja base y sus zonas en `img/plantillas/<id>/`. El `id` se genera a partir del nombre, en minúsculas, sin tildes y con guiones: `Admisión demo 120` se guarda como `admision-demo-120`. Esta carpeta no se versiona en Git, así que respáldala si necesitas conservar las plantillas.

### 4. Subir los escaneos

Sube una o varias hojas llenas: imágenes de hasta 20 MB, o PDF de hasta 150 MB. De cada PDF se leen como máximo 60 páginas.

### 5. Revisar los resultados

| Estado | Significado |
|---|---|
| Correcta | Sin marcas múltiples ni dudosas, código completo y buena coincidencia con la base |
| Revisar | Hay marcas múltiples o dudosas, dígitos sin leer o una parte de la hoja no coincide bien |
| No leída | La imagen está cortada, es de otro formato o no se pudo alinear |

Pulsa **Ver hoja** para ver el escaneo alineado, o una respuesta para verla de cerca. **Descargar CSV** genera `resultados.csv`, con una fila por hoja y una columna por pregunta.

![Resultados de la lectura](assets/ui-resultados.png)

La ayuda de la pantalla (tecla `?`) lista los atajos de teclado.

---

## Leer con una plantilla desde la API

Consulta los identificadores disponibles:

```bash
curl http://localhost:5000/plantillas
```

Envía el examen con el campo `plantilla_id`. Funciona en `/procesar` y `/procesar_async`:

```bash
curl -X POST http://localhost:5000/procesar \
  -F "plantilla_id=admision-demo-120" \
  -F "imagenes[]=@examen.jpg"
```

Sin `plantilla_id`, la API lee la hoja incluida. El formato de la respuesta se describe en [Lectura con plantilla](api.md#lectura-con-plantilla).

---

## Lector de PDFs por línea de comandos

También puedes usar el lector directamente desde la terminal sin levantar la API:

```bash
# Procesar un PDF específico
python app/pdf_lector.py ruta/al/examen.pdf

# Procesar todos los PDFs en la carpeta pdf/
python app/pdf_lector.py

# Modo debug (guarda cada página renderizada en pdf/_debug/)
python app/pdf_lector.py examen.pdf --debug
```

---

## Interpretación de resultados

Campos de la lectura de la hoja incluida. Las plantillas agregan otros: ver [Lectura con plantilla](api.md#lectura-con-plantilla).

| Campo | Tipo | Descripción |
|---|---|---|
| `ok` | bool | `true` si se detectó un formulario válido |
| `codigo` | string | Código del alumno leído del encabezado |
| `total_preguntas` | int | Número total de preguntas detectadas |
| `marcadas` | int | Preguntas con una opción seleccionada |
| `en_blanco` | int | Preguntas sin marcar |
| `respuestas` | object | Mapa `pregunta → opción` (null si en blanco) |

!!! warning "Resultado ok: false"
    Ocurre cuando la imagen no contiene un formulario reconocible, está muy desenfocada, o el archivo está dañado. Revisa el campo `error` para más detalles.
