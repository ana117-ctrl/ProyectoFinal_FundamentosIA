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
  horas_incumplidas  horas requeridas (hoja Materias) que no quedan cubiertas: una
                     sesión sin slot válido, o dos sesiones de la misma materia y
                     grupo encimadas en un slot, hacen perder una hora efectiva.
  max_diario         horas de una materia y grupo por encima de 2 en un mismo día.
  actividad_fija     sesiones que se enciman sobre una actividad fija del grupo
                     (Inglés, Valores del Ser, CAI).

RESTRICCIONES BLANDAS (cada una pesa entre 1 y 10)
  huecos        periodos libres entre dos clases de un grupo el mismo día.
  distribucion  sesiones de una materia y grupo por encima de ceil(horas/días)
                en un mismo día (concentrar la materia en pocos días).
  turno         sesiones fuera del turno de su grupo (matutino/vespertino).
  compactacion  periodos libres entre dos clases de un profesor el mismo día.
  balance       clases de un grupo por encima de ceil(total/días) en un mismo día
                (carga diaria despareja).
  consecutivas  días en que una materia tiene 2 horas que no van seguidas (sin
                otro periodo ni receso entre ellas).

  En «huecos» y «balance» las actividades fijas (Inglés, CAI...) cuentan como
  periodos ocupados del grupo.

CRITERIO DE LOS PESOS
  Las duras se cuentan *por violación* y valen 1000 cada una. Las blandas se
  miden como la fracción de una cota de su peor caso (0 = perfecto) y se
  multiplican por su peso (≤ 10). La suma de TODAS las blandas, en su peor caso,
  es 33 < 1000: una sola violación dura cuesta siempre más que cualquier
  combinación de blandas, sin importar el tamaño del problema.

SUPUESTOS Y LÍMITES
  * Disponibilidad: la hoja Disponibilidad de la plantilla (D y D* = disponible;
    N, N* y vacío = no disponible).
  * Un profesor sin disponibilidad capturada NO se evalúa ni se le inventa. En
    modo estricto (por defecto) se lanza ValueError con su nombre; con
    estricto=False sus sesiones se reportan en ``no_evaluables``.
  * Las sesiones sin profesor sólo cuentan para las restricciones del grupo; se
    reportan en ``no_evaluables``.
  * Las actividades fijas no tienen genes: datos.py las quita del dominio del grupo.
"""
from __future__ import annotations

from typing import Callable

import numpy as np

from datos import MAX_HORAS_MATERIA_DIA, Problema

# ----------------------------------------------------------------------------
# Pesos (ver «CRITERIO DE LOS PESOS» arriba)
# ----------------------------------------------------------------------------
PESO_DURA_PROFESOR = 1000
PESO_DURA_GRUPO = 1000
PESO_DURA_DISPONIBILIDAD = 1000
PESO_DURA_HORAS = 1000
PESO_DURA_MAX_DIARIO = 1000
PESO_DURA_FIJA = 1000

PESO_BLANDA_CONSECUTIVAS = 10
PESO_BLANDA_TURNO = 10
PESO_BLANDA_HUECOS = 5
PESO_BLANDA_DISTRIBUCION = 3
PESO_BLANDA_BALANCE = 3
PESO_BLANDA_COMPACTACION = 2

PESOS_DURAS = {
    "profesor_doble": PESO_DURA_PROFESOR,
    "grupo_doble": PESO_DURA_GRUPO,
    "disponibilidad": PESO_DURA_DISPONIBILIDAD,
    "horas_incumplidas": PESO_DURA_HORAS,
    "max_diario": PESO_DURA_MAX_DIARIO,
    "actividad_fija": PESO_DURA_FIJA,
}
PESOS_BLANDAS = {
    "huecos": PESO_BLANDA_HUECOS,
    "distribucion": PESO_BLANDA_DISTRIBUCION,
    "turno": PESO_BLANDA_TURNO,
    "compactacion": PESO_BLANDA_COMPACTACION,
    "balance": PESO_BLANDA_BALANCE,
    "consecutivas": PESO_BLANDA_CONSECUTIVAS,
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

        # Materia de cada sesión (grupo + materia), para las reglas por día.
        claves = ses["grupo"].astype(str) + "\x00" + ses["materia"].astype(str)
        self._mat_gen = np.unique(claves.to_numpy(dtype=str), return_inverse=True)[1]
        self._n_mats = int(self._mat_gen.max()) + 1
        bloque = np.zeros(self._n_per, dtype=int)
        bloque[self._per] = p.slot_bloque
        self._seguidos = bloque[1:] == bloque[:-1]     # periodos p y p+1 sin receso

        # Profesores reales (para compactación) y periodos fijos de cada grupo.
        nombres, self._prof_gen = np.unique(ses["profesor"].to_numpy(dtype=str), return_inverse=True)
        self._n_profs = len(nombres)
        id_grupo = {g: i for i, g in enumerate(np.unique(ses["grupo"].to_numpy()))}
        self._fijo = np.zeros((self._n_grupos, self._n_dias, self._n_per), dtype=bool)
        for g, s, _ in p.fijos:
            if g in id_grupo and self._dia[s] < self._n_dias:
                self._fijo[id_grupo[g], self._dia[s], self._per[s]] = True

        # Peor caso de cada criterio blando (para normalizar; ver docstring).
        sesiones_grupo = (np.bincount(self._grupo_gen, minlength=self._n_grupos)
                          + self._fijo.sum(axis=(1, 2)))
        sesiones_prof = np.bincount(self._prof_gen[~self._pseudo], minlength=self._n_profs)
        self._ideal_grupo = np.ceil(sesiones_grupo / self._n_dias).astype(np.int64)
        huecos_por_dia = max(0, self._n_per - 2)
        self._max_blandas = {
            "huecos": int(sum((min(int(n), 2 * self._n_dias) // 2) * huecos_por_dia
                              for n in sesiones_grupo)),
            "distribucion": int((self._horas_req - self._ideal).sum()),
            "turno": self.n_genes,
            "consecutivas": int((np.bincount(self._mat_gen) // 2).sum()),
            "compactacion": int(sum((min(int(n), 2 * self._n_dias) // 2) * huecos_por_dia
                                    for n in sesiones_prof)),
            "balance": int((sesiones_grupo - self._ideal_grupo).sum()),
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

        # S1: huecos de grupo (las actividades fijas ocupan su periodo) y H2 (no traslape).
        g, d, per = self._grupo_gen[valido], self._dia[a[valido]], self._per[a[valido]]
        actividad_fija = int(self._fijo[g, d, per].sum())
        ocupado = self._fijo.copy()
        ocupado[g, d, per] = True
        huecos = self._huecos(ocupado)

        # S4: huecos de profesor.
        reales = valido & ~self._pseudo
        con_clase = np.zeros((self._n_profs, nd, self._n_per), dtype=bool)
        con_clase[self._prof_gen[reales], self._dia[a[reales]], self._per[a[reales]]] = True
        compactacion = self._huecos(con_clase)

        # S5: carga diaria despareja de cada grupo.
        balance = int(np.maximum(ocupado.sum(axis=2) - self._ideal_grupo[:, None], 0).sum())

        # S2: materia concentrada en un día (exceso sobre ceil(horas/días)).
        por_dia = np.bincount(self._clase_gen[valido] * nd + d,
                              minlength=self._n_clases * nd).reshape(self._n_clases, nd)
        distribucion = int(np.maximum(por_dia - self._ideal[:, None], 0).sum())

        # Máximo diario por materia, y las 2 horas de un día una tras otra.
        mat = np.zeros((self._n_mats, nd, self._n_per), dtype=bool)
        mat[self._mat_gen[valido], d, per] = True
        veces = np.bincount(self._mat_gen[valido] * nd + d,
                            minlength=self._n_mats * nd).reshape(self._n_mats, nd)
        max_diario = int(np.maximum(veces - MAX_HORAS_MATERIA_DIA, 0).sum())
        pares = (mat[:, :, :-1] & mat[:, :, 1:] & self._seguidos).sum(axis=2)
        consecutivas = int(((mat.sum(axis=2) == 2) & (pares == 0)).sum())

        return {
            "duras": {"profesor_doble": profesor, "grupo_doble": grupo,
                      "disponibilidad": disponibilidad, "horas_incumplidas": horas,
                      "max_diario": max_diario, "actividad_fija": actividad_fija},
            "blandas": {"huecos": huecos, "distribucion": distribucion, "turno": turno,
                        "compactacion": compactacion, "balance": balance,
                        "consecutivas": consecutivas},
            "no_evaluables": {
                "disponibilidad_no_confirmada": int(self._no_confirmada.sum()),
                "sesiones_sin_profesor": int(self._pseudo.sum()),
            },
        }

    def _huecos(self, ocupado: np.ndarray) -> int:
        """Periodos libres entre la primera y la última clase de cada día.
        ``ocupado`` es (grupo o profesor, día, periodo)."""
        n_oc = ocupado.sum(axis=2)
        primero = ocupado.argmax(axis=2)
        ultimo = self._n_per - 1 - ocupado[:, :, ::-1].argmax(axis=2)
        return int(np.where(n_oc > 0, ultimo - primero + 1 - n_oc, 0).sum())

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
# Auditoría de horas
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
