# Lector OMR

API REST para la lectura automática de hojas de respuestas OMR (Optical Mark Recognition). A partir de una imagen o un PDF escaneado, devuelve las respuestas marcadas y el código del estudiante en formato JSON.

## Contenido

| Documento | Descripción |
|---|---|
| [Instalación y despliegue](instalacion.md) | Entorno, producción, logs y actualización |
| [Guía de uso](uso.md) | API, línea de comandos y calibración |
| [Referencia de la API](api.md) | Endpoints, parámetros y respuestas |
| [Arquitectura](arquitectura.md) | Módulos, flujo de lectura y ajuste del motor |

## Inicio rápido

```bash
git clone https://github.com/B1H3L/LECTOR_OMR.git
cd LECTOR_OMR
python -m venv venv
source venv/bin/activate      # Windows: venv\Scripts\activate
pip install -r requirements.txt
python app/api.py --host 127.0.0.1
```

## Proyecto

[Código fuente](https://github.com/B1H3L/LECTOR_OMR) distribuido bajo la [licencia AGPL-3.0](https://github.com/B1H3L/LECTOR_OMR/blob/master/LICENSE).
