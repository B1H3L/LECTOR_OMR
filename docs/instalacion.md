# Instalación y despliegue

[Volver al inicio](../README.md)

## Requisitos

| Requisito | Detalle |
|---|---|
| Python | 3.9 o superior |
| Sistema operativo | Windows, Linux o macOS |
| Plantilla | `img/base.png`, incluida en el repositorio |

## Instalación

```bash
git clone https://github.com/B1H3L/LECTOR_OMR.git
cd LECTOR_OMR
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
```

La API no arranca si falta `img/base.png` o si no se puede detectar su grilla. Para usar otra hoja, consulte [Adaptar la plantilla](arquitectura.md#adaptar-la-plantilla).

## Ejecución en desarrollo

```bash
python app/api.py
```

| Opción | Valor por defecto | Descripción |
|---|---|---|
| `--host` | `0.0.0.0` | Interfaz de escucha |
| `--port` | `5000` | Puerto |
| `--debug` | desactivado | Modo de depuración de Flask. Solo para uso local |

Compruebe que el servidor responde:

```bash
curl http://localhost:5000/ping
```

```json
{ "ok": true, "mensaje": "OMR API activa" }
```

## Producción (Linux)

`gunicorn` se instala con `requirements.txt` en Linux y macOS. Ejecute desde la raíz del repositorio:

```bash
gunicorn -w 1 --threads 4 -b 127.0.0.1:5000 app.api:app
```

> [!IMPORTANT]
> Use un solo proceso (`-w 1`). Los trabajos asíncronos y las conversiones se guardan en memoria, por lo que con varios procesos las consultas a `/resultado/{job_id}` pueden responder 404.

Coloque un proxy inverso (por ejemplo, nginx) delante del servicio para añadir autenticación, HTTPS y límite de tamaño de petición.

## Actualización

```bash
git pull
pip install -r requirements.txt
```

Reinicie el servicio para aplicar los cambios.

## Logs

La API escribe en la consola y en `logs/omr_api.log`. El archivo rota al alcanzar 10 MB y conserva 5 copias.

| Evento | Nivel |
|---|---|
| Respuesta HTTP 4xx | `WARNING` |
| Respuesta HTTP 5xx | `ERROR` |
| Excepción no controlada en una petición | `ERROR` |
| Caída del proceso | `CRITICAL` |
| Apagado por señal | `WARNING` |
