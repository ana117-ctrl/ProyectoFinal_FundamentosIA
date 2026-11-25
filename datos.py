from __future__ import annotations

import argparse
import difflib
import itertools
import math
import re
import sys
import unicodedata
from collections import Counter, defaultdict
from dataclasses import dataclass, field

import networkx as nx
import numpy as np
import openpyxl
import pandas as pd

# ----------------------------------------------------------------------------
# Configuracion (ajustar si cambia el formato)
# ----------------------------------------------------------------------------
HOJA_MATRIZ = "Matriz ITI"
HOJA_DISPONIBILIDAD = "Disponibilidad"

DIAS_ETIQUETA = ["Lunes", "Martes", "Miercoles", "Jueves", "Viernes", "Sabado"]
_DIA_ENCABEZADO = {"l": 0, "m": 1, "mi": 2, "j": 3, "v": 4, "s": 5}
TURNOS = ("matutino", "vespertino")
CORTE_TURNO_MIN = 14 * 60          # periodos que EMPIEZAN antes de las 14:00 = matutino
SEPARACION_BLOQUE_MIN = 15         # hueco >= 15 min entre periodos = receso (nuevo bloque)

# Significado de los colores en la hoja Disponibilidad (CONFIRMAR con el equipo)
COLOR_DISPONIBLE = {"FF00FF00"}                         # verde
COLOR_NO_DISPONIBLE = {"FFFF0000"}                      # rojo
COLORES_SIN_MARCA = {None, "FFFFFFFF", "00000000", "FFB7B7B7", "FFC0C0C0"}   # blanco / gris
# Celda con clase ya dibujada (texto "ITI 2-1" o relleno de otro color): se toma como disponible
CLASE_COLOCADA_ES_DISPONIBLE = True
BLANCO_ES_DISPONIBLE = False

# {"nombre en Disponibilidad": "nombre en Matriz"} para nombres que no se emparejan solos
ALIAS_PROFESORES: dict[str, str] = {
    # Mismo profesor con distinto apellido en cada hoja; confirmado porque los grupos y horas
    # del horario previo (ITI 4-1 y 7-1, 6 h c/u) coinciden con sus filas de la Matriz.
    "Luis R. Flores": "M.I. Luis R. De la Fuente",
}
UMBRAL_EMPAREJAMIENTO = 0.75


# ----------------------------------------------------------------------------
# Utilidades
# ----------------------------------------------------------------------------
def _vacio(x) -> bool:
    if x is None:
        return True
    if isinstance(x, str):
        return x.strip() == ""
    try:
        return bool(pd.isna(x))
    except (TypeError, ValueError):
        return False


def _norm(x) -> str:
    """Minusculas, sin acentos, espacios colapsados (para comparar nombres)."""
    if _vacio(x):
        return ""
    s = unicodedata.normalize("NFKD", str(x))
    s = "".join(c for c in s if not unicodedata.combining(c))
    return re.sub(r"\s+", " ", s).strip().lower()


def _txt(x) -> str:
    if _vacio(x):
        return ""
    if isinstance(x, float) and x.is_integer():
        return str(int(x))
    return re.sub(r"\s+", " ", str(x)).strip()


def _es_num(v) -> bool:
    return isinstance(v, (int, float)) and not isinstance(v, bool)


def _color(cell):
    f = cell.fill
    if f is None or not f.fill_type:
        return None
    c = f.fgColor
    return c.rgb if c.type == "rgb" else f"{c.type}"


def _parse_periodo(x):
    """'7:00-7:55' o '19:50 – 20:45' -> (minuto_inicio, minuto_fin)."""
    if _vacio(x):
        return None
    m = re.search(r"(\d{1,2})\s*:\s*(\d{2})\s*[-–—]\s*(\d{1,2})\s*:\s*(\d{2})", str(x))
    if not m:
        return None
    a, b, c, d = map(int, m.groups())
    return a * 60 + b, c * 60 + d


def _hhmm(minutos: int) -> str:
    return f"{minutos // 60}:{minutos % 60:02d}"


_TITULO_RE = re.compile(r"\bm\.\s?[a-z]\.(?:\s?[a-z]\.)?|\b(?:dr|dra|ing|lic|mtro|mtra)\b\.?")


def _tokens(nombre) -> list:
    s = re.sub(r"\(.*?\)", " ", _norm(nombre))
    s = _TITULO_RE.sub(" ", s)
    return [t for t in re.split(r"[^a-z0-9]+", s) if t]


def _similitud(a: list, b: list) -> float:
    """Similitud 0-1 entre dos nombres tokenizados; las iniciales solo suman si coinciden."""
    if not a or not b:
        return 0.0
    if len(a) > len(b):
        a, b = b, a
    tot, n, palabras = 0.0, 0, 0
    for t in a:
        mejor, por_palabra = 0.0, False
        for u in b:
            if t == u:
                s, pp = 1.0, True
            elif (len(t) == 1 and u.startswith(t)) or (len(u) == 1 and t.startswith(u)):
                s, pp = 0.9, False
            elif len(t) > 2 and len(u) > 2 and difflib.SequenceMatcher(None, t, u).ratio() >= 0.8:
                s, pp = 0.85, True
            else:
                s, pp = 0.0, False
            if s > mejor:
                mejor, por_palabra = s, pp
        if len(t) == 1 and mejor == 0.0:
            continue            # inicial sin pareja: no penaliza
        tot += mejor
        n += 1
        palabras += por_palabra
    # Una inicial sola nunca basta como evidencia (ej. 'Raquel' vs 'Luis R. ...')
    return tot / n if n and palabras else 0.0


@dataclass
class Incidencia:
    nivel: str  # ERROR | AVISO | INFO
    codigo: str
    mensaje: str

    def __str__(self) -> str:
        return f"[{self.nivel}] {self.codigo}: {self.mensaje}"


# ----------------------------------------------------------------------------
# Hoja "Matriz ITI"
# ----------------------------------------------------------------------------
_BLOQUE_RE = re.compile(r"^\s*(matutino|vespertino)\s*\((.*)\)\s*$", re.I)


def leer_matriz(path, hoja: str = HOJA_MATRIZ):
    """Devuelve (DataFrame de asignaciones, lista de profesores de la matriz, incidencias).

    DataFrame: una fila por (profesor, grupo, materia) con columnas
    fila, profesor, grupo, grado, turno, materia, horas, cuatrimestre, pseudo.
    Un renglon de materia con N grupos y H horas por grupo, y un profesor con V horas en
    esa fila, atiende V/H grupos (se asignan a los grupos del bloque en orden de columna).
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    if hoja not in wb.sheetnames:
        raise ValueError(f"No existe la hoja '{hoja}'. Hojas: {wb.sheetnames}")
    ws = wb[hoja]
    inc: list = []

    fila_enc = next((r for r in range(1, 10) if _norm(ws.cell(r, 2).value) == "grupos"), None)
    if fila_enc is None:
        raise ValueError(f"No encontre el encabezado ('grupos', 'Horas x materia', ...) en '{hoja}'.")
    col_resta = next((c for c in range(1, 15) if _norm(ws.cell(fila_enc, c).value) == "resta"), 5)

    profs: dict = {}
    for c in range(col_resta + 1, ws.max_column + 1):
        h = _norm(ws.cell(fila_enc, c).value)
        if h.startswith("horas cubiertas"):
            break
        if h:
            profs[c] = _txt(ws.cell(fila_enc, c).value)

    cuatri, turno, grupos = "", None, []
    filas, suma_prof = [], Counter()
    for r in range(fila_enc + 2, ws.max_row + 1):
        a = ws.cell(r, 1).value
        b, c = ws.cell(r, 2).value, ws.cell(r, 3).value
        texto = _txt(a)

        if _es_num(b) and _es_num(c):                       # fila de materia
            nombre = texto or f"(materia sin nombre, fila {r})"
            if not texto:
                inc.append(Incidencia("AVISO", "MATERIA_SIN_NOMBRE",
                                      f"Fila {r}: la materia no tiene nombre en la columna A."))
            n_gr, h = int(b), int(c)
            asignados = {col: v for col in profs
                         if _es_num(v := ws.cell(r, col).value) and v}
            for col, v in asignados.items():
                suma_prof[col] += v
            if n_gr == 0 or h == 0:
                if asignados:
                    inc.append(Incidencia("ERROR", "FILA_SIN_GRUPOS",
                                          f"Fila {r} ({nombre}): tiene horas asignadas pero grupos={n_gr}, horas={h}."))
                else:
                    inc.append(Incidencia("INFO", "MATERIA_OMITIDA",
                                          f"Fila {r} ({nombre}, {turno or '?'}): grupos={n_gr}, horas={h}; no se programa."))
                continue
            if turno is None or not grupos:
                inc.append(Incidencia("ERROR", "FILA_FUERA_DE_BLOQUE",
                                      f"Fila {r} ({nombre}): no hay encabezado 'Turno (grupos)' arriba."))
                continue
            if n_gr != len(grupos):
                inc.append(Incidencia("AVISO", "NUM_GRUPOS",
                                      f"Fila {r} ({nombre}): dice {n_gr} grupos pero el bloque lista "
                                      f"{len(grupos)} ({', '.join(grupos)}); se usan los primeros {min(n_gr, len(grupos))}."))
            usados = grupos[:n_gr]
            ptr = 0
            for col, v in asignados.items():
                if v % h:
                    inc.append(Incidencia("ERROR", "HORAS_NO_MULTIPLO",
                                          f"Fila {r} ({nombre}): {profs[col]} tiene {v} h, no es multiplo de {h} h/grupo."))
                    continue
                k = int(v // h)
                if ptr + k > len(usados):
                    inc.append(Incidencia("ERROR", "HORAS_EXCEDEN",
                                          f"Fila {r} ({nombre}): las horas asignadas exceden {n_gr} grupos x {h} h."))
                    k = max(0, len(usados) - ptr)
                for g in usados[ptr:ptr + k]:
                    filas.append(dict(fila=r, profesor=profs[col], grupo=g, turno=turno, materia=nombre,
                                      horas=h, cuatrimestre=cuatri, pseudo=False))
                ptr += k
            for g in usados[ptr:]:                          # horas sin profesor
                filas.append(dict(fila=r, profesor=f"(sin asignar: {nombre} / {g})", grupo=g, turno=turno,
                                  materia=nombre, horas=h, cuatrimestre=cuatri, pseudo=True))
                inc.append(Incidencia("AVISO", "SIN_PROFESOR",
                                      f"Fila {r}: '{nombre}' de {g} ({h} h/semana) no tiene profesor asignado; "
                                      "se programa solo con la restriccion del grupo."))
        elif (mt := _BLOQUE_RE.match(texto)):               # "Vespertino (ITI 1-1)"
            turno = mt.group(1).lower()
            grupos = [g.strip() for g in mt.group(2).split(",") if g.strip()]
        elif "cuatrimestre" in _norm(texto):
            cuatri = texto

    df = pd.DataFrame(filas, columns=["fila", "profesor", "grupo", "turno", "materia", "horas",
                                      "cuatrimestre", "pseudo"])
    df["grado"] = df["grupo"].map(lambda g: (re.search(r"(\d+)\s*-\s*\d+", g) or [None, ""])[1])

    # Verificacion cruzada con la fila "Horas Asignadas" que calcula la propia hoja
    for col, nombre in profs.items():
        v = ws.cell(fila_enc + 1, col).value
        if _es_num(v) and abs(v - suma_prof[col]) > 1e-9:
            inc.append(Incidencia("AVISO", "TOTAL_PROFESOR",
                                  f"{nombre}: la hoja dice {v:g} h asignadas pero la suma de sus celdas es {suma_prof[col]:g}."))
    return df, list(profs.values()), inc


# ----------------------------------------------------------------------------
# Hoja "Disponibilidad"
# ----------------------------------------------------------------------------
def _estado_celda(cell) -> str:
    """libre | bloqueado | clase | blanco  (segun texto y color)."""
    if not _vacio(cell.value):
        return "clase"
    col = _color(cell)
    if col in COLOR_DISPONIBLE:
        return "libre"
    if col in COLOR_NO_DISPONIBLE:
        return "bloqueado"
    if col in COLORES_SIN_MARCA:
        return "blanco"
    return "clase"      # relleno de otro color = clase ya colocada en el horario previo


def _disponible(estado: str) -> bool:
    return (estado == "libre" or (estado == "clase" and CLASE_COLOCADA_ES_DISPONIBLE)
            or (estado == "blanco" and BLANCO_ES_DISPONIBLE))


def leer_disponibilidad(path, hoja: str = HOJA_DISPONIBILIDAD):
    """Devuelve (disp, periodos, incidencias).

    disp[clave_norm] = {"nombre", "slots": {(dia, minuto_inicio)}, "estados": Counter,
                        "previo": [(slot, texto_celda)]}
    periodos = [(minuto_ini, minuto_fin), ...] ordenados.

    Estructura: cada profesor es un bloque de 5 columnas (L M Mi J V) con el nombre en una
    celda combinada arriba; los bloques se reparten en "bandas" horizontales (cada una con sus
    filas de periodos y la etiqueta de hora en la columna A).
    """
    wb = openpyxl.load_workbook(path, data_only=True)
    if hoja not in wb.sheetnames:
        raise ValueError(f"No existe la hoja '{hoja}'. Hojas: {wb.sheetnames}")
    ws = wb[hoja]
    inc: list = []

    por_fila = defaultdict(list)
    for rng in ws.merged_cells.ranges:
        if rng.min_row == rng.max_row and rng.max_col - rng.min_col == 4:
            nombre = _txt(ws.cell(rng.min_row, rng.min_col).value)
            if nombre:
                por_fila[rng.min_row].append((rng.min_col, nombre))
    if not por_fila:
        raise ValueError(f"No encontre bloques de profesor (5 columnas combinadas con nombre) en '{hoja}'.")
    filas_banda = sorted(por_fila)

    disp, periodos_set, hay_periodos = {}, set(), []
    for i, fila in enumerate(filas_banda):
        fin = filas_banda[i + 1] - 1 if i + 1 < len(filas_banda) else ws.max_row
        filas_per = {r: p for r in range(fila + 1, fin + 1) if (p := _parse_periodo(ws.cell(r, 1).value))}
        hay_periodos.append(tuple(sorted(filas_per.values())))
        periodos_set |= set(filas_per.values())
        for c0, nombre in sorted(por_fila[fila]):
            dias = {}
            for d in range(5):
                h = _norm(ws.cell(fila + 1, c0 + d).value)
                dias[c0 + d] = _DIA_ENCABEZADO.get(h, d)
            clave = _norm(nombre)
            e = disp.setdefault(clave, dict(nombre=nombre, slots=set(), estados=Counter(), previo=[]))
            for r, (ini, _fin) in filas_per.items():
                for col, dia in dias.items():
                    cell = ws.cell(r, col)
                    est = _estado_celda(cell)
                    e["estados"][est] += 1
                    if _disponible(est):
                        e["slots"].add((dia, ini))
                    if est == "clase" and not _vacio(cell.value):
                        e["previo"].append(((dia, ini), _txt(cell.value)))
    if len(set(hay_periodos)) > 1:
        inc.append(Incidencia("AVISO", "PERIODOS_DISTINTOS",
                              "Las bandas de la hoja Disponibilidad no tienen los mismos periodos."))
    periodos = sorted(periodos_set)
    if not periodos:
        raise ValueError(f"No encontre periodos tipo '7:00-7:55' en la columna A de '{hoja}'.")
    return disp, periodos, inc


# ----------------------------------------------------------------------------
# Emparejar nombres entre hojas
# ----------------------------------------------------------------------------
def emparejar_profesores(nombres_matriz: list, disp: dict, alias=None):
    """Empareja cada profesor de la Matriz con su bloque de Disponibilidad.
    Devuelve (dict nombre_matriz -> clave_disp, sugerencias {nombre_matriz: texto}, incidencias)."""
    alias_n = {_norm(k): _norm(v) for k, v in (alias or {}).items()}
    cand = []
    for kd, d in disp.items():
        td = _tokens(d["nombre"])
        for nm in nombres_matriz:
            s = 2.0 if alias_n.get(kd) == _norm(nm) else _similitud(td, _tokens(nm))
            cand.append((s, kd, nm))
    cand.sort(key=lambda x: -x[0])

    usados_d, usados_m, res, inc = set(), set(), {}, []
    for s, kd, nm in cand:
        if s < UMBRAL_EMPAREJAMIENTO:
            break
        if kd in usados_d or nm in usados_m:
            continue
        res[nm] = kd
        usados_d.add(kd)
        usados_m.add(nm)
        if 0.75 <= s < 0.95:
            inc.append(Incidencia("AVISO", "EMPAREJADO_DUDOSO",
                                  f"'{nm}' (Matriz) se emparejo con '{disp[kd]['nombre']}' (Disponibilidad), "
                                  f"similitud {s:.2f}; verificar."))
    sugerencias = {}
    for nm in nombres_matriz:
        if nm in res:
            continue
        mejores = sorted(((s, kd) for s, kd, n2 in cand if n2 == nm and kd not in usados_d), reverse=True)
        if mejores and mejores[0][0] >= 0.5:
            sugerencias[nm] = (f"Parecido a '{disp[mejores[0][1]]['nombre']}' en Disponibilidad "
                               f"(similitud {mejores[0][0]:.2f}); si es la misma persona, agrega "
                               f"ALIAS_PROFESORES['{disp[mejores[0][1]]['nombre']}'] = '{nm}'.")
    for kd, d in disp.items():
        if kd not in usados_d:
            inc.append(Incidencia("AVISO", "BLOQUE_SIN_PAREJA",
                                  f"El bloque '{d['nombre']}' de Disponibilidad no corresponde a nadie en la Matriz."))
    return res, sugerencias, inc


def _reasignar_grupos_con_previo(df, disp_raw, pares):
    """leer_matriz reparte los grupos de una fila entre varios profesores por orden de columna,
    pero la hoja Disponibilidad ya trae un horario previo (celdas con texto 'ITI 2-1').
    Si ese horario indica otro reparto, se permutan los grupos de esa fila (las horas por
    grupo son iguales dentro de una fila, asi que no cambia ninguna carga)."""
    inc, df = [], df.copy()
    previo = {nm: Counter(_norm(t) for _, t in disp_raw[kd]["previo"]) for nm, kd in pares.items()}
    sin_evidencia = []
    for fila, g in df[~df["pseudo"]].groupby("fila"):
        grupos = list(g["grupo"])
        if len(g) < 2 or len(set(grupos)) < 2 or len(grupos) > 6:
            continue
        idx = list(g.index)

        def puntaje(perm):
            return sum(previo.get(df.at[i, "profesor"], Counter()).get(_norm(gr), 0)
                       for i, gr in zip(idx, perm))
        mejor = max(itertools.permutations(grupos), key=lambda perm: (puntaje(perm), perm == tuple(grupos)))
        if puntaje(mejor) == 0:
            if any(df.at[i, "profesor"] in pares for i in idx):
                sin_evidencia.append(f"fila {fila} ({g['materia'].iloc[0]})")
            continue
        if list(mejor) != grupos:
            for i, gr in zip(idx, mejor):
                df.at[i, "grupo"] = gr
                df.at[i, "grado"] = (re.search(r"(\d+)\s*-\s*\d+", gr) or [None, ""])[1]
            inc.append(Incidencia("INFO", "GRUPOS_REASIGNADOS",
                                  f"Fila {fila} ({g['materia'].iloc[0]}): grupos repartidos segun el horario previo: "
                                  + "; ".join(f"{df.at[i, 'profesor']} -> {gr}" for i, gr in zip(idx, mejor))))
    if sin_evidencia:
        inc.append(Incidencia("AVISO", "REPARTO_GRUPOS_SIN_CONFIRMAR",
                              "Reparto de grupos por orden de columna (el horario previo no lo confirma): "
                              + ", ".join(sin_evidencia)))
    return df, inc


# ----------------------------------------------------------------------------
# Problema
# ----------------------------------------------------------------------------
@dataclass
class Problema:
    clases: pd.DataFrame            # una fila por (profesor, grupo, materia)
    sesiones: pd.DataFrame          # una fila por periodo a programar; indice = gen
    slots: list                     # [(dia, minuto_inicio), ...]  indice = valor del gen
    slot_labels: list               # ["Lun 7:00-7:55", ...]
    slot_dia: np.ndarray            # dia 0..4 de cada slot
    slot_periodo: np.ndarray        # posicion del periodo dentro del dia (0..13)
    slot_bloque: np.ndarray         # bloque contiguo sin receso (0..3)
    slot_turno: list                # "matutino" | "vespertino"
    dominios: list                  # dominios[gen] = np.ndarray de slots permitidos
    mascara: np.ndarray             # bool (n_genes, n_slots)
    G_asignacion: nx.Graph
    G_disp: nx.Graph
    G_conflictos: nx.Graph
    aristas: np.ndarray             # (E, 2) pares de genes en conflicto
    motivo_aristas: np.ndarray      # (E,) 0 = profesor, 1 = grupo, 2 = ambos
    vecinos: list                   # vecinos[gen] = np.ndarray de genes en conflicto
    incidencias: list = field(default_factory=list)

    @property
    def n_genes(self) -> int:
        return len(self.sesiones)

    @property
    def n_slots(self) -> int:
        return len(self.slots)

    @property
    def errores(self):
        return [i for i in self.incidencias if i.nivel == "ERROR"]

    # ---- cromosoma ---------------------------------------------------------
    def individuo_aleatorio(self, rng=None) -> np.ndarray:
        """Cada gen toma un slot al azar dentro de su dominio (respeta disponibilidad y turno)."""
        rng = rng or np.random.default_rng()
        vacios = [i for i, d in enumerate(self.dominios) if len(d) == 0]
        if vacios:
            raise ValueError(f"{len(vacios)} sesiones sin slots posibles (revisa las incidencias).")
        return np.array([rng.choice(d) for d in self.dominios], dtype=np.int32)

    def en_dominio(self, ind: np.ndarray) -> bool:
        """True si todos los genes usan un slot permitido (restricciones H1-H2)."""
        return bool(len(ind) == self.n_genes and self.mascara[np.arange(self.n_genes), ind].all())

    def contar_conflictos(self, ind: np.ndarray, por_tipo: bool = False):
        """Pares de sesiones en conflicto que cayeron en el mismo slot (H4-H5)."""
        if len(self.aristas) == 0:
            return {"profesor": 0, "grupo": 0, "ambos": 0} if por_tipo else 0
        choque = ind[self.aristas[:, 0]] == ind[self.aristas[:, 1]]
        if not por_tipo:
            return int(choque.sum())
        return {n: int((choque & (self.motivo_aristas == k)).sum())
                for k, n in enumerate(("profesor", "grupo", "ambos"))}

    def decodificar(self, ind: np.ndarray) -> pd.DataFrame:
        """Individuo -> tabla de horario (una fila por sesion)."""
        df = self.sesiones[["clase_id", "profesor", "grupo", "grado", "turno", "materia"]].copy()
        df["dia"] = [DIAS_ETIQUETA[self.slot_dia[s]] for s in ind]
        df["periodo"] = [self.slot_labels[s].split(" ", 1)[1] for s in ind]
        df["_d"] = [int(self.slot_dia[s]) for s in ind]
        df["_p"] = [int(self.slot_periodo[s]) for s in ind]
        return df.sort_values(["grupo", "_d", "_p"]).drop(columns=["_d", "_p"]).reset_index(drop=True)

    def tabla(self, ind: np.ndarray, grupo: str | None = None, profesor: str | None = None):
        """Horario en cuadricula periodo x dia para un grupo o un profesor."""
        df = self.decodificar(ind)
        if grupo is not None:
            df = df[df["grupo"] == grupo]
            celda = df["materia"] + " - " + df["profesor"]
        elif profesor is not None:
            df = df[df["profesor"] == profesor]
            celda = df["materia"] + " - " + df["grupo"]
        else:
            raise ValueError("Indica grupo= o profesor=")
        df = df.assign(celda=celda)
        orden = {lab.split(" ", 1)[1]: self.slot_periodo[i] for i, lab in enumerate(self.slot_labels)}
        pv = df.pivot_table(index="periodo", columns="dia", values="celda", aggfunc=" / ".join)
        pv = pv.reindex(sorted(pv.index, key=lambda x: orden[x]))
        return pv.reindex(columns=[d for d in DIAS_ETIQUETA if d in pv.columns])

    # ---- informe -----------------------------------------------------------
    def resumen(self) -> str:
        n, e = self.n_genes, len(self.aristas)
        dens = (2 * e / (n * (n - 1))) if n > 1 else 0.0
        log10 = sum(math.log10(len(d)) for d in self.dominios if len(d) > 0)
        reales = self.clases[~self.clases["pseudo"]]
        lineas = [
            "=== RESUMEN DEL PROBLEMA ===",
            f"Profesores con carga : {reales['profesor'].nunique()}",
            f"Grupos               : {self.clases['grupo'].nunique()}",
            f"Clases               : {len(self.clases)}  ({int(self.clases['pseudo'].sum())} sin profesor)",
            f"Genes (periodos)     : {n}",
            f"Slots (dia, periodo) : {self.n_slots}",
            f"Aristas de conflicto : {e}  (densidad {dens:.3f})",
            f"Espacio de busqueda  : ~10^{log10:.0f} individuos",
            "Carga por grupo      : " + ", ".join(
                f"{g} {int(h)}/{sum(t == tu for t in self.slot_turno) // 5 * 5}"
                for g, h, tu in self.clases.groupby("grupo").agg(h=("horas", "sum"), t=("turno", "first")).reset_index()
                [["grupo", "h", "t"]].itertuples(index=False)),
            f"Incidencias          : {len(self.errores)} errores, "
            f"{sum(i.nivel == 'AVISO' for i in self.incidencias)} avisos, "
            f"{sum(i.nivel == 'INFO' for i in self.incidencias)} info",
        ]
        for i in sorted(self.incidencias, key=lambda x: ("ERROR", "AVISO", "INFO").index(x.nivel)):
            lineas.append("  " + str(i))
        return "\n".join(lineas)


# ----------------------------------------------------------------------------
# Construccion del problema (validacion + grafos)
# ----------------------------------------------------------------------------
def construir_problema(clases_df, disp, periodos, incidencias_previas=(), sugerencias=None) -> Problema:
    """clases_df: salida de leer_matriz. disp[clave_norm_profesor] = {"nombre", "slots", ["pseudo"]}."""
    inc = list(incidencias_previas)
    sugerencias = sugerencias or {}
    df = clases_df.copy()
    df["prof_key"] = df["profesor"].map(_norm)
    df["materia_key"] = df["materia"].map(_norm)
    df["horas"] = df["horas"].astype(int)

    claves = ["prof_key", "grupo", "materia_key"]
    dup = df.duplicated(claves, keep=False)
    if dup.any():
        inc.append(Incidencia("AVISO", "DUPLICADO",
                              f"{int(dup.sum())} filas repiten (profesor, grupo, materia); se sumaron sus horas."))
    clases = (df.groupby(claves, sort=False, as_index=False)
                .agg(profesor=("profesor", "first"), grado=("grado", "first"), turno=("turno", "first"),
                     materia=("materia", "first"), horas=("horas", "sum"), pseudo=("pseudo", "first"),
                     cuatrimestre=("cuatrimestre", "first")))
    clases["clase_id"] = np.arange(len(clases))
    clases = clases[["clase_id", "profesor", "grupo", "grado", "turno", "materia", "horas",
                     "cuatrimestre", "pseudo", "prof_key"]]

    # --- slots -------------------------------------------------------------
    dias = sorted({d for v in disp.values() for d, _ in v["slots"]} | set(range(5)))
    universo = {(d, ini) for d in dias for ini, _ in periodos}
    slots = sorted(universo | {s for v in disp.values() for s in v["slots"]})
    idx_slot = {s: i for i, s in enumerate(slots)}
    idx_per = {ini: i for i, (ini, _) in enumerate(periodos)}
    fin_per = dict(periodos)
    bloque_per, b = {periodos[0][0]: 0}, 0
    for (ini0, fin0), (ini1, _f1) in zip(periodos, periodos[1:]):
        if ini1 - fin0 >= SEPARACION_BLOQUE_MIN:
            b += 1
        bloque_per[ini1] = b
    slot_labels = [f"{DIAS_ETIQUETA[d][:3]} {_hhmm(ini)}-{_hhmm(fin_per[ini])}" for d, ini in slots]
    slot_dia = np.array([d for d, _ in slots], dtype=np.int8)
    slot_periodo = np.array([idx_per[i] for _, i in slots], dtype=np.int8)
    slot_bloque = np.array([bloque_per[i] for _, i in slots], dtype=np.int8)
    slot_turno = ["matutino" if i < CORTE_TURNO_MIN else "vespertino" for _, i in slots]
    slots_turno = {t: [i for i, tt in enumerate(slot_turno) if tt == t] for t in TURNOS}

    # --- profesores sin disponibilidad -----------------------------------
    for k in sorted(set(clases["prof_key"]) - set(disp)):
        nombre = clases.loc[clases["prof_key"] == k, "profesor"].iloc[0]
        h = int(clases.loc[clases["prof_key"] == k, "horas"].sum())
        sug = " " + sugerencias[nombre] if nombre in sugerencias else ""
        inc.append(Incidencia("ERROR", "PROF_SIN_DISP",
                              f"'{nombre}' tiene {h} h asignadas pero no tiene bloque en Disponibilidad.{sug}"))
    con_carga = set(clases["prof_key"])
    for k, v in disp.items():
        if k not in con_carga and not v.get("pseudo"):
            inc.append(Incidencia("INFO", "PROF_SIN_CARGA",
                                  f"'{v['nombre']}' esta en la Matriz pero no tiene horas asignadas."))

    # --- dominios por clase ------------------------------------------------
    dom_clase = {}
    for r in clases.itertuples():
        s_prof = disp.get(r.prof_key, {"slots": set()})["slots"]
        permitidos = [i for i in slots_turno[r.turno] if slots[i] in s_prof]
        dom_clase[r.clase_id] = np.array(permitidos, dtype=np.int32)
        if r.prof_key in disp and len(permitidos) < r.horas:
            inc.append(Incidencia("ERROR", "CLASE_SIN_SLOTS",
                                  f"{r.profesor} / {r.grupo} / {r.materia}: necesita {r.horas} h pero solo tiene "
                                  f"{len(permitidos)} periodos disponibles en turno {r.turno}."))

    # --- chequeos de carga agregada ---------------------------------------
    for (k, t), g in clases[~clases["pseudo"]].groupby(["prof_key", "turno"]):
        if k not in disp:
            continue
        libres = sum(1 for i in slots_turno[t] if slots[i] in disp[k]["slots"])
        carga = int(g["horas"].sum())
        if carga > libres:
            inc.append(Incidencia("ERROR", "PROF_SOBRECARGA",
                                  f"{g['profesor'].iloc[0]}: {carga} h en turno {t} pero solo {libres} periodos disponibles."))
        elif libres and carga / libres > 0.75:
            inc.append(Incidencia("AVISO", "PROF_AJUSTADO",
                                  f"{g['profesor'].iloc[0]}: {carga} h sobre {libres} periodos disponibles en {t} "
                                  f"({carga / libres:.0%}); poca holgura."))
    for gid, g in clases.groupby("grupo"):
        t = g["turno"].iloc[0]
        cap, carga = len(slots_turno[t]), int(g["horas"].sum())
        if carga > cap:
            inc.append(Incidencia("ERROR", "GRUPO_SOBRECARGA", f"{gid}: {carga} h/semana pero el turno solo tiene {cap} periodos."))
        elif cap and carga / cap > 0.85:
            inc.append(Incidencia("AVISO", "GRUPO_LLENO",
                                  f"{gid}: usa {carga}/{cap} periodos ({carga / cap:.0%}); sera dificil evitar huecos."))

    # --- sesiones (genes) --------------------------------------------------
    filas, dominios = [], []
    for r in clases.itertuples():
        for k in range(r.horas):
            filas.append({"clase_id": r.clase_id, "profesor": r.profesor, "grupo": r.grupo, "grado": r.grado,
                          "turno": r.turno, "materia": r.materia, "k": k + 1, "prof_key": r.prof_key})
            dominios.append(dom_clase[r.clase_id])
    sesiones = pd.DataFrame(filas)
    n = len(sesiones)
    mascara = np.zeros((n, len(slots)), dtype=bool)
    for i, d in enumerate(dominios):
        mascara[i, d] = True

    # --- grafos ------------------------------------------------------------
    G_asig = nx.Graph()
    for k, g in clases.groupby("prof_key", sort=False):
        G_asig.add_node("P:" + g["profesor"].iloc[0], tipo="profesor", pseudo=bool(g["pseudo"].iloc[0]),
                        carga=int(g["horas"].sum()),
                        disponibles=len(disp.get(k, {"slots": ()})["slots"]))
    for gid, g in clases.groupby("grupo", sort=False):
        G_asig.add_node("G:" + gid, tipo="grupo", turno=g["turno"].iloc[0], grado=g["grado"].iloc[0],
                        carga=int(g["horas"].sum()))
    for (k, gid), g in clases.groupby(["prof_key", "grupo"], sort=False):
        G_asig.add_edge("P:" + g["profesor"].iloc[0], "G:" + gid, horas=int(g["horas"].sum()),
                        materias=list(g["materia"]), clases=[int(c) for c in g["clase_id"]])

    G_disp = nx.Graph()
    for k, v in disp.items():
        if v.get("pseudo"):
            continue
        pn = "P:" + v["nombre"]
        G_disp.add_node(pn, tipo="profesor")
        for s in v["slots"]:
            sn = f"S:{idx_slot[s]}"
            if sn not in G_disp:
                G_disp.add_node(sn, tipo="slot", dia=s[0], etiqueta=slot_labels[idx_slot[s]])
            G_disp.add_edge(pn, sn)

    motivos = defaultdict(set)
    por_prof, por_grupo = defaultdict(list), defaultdict(list)
    for i, r in enumerate(sesiones.itertuples()):
        por_prof[r.prof_key].append(i)
        por_grupo[r.grupo].append(i)
    for lista, nombre in ((por_prof, "profesor"), (por_grupo, "grupo")):
        for genes in lista.values():
            for a, b2 in itertools.combinations(genes, 2):
                motivos[(a, b2)].add(nombre)
    G_conf = nx.Graph()
    for i, r in enumerate(sesiones.itertuples()):
        G_conf.add_node(i, profesor=r.profesor, grupo=r.grupo, materia=r.materia, clase_id=int(r.clase_id))
    for (a, b2), m in motivos.items():
        G_conf.add_edge(a, b2, motivo="ambos" if len(m) == 2 else next(iter(m)))

    ar = sorted(G_conf.edges(data="motivo"))
    aristas = np.array([(a, b2) for a, b2, _ in ar], dtype=np.int32).reshape(-1, 2)
    cod = {"profesor": 0, "grupo": 1, "ambos": 2}
    motivo_ar = np.array([cod[m] for _, _, m in ar], dtype=np.int8)
    vecinos = [np.fromiter(G_conf.neighbors(i), dtype=np.int32) for i in range(n)]

    return Problema(clases=clases.drop(columns="prof_key"), sesiones=sesiones.drop(columns="prof_key"),
                    slots=slots, slot_labels=slot_labels, slot_dia=slot_dia, slot_periodo=slot_periodo,
                    slot_bloque=slot_bloque, slot_turno=slot_turno, dominios=dominios, mascara=mascara,
                    G_asignacion=G_asig, G_disp=G_disp, G_conflictos=G_conf, aristas=aristas,
                    motivo_aristas=motivo_ar, vecinos=vecinos, incidencias=inc)


def cargar_problema(path, alias=None, estricto: bool = False, hoja_matriz: str = HOJA_MATRIZ,
                    hoja_disponibilidad: str = HOJA_DISPONIBILIDAD) -> Problema:
    """Lee el libro de Excel y devuelve el Problema.
    alias: {"nombre en Disponibilidad": "nombre en Matriz"} (se suma a ALIAS_PROFESORES).
    estricto=True lanza ValueError si hay errores de datos."""
    df, nombres_matriz, inc = leer_matriz(path, hoja_matriz)
    disp_raw, periodos, inc_d = leer_disponibilidad(path, hoja_disponibilidad)
    alias_total = {**ALIAS_PROFESORES, **(alias or {})}
    pares, sugerencias, inc_e = emparejar_profesores(nombres_matriz, disp_raw, alias_total)

    disp = {}
    for nm, kd in pares.items():
        disp[_norm(nm)] = dict(nombre=nm, slots=disp_raw[kd]["slots"], bloque=disp_raw[kd]["nombre"],
                               estados=disp_raw[kd]["estados"], previo=disp_raw[kd]["previo"], pseudo=False)
    universo = {(d, ini) for d in range(5) for ini, _ in periodos}
    for r in df[df["pseudo"]].itertuples():
        disp[_norm(r.profesor)] = dict(nombre=r.profesor, slots=universo, pseudo=True)

    df, inc_g = _reasignar_grupos_con_previo(df, disp_raw, pares)
    p = construir_problema(df, disp, periodos, inc + inc_d + inc_e + inc_g, sugerencias)
    p.emparejamiento = pares  # type: ignore[attr-defined]
    if estricto and p.errores:
        raise ValueError("Datos con errores:\n" + "\n".join(str(e) for e in p.errores))
    return p


# ----------------------------------------------------------------------------
# Visualizacion de los grafos (para el reporte)
# ----------------------------------------------------------------------------
def dibujar_asignacion(p: Problema, ruta: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    G = p.G_asignacion
    profs = [n for n, d in G.nodes(data=True) if d["tipo"] == "profesor" and not d.get("pseudo")]
    G = G.subgraph([n for n in G if n in profs or G.nodes[n]["tipo"] == "grupo"])
    pos = nx.bipartite_layout(G, profs, align="vertical", scale=1)
    fig, ax = plt.subplots(figsize=(12, max(6, 0.3 * len(profs))))
    grupos = [n for n in G if n not in profs]
    nx.draw_networkx_nodes(G, pos, nodelist=profs, node_color="#9ecae1", node_size=250, ax=ax)
    nx.draw_networkx_nodes(G, pos, nodelist=grupos, node_color="#fdd0a2", node_size=500, ax=ax)
    nx.draw_networkx_edges(G, pos, width=[0.3 + 0.12 * d["horas"] for *_, d in G.edges(data=True)],
                           alpha=0.45, ax=ax)
    for n, (x, y) in pos.items():
        izq = n in profs
        ax.text(x + (-0.04 if izq else 0.04), y, n[2:], fontsize=6, ha="right" if izq else "left", va="center")
    ax.set_title("Grafo de asignacion: profesor - grupo (grosor = horas/semana)")
    ax.set_xlim(-2.3, 1.5)
    ax.axis("off")
    fig.tight_layout()
    fig.savefig(ruta, dpi=150)
    plt.close(fig)


def dibujar_disponibilidad(p: Problema, ruta: str) -> None:
    import matplotlib
    matplotlib.use("Agg")
    import matplotlib.pyplot as plt

    G = p.G_disp
    profs = sorted(n for n, d in G.nodes(data=True) if d["tipo"] == "profesor")
    m = np.zeros((len(profs), p.n_slots))
    for i, pr in enumerate(profs):
        for s in G.neighbors(pr):
            m[i, int(s[2:])] = 1
    fig, ax = plt.subplots(figsize=(13, max(4, 0.28 * len(profs))))
    ax.imshow(m, aspect="auto", cmap="Blues", interpolation="nearest")
    ax.set_yticks(range(len(profs)), [x[2:] for x in profs], fontsize=6)
    ini_dia = [i for i in range(p.n_slots) if i == 0 or p.slot_dia[i] != p.slot_dia[i - 1]]
    for i in ini_dia[1:]:
        ax.axvline(i - 0.5, color="k", lw=0.8)
    ax.set_xticks([i + 6.5 for i in ini_dia], [DIAS_ETIQUETA[p.slot_dia[i]] for i in ini_dia])
    ax.set_title("Grafo de disponibilidad profesor - periodo (azul = disponible)")
    fig.tight_layout()
    fig.savefig(ruta, dpi=150)
    plt.close(fig)


# ----------------------------------------------------------------------------
# CLI
# ----------------------------------------------------------------------------
def _main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Carga y valida los datos del problema de horarios.")
    ap.add_argument("excel", help="libro con las hojas 'Matriz ITI' y 'Disponibilidad'")
    ap.add_argument("--dibujar", metavar="CARPETA", help="guarda PNG de los grafos en esta carpeta")
    ap.add_argument("--alias", action="append", default=[], metavar="'NOMBRE EN DISPONIBILIDAD=NOMBRE EN MATRIZ'",
                    help="empareja a mano un profesor (se puede repetir)")
    a = ap.parse_args(argv)
    alias = dict(x.split("=", 1) for x in a.alias)
    p = cargar_problema(a.excel, alias=alias)
    print(p.resumen())
    if a.dibujar:
        import os
        os.makedirs(a.dibujar, exist_ok=True)
        dibujar_asignacion(p, os.path.join(a.dibujar, "grafo_asignacion.png"))
        dibujar_disponibilidad(p, os.path.join(a.dibujar, "grafo_disponibilidad.png"))
        print(f"Graficos guardados en {a.dibujar}")
    return 1 if p.errores else 0


if __name__ == "__main__":
    sys.exit(_main())
