"""Busca burbujas dentro de una zona, ajustando radio y distancia."""
import cv2
import numpy as np


def candidatos(gris):
    """Contornos redondos de la zona como (x, y, radio)."""
    binaria = cv2.adaptiveThreshold(
        gris, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 35, 10)
    contornos, _ = cv2.findContours(binaria, cv2.RETR_LIST, cv2.CHAIN_APPROX_NONE)
    salida = []
    for c in contornos:
        x, y, w, h = cv2.boundingRect(c)
        if not (8 <= w <= 100 and 8 <= h <= 100 and 0.8 <= w / h <= 1.25):
            continue
        envolvente = cv2.contourArea(cv2.convexHull(c))
        elipse = np.pi * (w - 1) * (h - 1) / 4
        if not (0.85 <= envolvente / elipse <= 1.12):
            continue
        if cv2.contourArea(c) / envolvente < 0.85:
            continue
        salida.append((x + (w - 1) / 2, y + (h - 1) / 2, (w + h - 2) / 4))
    return salida


def radio_dominante(cands):
    """Radio más repetido; entre frecuencias parecidas, el mayor."""
    radios = np.array([r for _, _, r in cands])
    conteo = np.array([np.sum(np.abs(radios - r) <= 0.15 * r) for r in radios])
    return float(np.median(radios[conteo >= 0.7 * conteo.max()]))


def agrupar(valores, tolerancia):
    """Agrupa valores cercanos; devuelve (centro, cantidad) por grupo."""
    grupos = []
    for v in sorted(valores):
        if grupos and v - grupos[-1][-1] <= tolerancia:
            grupos[-1].append(v)
        else:
            grupos.append([v])
    return [(float(np.median(g)), len(g)) for g in grupos]


def rotar(puntos, grados):
    a = np.radians(grados)
    return np.asarray(puntos) @ np.array([[np.cos(a), np.sin(a)], [-np.sin(a), np.cos(a)]])


def inclinacion(puntos, radio):
    """Ángulo en el que filas y columnas quedan mejor concentradas."""
    def concentracion(angulo):
        rectos = rotar(puntos, -angulo)
        total = 0
        for eje in rectos.T:
            bordes = np.arange(eje.min(), eje.max() + radio, radio / 2)
            total += np.sum(np.histogram(eje, bordes)[0] ** 2)
        return total

    angulos = sorted(np.arange(-50, 51) / 10, key=abs)
    return float(max(angulos, key=concentracion))


def analizar_zona(gris, zona):
    """Devuelve burbujas, bloques, filas, grilla, radio y ángulo de una zona."""
    x0, y0, x1, y1 = zona
    cands = candidatos(gris[y0:y1, x0:x1])
    if not cands:
        return None
    radio = radio_dominante(cands)

    burbujas = []
    for x, y, r in sorted(cands, key=lambda c: abs(c[2] - radio)):
        if abs(r - radio) > 0.25 * radio:
            continue
        if all(np.hypot(x - a, y - b) > radio for a, b in burbujas):
            burbujas.append((x, y))
    burbujas = [(x + x0, y + y0) for x, y in burbujas]

    angulo = inclinacion(burbujas, radio)
    rectos = rotar(burbujas, -angulo)

    # Se descartan columnas y filas con pocas burbujas (números, texto)
    ejes = []
    for eje in (0, 1):
        grupos = agrupar(rectos[:, eje], 0.6 * radio)
        minimo = 0.5 * max(n for _, n in grupos)
        ejes.append([round(c) for c, n in grupos if n >= minimo])
    xs, ys = ejes

    bloques = [xs[:1]]
    paso = np.median(np.diff(xs)) if len(xs) > 1 else 0
    for anterior, x in zip(xs, xs[1:]):
        if x - anterior > 1.5 * paso:
            bloques.append([])
        bloques[-1].append(x)

    grilla = rotar([(x, y) for x in xs for y in ys], angulo)
    return {"burbujas": burbujas, "bloques": bloques, "filas": ys,
            "grilla": [tuple(p) for p in np.round(grilla).astype(int)],
            "radio": radio, "angulo": angulo}
