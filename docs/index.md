---
hide:
  - navigation
  - toc
---

<div class="hero" markdown>

# Lector OMR

API REST que lee hojas de respuestas a partir de una foto o un PDF escaneado y devuelve las respuestas y el código del alumno en JSON.

[Comenzar](instalacion.md){ .md-button .md-button--primary }
[Referencia API](api.md){ .md-button }
[GitHub](https://github.com/B1H3L/LECTOR_OMR){ .md-button }

</div>

<div class="stats">
  <div><strong>120</strong><span>preguntas por hoja</span></div>
  <div><strong>8</strong><span>dígitos de código</span></div>
  <div><strong>11</strong><span>endpoints REST</span></div>
  <div><strong>150 MB</strong><span>máximo por PDF</span></div>
</div>

## Características

<div class="grid cards" markdown>

-   :material-eye-check:{ .lg .middle } **Reconocimiento óptico de marcas**

    ---

    **OpenCV** detecta la grilla, la alinea con la plantilla mediante una transformación afín y puntúa cada burbuja.

    [:octicons-arrow-right-24: Arquitectura](arquitectura.md)

-   :material-api:{ .lg .middle } **API REST**

    ---

    Construida con **Flask**. Recibe uno o varios archivos por petición y responde con JSON estructurado.

    [:octicons-arrow-right-24: Referencia API](api.md)

-   :material-file-pdf-box:{ .lg .middle } **PDF nativo**

    ---

    **PyMuPDF** convierte cada página en una imagen y entrega un resultado independiente por página.

    [:octicons-arrow-right-24: Procesar un PDF](uso.md#procesar-un-pdf)

-   :material-monitor-dashboard:{ .lg .middle } **Pantalla web**

    ---

    Marca las zonas sobre la hoja en blanco, revisa las dudas y descarga el CSV.

    [:octicons-arrow-right-24: Pantalla web](uso.md#pantalla-web)

-   :material-file-document-multiple:{ .lg .middle } **Plantillas propias**

    ---

    Guarda otros diseños de hoja y úsalos desde la API con `plantilla_id`.

    [:octicons-arrow-right-24: Leer con una plantilla](uso.md#leer-con-una-plantilla-desde-la-api)

-   :material-lightning-bolt:{ .lg .middle } **Procesamiento asíncrono**

    ---

    Trabajos en segundo plano con progreso por página y cancelación en cualquier momento.

    [:octicons-arrow-right-24: Trabajos asíncronos](uso.md#procesamiento-asincrono-jobs)

-   :material-tune:{ .lg .middle } **Calibración**

    ---

    Ajuste global o por bloques, con vista previa y diagnóstico de cada burbuja.

    [:octicons-arrow-right-24: Calibración](api.md#calibracion)

-   :material-console:{ .lg .middle } **Línea de comandos**

    ---

    Procesa imágenes y carpetas de PDF sin levantar el servidor.

    [:octicons-arrow-right-24: Lector por terminal](uso.md#lector-de-pdfs-por-linea-de-comandos)

</div>

## Cómo funciona

```mermaid
flowchart LR
    A[Imagen o PDF] --> B[API REST]
    B --> C[Alineación con la plantilla]
    C --> D[Lectura de burbujas]
    D --> E[JSON]
```

## Inicio rápido

=== "Linux / macOS"

    ```bash
    git clone https://github.com/B1H3L/LECTOR_OMR.git
    cd LECTOR_OMR
    python3 -m venv venv
    source venv/bin/activate
    pip install -r requirements.txt
    python app/api.py
    ```

=== "Windows"

    ```powershell
    git clone https://github.com/B1H3L/LECTOR_OMR.git
    cd LECTOR_OMR
    python -m venv venv
    venv\Scripts\activate
    pip install -r requirements.txt
    python app/api.py
    ```

Envía el primer examen:

```bash
curl -X POST http://localhost:5000/procesar -F "imagenes[]=@examen.jpg"
```

```json title="Respuesta"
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

!!! warning "Seguridad"
    La API no incluye autenticación ni límite de peticiones. Publícala detrás de un proxy inverso que aplique autenticación y HTTPS, y que bloquee la ruta `/ui`.
