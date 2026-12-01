"""Núcleo AG de Oswaldo, compatible con el cromosoma de datos.Problema.

Un individuo es un ndarray int32: individuo[i] es el slot de la sesión i.
Profesor, grupo, materia y horas NO evolucionan. El fitness se maximiza.
Ejemplo: python ga.py Plantilla_Horarios.xlsx --semilla 42
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from numbers import Integral
from typing import Callable, Optional

import numpy as np

from datos import MAX_HORAS_MATERIA_DIA, Problema, cargar_problema


def _entero(valor, minimo=0):
    return isinstance(valor, Integral) and not isinstance(valor, (bool, np.bool_)) and valor >= minimo


def _huecos_mask(mask: int) -> int:
    """Cuenta periodos vacíos entre el bit mínimo y máximo de un bitmask."""
    if not mask:
        return 0
    hi = mask.bit_length() - 1
    lo = (mask & -mask).bit_length() - 1
    return (hi - lo + 1) - mask.bit_count()


@dataclass
class ResultadoGA:
    mejor: np.ndarray
    fitness: float
    historial: tuple[float, ...]
    generaciones: int
    conflictos: int
    max_diario: int = 0

    @property
    def factible(self):
        """Sin choques H4-H5 ni excesos diarios H6; H1-H3 se garantizan por dominio/longitud.

        No certifica datos pendientes (p. ej. pseudo-profesores), aulas ni
        restricciones externas que no estén modeladas en datos.py.
        """
        return self.conflictos == 0 and self.max_diario == 0


class AlgoritmoGenetico:
    def __init__(self, problema: Problema,
                 fitness: Optional[Callable[[np.ndarray], float]] = None,
                 semilla: Optional[int] = None):
        if problema.errores:
            raise ValueError('Datos con errores; resolver antes de ejecutar el AG:\n'
                             + '\n'.join(map(str, problema.errores)))
        if problema.n_genes == 0 or problema.n_slots == 0:
            raise ValueError('Se requieren sesiones y slots')
        if len(problema.dominios) != problema.n_genes:
            raise ValueError('Se requiere un dominio por sesión')

        self._dominios: list[list[int]] = []
        self._dominios_set: list[set[int]] = []
        self._dom_mask = np.zeros((problema.n_genes, problema.n_slots), dtype=bool)
        for i, dominio in enumerate(problema.dominios):
            d = np.asarray(dominio)
            if (d.ndim != 1 or not len(d) or not np.issubdtype(d.dtype, np.integer)
                    or np.any(d < 0) or np.any(d >= problema.n_slots)):
                raise ValueError(f'Dominio vacío o inválido para la sesión {i}')
            lista = d.tolist()
            self._dominios.append(lista)
            self._dominios_set.append(set(lista))
            self._dom_mask[i, d] = True

        self.problema = problema
        self._vecinos = [v.tolist() for v in problema.vecinos]

        # Datos para las reglas por día (máximo diario y horas seguidas).
        claves = list(zip(problema.sesiones['grupo'], problema.sesiones['materia']))
        por_materia: dict = {}
        for i, c in enumerate(claves):
            por_materia.setdefault(c, []).append(i)
        self._materia = [por_materia[c] for c in claves]     # sesiones de la materia de i
        self._materias_unicas = list(por_materia.values())

        grupos_unicos, self._grupo = np.unique(
            problema.sesiones['grupo'].to_numpy(dtype=str), return_inverse=True)
        self._grupo_list = self._grupo.tolist()
        self._genes_por_grupo = [
            np.flatnonzero(self._grupo == g).tolist() for g in range(len(grupos_unicos))
        ]
        id_grupo = {str(g): idx for idx, g in enumerate(grupos_unicos)}

        # Profesores reales por gen (para compactación en búsqueda local).
        clases_pseudo = problema.clases.set_index('clase_id')['pseudo'].to_dict()
        profs_map: dict[str, int] = {}
        self._prof_gen: list[int] = []
        self._genes_por_prof: list[list[int]] = []
        for i, row in enumerate(problema.sesiones.itertuples(index=False)):
            if bool(clases_pseudo.get(int(row.clase_id), False)):
                self._prof_gen.append(-1)
            else:
                nombre = str(row.profesor)
                pid = profs_map.setdefault(nombre, len(profs_map))
                if pid == len(self._genes_por_prof):
                    self._genes_por_prof.append([])
                self._genes_por_prof[pid].append(i)
                self._prof_gen.append(pid)

        self._dia = problema.slot_dia.tolist()
        self._per = problema.slot_periodo.tolist()
        # _seguidos[s][t]: mismo día, periodos contiguos y sin receso entre ellos.
        dia, per, bloque = (np.asarray(x, dtype=int) for x in
                            (problema.slot_dia, problema.slot_periodo, problema.slot_bloque))
        self._seguidos = ((dia[:, None] == dia) & (bloque[:, None] == bloque)
                          & (np.abs(per[:, None] - per) == 1)).tolist()

        # Actividades fijas por grupo y día como bitmask (O(1) para huecos de grupo).
        self._n_dias = int(dia.max()) + 1
        self._fijos_mask: list[list[int]] = [[0] * self._n_dias for _ in range(len(grupos_unicos))]
        for g_nom, s_fijo, _act in problema.fijos:
            gid = id_grupo.get(str(g_nom))
            if gid is not None:
                self._fijos_mask[gid][self._dia[s_fijo]] |= 1 << self._per[s_fijo]
        self._bit_slot = [1 << p for p in self._per]

        # Desempate suave por turno: True si el slot está fuera del turno del grupo.
        slot_turno = list(problema.slot_turno)
        self._fuera_turno = [
            [slot_turno[s] != t for s in range(problema.n_slots)]
            for t in problema.sesiones['turno'].astype(str).tolist()
        ]

        self.rng = np.random.default_rng(semilla)
        self.fitness = fitness if fitness is not None else self.fitness_prueba

    def _array(self, individuo, exigir_dominio=True):
        a = np.asarray(individuo)
        if (a.shape != (self.problema.n_genes,)
                or not np.issubdtype(a.dtype, np.integer)):
            raise ValueError('El individuo debe tener un entero por sesión, en orden fijo')
        if exigir_dominio:
            if np.any((a < 0) | (a >= self.problema.n_slots)):
                raise ValueError('Individuo fuera de dominio')
            if not self._dom_mask[np.arange(self.problema.n_genes), a].all():
                raise ValueError('Individuo fuera de dominio')
        # Siempre devuelve copia: padres, población y resultados no comparten memoria.
        return a.copy()

    def _contar_max_diario(self, individuo) -> int:
        a = individuo.tolist()
        exceso = 0
        dia = self._dia
        for genes in self._materias_unicas:
            por_dia: dict[int, int] = {}
            for j in genes:
                t = a[j]
                if 0 <= t < len(dia):
                    d = dia[t]
                    por_dia[d] = por_dia.get(d, 0) + 1
            for n in por_dia.values():
                if n > MAX_HORAS_MATERIA_DIA:
                    exceso += n - MAX_HORAS_MATERIA_DIA
        return exceso

    def fitness_prueba(self, individuo):
        """Fitness provisional: negativo del número de pares en conflicto.

        Cero = sin choques modelados. Valeria puede sustituirlo por su función
        fitness(individuo), con pesos y restricciones blandas.
        """
        a = self._array(individuo)
        return -float(self.problema.contar_conflictos(a))

    def _costes_gen(self, a: list[int], gen: int) -> list[float]:
        """Coste por slot del dominio del gen:
        - Entero (1.0 por vecino): choques H4-H5.
        - 0.9: superar el máximo diario H6.
        - 0.02: dejar 2 horas del mismo día separadas (blanda consecutivas).
        - <= 0.0086: desempate suave por turno y huecos de grupo/profesor.
        La jerarquía garantiza que las blandas nunca agregan un choque ni H6.
        """
        dom = self._dominios[gen]
        conteo: dict[int, int] = {}
        for v in self._vecinos[gen]:
            sv = a[v]
            if sv >= 0:
                conteo[sv] = conteo.get(sv, 0) + 1

        dia_slot = self._dia
        per_slot = self._per
        bit_slot = self._bit_slot
        seguidos = self._seguidos
        fuera_turno = self._fuera_turno[gen]
        nd = self._n_dias

        por_dia_mat: dict[int, list[int]] = {}
        for j in self._materia[gen]:
            t = a[j]
            if j != gen and t >= 0:
                por_dia_mat.setdefault(dia_slot[t], []).append(t)

        # Bitmask de periodos ocupados por día para el grupo (incl. fijas) y el profesor.
        gid = self._grupo_list[gen]
        mask_g = list(self._fijos_mask[gid])
        for j in self._genes_por_grupo[gid]:
            if j != gen:
                t = a[j]
                if t >= 0:
                    mask_g[dia_slot[t]] |= bit_slot[t]

        lo_g = [(m & -m).bit_length() - 1 if m else -1 for m in mask_g]
        hi_g = [m.bit_length() - 1 if m else -1 for m in mask_g]

        pid = self._prof_gen[gen]
        if pid >= 0:
            mask_p = [0] * nd
            for j in self._genes_por_prof[pid]:
                if j != gen:
                    t = a[j]
                    if t >= 0:
                        mask_p[dia_slot[t]] |= bit_slot[t]
            lo_p = [(m & -m).bit_length() - 1 if m else -1 for m in mask_p]
            hi_p = [m.bit_length() - 1 if m else -1 for m in mask_p]
        else:
            mask_p = lo_p = hi_p = None

        costes: list[float] = []
        for s in dom:
            c = float(conteo.get(s, 0))
            d = dia_slot[s]
            otras = por_dia_mat.get(d)
            if otras:
                if len(otras) >= MAX_HORAS_MATERIA_DIA:
                    c += 0.9
                elif len(otras) == 1 and not seguidos[s][otras[0]]:
                    c += 0.02

            # Desempate suave (< 0.01) en O(1) para compactar horarios y respetar turno.
            if fuera_turno[s]:
                c += 0.004
            mg = mask_g[d]
            if mg:
                p_s = per_slot[s]
                if not (mg & bit_slot[s]):
                    if p_s < lo_g[d]:
                        dg = lo_g[d] - p_s - 1
                        if dg > 0:
                            c += 0.0015 * (dg if dg < 2 else 2)
                    elif p_s > hi_g[d]:
                        dg = p_s - hi_g[d] - 1
                        if dg > 0:
                            c += 0.0015 * (dg if dg < 2 else 2)
                    else:
                        c -= 0.001  # rellena un hueco existente del grupo
            if mask_p is not None:
                mp = mask_p[d]
                if mp:
                    p_s = per_slot[s]
                    if not (mp & bit_slot[s]):
                        if p_s < lo_p[d]:
                            dp = lo_p[d] - p_s - 1
                            if dp > 0:
                                c += 0.0004 * (dp if dp < 4 else 4)
                        elif p_s > hi_p[d]:
                            dp = p_s - hi_p[d] - 1
                            if dp > 0:
                                c += 0.0004 * (dp if dp < 4 else 4)
                        else:
                            c -= 0.0004  # rellena un hueco existente del profesor
            costes.append(c)
        return costes

    def _coste_materia(self, a: list[int], genes: list[int]) -> float:
        """Incumplimiento de las reglas por día de una materia (a es una lista)."""
        dia_slot = self._dia
        seguidos = self._seguidos
        por_dia: dict[int, list[int]] = {}
        for j in genes:
            por_dia.setdefault(dia_slot[a[j]], []).append(a[j])
        coste = 0.0
        for slots in por_dia.values():
            if len(slots) > MAX_HORAS_MATERIA_DIA:
                coste += 0.9 * (len(slots) - MAX_HORAS_MATERIA_DIA)
            elif len(slots) == 2 and not seguidos[slots[0]][slots[1]]:
                coste += 0.02
        return coste

    def _delta_choques_swap(self, a: list[int], i: int, j: int, si: int, sj: int) -> int:
        """Cambio neto en pares en conflicto al intercambiar a[i]=si y a[j]=sj (mismo grupo)."""
        c_despues = 0
        c_antes = 0
        for v in self._vecinos[i]:
            sv = a[v]
            if sv == sj:
                c_despues += 1
            elif sv == si:
                c_antes += 1
        for v in self._vecinos[j]:
            sv = a[v]
            if sv == si:
                c_despues += 1
            elif sv == sj:
                c_antes += 1
        # i y j son del mismo grupo y si != sj: cada uno veía al otro antes del intercambio.
        return c_despues - c_antes - 2

    def _huecos_prof_en_dias(self, a: list[int], pid: int, d1: int, d2: int) -> int:
        if pid < 0:
            return 0
        dia_slot = self._dia
        bit_slot = self._bit_slot
        m1 = m2 = 0
        for g in self._genes_por_prof[pid]:
            t = a[g]
            d = dia_slot[t]
            if d == d1:
                m1 |= bit_slot[t]
            elif d == d2:
                m2 |= bit_slot[t]
        return _huecos_mask(m1) + (_huecos_mask(m2) if d2 != d1 else 0)

    def _intercambiar_para_mejorar(self, a: list[int]) -> list[int]:
        """Intercambia horas dentro de un grupo para cumplir las reglas por día y
        compactar huecos de profesor sin aumentar jamás los choques H4-H5."""
        dom_set = self._dominios_set
        materia = self._materia
        grupo_list = self._grupo_list
        genes_por_grupo = self._genes_por_grupo
        prof_gen = self._prof_gen
        dia_slot = self._dia
        n = len(a)

        # 1) Resolver max_diario y consecutivas mediante intercambios dentro del grupo.
        for i in self.rng.permutation(n).tolist():
            if not self._coste_materia(a, materia[i]):
                continue
            cand_grupo = genes_por_grupo[grupo_list[i]]
            for j in self.rng.permutation(cand_grupo).tolist():
                si, sj = a[i], a[j]
                if (si == sj or materia[i] is materia[j]
                        or sj not in dom_set[i] or si not in dom_set[j]):
                    continue
                antes = self._coste_materia(a, materia[i]) + self._coste_materia(a, materia[j])
                a[i], a[j] = sj, si
                cambio = (self._coste_materia(a, materia[i])
                          + self._coste_materia(a, materia[j])) - antes
                if cambio < -1e-9:
                    a[i], a[j] = si, sj
                    choques = self._delta_choques_swap(a, i, j, si, sj)
                    if choques <= 0 and choques + cambio < -1e-9:
                        a[i], a[j] = sj, si
                        break
                else:
                    a[i], a[j] = si, sj

        # 2) Compactación ligera de profesores por intercambios intra-grupo sin empeorar nada.
        muestra = self.rng.permutation(n).tolist()[: min(n, 24)]
        for i in muestra:
            pid_i = prof_gen[i]
            if pid_i < 0:
                continue
            si = a[i]
            di = dia_slot[si]
            cand_grupo = genes_por_grupo[grupo_list[i]]
            if len(cand_grupo) < 2:
                continue
            orden_j = self.rng.permutation(cand_grupo).tolist()[:10]
            for j in orden_j:
                sj = a[j]
                if (si == sj or materia[i] is materia[j]
                        or sj not in dom_set[i] or si not in dom_set[j]):
                    continue
                if self._delta_choques_swap(a, i, j, si, sj) > 0:
                    continue
                pid_j = prof_gen[j]
                if pid_i == pid_j:
                    continue
                dj = dia_slot[sj]
                antes_mat = self._coste_materia(a, materia[i]) + self._coste_materia(a, materia[j])
                antes_huecos = (self._huecos_prof_en_dias(a, pid_i, di, dj)
                                + self._huecos_prof_en_dias(a, pid_j, di, dj))
                a[i], a[j] = sj, si
                despues_mat = self._coste_materia(a, materia[i]) + self._coste_materia(a, materia[j])
                if despues_mat <= antes_mat + 1e-9:
                    despues_huecos = (self._huecos_prof_en_dias(a, pid_i, di, dj)
                                      + self._huecos_prof_en_dias(a, pid_j, di, dj))
                    if despues_huecos < antes_huecos:
                        break
                a[i], a[j] = si, sj
        return a

    def _orden(self):
        # Azar para empates; primero sesiones con pocos slots y muchos conflictos.
        return sorted(self.rng.permutation(self.problema.n_genes).tolist(),
                      key=lambda i: (len(self._dominios[i]), -len(self._vecinos[i])))

    def _heuristico(self):
        a = [-1] * self.problema.n_genes
        for i in self._orden():
            dom = self._dominios[i]
            costes = self._costes_gen(a, i)
            minimo = min(costes)
            mejores = [dom[k] for k, c in enumerate(costes) if c <= minimo + 1e-12]
            a[i] = int(self.rng.choice(mejores))
        return self.reparar(np.array(a, dtype=np.int32))

    def poblacion_inicial(self, cantidad=40, fraccion_heuristica=0.5):
        """Mezcla individuos aleatorios y voraces; todos respetan los dominios."""
        if not _entero(cantidad, 1) or not 0 <= fraccion_heuristica <= 1:
            raise ValueError('Cantidad/fracción heurística inválida')
        n_heuristica = round(cantidad * fraccion_heuristica)
        return [self._heuristico() if i < n_heuristica
                else self.problema.individuo_aleatorio(self.rng)
                for i in range(cantidad)]

    def seleccionar(self, poblacion, puntuaciones, torneo=3):
        if (not len(poblacion) or len(poblacion) != len(puntuaciones)
                or not _entero(torneo, 1) or not np.isfinite(puntuaciones).all()):
            raise ValueError('Torneo, población o puntuaciones inválidos')
        ids = self.rng.choice(len(poblacion), min(torneo, len(poblacion)), replace=False)
        ganador = max(ids, key=lambda i: puntuaciones[i])
        return self._array(poblacion[ganador])

    def cruzar(self, padre, madre):
        """Cruce uniforme por posición: no reordena sesiones ni pierde horas."""
        a, b = self._array(padre), self._array(madre)
        mascara = self.rng.random(len(a)) < 0.5
        return np.where(mascara, a, b).astype(np.int32), np.where(mascara, b, a).astype(np.int32)

    def mutar(self, individuo, modo=None):
        a = self._array(individuo)
        modo = modo if modo is not None else self.rng.choice(['mover', 'intercambiar'])
        if modo == 'mover':
            elegibles = [i for i, d in enumerate(self._dominios)
                         if len(d) > 1 or (len(d) == 1 and d[0] != a[i])]
            if elegibles:
                i = int(self.rng.choice(elegibles))
                opciones = [s for s in self._dominios[i] if s != a[i]]
                a[i] = int(self.rng.choice(opciones))
        elif modo == 'intercambiar':
            # Buscar una pareja compatible: no basta con intercambiar al azar
            # porque cada profesor y turno tiene dominios diferentes.
            dom_set = self._dominios_set
            for i in self.rng.permutation(len(a)).tolist():
                ai = int(a[i])
                candidatos = [j for j in range(len(a)) if ai != int(a[j])
                              and int(a[j]) in dom_set[i]
                              and ai in dom_set[j]]
                if candidatos:
                    j = int(self.rng.choice(candidatos))
                    a[i], a[j] = a[j], a[i]
                    break
        else:
            raise ValueError('Mutación desconocida: usar mover o intercambiar')
        return a.astype(np.int32)

    def reparar(self, individuo, pasadas=3):
        """Repara dominios y reduce choques por búsqueda local de conflictos mínimos.

        No cambia longitud ni identidad de sesiones. Una longitud equivocada se
        rechaza porque no permite identificar qué sesiones se perdieron.
        La reparación no garantiza factibilidad: el resultado puede tener choques.
        Para entradas ya en dominio nunca aumenta el número de pares en conflicto.
        """
        if not _entero(pasadas):
            raise ValueError('Las pasadas deben ser un entero no negativo')
        a = self._array(individuo, exigir_dominio=False).tolist()
        for i, d_set in enumerate(self._dominios_set):
            if a[i] not in d_set:
                a[i] = int(self.rng.choice(self._dominios[i]))
        if pasadas:
            n = len(a)
            for _ in range(pasadas):
                cambios = 0
                for i in self.rng.permutation(n).tolist():
                    dom = self._dominios[i]
                    if len(dom) <= 1:
                        continue
                    costes = self._costes_gen(a, i)
                    actual = costes[dom.index(a[i])]
                    minimo = min(costes)
                    if minimo < actual - 1e-12:
                        mejores = [dom[k] for k, c in enumerate(costes) if c <= minimo + 1e-12]
                        a[i] = int(self.rng.choice(mejores))
                        cambios += 1
                if not cambios:
                    break
            a = self._intercambiar_para_mejorar(a)
        return np.array(a, dtype=np.int32)

    def ejecutar(self, poblacion=40, generaciones=100, tasa_cruce=0.8,
                 tasa_mutacion=0.2, elitismo=2, torneo=3,
                 fraccion_heuristica=0.5, objetivo=None):
        """Maximiza fitness. Sin objetivo se ejecutan todas las generaciones.

        Las tasas son por pareja y por hijo, respectivamente. El mejor global
        se conserva incluso si elitismo=0. El historial incluye la población
        inicial y registra el mejor fitness acumulado, no el promedio.
        """
        if (not _entero(poblacion, 2) or not _entero(generaciones)
                or not _entero(elitismo) or elitismo >= poblacion
                or not _entero(torneo, 1)
                or not 0 <= tasa_cruce <= 1 or not 0 <= tasa_mutacion <= 1
                or not 0 <= fraccion_heuristica <= 1
                or (objetivo is not None and not np.isfinite(objetivo))):
            raise ValueError('Parámetros del algoritmo genético inválidos')
        actual = self.poblacion_inicial(poblacion, fraccion_heuristica)
        mejor, valor, historial = None, -np.inf, []
        for generacion in range(generaciones + 1):
            # La función externa recibe copia para no modificar los padres.
            scores = np.array([float(self.fitness(ind.copy())) for ind in actual])
            if not np.isfinite(scores).all():
                raise ValueError('El fitness debe ser un número finito')
            orden = np.argsort(-scores, kind='stable')
            if mejor is None or scores[orden[0]] > valor:
                mejor, valor = actual[orden[0]].copy(), float(scores[orden[0]])
            historial.append(valor)
            if generacion == generaciones or (objetivo is not None and valor >= objetivo):
                break
            siguiente = [actual[i].copy() for i in orden[:elitismo]]
            while len(siguiente) < poblacion:
                a = self.seleccionar(actual, scores, torneo)
                b = self.seleccionar(actual, scores, torneo)
                hijos = self.cruzar(a, b) if self.rng.random() < tasa_cruce else (a, b)
                for hijo in hijos:
                    if len(siguiente) == poblacion:
                        break
                    if self.rng.random() < tasa_mutacion:
                        hijo = self.mutar(hijo)
                    siguiente.append(self.reparar(hijo))
            actual = siguiente
        return ResultadoGA(
            mejor.copy(),
            valor,
            tuple(historial),
            generacion,
            int(self.problema.contar_conflictos(mejor)),
            self._contar_max_diario(mejor),
        )


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('excel', nargs='?', default='Plantilla_Horarios.xlsx')
    parser.add_argument('--semilla', type=int, default=42)
    parser.add_argument('--poblacion', type=int, default=40)
    parser.add_argument('--generaciones', type=int, default=50)
    args = parser.parse_args(argv)
    try:
        p = cargar_problema(args.excel, estricto=True)
        # Los avisos, incluido el pseudo-profesor, siguen visibles al ejecutar.
        print(p.resumen())
        ga = AlgoritmoGenetico(p, semilla=args.semilla)
        r = ga.ejecutar(poblacion=args.poblacion, generaciones=args.generaciones, objetivo=0)
        print(f'Fitness de prueba: {r.fitness} | Conflictos: {r.conflictos} | Max diario: {r.max_diario}')
        print(f'Generaciones: {r.generaciones} | Sesiones conservadas: {len(r.mejor)}')
        print('Sin choques ni excesos diarios; revisar avisos de datos.' if r.factible
              else 'No se encontró un horario factible; no usar como solución final.')
        return 0 if r.factible else 2
    except (ValueError, OSError) as exc:
        print(f'No se pudo ejecutar el AG: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
