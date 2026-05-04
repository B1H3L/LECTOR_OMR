# Lector OMR

API REST para lectura automática de hojas de respuestas OMR (Optical Mark Recognition).  
Detecta las respuestas marcadas y el código del alumno a partir de una foto de la hoja escaneada.

---

## Requisitos

- Python 3.10 o superior
- Las siguientes librerías (ver instalación):
  - `opencv-python`
  - `numpy`
  - `flask`
  - `gunicorn` (solo en producción Linux)
  - `pymupdf`

---

## Instalación local

```bash
# 1. Clonar el repositorio
git clone https://github.com/B1H3L/lector-omr.git
cd lector-omr

# 2. Crear entorno virtual
python -m venv venv

# 3. Activar el entorno virtual
# Windows:
venv\Scripts\activate
# Linux / Mac:
source venv/bin/activate

# 4. Instalar dependencias
pip install opencv-python numpy flask gunicorn  pymupdf
```

---

## Archivos necesarios (no incluidos en el repo)

| Archivo | Descripción |
|---|---|
| `img/base.png` | Plantilla OMR (hoja en blanco). Debe colocarse manualmente. |
| `img/` | Las imágenes de prueba van aquí (no se suben a Git). |

---

## Levantar el servidor en desarrollo

```bash
# Con el entorno virtual activado:
python app/api.py
```

El servidor corre en `http://localhost:5000`.

---

## Uso de la API

### `POST /procesar`

Envía una o más imágenes y recibe las respuestas detectadas.

**Ejemplo con curl:**
```bash
curl -X POST http://localhost:5000/procesar \
  -F "imagenes=@img/ejemplo1.png"
```

**Respuesta ejemplo:**
```json
[
  {
    "archivo": "ejemplo1.png",
    "ok": true,
    "codigo": "77508465",
    "respuestas": ["1","3","2","5","1","..."]
  }
]
```

---

## Levantar en producción (Linux con systemd)

```bash
# Correr con gunicorn manualmente:
gunicorn -w 2 -b 127.0.0.1:5000 app.api:app

# O como servicio systemd (configurar el .service aparte)
sudo systemctl start lector-omr
sudo systemctl enable lector-omr
```

nginx hace de proxy inverso hacia `http://127.0.0.1:5000`.

---

## Probar desde línea de comandos

```bash
python app/main.py img/ejemplo1.png
```

Imprime el JSON con el resultado directamente en la terminal.

---

## Estructura del proyecto

```
lector-omr/
├── app/
│   ├── main.py       # Lógica OMR (detección de respuestas y código)
│   └── api.py        # Servidor Flask
├── img/
│   └── base.png      # Plantilla (no incluida en Git)
└── README.md
```
