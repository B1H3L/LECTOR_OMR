# Lector OMR

<div class="grid cards" markdown>

-   :material-eye-check:{ .lg .middle } **Reconocimiento óptico de marcas**

    ---

    Utiliza **OpenCV** y la transformada de Hough para detectar burbujas en hojas de examen tipo múltiple opción. Normaliza la imagen, la alinea con una plantilla de referencia mediante una transformación afín y evalúa el porcentaje de píxeles marcados en cada burbuja. Lee **120 preguntas** con opciones del **1 al 5** (A–E) y un código de 8 dígitos.

-   :material-api:{ .lg .middle } **API REST**

    ---

    Construida con **Flask**, expone endpoints `POST /procesar` y `POST /procesar_async` para integrarse fácilmente con cualquier sistema externo (LMS, plataformas educativas, apps móviles). Acepta imágenes sueltas o múltiples archivos en una sola petición, valida extensiones y límites de tamaño (máx. 20 MB por imagen, 150 MB por PDF) y devuelve JSON estructurado con las respuestas detectadas.

-   :material-file-pdf-box:{ .lg .middle } **Soporte PDF nativo**

    ---

    Usa **PyMuPDF (fitz)** para renderizar cada página del PDF como imagen de alta resolución antes de procesarla. Admite lotes de exámenes escaneados en un solo archivo PDF y devuelve un resultado independiente por cada página.

-   :material-lightning-bolt:{ .lg .middle } **Procesamiento asíncrono**

    ---

    El endpoint `POST /procesar_async` encola el trabajo en segundo plano y devuelve de inmediato un `job_id`. El cliente puede consultar el estado con `GET /resultado/{job_id}` (`procesando` → `listo`) sin bloquear la interfaz. Para abortar un job, usa `DELETE /resultado/{job_id}`. Los jobs completados se conservan **1 hora** y luego se eliminan automáticamente.

</div>

---

## ¿Qué es Lector OMR?

**Lector OMR** es una API REST construida con Flask y OpenCV que permite leer automáticamente hojas de respuestas de exámenes (tipo burbuja). A partir de una foto o escaneo, detecta:

- Las respuestas marcadas por el alumno (opciones 1–5)
- El **código de identificación** del alumno (cuadrícula de código)
- Un resumen de preguntas marcadas y en blanco

!!! tip "Ideal para instituciones educativas"
    Automatiza la corrección de exámenes masivos sin equipos especializados. Solo necesitas una cámara o escáner y este servicio.

---

## Inicio rápido

```bash
# 1. Clonar el repositorio
git clone https://github.com/B1H3L/LECTOR_OMR.git
cd LECTOR_OMR

# 2. Crear y activar entorno virtual
python -m venv venv
venv\Scripts\activate        # Windows
source venv/bin/activate     # Linux / Mac

# 3. Instalar dependencias
pip install -r requirements.txt

# 4. Iniciar la API
python app/api.py
```

La API quedará disponible en `http://localhost:5000`. Consulta la sección [Instalación](instalacion.md) para la guía completa.

!!! warning "Seguridad"
    La API no incluye autenticación ni límite de peticiones. Publíquela detrás de un
    proxy inverso que aplique autenticación y HTTPS.

---

## Flujo básico

```
Imagen / PDF  ──►  POST /procesar  ──►  JSON con respuestas
```

```json title="Ejemplo de respuesta"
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
      "respuestas": {
        "1": "3",
        "2": "1",
        "3": null
      }
    }
  ]
}
```
