# Instalación

## Requisitos del sistema

| Requisito | Versión mínima |
|---|---|
| Python | 3.9+ |
| pip | 22+ |
| RAM | 512 MB recomendado |
| SO | Windows, Linux, macOS |

---

## 1. Clonar el repositorio

```bash
git clone https://github.com/B1H3L/LECTOR_OMR.git
cd LECTOR_OMR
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
pip install -r requirements.txt
```

| Paquete | Uso |
|---|---|
| `opencv-python-headless` | Procesamiento de imágenes y detección de marcas |
| `numpy` | Operaciones matriciales sobre píxeles |
| `flask` | Servidor web y API REST |
| `pymupdf` | Conversión de PDFs a imágenes |
| `gunicorn` | Servidor WSGI para producción (solo Linux) |

!!! note "Producción en Linux"
    `gunicorn` se instala con `requirements.txt` en Linux y macOS.

---

## 4. Colocar la plantilla OMR

El sistema necesita una imagen de la **hoja en blanco** como referencia para alinear los exámenes.

```
LECTOR_OMR/
└── img/
    └── base.png    ← Aquí va la plantilla (hoja vacía escaneada)
```

!!! warning "Archivo obligatorio"
    Sin `img/base.png` la API no arrancará. El repositorio incluye una plantilla; para usar otra hoja, consulta [Adaptar la plantilla](arquitectura.md#adaptar-la-plantilla).

---

## 5. Iniciar la API

=== "Desarrollo"

    ```bash
    python app/api.py
    ```

    La API arranca en `http://localhost:5000`.

=== "Producción (Linux)"

    ```bash
    gunicorn -w 1 --threads 4 -b 127.0.0.1:5000 "app.api:app"
    ```

!!! warning "Un solo proceso"
    Usa `-w 1`. Los trabajos asíncronos se guardan en memoria; con varios procesos,
    `GET /resultado/{job_id}` puede responder 404.

!!! danger "Bloquea `/ui` en el proxy inverso"
    La [pantalla web](uso.md#pantalla-web) está pensada solo para el propio equipo. Un proxy instalado en la misma máquina puede hacer que peticiones externas parezcan locales. En Nginx:

    ```nginx
    location /ui {
        return 403;
    }
    ```

---

## Verificar la instalación

```bash
curl http://localhost:5000/ping
```

```json
{ "ok": true, "mensaje": "OMR API activa" }
```

---

## Estructura de carpetas tras la instalación

```
LECTOR_OMR/
├── app/
│   ├── api.py
│   ├── main.py
│   ├── plantillas/     ← lectura con hoja base
│   ├── ui/             ← pantalla web
│   └── ...
├── img/
│   ├── base.png        ← plantilla OMR (obligatoria)
│   └── plantillas/     ← creada al guardar plantillas
├── logs/
│   └── omr_api.log     ← generado automáticamente al iniciar la API
└── ...
```

---

## Logs del servidor

La API genera un archivo de log en `logs/omr_api.log` automáticamente al iniciarse.  
Este archivo registra todos los eventos importantes:

| Evento | Nivel |
|---|---|
| Peticiones con error HTTP 4xx | `WARNING` |
| Errores internos HTTP 5xx | `ERROR` |
| Excepciones no manejadas | `ERROR` |
| Caída total del proceso | `CRITICAL` |
| Apagado por señal del sistema (Ctrl+C, systemd stop) | `WARNING` |

El log rota automáticamente al llegar a **10 MB** y conserva hasta **5 archivos** anteriores (`omr_api.log.1`, `omr_api.log.2`, ...).

!!! tip "Diagnóstico de caídas"
    Si el servidor se detiene de forma inesperada, revisa `logs/omr_api.log` — el motivo de la caída quedará registrado con fecha y hora exacta.

---

## Actualizar el servidor tras cambios en la API

Cada vez que se modifica el código y se sube al servidor, sigue estos pasos:

### 1. Descargar los cambios

```bash
cd LECTOR_OMR
git pull origin master
```

### 2. Instalar nuevas dependencias (si las hay)

```bash
venv\Scripts\activate        # Windows
# source venv/bin/activate   # Linux / macOS
pip install -r requirements.txt
```

### 3. Reiniciar el servidor

=== "Desarrollo (Windows)"

    Detén el proceso con `Ctrl+C` en la terminal donde está corriendo y vuelve a iniciarlo:

    ```powershell
    python app/api.py
    ```

=== "Producción (Linux con systemd)"

    ```bash
    sudo systemctl restart lector-omr
    ```

    Verifica que quedó corriendo:

    ```bash
    sudo systemctl status lector-omr
    ```

=== "Producción (Linux sin systemd)"

    Encuentra el proceso y mátalo, luego reinicia:

    ```bash
    pkill -f "api.py"
    nohup gunicorn -w 1 --threads 4 -b 127.0.0.1:5000 "app.api:app" &> logs/gunicorn.log &
    ```

### 4. Confirmar que el servidor está activo

```bash
curl http://localhost:5000/ping
```

```json
{ "ok": true, "mensaje": "OMR API activa" }
```

### 5. Revisar el log tras el reinicio

```bash
# Windows (PowerShell)
Get-Content logs\omr_api.log -Tail 20

# Linux / macOS
tail -20 logs/omr_api.log
```

!!! warning "Sin reinicio los cambios no aplican"
    Flask carga el código al iniciar. Si modificas `api.py` o cualquier otro módulo sin reiniciar el servidor, los cambios **no tendrán efecto** hasta el próximo reinicio.
