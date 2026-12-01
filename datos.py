"""Carga y validación de datos desde Plantilla_Horarios.xlsx y modelado en grafos.

Uso: python datos.py Plantilla_Horarios.xlsx [--dibujar carpeta]
"""
from __future__ import annotations

import argparse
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
# Configuración
# ----------------------------------------------------------------------------
DIAS_ETIQUETA = ["Lunes", "Martes", "Miercoles", "Jueves", "Viernes", "Sabado"]
TURNOS = ("matutino", "vespertino")
MAX_HORAS_MATERIA_DIA = 2          # horas de una misma materia por grupo y día
CORTE_TURNO_MIN = 14 * 60          # periodos que EMPIEZAN antes de las 14:00 = matutino
SEPARACION_BLOQUE_MIN = 15         # hueco >= 15 min entre periodos = receso (nuevo bloque)

# Códigos de la hoja Disponibilidad. El asterisco marca datos INVENTADOS para pruebas.
CODIGOS_DISPONIBLE = {"D", "D*"}
CODIGOS_NO_DISPONIBLE = {"N", "N*"}

ENCABEZADOS = {
    "Periodos": ["Periodo", "Inicio", "Fin", "Turno"],
    "Grupos": ["Grupo", "Cuatrimestre", "Turno", "Primera hora", "Última hora"],
    "Profesores": ["Profesor"],
    "Materias": ["Grupo", "Materia", "Horas por semana", "Profesor"],
    "Actividades_fijas": ["Grupo", "Actividad", "Día", "Inicio"],
    "Disponibilidad": ["Profesor", "Inicio", "Lunes", "Martes", "Miércoles", "Jueves", "Viernes"],
}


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


def _hhmm(minutos: int) -> str:
    return f"{minutos // 60}:{minutos % 60:02d}"


@dataclass
class Incidencia:
    nivel: str  # ERROR | AVISO | INFO
    codigo: str
    mensaje: str

    def __str__(self) -> str:
        return f"[{self.nivel}] {self.codigo}: {self.mensaje}"


# ----------------------------------------------------------------------------
# Lectura de la plantilla
# ----------------------------------------------------------------------------
def _minutos(x):
    """'7:55' o una hora de Excel -> minutos desde medianoche (None si no es una hora)."""
    if hasattr(x, "hour"):
        return x.hour * 60 + x.minute
    m = re.fullmatch(r"(\d{1,2}):(\d{2})(?::\d{2})?", _txt(x))
    return int(m[1]) * 60 + int(m[2]) if m else None


def _filas(wb, hoja):
    """Devuelve [(número de fila, {encabezado: valor})] de los renglones no vacíos."""
    if hoja not in wb.sheetnames:
        raise ValueError(f"No existe la hoja '{hoja}'. Hojas: {wb.sheetnames}")
    filas = wb[hoja].iter_rows(values_only=True)
    cab = [_norm(c) for c in next(filas, ())]
    faltan = [e for e in ENCABEZADOS[hoja] if _norm(e) not in cab]
    if faltan:
        raise ValueError(f"En la hoja '{hoja}' faltan los encabezados: {', '.join(faltan)}")
    pos = {e: cab.index(_norm(e)) for e in ENCABEZADOS[hoja]}
    for n, fila in enumerate(filas, start=2):
        if not all(_vacio(v) for v in fila):
            yield n, {e: fila[i] if i < len(fila) else None for e, i in pos.items()}


def leer_plantilla(path):
    """Lee la plantilla y devuelve un dict con los argumentos de construir_problema."""
    wb = openpyxl.load_workbook(path, data_only=True)
    inc: list = []

    def error(codigo, mensaje):
        inc.append(Incidencia("ERROR", codigo, mensaje))

    periodos = []
    for n, f in _filas(wb, "Periodos"):
        ini, fin = _minutos(f["Inicio"]), _minutos(f["Fin"])
        if ini is None or fin is None or fin <= ini:
            raise ValueError(f"Periodos, fila {n}: hora inválida.")
        periodos.append((ini, fin))
    periodos.sort()
    if not periodos:
        raise ValueError("La hoja Periodos está vacía.")
    inicios = {i for i, _ in periodos}
    fin_a_ini = {f: i for i, f in periodos}

    grupos = {}
    for n, f in _filas(wb, "Grupos"):
        g, turno = _txt(f["Grupo"]), _norm(f["Turno"])
        ini, ult = _minutos(f["Primera hora"]), _minutos(f["Última hora"])
        if g in grupos:
            error("GRUPO_REPETIDO", f"Grupos, fila {n}: '{g}' está repetido.")
        if turno not in TURNOS or ini not in inicios or ult not in fin_a_ini or ini > fin_a_ini.get(ult, -1):
            error("GRUPO_INVALIDO", f"Grupos, fila {n} ({g}): turno u horas no coinciden con la hoja Periodos.")
            continue
        grado = (re.search(r"(\d+)\s*-\s*\d+", g) or [None, ""])[1]
        grupos[g] = dict(turno=turno, grado=grado, cuatrimestre=_txt(f["Cuatrimestre"]),
                         ventana=(ini, fin_a_ini[ult]))

    profes = {}
    for n, f in _filas(wb, "Profesores"):
        nombre = _txt(f["Profesor"])
        if _norm(nombre) in profes:
            error("PROF_REPETIDO", f"Profesores, fila {n}: '{nombre}' está repetido.")
        profes[_norm(nombre)] = nombre

    filas = []
    for n, f in _filas(wb, "Materias"):
        g, materia, horas, prof = _txt(f["Grupo"]), _txt(f["Materia"]), f["Horas por semana"], _txt(f["Profesor"])
        if g not in grupos:
            error("GRUPO_DESCONOCIDO", f"Materias, fila {n}: el grupo '{g}' no está en la hoja Grupos.")
            continue
        if not materia or not _es_num(horas) or horas <= 0 or horas != int(horas):
            error("MATERIA_INVALIDA", f"Materias, fila {n}: falta la materia o las horas no son un entero positivo.")
            continue
        pseudo = not prof
        if pseudo:
            prof = f"(sin asignar: {materia} / {g})"
            inc.append(Incidencia("AVISO", "SIN_PROFESOR",
                                  f"Materias, fila {n}: '{materia}' de {g} no tiene profesor."))
        elif _norm(prof) not in profes:
            error("PROF_DESCONOCIDO", f"Materias, fila {n}: '{prof}' no está en la hoja Profesores.")
            continue
        filas.append(dict(profesor=profes.get(_norm(prof), prof), grupo=g, materia=materia, horas=int(horas),
                          turno=grupos[g]["turno"], grado=grupos[g]["grado"],
                          cuatrimestre=grupos[g]["cuatrimestre"], pseudo=pseudo))

    dias = {_norm(d): i for i, d in enumerate(DIAS_ETIQUETA)}
    fijos: dict = defaultdict(dict)
    for n, f in _filas(wb, "Actividades_fijas"):
        g, act = _txt(f["Grupo"]), _txt(f["Actividad"])
        dia, ini = dias.get(_norm(f["Día"])), _minutos(f["Inicio"])
        if g not in grupos or not act or dia is None or ini not in inicios:
            error("FIJA_INVALIDA", f"Actividades_fijas, fila {n}: grupo, actividad, día u hora inválidos.")
        elif (dia, ini) in fijos[g]:
            error("FIJA_ENCIMADA", f"Actividades_fijas, fila {n}: {g} ya tiene una actividad a esa hora.")
        else:
            fijos[g][(dia, ini)] = act

    disp = {k: dict(nombre=v, slots=set(), pseudo=False) for k, v in profes.items()}
    vistos, inventados, vacios = set(), Counter(), Counter()
    for n, f in _filas(wb, "Disponibilidad"):
        nombre, ini = _txt(f["Profesor"]), _minutos(f["Inicio"])
        k = _norm(nombre)
        if k not in profes or ini not in inicios:
            error("DISP_INVALIDA", f"Disponibilidad, fila {n}: profesor u hora desconocidos ('{nombre}').")
            continue
        if (k, ini) in vistos:
            error("DISP_REPETIDA", f"Disponibilidad, fila {n}: renglón repetido para {nombre}.")
        vistos.add((k, ini))
        for d, columna in enumerate(ENCABEZADOS["Disponibilidad"][2:]):
            codigo = _txt(f[columna]).upper()
            if codigo in CODIGOS_DISPONIBLE:
                disp[k]["slots"].add((d, ini))
            elif not codigo:
                vacios[k] += 1
            elif codigo not in CODIGOS_NO_DISPONIBLE:
                error("CODIGO_INVALIDO", f"Disponibilidad, fila {n}: '{codigo}' no es D, N, D* ni N*.")
            if codigo.endswith("*"):
                inventados[k] += 1
    con_carga = {_norm(r["profesor"]) for r in filas if not r["pseudo"]}
    for k in sorted(con_carga):
        faltan = vacios[k] + 5 * sum((k, i) not in vistos for i in inicios)
        if not any(v[0] == k for v in vistos):
            del disp[k]                     # construir_problema lo reporta como PROF_SIN_DISP
        elif faltan:
            inc.append(Incidencia("AVISO", "SIN_DATO",
                                  f"{profes[k]}: {faltan} periodos sin dato (se toman como no disponibles)."))
    if inventados:
        inc.append(Incidencia("AVISO", "DATOS_DE_PRUEBA",
                              f"{sum(inventados.values())} celdas de disponibilidad de {len(inventados)} profesores "
                              "son inventadas (D*/N*); el horario no es oficial."))
    for r in filas:
        if r["pseudo"]:
            universo = {(d, i) for d in range(5) for i in inicios}
            disp[_norm(r["profesor"])] = dict(nombre=r["profesor"], slots=universo, pseudo=True)

    columnas = ["profesor", "grupo", "grado", "turno", "materia", "horas", "cuatrimestre", "pseudo"]
    return dict(clases_df=pd.DataFrame(filas, columns=columnas), disp=disp, periodos=periodos,
                incidencias_previas=inc, fijos=dict(fijos),
                ventanas={g: v["ventana"] for g, v in grupos.items()})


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
    fijos: list = field(default_factory=list)   # [(grupo, slot, actividad)]: Inglés, etc.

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
            extra = pd.DataFrame(
                [dict(dia=DIAS_ETIQUETA[self.slot_dia[s]], periodo=self.slot_labels[s].split(" ", 1)[1],
                      celda=act) for g, s, act in self.fijos if g == grupo])
            df = pd.concat([df.assign(celda=celda), extra], ignore_index=True)
            celda = df["celda"]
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
                f"{g} {int(h)}+{sum(x[0] == g for x in self.fijos)} fijas"
                for g, h in self.clases.groupby("grupo")["horas"].sum().items()),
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
def construir_problema(clases_df, disp, periodos, incidencias_previas=(), fijos=None,
                       ventanas=None) -> Problema:
    """clases_df: una fila por (profesor, grupo, materia).
    disp[clave_norm_profesor] = {"nombre", "slots": {(dia, minuto_inicio)}, ["pseudo"]}.
    fijos[grupo] = {(dia, minuto_inicio): actividad}: periodos que el grupo ya tiene ocupados.
    ventanas[grupo] = (primer_inicio, último_inicio); sin ventana se usa el turno del grupo."""
    inc = list(incidencias_previas)
    fijos, ventanas = fijos or {}, ventanas or {}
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
        inc.append(Incidencia("ERROR", "PROF_SIN_DISP",
                              f"'{nombre}' tiene {h} h asignadas pero no tiene disponibilidad capturada."))
    con_carga = set(clases["prof_key"])
    for k, v in disp.items():
        if k not in con_carga and not v.get("pseudo"):
            inc.append(Incidencia("INFO", "PROF_SIN_CARGA", f"'{v['nombre']}' no tiene horas asignadas."))

    # --- periodos que puede usar cada grupo (ventana menos actividades fijas) ---
    libres_grupo = {}
    for gid, g in clases.groupby("grupo"):
        if gid in ventanas:
            ini, ult = ventanas[gid]
            ventana = [i for i, (_, m) in enumerate(slots) if ini <= m <= ult]
        else:
            ventana = slots_turno[g["turno"].iloc[0]]
        ocupados = fijos.get(gid, {})
        libres_grupo[gid] = [i for i in ventana if slots[i] not in ocupados]

    # --- dominios por clase ------------------------------------------------
    dom_clase = {}
    for r in clases.itertuples():
        s_prof = disp.get(r.prof_key, {"slots": set()})["slots"]
        permitidos = [i for i in libres_grupo[r.grupo] if slots[i] in s_prof]
        dom_clase[r.clase_id] = np.array(permitidos, dtype=np.int32)
        if r.prof_key in disp and len(permitidos) < r.horas:
            inc.append(Incidencia("ERROR", "CLASE_SIN_SLOTS",
                                  f"{r.profesor} / {r.grupo} / {r.materia}: necesita {r.horas} h pero solo tiene "
                                  f"{len(permitidos)} periodos posibles."))

    # --- cada materia debe caber con el máximo diario ---------------------
    for (gid, _), g in clases.groupby(["grupo", "materia"]):
        posibles = set().union(*(set(dom_clase[c].tolist()) for c in g["clase_id"]))
        por_dia = Counter(slots[i][0] for i in posibles)
        cabe = sum(min(n, MAX_HORAS_MATERIA_DIA) for n in por_dia.values())
        horas = int(g["horas"].sum())
        if posibles and cabe < horas <= len(posibles):
            inc.append(Incidencia("ERROR", "MATERIA_SIN_DIAS",
                                  f"{gid} / {g['materia'].iloc[0]}: necesita {horas} h pero con máximo "
                                  f"{MAX_HORAS_MATERIA_DIA} por día solo caben {cabe}."))

    # --- chequeos de carga agregada ---------------------------------------
    for k, g in clases[~clases["pseudo"]].groupby("prof_key"):
        if k not in disp:
            continue
        posibles = set().union(*(set(dom_clase[c].tolist()) for c in g["clase_id"]))
        carga, libres = int(g["horas"].sum()), len(posibles)
        if carga > libres:
            inc.append(Incidencia("ERROR", "PROF_SOBRECARGA",
                                  f"{g['profesor'].iloc[0]}: {carga} h pero solo {libres} periodos posibles."))
        elif libres and carga / libres > 0.75:
            inc.append(Incidencia("AVISO", "PROF_AJUSTADO",
                                  f"{g['profesor'].iloc[0]}: {carga} h sobre {libres} periodos posibles "
                                  f"({carga / libres:.0%}); poca holgura."))
    for gid, g in clases.groupby("grupo"):
        cap, carga = len(libres_grupo[gid]), int(g["horas"].sum())
        if carga > cap:
            inc.append(Incidencia("ERROR", "GRUPO_SOBRECARGA",
                                  f"{gid}: {carga} h/semana pero solo quedan {cap} periodos libres."))
        elif cap and carga / cap > 0.85:
            inc.append(Incidencia("AVISO", "GRUPO_LLENO",
                                  f"{gid}: usa {carga}/{cap} periodos libres ({carga / cap:.0%})."))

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
                    motivo_aristas=motivo_ar, vecinos=vecinos, incidencias=inc,
                    fijos=[(g, idx_slot[s], act) for g, d in fijos.items() for s, act in d.items()
                           if s in idx_slot])


def cargar_problema(path, estricto: bool = False) -> Problema:
    """Lee la plantilla de Excel y devuelve el Problema.
    estricto=True lanza ValueError si hay errores de datos."""
    p = construir_problema(**leer_plantilla(path))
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
    ap.add_argument("excel", nargs="?", default="Plantilla_Horarios.xlsx")
    ap.add_argument("--dibujar", metavar="CARPETA", help="guarda PNG de los grafos en esta carpeta")
    a = ap.parse_args(argv)
    p = cargar_problema(a.excel)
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
