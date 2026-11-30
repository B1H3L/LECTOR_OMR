"""Lee hojas escaneadas comparándolas con una hoja base y sus zonas."""
import cv2
import numpy as np

from . import detector

UMBRAL_MARCA = 0.40      # fracción oscurecida para considerar pintada una burbuja
UMBRAL_DUDA = 0.18       # por debajo, la burbuja está vacía
OSCURECIDO = 0.25        # cuánto debe oscurecerse un píxel respecto a la base
CORRELACION_MINIMA = 0.30   # hojas correctas: desde 0.41; de otro diseño: hasta 0.09
CORRELACION_TRAMO = 0.20    # un tramo por debajo obliga a revisar la hoja
COINCIDENCIAS_MINIMAS = 15
FILAS_POR_TRAMO = 10
LADO_MAXIMO = 2600       # px del lado mayor de un escaneo


class ZonaNoValida(ValueError):
    """La configuración de una zona no permite leerla."""


def _preparar_zona(gris, zona, numero):
    r = detector.analizar_zona(gris, tuple(zona["caja"]))
    if r is None:
        raise ZonaNoValida(f"Zona {numero}: no hay burbujas.")
    bloques = []
    for xs in r["bloques"]:
        puntos = detector.rotar([(x, y) for y in r["filas"] for x in xs], r["angulo"])
        bloques.append(puntos.reshape(len(r["filas"]), len(xs), 2))

    if zona["tipo"] == "respuestas":
        columnas = {b.shape[1] for b in bloques}
        if columnas != {len(zona["opciones"])}:
            detectadas = " o ".join(map(str, sorted(columnas)))
            raise ZonaNoValida(f"Zona {numero}: hay {detectadas} columnas y "
                               f"{len(zona['opciones'])} opciones.")
    elif len(r["filas"]) > 10:
        raise ZonaNoValida(f"Zona {numero}: un código admite como máximo 10 filas.")
    return {**zona, "numero": numero, "bloques": bloques, "radio": r["radio"]}


class Base:
    """Hoja en blanco preparada para alinear y leer escaneos."""

    def __init__(self, gris, zonas):
        self.gris = gris
        self.zonas = [_preparar_zona(gris, z, i) for i, z in enumerate(zonas, 1)]
        # Las burbujas se excluyen al buscar puntos: son todas iguales
        mascara = np.full(gris.shape, 255, np.uint8)
        for zona in self.zonas:
            for bloque in zona["bloques"]:
                for x, y in bloque.reshape(-1, 2):
                    cv2.circle(mascara, (round(x), round(y)), round(1.5 * zona["radio"]), 0, -1)
        self.burbujas = np.concatenate(
            [b.reshape(-1, 2) for z in self.zonas for b in z["bloques"]]).astype(np.float64)
        self.sift = cv2.SIFT_create(nfeatures=8000, contrastThreshold=0.02)
        self.puntos, self.descriptores = self.sift.detectAndCompute(gris, mascara)


def alinear(base, gris):
    """Lleva el escaneo a las coordenadas de la base.

    Devuelve (imagen alineada, None) o (None, motivo del rechazo).
    """
    sin_alinear = None, "No se pudo alinear con la hoja base."
    if base.descriptores is None:
        return sin_alinear
    escala = min(1.0, 2200 / max(gris.shape))
    chico = cv2.resize(gris, None, fx=escala, fy=escala, interpolation=cv2.INTER_AREA)
    puntos, descriptores = base.sift.detectAndCompute(chico, None)
    if descriptores is None or len(puntos) < COINCIDENCIAS_MINIMAS:
        return sin_alinear
    pares = cv2.BFMatcher(cv2.NORM_L2).knnMatch(base.descriptores, descriptores, k=2)
    buenos = [p[0] for p in pares if len(p) == 2 and p[0].distance < 0.8 * p[1].distance]
    if len(buenos) < COINCIDENCIAS_MINIMAS:
        return sin_alinear
    origen = np.float32([puntos[m.trainIdx].pt for m in buenos]) / escala
    destino = np.float32([base.puntos[m.queryIdx].pt for m in buenos])
    H, validos = cv2.findHomography(origen, destino, cv2.USAC_MAGSAC, 3.0,
                                    maxIters=20000, confidence=0.999)
    if H is None or validos.sum() < COINCIDENCIAS_MINIMAS:
        return sin_alinear
    # Una burbuja fuera del escaneo se leería en blanco sin serlo
    try:
        en_escaneo = cv2.perspectiveTransform(base.burbujas[None], np.linalg.inv(H))[0]
    except np.linalg.LinAlgError:
        return sin_alinear
    limite = np.array(gris.shape[::-1]) - 1
    if np.any(en_escaneo < 0) or np.any(en_escaneo > limite):
        return None, ("Faltan burbujas en la imagen: está cortada o no es del mismo "
                      "formato que la hoja base.")
    alto, ancho = base.gris.shape
    return cv2.warpPerspective(gris, H, (ancho, alto), borderValue=255), None


def _aplanar(gris, radio):
    """Divide por el brillo del papel cercano para anular sombras y contraste."""
    lado = int(6 * radio) | 1
    nucleo = cv2.getStructuringElement(cv2.MORPH_RECT, (lado, lado))
    fondo = cv2.morphologyEx(gris, cv2.MORPH_CLOSE, nucleo)
    fondo = cv2.blur(fondo, (lado, lado)).astype(np.float32)
    return np.clip(gris.astype(np.float32) / np.maximum(fondo, 1), 0, 1.2)


def _ajustar_tramo(base_gris, hoja, puntos, radio):
    """Desplazamiento local que mejor superpone un tramo, y su correlación."""
    alto, ancho = base_gris.shape
    plano = puntos.reshape(-1, 2)
    x0, y0 = np.maximum(plano.min(axis=0) - 2 * radio, 0).astype(int)
    x1, y1 = np.minimum(plano.max(axis=0) + 2 * radio, (ancho, alto)).astype(int)
    paso = np.linalg.norm(puntos[0, 1] - puntos[0, 0]) if puntos.shape[1] > 1 else 4 * radio
    # La búsqueda no supera media separación para no saltar a la burbuja vecina
    margen = int(max(3, min(paso / 2 - 1, 10)))
    mx0, my0 = max(0, x0 - margen), max(0, y0 - margen)
    mx1, my1 = min(ancho, x1 + margen), min(alto, y1 + margen)
    mapa = cv2.matchTemplate(hoja[my0:my1, mx0:mx1], base_gris[y0:y1, x0:x1],
                             cv2.TM_CCOEFF_NORMED)
    _, valor, _, (dx, dy) = cv2.minMaxLoc(mapa)
    return (dx + mx0 - x0, dy + my0 - y0), float(valor), (x0, y0, x1, y1)


def _puntuar_tramo(base_gris, hoja, puntos, radio):
    """Fracción pintada de cada burbuja del tramo, su desplazamiento y correlación."""
    (dx, dy), correlacion, (x0, y0, x1, y1) = _ajustar_tramo(base_gris, hoja, puntos, radio)
    margen = int(6 * radio)
    alto, ancho = base_gris.shape
    ax0, ay0 = max(0, x0 - margen), max(0, y0 - margen)
    ax1, ay1 = min(ancho, x1 + margen), min(alto, y1 + margen)
    corrida = cv2.warpAffine(hoja, np.float32([[1, 0, -dx], [0, 1, -dy]]), (ancho, alto),
                             borderValue=255)
    esperado = _aplanar(base_gris[ay0:ay1, ax0:ax1], radio)
    real = _aplanar(corrida[ay0:ay1, ax0:ax1], radio)
    # El mínimo local tolera un píxel de desalineación en anillos y letras
    esperado = cv2.erode(esperado, np.ones((3, 3), np.uint8))
    medible = esperado > 0.55
    pintado = medible & (esperado - real > OSCURECIDO)

    interior = max(3, round(0.7 * radio))
    yy, xx = np.mgrid[-interior:interior + 1, -interior:interior + 1]
    disco = xx ** 2 + yy ** 2 <= interior ** 2
    puntajes = np.zeros(puntos.shape[:2])
    for indice in np.ndindex(puntajes.shape):
        cx, cy = np.round(puntos[indice]).astype(int) - (ax0, ay0)
        ventana = (slice(cy - interior, cy + interior + 1), slice(cx - interior, cx + interior + 1))
        if cy < interior or cx < interior or medible[ventana].shape != disco.shape:
            continue
        total = np.sum(medible[ventana] & disco)
        puntajes[indice] = np.sum(pintado[ventana] & disco) / max(total, 1)
    return puntajes, (dx, dy), correlacion


def clasificar(puntajes):
    """(índice elegido o None, estado) a partir de las burbujas de una pregunta."""
    orden = np.argsort(puntajes)[::-1]
    mejor = puntajes[orden[0]]
    segundo = puntajes[orden[1]] if len(orden) > 1 else 0.0
    if mejor < UMBRAL_DUDA:
        return None, "en_blanco"
    if segundo >= UMBRAL_MARCA:
        return None, "multiple"
    if mejor >= UMBRAL_MARCA and mejor - segundo >= 0.15:
        return int(orden[0]), "ok"
    return None, "dudosa"


def leer(base, gris, avisar=lambda paso, detalle="": None):
    """Lee un escaneo en escala de grises. Devuelve (resultado, imagen alineada).

    avisar(paso, detalle) se llama al empezar cada etapa.
    """
    avisar("alineando")
    exceso = max(gris.shape) / LADO_MAXIMO
    if exceso > 1:  # reducir antes de alinear evita perder anillos finos
        gris = cv2.resize(gris, None, fx=1 / exceso, fy=1 / exceso, interpolation=cv2.INTER_AREA)
    hoja, motivo = alinear(base, gris)
    if hoja is None:
        return {"estado": "rechazada", "motivo": motivo}, None

    respuestas, detalle, codigos, marcas, correlaciones = {}, {}, [], [], []
    cajas = {}  # rectángulo que ocupa cada pregunta en la imagen alineada

    def anotar(puntos, puntajes, estado, desplazamiento, radio):
        if estado == "en_blanco":
            return
        for punto, puntaje in zip(puntos, puntajes):
            if puntaje >= UMBRAL_DUDA and (estado != "ok" or puntaje >= UMBRAL_MARCA):
                x, y = punto + desplazamiento
                marcas.append([round(float(x), 1), round(float(y), 1),
                               round(float(radio), 1), estado])

    # Primero las respuestas y después los códigos
    for zona in sorted(base.zonas, key=lambda z: z["tipo"] != "respuestas"):
        if zona["tipo"] == "respuestas":
            total = sum(b.shape[0] for b in zona["bloques"])
            avisar("respuestas", f"preguntas {zona['primera']} a {zona['primera'] + total - 1}")
        else:
            avisar("codigo", f"zona {zona['numero']}")
        radio = zona["radio"]
        leidos = []  # por bloque: (puntos, puntajes, desplazamientos por fila)
        for bloque in zona["bloques"]:
            filas = bloque.shape[0]
            tramos = np.array_split(np.arange(filas), max(1, round(filas / FILAS_POR_TRAMO)))
            puntajes = np.zeros(bloque.shape[:2])
            corrimientos = np.zeros((filas, 2))
            for tramo in tramos:
                p, d, c = _puntuar_tramo(base.gris, hoja, bloque[tramo], radio)
                puntajes[tramo], corrimientos[tramo] = p, d
                correlaciones.append(c)
            leidos.append((bloque, puntajes, corrimientos))

        if zona["tipo"] == "respuestas":
            numero = zona["primera"]
            for bloque, puntajes, corrimientos in leidos:
                for fila in range(bloque.shape[0]):
                    elegido, estado = clasificar(puntajes[fila])
                    respuestas[numero] = None if elegido is None else zona["opciones"][elegido]
                    if estado != "ok":
                        detalle[numero] = estado
                    anotar(bloque[fila], puntajes[fila], estado, corrimientos[fila], radio)
                    centros = bloque[fila] + corrimientos[fila]
                    esquinas = [*(centros.min(axis=0) - radio), *(centros.max(axis=0) + radio)]
                    cajas[numero] = [round(float(v), 1) for v in esquinas]
                    numero += 1
        else:
            digitos = ""
            for bloque, puntajes, corrimientos in leidos:
                for columna in range(bloque.shape[1]):
                    elegido, estado = clasificar(puntajes[:, columna])
                    digitos += "?" if elegido is None else str(elegido)
                    if elegido is not None:
                        anotar(bloque[[elegido], columna], puntajes[[elegido], columna],
                               estado, corrimientos[elegido], radio)
                    elif estado != "en_blanco":
                        for fila in range(bloque.shape[0]):
                            anotar(bloque[[fila], columna], puntajes[[fila], columna],
                                   estado, corrimientos[fila], radio)
            codigos.append(digitos)

    confianza = float(np.median(correlaciones))
    if confianza < CORRELACION_MINIMA:
        return {"estado": "rechazada", "confianza": round(confianza, 2),
                "motivo": "La imagen no coincide con la hoja base."}, hoja

    tapada = min(correlaciones) < CORRELACION_TRAMO
    dudas = tapada or any(v != "en_blanco" for v in detalle.values()) \
        or any("?" in c for c in codigos)
    return {"estado": "revisar" if dudas else "ok",
            "motivo": "Una parte de la hoja no coincide bien con la base." if tapada else None,
            "confianza": round(confianza, 2),
            "codigo": " ".join(codigos) if codigos else None,
            "respuestas": respuestas,
            "detalle": detalle,
            "marcas": marcas,
            "cajas": cajas}, hoja
