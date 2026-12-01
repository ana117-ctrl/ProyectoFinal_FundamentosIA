"""Restricciones y función fitness del problema de horarios (Persona 3).

Se apoya en las estructuras de ``datos.Problema``: el cromosoma (ndarray int32,
un slot por sesión), ``aristas``/``motivo_aristas`` (choques de profesor y de
grupo), ``G_disp`` (disponibilidad confirmada de cada profesor), ``clases``
(horas requeridas por materia y grupo) y los arreglos ``slot_*``.

Uso con el algoritmo genético::

    from fitness import crear_fitness
    ga = AlgoritmoGenetico(p, semilla=42)
    fitness = crear_fitness(p)
    ga.fitness = fitness              # el AG maximiza: fitness = -penalización

RESTRICCIONES DURAS (se cuentan en unidades enteras; cada una pesa 1000)
  profesor_doble     pares de sesiones del mismo profesor en el mismo slot.
  grupo_doble        pares de sesiones del mismo grupo en el mismo slot.
  disponibilidad     sesiones fuera de los slots disponibles del profesor.
  horas_incumplidas  horas requeridas (Matriz ITI) que no quedan cubiertas: una
                     sesión sin slot válido, o dos sesiones de la misma materia y
                     grupo encimadas en un slot, hacen perder una hora efectiva.

RESTRICCIONES BLANDAS (cada una pesa entre 1 y 10)
  huecos        periodos libres entre dos clases de un grupo el mismo día.
  distribucion  sesiones de una materia y grupo por encima de ceil(horas/días)
                en un mismo día (concentrar la materia en pocos días).
  turno         sesiones fuera del turno de su grupo (matutino/vespertino).

CRITERIO DE LOS PESOS
  Las duras se cuentan *por violación* y valen 1000 cada una. Las blandas se
  miden como la fracción del peor caso posible de ese criterio (0 = perfecto,
  1 = el peor horario imaginable) y se multiplican por su peso (≤ 10). Así la
  suma de TODAS las blandas, en su peor caso, es 18 < 1000: una sola violación
  dura cuesta siempre más que cualquier combinación de blandas, sin importar
  el tamaño del problema. Entre horarios sin violaciones duras, el AG minimiza
  las blandas.

SUPUESTOS Y LÍMITES (documentados, no ocultos)
  * Disponibilidad: la que construye datos.py (verde = disponible; blanco y
    rojo = no disponible; celda con clase ya dibujada = disponible). Si el
    equipo confirma otra lectura de colores, se cambia en datos.py.
  * Profesores sin bloque en la hoja Disponibilidad (hoy: Héctor Hugo Avilés
    Arriaga) NO se evalúan ni se les inventa disponibilidad. En modo estricto
    (por defecto) se lanza ValueError con su nombre; con estricto=False sus
    sesiones se reportan en ``no_evaluables`` y no suman penalización.
  * Las sesiones sin profesor real (pseudo-profesor) sólo cuentan para las
    restricciones del grupo; se reportan en ``no_evaluables``.
  * Inglés no se programa (la matriz marca 0 grupos): no hay genes para sus
    horas y sus periodos fijos del horario previo no se bloquean.
  * Las horas requeridas vienen de las filas de materia de la Matriz
    (grupos × horas), no del renglón «Totales» del libro (ver auditar_libro).
"""
from __future__ import annotations

import re
from typing import Callable

import numpy as np
import openpyxl

from datos import HOJA_MATRIZ, Problema, _es_num, _norm

# ----------------------------------------------------------------------------
# Pesos (ver «CRITERIO DE LOS PESOS» arriba)
# ----------------------------------------------------------------------------
PESO_DURA_PROFESOR = 1000
PESO_DURA_GRUPO = 1000
PESO_DURA_DISPONIBILIDAD = 1000
PESO_DURA_HORAS = 1000

PESO_BLANDA_TURNO = 10
PESO_BLANDA_HUECOS = 5
PESO_BLANDA_DISTRIBUCION = 3

PESOS_DURAS = {
    "profesor_doble": PESO_DURA_PROFESOR,
    "grupo_doble": PESO_DURA_GRUPO,
    "disponibilidad": PESO_DURA_DISPONIBILIDAD,
    "horas_incumplidas": PESO_DURA_HORAS,
}
PESOS_BLANDAS = {
    "huecos": PESO_BLANDA_HUECOS,
    "distribucion": PESO_BLANDA_DISTRIBUCION,
    "turno": PESO_BLANDA_TURNO,
}


# ----------------------------------------------------------------------------
# Evaluador
# ----------------------------------------------------------------------------
class Evaluador:
    """Precalcula lo que no cambia entre individuos y evalúa cromosomas.

    estricto=True lanza ValueError si algún profesor con carga no tiene
    disponibilidad confirmada (no se inventa). Con estricto=False esas sesiones
    se excluyen de la restricción de disponibilidad y se reportan aparte.
    """

    def __init__(self, problema: Problema, estricto: bool = True):
        p = problema
        if p.n_genes == 0 or p.n_slots == 0:
            raise ValueError("Se requieren sesiones y slots")
        self.problema, self.estricto = p, estricto
        self.n_genes, self.n_slots = p.n_genes, p.n_slots
        ses = p.sesiones
        self._pos = np.arange(self.n_genes)

        # Clases (materia, grupo, profesor): horas requeridas y pseudo-profesor.
        clases = p.clases.set_index("clase_id")
        ids, self._clase_gen = np.unique(ses["clase_id"].to_numpy(), return_inverse=True)
        self._n_clases = len(ids)
        self._horas_req = clases.loc[ids, "horas"].to_numpy(dtype=np.int64)
        self._pseudo = clases.loc[ids, "pseudo"].to_numpy(dtype=bool)[self._clase_gen]

        # Aristas de conflicto de datos.py (0 = profesor, 1 = grupo, 2 = ambos).
        self._ai, self._aj = p.aristas[:, 0], p.aristas[:, 1]
        self._am = p.motivo_aristas
        self._a_pseudo = self._pseudo[self._ai] if len(self._ai) else np.zeros(0, bool)

        # Disponibilidad confirmada, tomada de G_disp (profesor -> slots).
        self._disp = np.ones((self.n_genes, self.n_slots), dtype=bool)
        self._no_confirmada = np.zeros(self.n_genes, dtype=bool)
        por_prof: dict = {}
        for i, prof in enumerate(ses["profesor"]):
            if self._pseudo[i]:
                continue
            if prof not in por_prof:
                nodo = "P:" + prof
                if nodo in p.G_disp:
                    m = np.zeros(self.n_slots, dtype=bool)
                    for s in p.G_disp.neighbors(nodo):
                        m[int(s[2:])] = True
                    por_prof[prof] = m
                else:
                    por_prof[prof] = None
            if por_prof[prof] is None:
                self._no_confirmada[i] = True
            else:
                self._disp[i] = por_prof[prof]
        self.profesores_sin_disponibilidad = sorted(
            {prof for prof, m in por_prof.items() if m is None})
        if estricto and self.profesores_sin_disponibilidad:
            raise ValueError(
                "Disponibilidad no confirmada (no se inventa) para: "
                + ", ".join(self.profesores_sin_disponibilidad)
                + ". Confirmar el bloque en la hoja Disponibilidad o usar estricto=False.")

        # Estructura temporal.
        self._dia = p.slot_dia.astype(np.intp)
        self._per = p.slot_periodo.astype(np.intp)
        self._n_dias = int(self._dia.max()) + 1
        self._n_per = int(self._per.max()) + 1
        self._turno_slot = np.asarray(p.slot_turno, dtype=str)
        self._turno_gen = ses["turno"].to_numpy(dtype=str)
        self._grupo_gen = np.unique(ses["grupo"].to_numpy(), return_inverse=True)[1]
        self._n_grupos = int(self._grupo_gen.max()) + 1
        self._ideal = np.ceil(self._horas_req / self._n_dias).astype(np.int64)

        # Peor caso de cada criterio blando (para normalizar; ver docstring).
        sesiones_grupo = np.bincount(self._grupo_gen, minlength=self._n_grupos)
        huecos_por_dia = max(0, self._n_per - 2)
        self._max_blandas = {
            "huecos": int(sum((min(int(n), 2 * self._n_dias) // 2) * huecos_por_dia
                              for n in sesiones_grupo)),
            "distribucion": int((self._horas_req - self._ideal).sum()),
            "turno": self.n_genes,
        }

    # ---- evaluación --------------------------------------------------------
    def _validar(self, individuo) -> np.ndarray:
        a = np.asarray(individuo)
        if a.shape != (self.n_genes,) or not np.issubdtype(a.dtype, np.integer):
            raise ValueError("El individuo debe tener un entero por sesión, en orden fijo")
        return a

    def contar_violaciones(self, individuo) -> dict:
        """Cuenta violaciones por restricción.

        Devuelve {"duras": {...}, "blandas": {...}, "no_evaluables": {...}}.
        Un slot fuera de rango (p. ej. -1) se interpreta como sesión sin asignar.
        """
        a = self._validar(individuo)
        ns, nd = self.n_slots, self._n_dias
        valido = (a >= 0) & (a < ns)
        idx = np.where(valido, a, 0).astype(np.intp)

        # H4-H5: choques. Las sesiones sin asignar no chocan entre sí.
        unico = np.where(valido, a, -1 - self._pos)
        if len(self._ai):
            choque = unico[self._ai] == unico[self._aj]
            profesor = int((choque & (self._am != 1) & ~self._a_pseudo).sum())
            grupo = int((choque & (self._am != 0)).sum())
        else:
            profesor = grupo = 0

        # H1: disponibilidad (sólo sesiones con slot y con bloque confirmado).
        disponibilidad = int((valido & ~self._disp[self._pos, idx]).sum())

        # H3: horas efectivas = slots distintos válidos por clase.
        clave = np.unique(self._clase_gen[valido].astype(np.int64) * ns + a[valido])
        entregadas = np.bincount(clave // ns, minlength=self._n_clases)
        horas = int(np.maximum(self._horas_req - entregadas, 0).sum())

        # S3: turno del grupo.
        turno = int((valido & (self._turno_slot[idx] != self._turno_gen)).sum())

        # S1: huecos = periodos libres entre la primera y la última clase del día.
        g, d, per = self._grupo_gen[valido], self._dia[a[valido]], self._per[a[valido]]
        ocupado = np.zeros((self._n_grupos, nd, self._n_per), dtype=bool)
        ocupado[g, d, per] = True
        n_oc = ocupado.sum(axis=2)
        primero = ocupado.argmax(axis=2)
        ultimo = self._n_per - 1 - ocupado[:, :, ::-1].argmax(axis=2)
        huecos = int(np.where(n_oc > 0, ultimo - primero + 1 - n_oc, 0).sum())

        # S2: materia concentrada en un día (exceso sobre ceil(horas/días)).
        por_dia = np.bincount(self._clase_gen[valido] * nd + d,
                              minlength=self._n_clases * nd).reshape(self._n_clases, nd)
        distribucion = int(np.maximum(por_dia - self._ideal[:, None], 0).sum())

        return {
            "duras": {"profesor_doble": profesor, "grupo_doble": grupo,
                      "disponibilidad": disponibilidad, "horas_incumplidas": horas},
            "blandas": {"huecos": huecos, "distribucion": distribucion, "turno": turno},
            "no_evaluables": {
                "disponibilidad_no_confirmada": int(self._no_confirmada.sum()),
                "sesiones_sin_profesor": int(self._pseudo.sum()),
            },
        }

    def penalizacion(self, violaciones: dict) -> float:
        """Penalización total (≥ 0) a partir del diccionario de violaciones."""
        dura = sum(PESOS_DURAS[k] * v for k, v in violaciones["duras"].items())
        blanda = sum(PESOS_BLANDAS[k] * v / self._max_blandas[k]
                     for k, v in violaciones["blandas"].items() if self._max_blandas[k] > 0)
        return float(dura + blanda)

    @property
    def penalizacion_blanda_maxima(self) -> float:
        """Peor caso de todas las blandas juntas; siempre < una violación dura."""
        return float(sum(PESOS_BLANDAS[k] for k, m in self._max_blandas.items() if m > 0))

    def fitness(self, individuo) -> float:
        """Valor a maximizar: negativo de la penalización total."""
        return -self.penalizacion(self.contar_violaciones(individuo))

    def es_factible(self, individuo) -> bool:
        """Sin violaciones duras (no certifica los datos no evaluables)."""
        return not any(self.contar_violaciones(individuo)["duras"].values())


# ----------------------------------------------------------------------------
# Funciones de conveniencia
# ----------------------------------------------------------------------------
def crear_fitness(problema: Problema, estricto: bool = True) -> Callable[[np.ndarray], float]:
    """Devuelve ``fitness(individuo)`` listo para ``ga.fitness = fitness``.

    El evaluador (con lo precalculado) queda en ``fitness.evaluador``.
    """
    ev = Evaluador(problema, estricto=estricto)

    def fitness(individuo) -> float:
        return ev.fitness(individuo)

    fitness.evaluador = ev  # type: ignore[attr-defined]
    return fitness


def contar_violaciones(problema: Problema, individuo, estricto: bool = True) -> dict:
    """Atajo de una sola vez; en bucles usar Evaluador/crear_fitness (precalcula)."""
    return Evaluador(problema, estricto=estricto).contar_violaciones(individuo)


# ----------------------------------------------------------------------------
# Auditoría de horas (discrepancias del libro)
# ----------------------------------------------------------------------------
def auditar_horas(problema: Problema) -> dict:
    """Horas requeridas según las clases ya cargadas en el Problema."""
    c = problema.clases
    total = int(c["horas"].sum())
    sin = int(c.loc[c["pseudo"], "horas"].sum())
    return {
        "horas_requeridas": total,
        "horas_con_profesor": total - sin,
        "horas_sin_profesor": sin,
        "genes": problema.n_genes,
        "coincide_con_genes": total == problema.n_genes,
        "clases_sin_profesor": [f"{r.materia} / {r.grupo} ({r.horas} h)"
                                for r in c[c["pseudo"]].itertuples()],
    }


def _entero(x):
    return int(x) if isinstance(x, float) and x.is_integer() else x


def auditar_libro(ruta, hoja: str = HOJA_MATRIZ) -> dict:
    """Compara los totales del libro con lo verificable en sus celdas.

    Sólo se usan valores calculados (guardados por Excel). Las fórmulas sin
    valor, o celdas con marcas como «#FORMULA:...», se listan en
    ``formulas_sin_valor`` y no se usan. Todo desacuerdo queda en ``notas``.
    """
    wf = openpyxl.load_workbook(ruta)
    wv = openpyxl.load_workbook(ruta, data_only=True)
    if hoja not in wf.sheetnames:
        raise ValueError(f"No existe la hoja '{hoja}'. Hojas: {wf.sheetnames}")
    f, v = wf[hoja], wv[hoja]
    fila_enc = next((r for r in range(1, 10) if _norm(v.cell(r, 2).value) == "grupos"), None)
    if fila_enc is None:
        raise ValueError(f"No encontré el encabezado 'grupos' en '{hoja}'.")
    fila_tot = next((r for r in range(fila_enc + 2, v.max_row + 1)
                     if _norm(v.cell(r, 1).value) == "totales"), None)
    col_resta = next((c for c in range(1, 15) if _norm(v.cell(fila_enc, c).value) == "resta"), 5)
    col_cub = next((c for c in range(col_resta + 1, v.max_column + 1)
                    if _norm(v.cell(fila_enc, c).value).startswith("horas cubiertas")), None)
    cols_prof = [c for c in range(col_resta + 1, col_cub or v.max_column + 1)
                 if v.cell(fila_enc, c).value is not None]

    # Fórmulas sin valor calculado (o con error) y marcas '#FORMULA:'.
    formulas, pendientes = [], []
    for fila in f.iter_rows():
        for c in fila:
            t = c.value
            if isinstance(t, str) and t.startswith("="):
                formulas.append(c.coordinate)
                cache = v[c.coordinate].value
                if cache is None or (isinstance(cache, str) and cache.startswith("#")):
                    pendientes.append(c.coordinate)
            elif isinstance(t, str) and t.upper().startswith("#FORMULA"):
                pendientes.append(c.coordinate)
    pend = set(pendientes)

    # Horas requeridas verificables: grupos × horas por materia (B × C).
    req = asig = 0
    filas_mat, no_verif = [], []
    for r in range(fila_enc + 2, fila_tot or v.max_row + 1):
        b, c = v.cell(r, 2).value, v.cell(r, 3).value
        if f.cell(r, 2).coordinate in pend or f.cell(r, 3).coordinate in pend:
            no_verif.append(r)
        elif _es_num(b) and _es_num(c):
            filas_mat.append((r, b * c))
            req += b * c
            asig += sum(x for col in cols_prof if _es_num(x := v.cell(r, col).value))
    req, asig = _entero(req), _entero(asig)

    total_libro = v.cell(fila_tot, 4).value if fila_tot else None
    formula_total = f.cell(fila_tot, 4).value if fila_tot else None
    cubiertas = v.cell(fila_enc + 1, col_cub).value if col_cub else None
    restantes = v.cell(fila_tot + 1, 4).value if fila_tot else None

    notas = []
    if pendientes:
        notas.append(f"{len(pendientes)} fórmulas sin valor calculado ({', '.join(pendientes[:5])}"
                     f"{'...' if len(pendientes) > 5 else ''}); no se usaron.")
    if no_verif:
        notas.append(f"Filas con horas no verificables, excluidas: {no_verif}.")
    if not _es_num(total_libro):
        notas.append("El total de horas del libro no tiene valor calculado; no verificable.")
    elif total_libro != req:
        nota = f"El total del libro ({_entero(total_libro)} h) no coincide con la suma verificable ({req} h)."
        m = re.search(r"SUM\(\s*D(\d+)\s*:\s*D(\d+)\s*\)", str(formula_total), re.I)
        if m:
            ini, fin = int(m.group(1)), int(m.group(2))
            fuera = [(r, h) for r, h in filas_mat if r < ini or r > fin]
            if fuera:
                nota += (f" Su fórmula {formula_total} omite {len(fuera)} filas de materia "
                         f"({_entero(sum(h for _, h in fuera))} h).")
        notas.append(nota)
    if _es_num(cubiertas) and cubiertas != asig:
        notas.append(f"'Horas Cubiertas' del libro ({_entero(cubiertas)}) difiere de la suma "
                     f"verificable de celdas de profesores ({asig}).")
    if req != asig:
        notas.append(f"{_entero(req - asig)} h requeridas no tienen profesor asignado en la Matriz.")
    if _es_num(restantes) and restantes != req - asig:
        notas.append(f"'Horas restantes' del libro ({_entero(restantes)}) no coincide con lo "
                     f"verificable (requeridas - asignadas = {_entero(req - asig)}).")
    return {
        "hoja": hoja,
        "horas_requeridas_verificables": req,
        "horas_asignadas_verificables": asig,
        "horas_sin_cubrir": _entero(req - asig),
        "total_libro": total_libro,
        "formula_total_libro": formula_total,
        "horas_cubiertas_libro": cubiertas,
        "horas_restantes_libro": restantes,
        "formulas": len(formulas),
        "formulas_sin_valor": pendientes,
        "filas_no_verificables": no_verif,
        "notas": notas,
    }
