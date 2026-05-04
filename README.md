# Lector OMR

API REST para lectura automática de hojas de respuestas OMR (Optical Mark Recognition).  
Detecta las respuestas marcadas y el código del alumno a partir de una foto o PDF escaneado.

📄 **Documentación completa:** [shiny-tartufo-ad5f07.netlify.app](https://shiny-tartufo-ad5f07.netlify.app)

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
curl -X POST http://localhost:5000/procesar \
  -F "imagenes[]=@examen.jpg"
```

Consulta la [Referencia API](https://shiny-tartufo-ad5f07.netlify.app/api/) para todos los endpoints y ejemplos.

---

## Stack

- **OpenCV** — detección de burbujas
- **Flask** — API REST
- **PyMuPDF** — soporte PDF nativo

