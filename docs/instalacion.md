# Instalación

## Requisitos del sistema

| Requisito | Versión mínima |
|---|---|
| Python | 3.10+ |
| pip | 22+ |
| RAM | 512 MB recomendado |
| SO | Windows, Linux, macOS |

---

## 1. Clonar el repositorio

```bash
git clone https://github.com/B1H3L/lector-omr.git
cd lector-omr
```

---

## 2. Crear el entorno virtual

=== "Windows"

    ```powershell
    python -m venv venv
    venv\Scripts\activate
    ```

=== "Linux / macOS"

    ```bash
    python3 -m venv venv
    source venv/bin/activate
    ```

---

## 3. Instalar dependencias

```bash
pip install opencv-python numpy flask pymupdf
```

| Paquete | Uso |
|---|---|
| `opencv-python` | Procesamiento de imágenes y detección de marcas |
| `numpy` | Operaciones matriciales sobre píxeles |
| `flask` | Servidor web y API REST |
| `pymupdf` | Conversión de PDFs a imágenes |
| `gunicorn` | Servidor WSGI para producción (solo Linux) |

!!! note "Producción en Linux"
    Instala también `gunicorn` para un servidor más robusto:
    ```bash
    pip install gunicorn
    ```

---

## 4. Colocar la plantilla OMR

El sistema necesita una imagen de la **hoja en blanco** como referencia para alinear los exámenes.

```
lector-omr/
└── img/
    └── base.png    ← Aquí va la plantilla (hoja vacía escaneada)
```

!!! warning "Archivo obligatorio"
    Sin `img/base.png` la API no arrancará. Este archivo no se incluye en el repositorio porque es específico de cada institución.

---

## 5. Iniciar la API

=== "Desarrollo"

    ```bash
    python app/api.py
    ```

    La API arranca en `http://localhost:5000`.

=== "Producción (Linux)"

    ```bash
    gunicorn -w 4 -b 0.0.0.0:5000 "app.api:app"
    ```

---

## Verificar la instalación

```bash
curl http://localhost:5000/
```

Deberías recibir una respuesta `200 OK` del servidor.
