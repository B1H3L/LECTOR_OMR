"""Plantillas guardadas en img/plantillas."""
import json
import logging
import threading
from collections import OrderedDict
from pathlib import Path

import cv2
import numpy as np

from . import lector

CARPETA = Path(__file__).resolve().parents[2] / "img" / "plantillas"
MAX_PREPARADAS = 5

log = logging.getLogger(__name__)

_preparadas = OrderedDict()  # lector.Base ya calculadas
_candado = threading.Lock()


def listar():
    """{id: (nombre, carpeta, config)} de las plantillas legibles."""
    resultado = {}
    for ruta in sorted(CARPETA.glob("*/config.json")):
        try:
            config = json.loads(ruta.read_text(encoding="utf-8"))
            resultado[ruta.parent.name] = (config["nombre"], ruta.parent, config)
        except (OSError, ValueError, KeyError):
            log.warning("Plantilla ilegible: %s", ruta)
    return resultado


def preparar(identificador):
    """lector.Base de una plantilla guardada, o None si no existe."""
    entrada = listar().get(identificador)
    if entrada is None:
        return None
    _, carpeta, config = entrada
    imagen = carpeta / "base.png"
    # Las fechas invalidan la copia en memoria al sobrescribir la plantilla
    firma = (identificador, (carpeta / "config.json").stat().st_mtime_ns,
             imagen.stat().st_mtime_ns)
    with _candado:
        base = _preparadas.get(firma)
        if base is None:
            # cv2.imread falla en Windows con tildes en la ruta
            img = cv2.imdecode(np.fromfile(imagen, np.uint8), cv2.IMREAD_COLOR)
            if img is None:
                raise ValueError("La imagen de la plantilla está dañada.")
            base = lector.Base(cv2.cvtColor(img, cv2.COLOR_BGR2GRAY), config["zonas"])
            _preparadas[firma] = base
            while len(_preparadas) > MAX_PREPARADAS:
                _preparadas.popitem(last=False)
    return base
