import cv2
import numpy as np
import json
from pathlib import Path

BASE_DIR  = Path(__file__).resolve().parent.parent
IMG_DIR   = BASE_DIR / "img"
PLANTILLA = IMG_DIR / "base.png"

class OrientacionErronea(Exception):
    """La imagen parece estar rotada respecto a la orientacion esperada."""
    def __init__(self, angulo):
        self.angulo = angulo
        super().__init__(f"Imagen rotada {angulo}\u00b0")


ANCHO_OBJ      = 1584     # ancho al que se normalizan todas las imagenes
N_FILAS        = 30
OPTIONS        = "12345"
DIFF_THR       = 0.22     # fraccion minima de pixeles "marca" en la burbuja
DIFF_DELTA     = 0.10     # diferencia minima entre top1 y top2
HEADER_FILL_THR = 0.43    # para descartar filas no-respuesta del grid
AVG_R          = 6        # radio de lectura de burbujas (px en imagen 1584px)


# ---------- utilidades comunes ----------

def _redim(img):
    h, w = img.shape[:2]
    if w == ANCHO_OBJ:
        return img
    escala = ANCHO_OBJ / w
    return cv2.resize(img, (ANCHO_OBJ, round(h * escala)),
                      interpolation=cv2.INTER_AREA)


def _agrupar_1d(valores, tolerancia):
    clusters = []
    for v in sorted(valores):
        ok = False
        for c in clusters:
            if abs(v - sum(c) / len(c)) < tolerancia:
                c.append(v)
                ok = True
                break
        if not ok:
            clusters.append([v])
    return sorted(round(sum(c) / len(c)) for c in clusters)


def _bloque_principal(centros, max_gap=35):
    if not centros:
        return centros
    s = sorted(centros)
    mejor, actual = [s[0]], [s[0]]
    for prev, curr in zip(s, s[1:]):
        if curr - prev <= max_gap:
            actual.append(curr)
        else:
            if len(actual) > len(mejor):
                mejor = actual
            actual = [curr]
    return mejor if len(mejor) >= len(actual) else actual


def _detectar_circulos(img):
    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY) if img.ndim == 3 else img
    blur = cv2.GaussianBlur(gray, (5, 5), 1)
    circles = cv2.HoughCircles(
        blur, cv2.HOUGH_GRADIENT, dp=1.2,
        minDist=20, param1=60, param2=18,
        minRadius=4, maxRadius=14
    )
    if circles is None:
        return []
    return [(int(x), int(y), int(r)) for x, y, r in np.round(circles[0]).astype(int)]


# ---------- alineacion por grid ----------

def _puntos_referencia(secs, ys_grid):
    return np.float32([
        [secs[0][0],  ys_grid[0]],
        [secs[3][4],  ys_grid[0]],
        [secs[0][0],  ys_grid[-1]],
    ])

def _estimar_afin(secs_p, ys_p, secs_r, ys_r):
    """Affine template→scan usando 4 bloques × 5 cols × 2 filas (40 pts, RANSAC).
    Reduce error acumulativo en B3 vs getAffineTransform(3 pts)."""
    n = min(len(secs_p), len(secs_r))
    src, dst = [], []
    for ri in [0, len(ys_p) - 1]:
        yp = ys_p[ri]
        yr = ys_r[min(ri, len(ys_r) - 1)]
        for bi in range(n):
            nc = min(len(secs_p[bi]), len(secs_r[bi]))
            for ci in range(nc):
                src.append([secs_p[bi][ci], yp])
                dst.append([secs_r[bi][ci], yr])
    M, _ = cv2.estimateAffine2D(np.float32(src), np.float32(dst),
                                method=cv2.RANSAC, ransacReprojThreshold=5.0)
    if M is None:
        pts_p = _puntos_referencia(secs_p, ys_p)
        pts_r = _puntos_referencia(secs_r, ys_r)
        M = cv2.getAffineTransform(pts_p, pts_r)
    return M


# def _alinear_plantilla_a_respuesta(plantilla_gray, pts_plantilla,
#                                    pts_respuesta, shape_destino):
#     M = cv2.getAffineTransform(pts_plantilla, pts_respuesta)
#     h, w = shape_destino
#     return cv2.warpAffine(
#         plantilla_gray, M, (w, h),
#         flags=cv2.INTER_LINEAR,
#         borderMode=cv2.BORDER_REPLICATE
#     )


# ---------- preprocesamiento del scan ----------

_clahe = cv2.createCLAHE(clipLimit=2.5, tileGridSize=(8, 8))

def _normalizar_scan(gray):
    """CLAHE: normaliza contraste local del scan.
    Hace que marcas débiles (ej. JPEG lovepdf) produzcan diff más fuerte."""
    return _clahe.apply(gray)


_CAJA_RESP = (800, 235, 1460, 940)   # grilla de respuestas en coords de plantilla (x0, y0, x1, y1)


def _ajuste_brillo(pa, gray, caja, M):
    """(a, b) tal que gray ~ a*pa + b sobre la caja, ajuste lineal robusto (descarta el
    10% de peores residuos, que son las marcas). CLAHE estira el contraste del scan distinto
    que el de la plantilla: en scans muy blancos las franjas grises quedan ~60 niveles mas
    oscuras que en la plantilla, mas que el umbral de marca (40), y filas enteras salian
    marcadas. Devuelve (1, 0) si no se puede ajustar."""
    h, w = gray.shape
    x0, y0, x1, y1 = caja
    pts = cv2.transform(np.float32([[[x0, y0], [x1, y0], [x0, y1], [x1, y1]]]), M)[0]
    X0, Y0 = max(0, int(pts[:, 0].min())), max(0, int(pts[:, 1].min()))
    X1, Y1 = min(w, int(pts[:, 0].max())), min(h, int(pts[:, 1].max()))
    if X1 - X0 < 20 or Y1 - Y0 < 20:
        return 1.0, 0.0
    p = pa[Y0:Y1:2, X0:X1:2].astype(np.float32).ravel()
    g = gray[Y0:Y1:2, X0:X1:2].astype(np.float32).ravel()
    keep = np.ones(p.size, bool)
    try:
        for _ in range(3):
            a, b = np.polyfit(p[keep], g[keep], 1)
            res = np.abs(g - (a * p + b))
            keep = res <= np.percentile(res, 90)
    except (np.linalg.LinAlgError, ValueError):
        return 1.0, 0.0
    if not (0.3 <= a <= 4.0):
        return 1.0, 0.0
    return float(a), float(b)


def _marcas_desplazadas(plantilla_gray, M, gray, sh=1, caja=_CAJA_RESP):
    """Mascaras de marca (plantilla - scan) con la plantilla movida +-sh px.
    El anillo de una burbuja vacia mal alineado 1-2 px aparece como 'marca';
    una marca real aparece en todos los desplazamientos. Ver _score_burbuja.
    `caja` (coords de plantilla) es la zona donde se iguala el brillo plantilla-scan."""
    h, w = gray.shape
    pl = _normalizar_scan(plantilla_gray)   # misma normalizacion que el scan
    pa0 = cv2.warpAffine(pl, M, (w, h), flags=cv2.INTER_LINEAR,
                         borderMode=cv2.BORDER_REPLICATE)
    a, b = _ajuste_brillo(pa0, gray, caja, M)
    pl = np.clip(pl.astype(np.float32) * a + b, 0, 255).astype(np.uint8)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    out = []
    for dx in range(-sh, sh + 1):
        for dy in range(-sh, sh + 1):
            M2 = M.copy()
            M2[0, 2] += dx
            M2[1, 2] += dy
            pa = cv2.warpAffine(pl, M2, (w, h), flags=cv2.INTER_LINEAR,
                                borderMode=cv2.BORDER_REPLICATE)
            _, m = cv2.threshold(cv2.subtract(pa, gray), 40, 255, cv2.THRESH_BINARY)
            out.append(cv2.morphologyEx(m, cv2.MORPH_OPEN, kernel))
    return out


def _marca_simple(plantilla_gray, M, gray):
    """Mascara de marca original (plantilla cruda - scan, un solo alineado). Se usa
    solo para leer el CODIGO, que no pasa por el esquema de desplazamientos."""
    h, w = gray.shape
    pa = cv2.warpAffine(plantilla_gray, M, (w, h), flags=cv2.INTER_LINEAR,
                        borderMode=cv2.BORDER_REPLICATE)
    _, m = cv2.threshold(cv2.subtract(pa, gray), 40, 255, cv2.THRESH_BINARY)
    kernel = cv2.getStructuringElement(cv2.MORPH_ELLIPSE, (3, 3))
    return cv2.morphologyEx(m, cv2.MORPH_OPEN, kernel)


def _score_burbuja(marcas, cx, cy, r):
    """Fraccion rellena de la burbuja: minimo entre los desplazamientos."""
    r = max(r, 4)
    mask = np.zeros((2 * r + 1, 2 * r + 1), np.uint8)
    cv2.circle(mask, (r, r), r, 255, -1)
    total = cv2.countNonZero(mask)
    y0, x0 = cy - r, cx - r
    if y0 < 0 or x0 < 0:
        return 0.0
    filled = min(cv2.countNonZero(cv2.bitwise_and(m[y0:y0 + 2 * r + 1, x0:x0 + 2 * r + 1], mask))
                 for m in marcas)
    return filled / total if total else 0.0


# ---------- calibracion de grid ----------

def _elegir_bloques(cands):
    """Elige 4 grupos de 5 columnas sin solapar. Los bloques del formulario estan
    equiespaciados: se exige separacion de inicios regular y gana la combinacion con
    mas circulos detectados (evita tomar B..E + numero de pregunta del bloque
    siguiente, que Hough detecta como circulo, en vez de A..E)."""
    from itertools import combinations
    # Primero separacion casi perfecta (los bloques reales dan var < 5); el umbral laxo
    # queda de respaldo. Con solo var <= 100 ganaba una combinacion irregular con mas
    # circulos (dos bloques corridos una columna, var ~95) sobre la correcta.
    for max_var in (36, 100):
        mejor, mejor_k = None, None
        for combo in combinations(cands, 4):
            idx = set()
            for _, _, i, _ in combo:
                idx |= set(range(i, i + 5))
            if len(idx) < 20:
                continue
            gs = sorted((c[3] for c in combo), key=lambda g: g[0])
            sep = [gs[k + 1][0] - gs[k][0] for k in range(3)]
            if min(sep) < 100:
                continue
            var = float(np.var(sep))
            if var > max_var:
                continue
            k = (sum(c[0] for c in combo), var)
            if mejor_k is None or k < mejor_k:
                mejor, mejor_k = gs, k
        if mejor is not None:
            return mejor
    return None


def _calibrar_grid(img_color, thresh):
    todos = _detectar_circulos(img_color)
    if not todos:
        return None

    x_todos  = _agrupar_1d([b[0] for b in todos], 14)
    conteo_x = {cx: sum(1 for b in todos if abs(b[0] - cx) <= 14) for cx in x_todos}

    cands = []
    for i in range(len(x_todos) - 4):
        g  = x_todos[i:i + 5]
        gp = [g[j + 1] - g[j] for j in range(4)]
        if all(14 <= x <= 40 for x in gp):
            cands.append((-min(conteo_x.get(c, 0) for c in g),
                          float(np.var(gp)), i, g))
    cands.sort()

    secs = _elegir_bloques(cands)
    if secs is None:
        return None

    xmin, xmax = secs[0][0] - 20, secs[-1][-1] + 20
    cg = [(x, y, r) for x, y, r in todos if xmin <= x <= xmax]
    if not cg:
        return None
    avg_r = max(6, round(np.mean([r for _, _, r in cg])))

    zo = sorted(cg, key=lambda b: b[1])
    fr = []
    for b in zo:
        ok = False
        for f in fr:
            if abs(b[1] - sum(c[1] for c in f) / len(f)) < 16:
                f.append(b); ok = True; break
        if not ok:
            fr.append([b])

    fv = sorted([f for f in fr if len(f) >= 3],
                key=lambda f: sum(b[1] for b in f) / len(f))

    def _fila_score(f):
        s = 0.0
        for x, y, r in f:
            mask = np.zeros(thresh.shape, np.uint8)
            cv2.circle(mask, (x, y), max(r, 4), 255, -1)
            s += cv2.countNonZero(cv2.bitwise_and(thresh, thresh, mask=mask)) \
                 / max(1, cv2.countNonZero(mask))
        return s / len(f)

    def _bloques_cubiertos(f):
        """Bloques con >=3 de sus 5 columnas con circulo en la fila. Una fila de respuestas
        cubre los 4; el texto del titulo (letras que Hough toma por circulos) cubre 1-2."""
        n = 0
        for sec in secs:
            if sum(1 for cx in sec if any(abs(b[0] - cx) <= 8 for b in f)) >= 3:
                n += 1
        return n

    n_min_resp = len(secs) * 4
    min_bloques = max(2, len(secs) - 1)
    # Una fila densa (>= n_min_resp circulos) es de respuestas aunque tenga burbujas
    # rellenas, que Hough no detecta y bajan los bloques cubiertos. El filtro de bloques
    # solo aplica a las filas ralas (texto del titulo).
    fre = [f for f in fv
           if len(f) >= n_min_resp
           or (_fila_score(f) < HEADER_FILL_THR and _bloques_cubiertos(f) >= min_bloques)]
    if not fre:
        return None

    ys = [round(sum(b[1] for b in f) / len(f)) for f in fre]
    yb = _bloque_principal(ys, 60)
    ymn, ymx = yb[0], yb[-1]
    fre = [f for f, yc in zip(fre, ys) if ymn <= yc <= ymx]
    if len(fre) < 2:
        return None

    ys_d = sorted(round(sum(b[1] for b in f) / len(f)) for f in fre)
    gp2  = [ys_d[i + 1] - ys_d[i] for i in range(len(ys_d) - 1)]
    mg   = min(gp2)
    ug   = [g for g in gp2 if g <= 2 * mg]
    sp   = float(np.median(ug)) if ug else float(np.median(gp2))
    y0   = ys_d[0]
    # Ajuste lineal sobre todas las filas detectadas: la mediana de saltos enteros
    # (22 vs 21.7 real) acumula ~8 px de deriva al llegar a la fila 30.
    # Indice por salto acumulado entre filas contiguas: round((y - y0) / sp) respecto de la
    # primera acumula el error de `sp` (21.0 vs 21.6 real) y a mitad de tabla se salta una fila.
    idx = [0]
    for g in gp2:
        idx.append(idx[-1] + max(1, round(g / sp)))
    if len(set(idx)) >= 5:
        sp, y0 = np.polyfit(idx, ys_d, 1)
    ys_grid = [round(y0 + i * sp) for i in range(N_FILAS)]
    return secs, ys_grid, avg_r


def _validar_grid(secs_r, ys_r, secs_p, ys_p):
    """Corrige errores comunes de _calibrar_grid:
    - Filas extra detectadas encima del area de respuestas (Y inicio muy alto)
    - Posicion incorrecta de cualquier bloque en X (usa el resto como referencia confiable)
    """
    n = len(secs_p)
    if len(secs_r) != n or len(ys_r) < 5:
        return secs_r, ys_r

    # 1. Corregir Y: si hay filas extra arriba del area de respuestas
    step_r = float(np.median([ys_r[i + 1] - ys_r[i] for i in range(min(5, len(ys_r) - 1))]))
    if step_r > 0:
        idx0 = min(range(len(ys_r)), key=lambda k: abs(ys_r[k] - ys_p[0]))
        if idx0 > 0 and abs(ys_r[idx0] - ys_p[0]) <= step_r:
            ys_r = [round(ys_r[idx0] + i * step_r) for i in range(N_FILAS)]

    # 2. Corregir cualquier bloque cuyo offset X se aleje de la mediana de los demas
    # (lineal en X: el scan puede tener otra escala que la plantilla, no solo desplazamiento)
    secs_r = list(secs_r)
    for i in range(n):
        idx_o = [j for j in range(n) if j != i]
        if len(idx_o) < 2:
            continue
        px = [secs_p[j][0] for j in idx_o]
        rx = [secs_r[j][0] for j in idx_o]
        a, b = np.polyfit(px, rx, 1)
        expected_bi = round(a * secs_p[i][0] + b)
        if abs(secs_r[i][0] - expected_bi) > 12:
            b_steps = [np.median([secs_r[j][k + 1] - secs_r[j][k] for k in range(4)])
                       for j in range(n) if j != i]
            b_step = round(float(np.median(b_steps)))
            secs_r[i] = [expected_bi + j * b_step for j in range(5)]

    return secs_r, ys_r


# ---------- deteccion grid CODIGO ----------

# Coordenadas del grid CODIGO en la plantilla (base.png redimensionada a 1584).
CODIGO_XS_PLANTILLA = [289, 313, 338, 362, 386, 411, 435, 459]
CODIGO_YS_PLANTILLA = [341, 367, 393, 418, 443, 469, 494, 519, 544, 571]


_TPL_CODIGO = None
_TPL_CODIGO_BOX = (275, 329, 473, 585)   # x0, y0, x1, y1: solo burbujas (sin casillas manuscritas)
_TPL_CODIGO_MIN_SCORE = 0.30


def _tpl_codigo():
    """Recorte del bloque de burbujas del CODIGO en la plantilla (cacheado)."""
    global _TPL_CODIGO
    if _TPL_CODIGO is None:
        p = cv2.imread(str(PLANTILLA))
        if p is None:
            return None
        gray = cv2.cvtColor(_redim(p), cv2.COLOR_BGR2GRAY)
        x0, y0, x1, y1 = _TPL_CODIGO_BOX
        _TPL_CODIGO = gray[y0:y1, x0:x1].copy()
    return _TPL_CODIGO


def _anclar_codigo(img_color):
    """Desplazamiento (dx, dy) del bloque CODIGO del scan vs la plantilla, por template
    matching. No depende de la afin de respuestas (que no encaja con este bloque) ni de
    Hough (que detecta la caligrafia como circulos y corre y0 una fila). None si falla."""
    tpl = _tpl_codigo()
    if tpl is None:
        return None
    gray = cv2.cvtColor(img_color, cv2.COLOR_BGR2GRAY) if img_color.ndim == 3 else img_color
    h, w = gray.shape[:2]
    sx1, sy1 = int(w * 0.48), int(h * 0.75)
    if sx1 < tpl.shape[1] or sy1 < tpl.shape[0]:
        return None
    res = cv2.matchTemplate(gray[:sy1, :sx1], tpl, cv2.TM_CCOEFF_NORMED)
    _, score, _, loc = cv2.minMaxLoc(res)
    if score < _TPL_CODIGO_MIN_SCORE:
        return None
    return loc[0] - _TPL_CODIGO_BOX[0], loc[1] - _TPL_CODIGO_BOX[1]


def _top_recuadro_azul(img_color, cod_xs, y_desde, umbral=25, sostenido=8):
    """Y donde empieza el recuadro azul de las burbujas del CODIGO (fondo blanco encima,
    franjas azules dentro: azul - rojo salta de ~5 a ~50). None si el scan es de grises o
    no hay un salto claro."""
    if img_color.ndim != 3:
        return None
    x0, x1 = max(0, cod_xs[0] - 12), min(img_color.shape[1], cod_xs[-1] + 12)
    azul = img_color[:, x0:x1, 0].astype(np.float32) - img_color[:, x0:x1, 2].astype(np.float32)
    prof = cv2.blur(azul.mean(axis=1).reshape(-1, 1), (1, 5)).ravel()
    for y in range(max(0, int(y_desde)), min(len(prof) - sostenido - 120, int(y_desde) + 160)):
        if prof[y] >= umbral and prof[y:y + sostenido].min() >= umbral and prof[y + 8:y + 120].mean() >= umbral:
            return y
    return None


def _detectar_codigo_grid(img_color, hint_xs=None, hint_ys=None):
    h, w = img_color.shape[:2]
    # Ancla por plantilla: sustituye al hint del llamador (derivado de la grilla de respuestas)
    anc = _anclar_codigo(img_color)
    y0_pred = None
    if anc is not None:
        hint_xs = [x + anc[0] for x in CODIGO_XS_PLANTILLA]
        hint_ys = [y + anc[1] for y in CODIGO_YS_PLANTILLA]
        y0_pred = hint_ys[0]
    if hint_ys is not None:
        y0 = max(0, int(min(hint_ys)) - 30)
        y1 = min(h, int(max(hint_ys)) + 30)
    else:
        y0, y1 = 0, int(h * 0.65)
    if hint_xs is not None:
        x0 = max(0, int(min(hint_xs)) - 25)
        x1 = min(w, int(max(hint_xs)) + 25)
    else:
        x0, x1 = 0, int(w * 0.48)

    roi = img_color[y0:y1, x0:x1]
    todos_roi = _detectar_circulos(roi)
    todos = [(x + x0, y + y0, r) for x, y, r in todos_roi]
    if len(todos) < 30:
        return None

    def _agr(vals, tol=10):
        clusters = []
        for v in sorted(vals):
            ok = False
            for c in clusters:
                if abs(v - sum(c) / len(c)) < tol:
                    c.append(v); ok = True; break
            if not ok:
                clusters.append([v])
        return sorted(round(sum(c) / len(c)) for c in clusters)

    #  Tomar solo columnas X que tengan >=7 circulos (descarta texto/ruido).
    xs_all = _agr([b[0] for b in todos], 8)
    xs_dens = []  # [(cx, n_filas, [ys])]
    for cx in xs_all:
        ys_c = _agr([b[1] for b in todos if abs(b[0] - cx) <= 10], 10)
        if len(ys_c) >= 7:
            xs_dens.append((cx, len(ys_c), ys_c))

    #  Buscar 8 columnas con espaciado uniforme.
    xs_dens.sort(key=lambda t: t[0])

    if len(xs_dens) < 8:
        return None

    mejor = None

    if len(xs_dens) <= 13:
        from itertools import combinations as _combs
        for combo in _combs(xs_dens, 8):
            xs_g = [t[0] for t in combo]
            gaps = [xs_g[j + 1] - xs_g[j] for j in range(7)]
            if not (all(14 <= d <= 35 for d in gaps) and max(gaps) - min(gaps) < 10):
                continue
            var = float(np.var(gaps))
            score = (-sum(t[1] for t in combo), var)
            if mejor is None or score < mejor[0]:
                mejor = (score, list(combo))
    else:
        filt = []
        for t in xs_dens:
            if filt and (t[0] - filt[-1][0]) < 20:
                if t[1] > filt[-1][1]:
                    filt[-1] = t
            else:
                filt.append(t)

        for i in range(len(filt) - 7):
            g = filt[i:i + 8]
            xs_g = [t[0] for t in g]
            gaps = [xs_g[j + 1] - xs_g[j] for j in range(7)]
            if not (all(14 <= d <= 35 for d in gaps) and max(gaps) - min(gaps) < 10):
                continue
            var = float(np.var(gaps))
            score = (-sum(t[1] for t in g), var)
            if mejor is None or score < mejor[0]:
                mejor = (score, g)

    if mejor is None:
        return None

    g = mejor[1]
    cod_xs = [t[0] for t in g]

    # Estimar paso vertical (sp) desde gaps internos de las 8 columnas.
    gaps_pool = []
    for cx in cod_xs:
        ys_c = sorted(b[1] for b in todos if abs(b[0] - cx) <= 10)
        for k in range(len(ys_c) - 1):
            d = ys_c[k + 1] - ys_c[k]
            if 18 <= d <= 32:
                gaps_pool.append(d)
    if len(gaps_pool) < 5:
        return None
    sp = float(np.median(gaps_pool))

    # Reunir Y por columna (set).
    ys_set_por_col = []
    for cx in cod_xs:
        ys_set_por_col.append(sorted(b[1] for b in todos if abs(b[0] - cx) <= 10))

    if not any(ys_set_por_col):
        return None
    y_min = min(min(s) for s in ys_set_por_col if s)
    y_max = max(max(s) for s in ys_set_por_col if s)

    def _hay_circulo(ci, y, tol=7):
        return any(abs(yy - y) <= tol for yy in ys_set_por_col[ci])

    # Probar y0 en pasos de 1 px y contar matches en grid 8x10.
    mejor_y0 = None
    rango = range(int(y_min) - 5, int(y_max - 9 * sp) + 6)
    if y0_pred is not None:
        # y0 solo puede ser la fila 0 real: +-media fila alrededor del ancla.
        rango = range(int(y0_pred - sp / 2), int(y0_pred + sp / 2) + 1)
    top = _top_recuadro_azul(img_color, cod_xs, y_min - 40)
    if top is not None:
        # La fila 0 queda justo bajo el borde del recuadro. Sin esto, la caligrafia de
        # encima (que Hough toma por circulos) empata con la fila 0 y se corre una fila.
        rango = range(int(top + 0.25 * sp), int(top + 0.95 * sp) + 1)
    for y0_int in rango:
        hits = 0
        for k in range(10):
            yk = y0_int + k * sp
            for ci in range(8):
                if _hay_circulo(ci, yk):
                    hits += 1
        if mejor_y0 is None or hits > mejor_y0[0]:
            mejor_y0 = (hits, y0_int)

    if mejor_y0 is None or mejor_y0[0] < 40:
        return None

    y0 = mejor_y0[1]
    ys_grid = [round(y0 + k * sp) for k in range(10)]

    avg_r = max(4, round(float(np.mean([b[2] for b in todos]))))
    return cod_xs, ys_grid, avg_r


def _leer_codigo(img, gray, plantilla_gray, marcas_cod, cod_xs, cod_ys, cod_r, anclar):
    """Lee los 8 digitos del CODIGO. Con anclar=True la plantilla se alinea con el bloque
    del codigo (template matching) en vez de usar la afin de las respuestas: esa afin deja
    ruido de fondo alto (0.2-0.35) y las marcas debiles caian bajo el umbral ('?')."""
    marcas, r = [marcas_cod], cod_r
    if anclar:
        anc = _anclar_codigo(img)
        if anc is not None:
            M = np.float32([[1, 0, anc[0]], [0, 1, anc[1]]])
            marcas = _marcas_desplazadas(plantilla_gray, M, gray, caja=_TPL_CODIGO_BOX)
            r = AVG_R

    digitos = []
    for cx in cod_xs:
        scores_d = [_score_burbuja(marcas, cx, cy, r) for cy in cod_ys]
        mejor_ri = int(np.argmax(scores_d))
        top_d    = scores_d[mejor_ri]
        seg_d    = sorted(scores_d, reverse=True)[1]
        digitos.append(str(mejor_ri) if top_d >= DIFF_THR and (top_d - seg_d) >= DIFF_DELTA else "?")
    return "".join(digitos)


# ---------- verificacion de orientacion ----------

def _verificar_orientacion(img_gray, plantilla_gray):
    """
    Los formularios deben llegar en landscape (ancho > alto), igual que la plantilla.
    Si la imagen llega en portrait (alto > ancho) esta girada 90 o 270 grados.
    Devuelve 90, 270 o 0 (correcto).
    """
    h_img, w_img = img_gray.shape[:2]
    if w_img >= h_img:
        return 0  # landscape o cuadrada: correcto

    # Portrait → esta girada. Determinar 90 o 270 por correlacion con miniatura
    h_plt, w_plt = plantilla_gray.shape[:2]
    W, H = max(w_plt, h_plt), min(w_plt, h_plt)  # miniatura landscape
    tmpl = cv2.resize(plantilla_gray, (W, H)).astype(np.float32)
    r90  = cv2.resize(cv2.rotate(img_gray, cv2.ROTATE_90_CLOCKWISE),        (W, H)).astype(np.float32)
    r270 = cv2.resize(cv2.rotate(img_gray, cv2.ROTATE_90_COUNTERCLOCKWISE), (W, H)).astype(np.float32)
    s90  = float(cv2.matchTemplate(r90,  tmpl, cv2.TM_CCOEFF_NORMED)[0, 0])
    s270 = float(cv2.matchTemplate(r270, tmpl, cv2.TM_CCOEFF_NORMED)[0, 0])
    return 90 if s90 >= s270 else 270


# ---------- proceso principal ----------

def _process_bloques(img, gray, thresh_resp, plantilla_gray, secs_p, ys_p, calib):
    """Calibración por bloques: cada sección tiene su propio offset_x/offset_y.
    La auto-detección siempre se ejecuta como base; el offset del usuario es fine-tuning
    encima de las posiciones auto-detectadas, no del template."""
    n = len(secs_p)
    bloques = calib["bloques"]

    # Auto-detección SIEMPRE: es la base más precisa. El offset del usuario
    # es relativo a lo que vio en la UI (posiciones auto-detectadas), no al template.
    cal_auto = _calibrar_grid(img, thresh_resp)
    if cal_auto is not None:
        sa, ya, ra = cal_auto
        sa, ya = _validar_grid(sa, ya, secs_p, ys_p)
        cal_auto = (sa, ya, ra)

    # Base: auto-detectado si disponible, plantilla como fallback
    if cal_auto is not None:
        base_secs, base_ys = cal_auto[0], cal_auto[1]
        M_auto = _estimar_afin(secs_p, ys_p, base_secs, base_ys)
    else:
        base_secs, base_ys = list(secs_p), list(ys_p)
        M_auto = np.float32([[1, 0, 0], [0, 1, 0]])

    # Construir secs_r y ys_r: auto-detectado + offset fino del usuario
    secs_r, ys_r_list = [], []
    for i, base_sec in enumerate(base_secs):
        bl = bloques[i] if i < len(bloques) else None
        ox_i = float(bl.get("offset_x", 0)) if isinstance(bl, dict) else 0.0
        oy_i = float(bl.get("offset_y", 0)) if isinstance(bl, dict) else 0.0
        secs_r.append([round(cx + ox_i) for cx in base_sec])
        ys_r_list.append([round(y + oy_i) for y in base_ys])

    # Marcas por bloque: M_auto como base + offset fino por bloque
    marcas_list = []
    for i in range(n):
        bl = bloques[i] if i < len(bloques) else None
        ox_i = float(bl.get("offset_x", 0)) if isinstance(bl, dict) else 0.0
        oy_i = float(bl.get("offset_y", 0)) if isinstance(bl, dict) else 0.0
        M_i = M_auto.copy()
        M_i[0, 2] += ox_i
        M_i[1, 2] += oy_i
        marcas_list.append(_marcas_desplazadas(plantilla_gray, M_i, gray))
        if i == 0:
            marcas_cod = _marca_simple(plantilla_gray, M_i, gray)

    avg_r = AVG_R
    answers = {}
    for si, (sxs, ys_r) in enumerate(zip(secs_r, ys_r_list)):
        marcas = marcas_list[si]
        for ri, ry in enumerate(ys_r):
            q = si * N_FILAS + ri + 1
            scores = []
            for cx in sxs:
                scores.append(_score_burbuja(marcas, cx, ry, avg_r))
            mejor_oi = int(np.argmax(scores))
            top      = scores[mejor_oi]
            segundo  = sorted(scores, reverse=True)[1]
            if top >= DIFF_THR and (top - segundo) >= DIFF_DELTA:
                answers[q] = OPTIONS[mejor_oi]
            else:
                answers[q] = None

    # CODIGO: usar M_auto como base + offset fino propio si existe
    cod_calib = calib.get("codigo") if isinstance(calib.get("codigo"), dict) else None
    cod_ox = float(cod_calib.get("offset_x", 0)) if cod_calib is not None else 0.0
    cod_oy = float(cod_calib.get("offset_y", 0)) if cod_calib is not None else 0.0
    def _aplicar_M(x, y):
        return (M_auto[0,0]*x + M_auto[0,1]*y + M_auto[0,2],
                M_auto[1,0]*x + M_auto[1,1]*y + M_auto[1,2])
    hint_ys = [_aplicar_M(CODIGO_XS_PLANTILLA[0], y)[1] for y in CODIGO_YS_PLANTILLA]
    cod_det = _detectar_codigo_grid(img, hint_ys=hint_ys)
    if cod_det is not None:
        # Grid detectado directo en el scan (M_auto sale de la grilla de respuestas
        # y desplaza el codigo varias columnas).
        cod_xs = [round(x + cod_ox) for x in cod_det[0]]
        cod_ys = [round(y + cod_oy) for y in cod_det[1]]
        cod_r = cod_det[2]
    else:
        cod_r = AVG_R
        cod_xs = [round(_aplicar_M(x, CODIGO_YS_PLANTILLA[0])[0] + cod_ox) for x in CODIGO_XS_PLANTILLA]
        cod_ys = [round(_aplicar_M(CODIGO_XS_PLANTILLA[0], y)[1] + cod_oy) for y in CODIGO_YS_PLANTILLA]

    codigo = _leer_codigo(img, gray, plantilla_gray, marcas_cod,
                          cod_xs, cod_ys, cod_r, anclar=cod_det is not None)

    return {k: answers[k] for k in sorted(answers)}, codigo


def process(img, plantilla_info, calib=None):
    """plantilla_info = (plantilla_gray, secs_p, ys_p).
    calib = {"offset_x": float, "offset_y": float} — desplazamiento en px del scan vs plantilla.
    El scan se fuerza al mismo tamano que la plantilla antes de procesar."""
    plantilla_gray, secs_p, ys_p = plantilla_info

    img = _redim(img)

    # Solo forzar dimensiones exactas de la plantilla cuando viene calibración manual
    if calib is not None and "bloques" in calib:
        gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)
        angulo = _verificar_orientacion(gray, plantilla_gray)
        if angulo != 0:
            raise OrientacionErronea(angulo)
        gray = _normalizar_scan(gray)
        thresh_resp = cv2.adaptiveThreshold(
            gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C, cv2.THRESH_BINARY_INV, 35, 10)
        return _process_bloques(img, gray, thresh_resp, plantilla_gray, secs_p, ys_p, calib)

    if calib is not None:
        h_tmpl, w_tmpl = plantilla_gray.shape[:2]
        if img.shape[:2] != (h_tmpl, w_tmpl):
            img = cv2.resize(img, (w_tmpl, h_tmpl), interpolation=cv2.INTER_AREA)

    gray = cv2.cvtColor(img, cv2.COLOR_BGR2GRAY)

    # Verificar orientacion ANTES de procesar (comparacion rapida por miniatura)
    angulo = _verificar_orientacion(gray, plantilla_gray)
    if angulo != 0:
        raise OrientacionErronea(angulo)

    gray = _normalizar_scan(gray)

    thresh_resp = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, 35, 10
    )

    if calib is not None:
        ox = float(calib.get("offset_x", 0))
        oy = float(calib.get("offset_y", 0))
        secs_r = [[round(cx + ox) for cx in sec] for sec in secs_p]
        ys_r   = [round(y  + oy) for y  in ys_p]
        avg_r  = AVG_R
        M      = np.float32([[1, 0, ox], [0, 1, oy]])
    else:
        # Calibrar grid de la respuesta sobre su propio thresh.
        cal = _calibrar_grid(img, thresh_resp)
        if cal is None:
            return {}, None
        secs_r, ys_r, _ = cal
        secs_r, ys_r = _validar_grid(secs_r, ys_r, secs_p, ys_p)
        avg_r = AVG_R

        M = _estimar_afin(secs_p, ys_p, secs_r, ys_r)

    marcas = _marcas_desplazadas(plantilla_gray, M, gray)
    marcas_cod = _marca_simple(plantilla_gray, M, gray)

    answers = {}
    for ri, ry in enumerate(ys_r):
        for si, sxs in enumerate(secs_r):
            q = si * N_FILAS + ri + 1
            scores = []
            for cx in sxs:
                scores.append(_score_burbuja(marcas, cx, ry, avg_r))

            mejor_oi = int(np.argmax(scores))
            top      = scores[mejor_oi]
            segundo  = sorted(scores, reverse=True)[1]

            if top >= DIFF_THR and (top - segundo) >= DIFF_DELTA:
                answers[q] = OPTIONS[mejor_oi]
            else:
                answers[q] = None

    # Leer CODIGO
    if calib is not None:
        cod_calib = calib.get("codigo") if isinstance(calib.get("codigo"), dict) else None
        if cod_calib is not None:
            c_ox = float(cod_calib.get("offset_x", 0))
            c_oy = float(cod_calib.get("offset_y", 0))
        else:
            c_ox, c_oy = ox, oy
        cod_xs  = [round(x + c_ox) for x in CODIGO_XS_PLANTILLA]
        cod_ys  = [round(y + c_oy) for y in CODIGO_YS_PLANTILLA]
        cod_cal = (cod_xs, cod_ys, 8)
    else:
        def _aplicar_M(x, y):
            return (M[0, 0] * x + M[0, 1] * y + M[0, 2],
                    M[1, 0] * x + M[1, 1] * y + M[1, 2])
        hint_ys = [_aplicar_M(CODIGO_XS_PLANTILLA[0], y)[1] for y in CODIGO_YS_PLANTILLA]
        cod_cal = _detectar_codigo_grid(img, hint_ys=hint_ys)

    if cod_cal is not None:
        cod_xs, cod_ys, cod_r = cod_cal
        codigo = _leer_codigo(img, gray, plantilla_gray, marcas_cod,
                              cod_xs, cod_ys, cod_r, anclar=calib is None)
    else:
        codigo = None

    return {k: answers[k] for k in sorted(answers)}, codigo


def cargar_plantilla():
    p = cv2.imread(str(PLANTILLA))
    if p is None:
        raise FileNotFoundError(f"No se encontro la plantilla {PLANTILLA}")
    p = _redim(p)
    gray = cv2.cvtColor(p, cv2.COLOR_BGR2GRAY)
    thresh = cv2.adaptiveThreshold(
        gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
        cv2.THRESH_BINARY_INV, 35, 10
    )
    cal = _calibrar_grid(p, thresh)
    if cal is None:
        raise RuntimeError("No se pudo calibrar el grid de la plantilla")
    secs, ys_grid, _ = cal
    return gray, secs, ys_grid


def main():
    import sys
    args = sys.argv[1:]
    if args:
        img_paths = [Path(args[0])]
    else:
        img_paths = [
            p for p in IMG_DIR.iterdir()
            if p.suffix.lower() in {".jpg", ".jpeg", ".png", ".bmp", ".tiff", ".tif", ".webp"}
            and p.name != PLANTILLA.name
        ]

    plantilla_gray = cargar_plantilla()

    results = []
    for img_path in sorted(img_paths):
        img = cv2.imread(str(img_path))
        if img is None:
            continue
        try:
            respuestas, codigo = process(img, plantilla_gray)
        except OrientacionErronea as exc:
            results.append({
                "archivo": img_path.name,
                "ok": False,
                "error": f"ALINEACION ERRONEA — suba la imagen correctamente (rotada {exc.angulo}°)"
            })
            break  
        marcadas = sum(1 for v in respuestas.values() if v is not None)
        nulas    = sum(1 for v in respuestas.values() if v is None)
        results.append({
            "archivo": img_path.name,
            "codigo": codigo,
            "total_preguntas": len(respuestas),
            "respuestas": respuestas,
            "resumen": {"marcadas": marcadas, "en_blanco": nulas}
        })

    print(json.dumps(results, indent=2, ensure_ascii=False))


if __name__ == "__main__":
    main()
