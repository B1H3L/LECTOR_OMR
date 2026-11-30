# Arquitectura

[Volver al inicio](../README.md)

## Módulos

| Archivo | Responsabilidad |
|---|---|
| `app/main.py` | Motor OMR: alineación, detección de marcas y lectura del código |
| `app/api.py` | Endpoints Flask, trabajos asíncronos y calibración |
| `app/pdf_utils.py` | Conversión de páginas PDF a imágenes con PyMuPDF |
| `app/pdf_lector.py` | Lectura de PDF por línea de comandos |

## Flujo de lectura

```mermaid
flowchart TD
    A[Imagen o PDF] --> B[Redimensionar a 1584 px]
    B --> C{Horizontal?}
    C -- No --> X[Error de alineación]
    C -- Sí --> D[Normalizar contraste con CLAHE]
    D --> E[Detectar la grilla con Hough]
    E --> F[Alinear la plantilla: afín con RANSAC]
    F --> G[Restar la imagen a la plantilla]
    G --> H[Puntuar cada burbuja]
    H --> I[Leer el código]
    I --> J[Respuesta JSON]
```

El diagrama describe la detección automática. Con [calibración manual](uso.md#calibración), cambia la forma de obtener las posiciones.

1. **Grilla.** `_calibrar_grid` localiza 4 bloques de 5 columnas y 30 filas. `_validar_grid` corrige filas sobrantes y bloques desplazados.
2. **Alineación.** `_estimar_afin` calcula la transformación entre la plantilla y la imagen.
3. **Marcas.** `_marcas_desplazadas` iguala el brillo, resta la imagen a la plantilla y repite la operación con desplazamientos de ±1 px. La puntuación de una burbuja es el mínimo de todas las variantes, lo que descarta bordes mal alineados.
4. **Decisión.** Una alternativa se acepta si supera `DIFF_THR` y aventaja a la segunda en al menos `DIFF_DELTA`.
5. **Código.** El bloque de 8 columnas y 10 filas se ubica por correlación con la plantilla y detección de círculos.

## Parámetros del motor

Definidos al inicio de `app/main.py`.

| Constante | Valor | Descripción |
|---|---|---|
| `ANCHO_OBJ` | 1584 | Ancho de trabajo en píxeles. También está definido en `pdf_utils.py` |
| `N_FILAS` | 30 | Filas por bloque |
| `OPTIONS` | `"12345"` | Valores devueltos para las alternativas |
| `DIFF_THR` | 0.22 | Fracción mínima rellena para aceptar una marca |
| `DIFF_DELTA` | 0.10 | Ventaja mínima sobre la segunda alternativa |
| `HEADER_FILL_THR` | 0.43 | Umbral para descartar filas que no son de respuestas |
| `AVG_R` | 6 | Radio de lectura en píxeles |

Pruebe cualquier cambio de umbrales o de los parámetros de `HoughCircles` con muestras reales.

## Adaptar la plantilla

Para usar otra hoja:

1. Reemplace `img/base.png` por la hoja en blanco, en orientación horizontal.
2. Actualice las coordenadas del código, referidas a la imagen de 1584 px: `CODIGO_XS_PLANTILLA`, `CODIGO_YS_PLANTILLA` y `_TPL_CODIGO_BOX`.
3. Actualice `_CAJA_RESP` con la zona de respuestas.
4. Ajuste `N_FILAS` y `OPTIONS` si corresponde.
5. Verifique las posiciones con `POST /calibrar/debug`.

La cantidad de bloques (4) y de columnas por bloque (5) está fija en el código. Cambiarla requiere modificar el motor.

## Concurrencia

- Las llamadas a `omr.process()` se serializan con `_omr_lock`. Los hilos permiten reportar progreso y cancelar, pero la lectura se ejecuta de una en una.
- Los trabajos y las conversiones se almacenan en memoria y se pierden al reiniciar. Para varios procesos se necesita un almacenamiento externo.
