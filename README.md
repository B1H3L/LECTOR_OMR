# Lector OMR

API REST para lectura automática de hojas de respuestas OMR (Optical Mark Recognition).  
Detecta las respuestas marcadas y el código del alumno a partir de una foto o PDF escaneado.

📄 **Documentación completa:** [shiny-tartufo-ad5f07.netlify.app](https://lector-omr.netlify.app/)

---

## Inicio rápido

```bash
git clone https://github.com/B1H3L/lector-omr.git
cd lector-omr
python -m venv venv
venv\Scripts\activate        # Windows
pip install opencv-python numpy flask pymupdf
python app/api.py
```

API disponible en `http://localhost:5000`.

---

## Uso básico

```bash
# Procesar una imagen
curl -X POST http://localhost:5000/procesar \
  -F "imagenes[]=@examen.jpg"

# Procesamiento asíncrono (lotes grandes)
curl -X POST http://localhost:5000/procesar_async \
  -F "imagenes[]=@lote.pdf"

# Consultar progreso del job
curl http://localhost:5000/resultado/<job_id>

# Verificar que el servidor está activo
curl http://localhost:5000/ping
```

Consulta la [Referencia API](https://lector-omr.netlify.app/api/) para todos los endpoints y ejemplos.

---

## Logs

La API genera automáticamente un archivo de log en `logs/omr_api.log`.  
Registra errores HTTP, excepciones, caídas del proceso y señales de apagado — útil para diagnosticar por qué el servidor se detuvo.

---

## Stack

- **OpenCV** — detección de burbujas
- **Flask** — API REST
- **PyMuPDF** — soporte PDF nativo

