"""Núcleo AG de Oswaldo, compatible con el cromosoma de datos.Problema.

Un individuo es un ndarray int32: individuo[i] es el slot de la sesión i.
Profesor, grupo, materia y horas NO evolucionan. El fitness se maximiza.
Ejemplo: python ga.py "Horarios EneAbr18.xlsx" --semilla 42
"""
from __future__ import annotations

import argparse
from dataclasses import dataclass
from numbers import Integral
from typing import Callable, Optional

import numpy as np

from datos import Problema, cargar_problema


def _entero(valor, minimo=0):
    return isinstance(valor, Integral) and not isinstance(valor, (bool, np.bool_)) and valor >= minimo


@dataclass
class ResultadoGA:
    mejor: np.ndarray
    fitness: float
    historial: tuple[float, ...]
    generaciones: int
    conflictos: int

    @property
    def factible(self):
        """Sin choques H4-H5; H1-H3 están garantizadas por los dominios/longitud.

        No certifica datos pendientes (p. ej. pseudo-profesores), aulas ni
        restricciones externas que no estén modeladas en datos.py.
        """
        return self.conflictos == 0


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
        for i, dominio in enumerate(problema.dominios):
            d = np.asarray(dominio)
            if (d.ndim != 1 or not len(d) or not np.issubdtype(d.dtype, np.integer)
                    or np.any(d < 0) or np.any(d >= problema.n_slots)):
                raise ValueError(f'Dominio vacío o inválido para la sesión {i}')
        self.problema = problema
        self.rng = np.random.default_rng(semilla)
        self.fitness = fitness if fitness is not None else self.fitness_prueba

    def _array(self, individuo, exigir_dominio=True):
        a = np.asarray(individuo)
        if (a.shape != (self.problema.n_genes,)
                or not np.issubdtype(a.dtype, np.integer)):
            raise ValueError('El individuo debe tener un entero por sesión, en orden fijo')
        if exigir_dominio and any(a[i] not in d for i, d in enumerate(self.problema.dominios)):
            raise ValueError('Individuo fuera de dominio')
        # Siempre devuelve copia: padres, población y resultados no comparten memoria.
        return a.copy()

    def fitness_prueba(self, individuo):
        """Fitness provisional: negativo del número de pares en conflicto.

        Cero = sin choques modelados. Valeria puede sustituirlo por su función
        fitness(individuo), con pesos y restricciones blandas.
        """
        a = self._array(individuo)
        return -float(self.problema.contar_conflictos(a))

    def _costes(self, individuo, gen):
        vecinos = self.problema.vecinos[gen]
        slots = individuo[vecinos]
        conteo = np.bincount(slots[slots >= 0], minlength=self.problema.n_slots)
        return conteo[self.problema.dominios[gen]]

    def _orden(self):
        # Azar para empates; primero sesiones con pocos slots y muchos conflictos.
        return sorted(self.rng.permutation(self.problema.n_genes).tolist(),
                      key=lambda i: (len(self.problema.dominios[i]),
                                     -len(self.problema.vecinos[i])))

    def _heuristico(self):
        a = np.full(self.problema.n_genes, -1, dtype=np.int32)
        for i in self._orden():
            d = self.problema.dominios[i]
            costes = self._costes(a, i)
            a[i] = self.rng.choice(d[costes == costes.min()])
        return self.reparar(a)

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
            elegibles = [i for i, d in enumerate(self.problema.dominios)
                         if np.any(d != a[i])]
            if elegibles:
                i = int(self.rng.choice(elegibles))
                d = self.problema.dominios[i]
                a[i] = self.rng.choice(d[d != a[i]])
        elif modo == 'intercambiar':
            # Buscar una pareja compatible: no basta con intercambiar al azar
            # porque cada profesor y turno tiene dominios diferentes.
            for i in self.rng.permutation(len(a)):
                candidatos = [j for j in range(len(a)) if a[i] != a[j]
                              and a[j] in self.problema.dominios[i]
                              and a[i] in self.problema.dominios[j]]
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
        a = self._array(individuo, exigir_dominio=False)
        for i, d in enumerate(self.problema.dominios):
            if a[i] not in d:
                a[i] = self.rng.choice(d)
        a = a.astype(np.int32)
        for _ in range(pasadas):
            cambios = 0
            for i in self.rng.permutation(len(a)):
                d = self.problema.dominios[i]
                costes = self._costes(a, i)
                actual = costes[np.flatnonzero(d == a[i])[0]]
                minimo = costes.min()
                if minimo < actual:
                    a[i] = self.rng.choice(d[costes == minimo])
                    cambios += 1
            if not cambios:
                break
        return a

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
        return ResultadoGA(mejor.copy(), valor, tuple(historial), generacion,
                           int(self.problema.contar_conflictos(mejor)))


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('excel')
    parser.add_argument('--semilla', type=int, default=42)
    parser.add_argument('--poblacion', type=int, default=40)
    parser.add_argument('--generaciones', type=int, default=50)
    parser.add_argument('--alias', action='append', default=[], metavar='DISPONIBILIDAD=MATRIZ',
                        help='Sólo usar equivalencias de nombres confirmadas')
    args = parser.parse_args(argv)
    try:
        alias = {}
        for item in args.alias:
            origen, separador, destino = item.partition('=')
            if not separador or not origen.strip() or not destino.strip():
                raise ValueError('Cada alias debe tener formato DISPONIBILIDAD=MATRIZ')
            alias[origen.strip()] = destino.strip()
        p = cargar_problema(args.excel, alias=alias, estricto=True)
        # Los avisos, incluido el pseudo-profesor, siguen visibles al ejecutar.
        print(p.resumen())
        ga = AlgoritmoGenetico(p, semilla=args.semilla)
        r = ga.ejecutar(poblacion=args.poblacion, generaciones=args.generaciones, objetivo=0)
        print(f'Fitness de prueba: {r.fitness} | Conflictos: {r.conflictos}')
        print(f'Generaciones: {r.generaciones} | Sesiones conservadas: {len(r.mejor)}')
        print('Sin choques modelados; revisar avisos de datos.' if r.factible
              else 'No se encontró un horario sin choques; no usar como solución final.')
        return 0 if r.factible else 2
    except (ValueError, OSError) as exc:
        print(f'No se pudo ejecutar el AG: {exc}')
        return 1


if __name__ == '__main__':
    raise SystemExit(main())
