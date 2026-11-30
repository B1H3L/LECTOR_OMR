# Arquitectura

!!! warning "Lee esto antes de tocar el código"
    Este documento explica **qué hace cada parte del sistema, qué puedes cambiar con seguridad y qué no debes tocar** sin entender bien las consecuencias. El motor OMR es sensible a cambios pequeños: un umbral mal ajustado puede hacer que el sistema deje de detectar respuestas correctamente.

---

## Estructura del proyecto

```
lector-omr/
├── app/
│   ├── api.py          # Servidor Flask: endpoints REST y gestión de jobs
│   ├── main.py         # Motor OMR: detección de círculos y lectura de marcas
│   ├── pdf_utils.py    # Conversión de PDFs a imágenes con PyMuPDF
│   └── pdf_lector.py   # CLI: procesar PDFs directamente desde terminal
├── img/
│   └── base.png        # Plantilla OMR (hoja en blanco) — NO incluida en el repo
├── logs/               # Logs rotativos generados automáticamente
├── pdf/                # Carpeta de entrada para el CLI
├── docs/               # Esta documentación
└── mkdocs.yml          # Configuración de MkDocs
```

---

## `main.py` — Motor OMR

> **Este es el corazón del sistema.** Contiene toda la lógica de visión por computadora. Es el archivo más delicado: un cambio en un umbral puede afectar la precisión de lectura en todos los exámenes.

### Constantes de configuración

Están al inicio del archivo. Son los únicos valores que **puedes ajustar con seguridad** si cambia el diseño de la hoja:

| Constante | Valor actual | Cuándo cambiarla |
|---|---|---|
| `ANCHO_OBJ` | `1584 px` | Si cambia el tamaño de la hoja escaneada. **Cambiar también la plantilla `base.png`.** |
| `N_FILAS` | `30` | Si el formulario tiene más o menos preguntas. |
| `OPTIONS` | `"12345"` | Si las opciones de respuesta son distintas (ej. `"ABCDE"`). |
| `DIFF_THR` | `0.22` | Fracción mínima de píxeles oscuros para considerar una burbuja marcada. Súbelo si detecta falsos positivos; bájalo si no detecta marcas tenues. |
| `DIFF_DELTA` | `0.10` | Diferencia mínima entre la opción más marcada y la segunda. Evita empates. Súbelo si hay ambigüedades frecuentes. |
| `HEADER_FILL_THR` | `0.43` | Umbral para ignorar filas del encabezado (ya impresas en la hoja). No tocar salvo que la plantilla cambie radicalmente. |
| `AVG_R` | `6 px` | Radio de lectura de burbujas en la imagen normalizada. |

### Coordenadas del grid de código

```python
CODIGO_XS_PLANTILLA = [289, 313, 338, 362, 386, 411, 435, 459]  # 8 columnas (dígitos)
CODIGO_YS_PLANTILLA = [341, 367, 393, 418, 443, 469, 494, 519, 544, 571]  # 10 filas (0–9)
```

Estas coordenadas corresponden a `base.png` normalizada a 1584 px de ancho. **Si cambias la plantilla, recalibra estos valores.**

---

### Funciones internas (`_` prefijo)

Las funciones con prefijo `_` son **internas**. No las llames desde fuera de `main.py`. Si necesitas cambiar el comportamiento del motor, ajusta las constantes de arriba antes de modificar estas funciones.

---

#### `_redim(img)`
Redimensiona cualquier imagen para que tenga exactamente `ANCHO_OBJ` píxeles de ancho, manteniendo la proporción. Se aplica a todas las imágenes antes de cualquier procesamiento.

- **Por qué existe:** el motor está calibrado para un ancho fijo. Sin esto, los radios de las burbujas y las distancias entre columnas no coincidirían.
- **No tocar** salvo que cambies `ANCHO_OBJ`.

---

#### `_normalizar_scan(gray)`
Aplica **CLAHE** (Contrast Limited Adaptive Histogram Equalization) al canal de grises para normalizar el contraste local del scan.

- **Por qué existe:** los scans con compresión JPEG fuerte o iluminación irregular producen marcas tenues. CLAHE las intensifica para que la comparación con la plantilla genere diferencias más fuertes.
- El objeto `_clahe` se crea una sola vez al importar el módulo (clipLimit=2.5, tileGridSize=8×8).

---

#### `_agrupar_1d(valores, tolerancia)`
Agrupa una lista de coordenadas numéricas en clusters por proximidad. Se usa para encontrar las filas (coordenadas Y) y columnas (coordenadas X) de las burbujas detectadas.

- **Ejemplo:** si se detectan círculos en Y = `[101, 103, 99, 145, 147]`, los agrupa en dos filas: `[101]` y `[146]`.
- **Tolerancia** por defecto es `14 px`. Si la hoja está muy inclinada y los círculos de una misma fila tienen Y muy distintas, puede fallar. En ese caso, primero corrije la alineación.

---

#### `_bloque_principal(centros, max_gap=35)`
De todos los grupos detectados, extrae el bloque más largo de grupos consecutivos (sin saltos mayores a `max_gap` px). Sirve para aislar el área de respuestas y descartar ruido o elementos decorativos de la hoja.

- **Por qué es necesario:** a veces se detectan círculos fuera del área de preguntas (logos, sellos, etc.). Esta función descarta esos círculos tomando solo el bloque continuo más grande.
- Si el formulario tiene **columnas de preguntas separadas** por mucho espacio, puede que haga falta ajustar `max_gap`.

---

#### `_detectar_circulos(img)`
Usa la **Transformada de Hough** (`cv2.HoughCircles`) para encontrar todos los círculos en la imagen. Aplica un desenfoque gaussiano previo para reducir ruido.

- Detecta círculos con radio entre `4` y `14 px` (tamaño de burbuja esperado en la hoja normalizada).
- Si cambias `ANCHO_OBJ`, los radios mínimo y máximo también pueden necesitar ajuste.
- **No modificar** los parámetros de Hough (`dp`, `param1`, `param2`) sin pruebas extensas: son muy sensibles.

---

#### `_calibrar_grid(img_color, thresh)`
Es la función más compleja del motor. Detecta y valida la cuadrícula de respuestas completa:

1. Detecta todos los círculos de la imagen.
2. Agrupa las coordenadas X para encontrar las **5 columnas** de opciones.
3. Encuentra 4 grupos de 5 columnas con espaciado uniforme (los 4 bloques del formulario).
4. Descarta filas con demasiados píxeles oscuros (que corresponden al encabezado impreso, no a respuestas).
5. Calcula el espaciado vertical promedio entre filas y proyecta las `N_FILAS` posiciones esperadas.
6. Devuelve: las secciones (columnas), las coordenadas Y de cada fila, y el radio promedio de burbuja.

- Si esta función devuelve `None`, el sistema reporta `"No se detectó un formulario válido"`.
- Las causas más comunes de fallo: imagen muy oscura, hoja muy inclinada, burbuja mal impresa, o resolución insuficiente.

---

#### `_validar_grid(secs_r, ys_r, secs_p, ys_p)`
Corrige errores comunes de `_calibrar_grid`:

- **Filas extra arriba:** si el detector incluyó filas del encabezado, desplaza el origen Y para alinearlo con la primera fila real de preguntas.
- **Bloque 0 desplazado en X:** usa los bloques B1..B3 (más confiables) como referencia para corregir la posición X del bloque B0.

Siempre se llama después de `_calibrar_grid` antes de usar las coordenadas.

---

#### `_estimar_afin(secs_p, ys_p, secs_r, ys_r)`
Estima la **transformación afín** plantilla → scan usando hasta 40 puntos de correspondencia (4 bloques × 5 columnas × 2 filas extremas) con **RANSAC**.

- Reemplazó el enfoque anterior de `getAffineTransform(3 pts)` que acumulaba error en el bloque 3.
- Si `estimateAffine2D` falla, hace fallback a `getAffineTransform` con 3 puntos de referencia.

---

#### `_detectar_codigo_grid(img_color, ...)`
Lee el **código de identificación del alumno** desde la cuadrícula del encabezado de la hoja (8 columnas × 10 filas de dígitos 0–9).

- Las coordenadas esperadas del grid de código están definidas en `CODIGO_XS_PLANTILLA` y `CODIGO_YS_PLANTILLA`. **Estos valores están calibrados para `base.png` a 1584 px de ancho.** Si cambia la plantilla, hay que recalibrarlos.
- Acepta pistas (`hint_xs`, `hint_ys`) derivadas de la transformación afín del grid de respuestas para acotar la zona de búsqueda.
- Funciona analizando qué burbuja de cada columna tiene más píxeles oscuros, eligiendo el dígito marcado.

---

#### `_verificar_orientacion(img_gray, plantilla_gray)`
Verifica que la imagen esté en **orientación landscape** (ancho ≥ alto), que es la orientación esperada del formulario.

- Si la imagen está en portrait, genera miniaturas de las dos rotaciones posibles y las compara con la plantilla usando `matchTemplate` para determinar si son 90° o 270°.
- Devuelve `0` (correcto), `90` o `270`.
- Se ejecuta antes de cualquier procesamiento. Si detecta rotación, lanza `OrientacionErronea`.

---

#### Excepción `OrientacionErronea`

Se lanza cuando la imagen detectada está en orientación portrait. El campo `angulo` indica cuántos grados hay que rotar para corregirla.

En `api.py` se captura y convierte en `{"ok": false, "error": "ALINEACION ERRONEA — suba la imagen correctamente (rotada N°)"}`.

---

#### `cargar_plantilla()`
Carga `img/base.png`, la redimensiona a `ANCHO_OBJ` y la convierte a escala de grises. Se ejecuta **una sola vez al arrancar la API** y el resultado se guarda en memoria como tupla `(plantilla_gray, secs_p, ys_p)`.

- Si la plantilla no existe o está corrupta, la API no arranca.
- **La plantilla debe ser una foto limpia de la hoja en blanco**, sin marcas ni escritura.

---

#### `process(img, plantilla)`
Función principal que orquesta todo el procesamiento de una imagen:

1. Redimensiona la imagen.
2. Verifica orientación (`_verificar_orientacion`); lanza `OrientacionErronea` si está girada.
3. Normaliza el contraste con CLAHE (`_normalizar_scan`).
4. Calibra el grid de respuestas (`_calibrar_grid` + `_validar_grid`), o aplica offset/bloques si hay `calib`.
5. Alinea la plantilla con la imagen del alumno usando una transformación afín (`_estimar_afin`).
6. Para cada pregunta y cada opción, calcula cuántos píxeles oscuros hay en esa burbuja comparado con la plantilla vacía.
7. Determina si está marcada comparando contra `DIFF_THR` y `DIFF_DELTA`.
8. Lee el código del alumno (`_detectar_codigo_grid`).
9. Devuelve un diccionario `{pregunta: opción}` y el código.

Si `calib` incluye `"bloques"`, delega a `_process_bloques()` para calibración por sección independiente.

---

#### `_process_bloques(...)`
Procesamiento alternativo para calibración por bloques. Cada sección tiene su propio offset_x/offset_y.

- La auto-detección (`_calibrar_grid`) siempre se ejecuta como base; el offset del usuario es ajuste fino encima de las posiciones auto-detectadas, no del template.
- Genera una máscara de marcas por bloque: cada sección tiene su propia transformación afín (M_auto + offset_i).

---

## `api.py` — Servidor Flask

> **Aquí puedes hacer cambios con más libertad**, siempre que no modifiques la forma en que se llama a `omr.process()`.

### Funciones y su propósito

#### `_resultado_imagen(img, nombre_base, pagina=None, calib=None)`
Recibe una imagen OpenCV ya decodificada, llama al motor OMR protegido por `_omr_lock`, y devuelve el dict de resultado estándar. Maneja todos los errores posibles del motor y los convierte en `{"ok": false, "error": "..."}`.

- **El lock es obligatorio:** el motor OMR no es thread-safe. Si quitas el `with _omr_lock`, el sistema se comportará de forma impredecible bajo carga concurrente.

#### `_procesar_archivo(nombre, datos, cancel_flag, reg_executor, on_progress=None, calib=None, imagenes_pre=None)`
Recibe el nombre y los bytes raw de un archivo (o imágenes ya pre-convertidas via `imagenes_pre`). Decide si es imagen o PDF, valida extensión y tamaño, y orquesta el procesamiento:

- Si es **PDF**: llama a `pdf_utils.pdf_a_imagenes()` y procesa cada página en paralelo con `ThreadPoolExecutor`. Registra el executor en `reg_executor` para que pueda ser cancelado externamente.
- Si es **imagen**: decodifica con OpenCV y llama a `_resultado_imagen()`.
- Comprueba `cancel_flag` antes de cada operación costosa. Si está activo, lanza `_JobCancelado` inmediatamente.

**Puedes cambiar aquí:**

- `EXTENSIONES_PERMITIDAS`: agregar nuevos formatos de imagen soportados por OpenCV.
- `TAMANO_MAX_BYTES`: límite de imágenes (20 MB). `TAMANO_MAX_BYTES_PDF`: límite de PDF (150 MB).
- `MAX_WORKERS`: número de páginas de PDF procesadas en paralelo (actualmente 5).

#### `_leer_archivos_request()`
Lee los archivos del request Flask. Soporta tanto `imagenes[]` (múltiples archivos) como `imagen` (archivo único). Devuelve una lista de tuplas `(nombre, bytes, error)`.

#### `_leer_calib_request()`
Lee el campo `calibracion` del form como string JSON y lo devuelve como dict o `None` si está ausente o malformado.

#### `_ejecutar_lote(pares, cancel_flag, reg_executor, on_progress=None, calib=None, imagenes_pre_map=None)`
Itera sobre todos los archivos recibidos, llama a `_procesar_archivo()` por cada uno, y arma el JSON de respuesta final con totales de éxito/error. Crea su propio `ThreadPoolExecutor` y lo registra en `reg_executor` para cancelación inmediata.

#### Jobs asíncronos (`_jobs`, `_correr_job`, `_purgar_jobs`)
Los jobs se guardan en el diccionario `_jobs` en memoria. **Si la API se reinicia, todos los jobs pendientes o completados se pierden.** Si necesitas persistencia de jobs, habría que reemplazar este dict por una base de datos o Redis.

- `JOB_TTL_SEG` (3600 s = 1 hora): tiempo que se conserva un job completado antes de eliminarse. Puedes aumentarlo si los clientes tardan mucho en consultar el resultado.
- Cada job guarda internamente `_cancel_flag` (un `threading.Event`) y `_executores` (lista de todos los `ThreadPoolExecutor` activos). El endpoint `DELETE /resultado/{job_id}` los usa para abortar todo al instante.

#### Sistema de conversiones pre-cargadas (`_conversiones`, `CONV_TTL_SEG`)
Cuando `POST /calibrar/preview` recibe un PDF, inicia en background la conversión completa (`_convertir_pdf_bg`). Las imágenes quedan en `_conversiones[conv_id]`.

El `conversion_id` puede pasarse a `/procesar` o `/procesar_async` para procesar sin volver a convertir el PDF. Las conversiones expiran tras `CONV_TTL_SEG` (600 s = 10 minutos).

#### `_correr_job_pdf_imagenes(job_id, datos)`
Job específico para `POST /pdf/imagenes/async`. Convierte el PDF a JPEG base64 (~900 px de ancho) para previsualización. Escribe el PDF a un archivo temporal para que los workers lo abran por ruta sin duplicar en RAM, y lo elimina al finalizar.

---

## `pdf_utils.py` — Conversión PDF

> Archivo auxiliar. **Normalmente no necesitas tocarlo.**

Convierte cada página de un PDF a una imagen BGR compatible con OpenCV usando **PyMuPDF (fitz)**:

1. Calcula la escala necesaria para que la imagen resultante tenga `ANCHO_OBJ` píxeles de ancho.
2. Normaliza el espacio de color (soporta grises, RGB y RGBA → siempre devuelve BGR).

El parámetro `max_pages` limita cuántas páginas se procesan (usado en endpoints de preview como `/calibrar/preview`).

**Cuándo tocarlo:** si cambian los requisitos de resolución o si PyMuPDF cambia su API en una versión futura.

---

## `pdf_lector.py` — CLI

> Herramienta independiente para uso offline. **No afecta a la API.**

```bash
python app/pdf_lector.py [archivo.pdf] [--debug]
```

- Sin argumentos: procesa todos los PDFs en `pdf/` y muestra resultados en consola.
- `--debug`: guarda cada página renderizada como imagen en `pdf/_debug/` para inspección visual. Útil para diagnosticar por qué una hoja no se lee correctamente.

---

## Flujo de procesamiento completo

```
Archivo recibido (imagen o PDF)
      │
      ▼
 ¿Es PDF?
  ├── Sí ──► PyMuPDF renderiza cada página a imagen BGR
  │           └── Páginas procesadas en paralelo (hasta MAX_WORKERS threads)
  └── No ──► OpenCV decodifica la imagen directamente
                        │
                        ▼
              _redim(): normalizar a ANCHO_OBJ px de ancho
                        │
                        ▼
              _verificar_orientacion(): abortar si está girada 90° o 270°
                        │
                        ▼
              _normalizar_scan(): CLAHE para mejorar contraste
                        │
                        ▼
              ¿Hay calibracion con "bloques"?
              ├── Sí ──► _process_bloques(): calibración por sección
              └── No ──► _calibrar_grid(): detectar burbujas y construir la cuadrícula
                              │         + _validar_grid(): corregir errores comunes
                         ¿Grid válido?
                        ├── No ──► {"ok": false, "error": "No se detectó formulario"}
                        └── Sí ──► _estimar_afin(): transformación afín con RANSAC
                                        │
                                        ▼
                              Alinear plantilla base.png con la imagen (warpAffine)
                                        │
                                        ▼
                          Para cada fila (pregunta) y columna (opción):
                          comparar píxeles imagen alumno vs. plantilla vacía
                                        │
                                        ▼
                          Aplicar DIFF_THR y DIFF_DELTA para decidir la respuesta
                                        │
                                        ▼
                          _detectar_codigo_grid(): leer código del alumno
                                        │
                                        ▼
                          Devolver {"ok": true, "codigo": ..., "respuestas": {...}}
```

---

## Qué NO hacer

!!! danger "Cambios que pueden romper el sistema"
    - **No mover ni renombrar `img/base.png`** sin actualizar `PLANTILLA` en `main.py`.
    - **No cambiar `ANCHO_OBJ`** sin también reemplazar `base.png` por una versión del mismo ancho y recalibrar `CODIGO_XS_PLANTILLA` / `CODIGO_YS_PLANTILLA`.
    - **No quitar el `_omr_lock`** en `api.py`. El motor no es thread-safe.
    - **No modificar los parámetros de `HoughCircles`** sin pruebas con muestras reales.
    - **No cambiar el formato de respuesta de `process()`** sin actualizar `_resultado_imagen()` en `api.py`.


---

## Módulos

### `main.py` — Motor OMR

Contiene toda la lógica de visión por computadora.

| Función | Descripción |
|---|---|
| `cargar_plantilla()` | Carga y preprocesa `img/base.png` como referencia; devuelve `(gray, secs, ys)` |
| `process(img, plantilla, calib)` | Función principal: alinea, detecta burbujas y lee respuestas |
| `_redim(img)` | Normaliza el ancho de la imagen a 1584 px |
| `_normalizar_scan(gray)` | CLAHE para normalizar contraste local del scan |
| `_detectar_circulos(img)` | Detecta burbujas con la transformada de Hough |
| `_agrupar_1d(valores, tol)` | Agrupa centros de círculos en filas/columnas |
| `_bloque_principal(centros)` | Extrae el bloque contiguo de mayor tamaño |
| `_calibrar_grid(img, thresh)` | Detecta y valida la cuadrícula de respuestas |
| `_validar_grid(secs_r, ys_r, secs_p, ys_p)` | Corrige errores comunes de `_calibrar_grid` |
| `_estimar_afin(secs_p, ys_p, secs_r, ys_r)` | Transformación afín con RANSAC (40 puntos) |
| `_verificar_orientacion(img_gray, plantilla_gray)` | Detecta si la imagen está rotada |
| `_detectar_codigo_grid(img, hint_xs, hint_ys)` | Lee el grid de código del alumno (8×10) |
| `_process_bloques(...)` | Procesamiento con calibración por sección independiente |
| `OrientacionErronea` | Excepción: imagen girada 90° o 270° |

**Constantes clave:**

| Constante | Valor | Descripción |
|---|---|---|
| `ANCHO_OBJ` | 1584 px | Ancho al que se normalizan todas las imágenes |
| `N_FILAS` | 30 | Número de preguntas por formulario |
| `OPTIONS` | `"12345"` | Opciones de respuesta válidas |
| `DIFF_THR` | 0.22 | Fracción mínima de píxeles para considerar una burbuja marcada |
| `DIFF_DELTA` | 0.10 | Diferencia mínima entre la primera y segunda opción más marcada |
| `AVG_R` | 6 px | Radio de lectura de burbujas |

---

### `api.py` — Servidor Flask

Expone los endpoints REST y gestiona el ciclo de vida de los jobs asíncronos.

=== "Endpoints"

    | Método | Ruta | Descripción |
    |---|---|---|
    | `GET` | `/ping` | Health-check del servidor |
    | `GET` | `/plantilla` | Devuelve `base.png` en base64 para el editor de calibración |
    | `POST` | `/calibrar/preview` | Vista previa de imagen + posiciones auto-detectadas de la grilla |
    | `POST` | `/calibrar/debug` | Imagen anotada con los puntos exactos de lectura de burbujas |
    | `POST` | `/diagnostico` | Scores crudos por burbuja para depuración |
    | `POST` | `/procesar` | Procesamiento síncrono, devuelve resultados al instante |
    | `POST` | `/procesar_async` | Encola el trabajo en segundo plano, devuelve `job_id` |
    | `GET` | `/resultado/{job_id}` | Consulta estado y progreso de un job |
    | `DELETE` | `/resultado/{job_id}` | Cancela un job en curso |
    | `POST` | `/pdf/imagenes/async` | Convierte PDF a JPEG base64 async (solo previsualización, sin OMR) |

=== "Flujo interno"

    ```
    Cliente
      │
      ├── GET  /plantilla             →  Lee img/base.png y devuelve base64
      │
      ├── POST /calibrar/preview      →  Convierte a PNG + auto-detecta grilla
      │                                    └── Inicia _convertir_pdf_bg() si es PDF
      │
      ├── POST /calibrar/debug        →  Imagen anotada con puntos de lectura
      │
      ├── POST /diagnostico           →  Scores crudos por burbuja
      │
      ├── POST /procesar              →  _leer_archivos_request()
      │                                    └── _ejecutar_lote()
      │                                          └── _procesar_archivo()  (por archivo)
      │                                                ├── pdf_utils.pdf_a_imagenes()  (si PDF)
      │                                                └── _resultado_imagen()  (por imagen)
      │
      ├── POST /procesar_async        →  Encola job en hilo de fondo
      │     GET /resultado/{job_id}   →  Consulta estado y progreso del job
      │  DELETE /resultado/{job_id}   →  Cancela un job en curso
      │
      ├── POST /pdf/imagenes/async    →  _correr_job_pdf_imagenes() en hilo de fondo
      │     GET /resultado/{job_id}   →  Consulta estado; devuelve páginas JPEG cuando listo
      │
      └── GET  /ping                  →  Health-check del servidor
    ```

=== "Límites de seguridad"

    | Límite | Valor |
    |---|---|
    | Tamaño máximo por archivo (OMR) | 20 MB imagen, 150 MB PDF |
    | Tamaño máximo PDF para preview | 150 MB |
    | Workers paralelos (PDF) | 5 |
    | TTL de jobs completados | 1 hora |
    | TTL de conversiones pre-cargadas | 10 minutos |

---

### `pdf_utils.py` — Conversión PDF

Usa **PyMuPDF (fitz)** para renderizar cada página del PDF como imagen BGR compatible con OpenCV.

- Calcula automáticamente la escala para que el ancho coincida con `ANCHO_OBJ`
- Soporta imágenes en escala de grises, RGB y RGBA
- El parámetro `max_pages` limita las páginas procesadas (usado en endpoints de preview)

---

### `pdf_lector.py` — CLI

Herramienta de línea de comandos para procesamiento offline.

```bash
python app/pdf_lector.py [archivo.pdf] [--debug]
```

- Sin argumentos: procesa todos los PDFs en la carpeta `pdf/`
- Con `--debug`: guarda cada página renderizada en `pdf/_debug/` para inspección visual

---

## Flujo de procesamiento completo

```
Archivo recibido
      │
      ▼
 ¿Es PDF?
  ├── Sí → PyMuPDF convierte cada página a imagen BGR
  │         └── Procesar páginas en paralelo (ThreadPoolExecutor)
  └── No → Decodificar imagen con OpenCV
                │
                ▼
         Normalizar ancho (1584 px)
                │
                ▼
         Verificar orientación (landscape)
                │
                ▼
         Normalizar contraste (CLAHE)
                │
                ▼
         Detectar/validar cuadrícula o aplicar calibración
                │
                ▼
         Alinear con plantilla (transformación afín RANSAC)
                │
                ▼
         Evaluar píxeles por burbuja (DIFF_THR / DIFF_DELTA)
                │
                ▼
         Leer código del alumno (encabezado 8×10)
                │
                ▼
         Devolver JSON con respuestas
```

---

## Concurrencia y thread safety

El motor OMR (`main.py`) **no es thread-safe** por diseño (comparte estado global de OpenCV). Por ello, `api.py` protege cada llamada a `omr.process()` con un `threading.Lock`:

```python
_omr_lock = threading.Lock()

with _omr_lock:
    respuestas, codigo = omr.process(img, _plantilla, calib=calib)
```

Las páginas de un mismo PDF se procesan en paralelo, pero cada una espera su turno para acceder al motor OMR.
