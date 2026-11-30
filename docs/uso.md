# Guía de uso

[Volver al inicio](../README.md)

## Procesar archivos

`POST /procesar` acepta uno o varios archivos, imágenes y PDF combinados. Cada página de un PDF genera un resultado independiente.

```bash
curl -X POST http://localhost:5000/procesar \
  -F "imagenes[]=@examen1.jpg" \
  -F "imagenes[]=@lote.pdf"
```

Ejemplo en Python:

```python
import requests

with open("examen.jpg", "rb") as f:
    r = requests.post("http://localhost:5000/procesar", files={"imagenes[]": f})

print(r.json())
```

### Recomendaciones de escaneo

- Escanee la hoja en orientación horizontal. Las imágenes verticales se rechazan.
- Incluya la hoja completa, sin recortes y con la menor inclinación posible.

## Procesamiento asíncrono

Recomendado para lotes grandes.

1. Envíe el trabajo. La respuesta incluye un `job_id`.

   ```bash
   curl -X POST http://localhost:5000/procesar_async -F "imagenes[]=@lote.pdf"
   ```

2. Consulte el estado hasta que sea `listo`, `error` o `cancelado`.

   ```bash
   curl http://localhost:5000/resultado/<job_id>
   ```

3. Si es necesario, cancele el trabajo.

   ```bash
   curl -X DELETE http://localhost:5000/resultado/<job_id>
   ```

## Calibración

Si la detección automática no coincide con la hoja, envíe el campo `calibracion` (JSON como texto). Los valores son desplazamientos en píxeles sobre una imagen de 1584 px de ancho.

### Global

Parte de las posiciones de la plantilla y les aplica el mismo desplazamiento. No usa detección automática.

```json
{ "offset_x": 5, "offset_y": -3 }
```

### Por bloques

Parte de las posiciones detectadas automáticamente y ajusta cada uno de los 4 bloques, de izquierda a derecha.

```json
{
  "bloques": [
    { "offset_x": 2, "offset_y": 0 },
    { "offset_x": -1, "offset_y": 2 },
    { "offset_x": 0, "offset_y": -1 },
    { "offset_x": 3, "offset_y": 1 }
  ],
  "codigo": { "offset_x": 1, "offset_y": 0 }
}
```

La clave `codigo` es opcional en ambos formatos. Si se omite, el formato global aplica al código el mismo desplazamiento y el formato por bloques no le aplica ninguno.

### Flujo recomendado

1. `POST /calibrar/preview` con una hoja de muestra para obtener la imagen y los puntos detectados.
2. Ajuste los puntos en el cliente y genere el JSON de calibración.
3. Verifique el resultado con `POST /calibrar/debug`.
4. Envíe el mismo JSON a `/procesar` o `/procesar_async`.

```bash
curl -X POST http://localhost:5000/procesar \
  -F "imagenes[]=@lote.pdf" \
  -F 'calibracion={"offset_x": 5, "offset_y": -3}'
```

## Línea de comandos

No requiere levantar la API. El resultado se imprime en formato JSON.

```bash
# Una imagen
python app/main.py ruta/examen.jpg

# Un PDF
python app/pdf_lector.py ruta/examenes.pdf

# Todos los PDF de la carpeta pdf/
python app/pdf_lector.py

# Guardar cada página renderizada en pdf/_debug/
python app/pdf_lector.py ruta/examenes.pdf --debug
```
