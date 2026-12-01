"""Pruebas de Oswaldo: usan Problema real construido con datos controlados."""
import unittest
from contextlib import redirect_stdout
from io import StringIO
from unittest.mock import patch

import numpy as np
import pandas as pd

from datos import Incidencia, construir_problema
from ga import AlgoritmoGenetico, main


def problema(solo_un_slot=False):
    filas = [dict(profesor='P', grupo=g, grado=1, turno='matutino', materia='X',
                  horas=2, cuatrimestre='Primero', pseudo=False) for g in ('A', 'B')]
    periodos = [(420, 475), (475, 530), (530, 585)]
    slots = {(0, 420)} if solo_un_slot else {(d, ini) for d in range(5) for ini, _ in periodos}
    return construir_problema(pd.DataFrame(filas),
                              {'p': {'nombre': 'P', 'slots': slots}}, periodos)


class TestGA(unittest.TestCase):
    def test_poblacion_y_horas_fijas(self):
        p = problema()
        original = p.sesiones.copy(deep=True)
        ga = AlgoritmoGenetico(p, semilla=1)
        for fraccion in (0, 0.5, 1):
            poblacion = ga.poblacion_inicial(7, fraccion)
            self.assertEqual(len(poblacion), 7)
            for a in poblacion:
                self.assertEqual(a.shape, (4,))
                self.assertEqual(a.dtype, np.int32)
                self.assertTrue(p.en_dominio(a))
            self.assertFalse(np.shares_memory(poblacion[0], poblacion[1]))
        pd.testing.assert_frame_equal(p.sesiones, original)

    def test_cruce_sin_perder_sesiones_ni_modificar_padres(self):
        p = problema()
        ga = AlgoritmoGenetico(p, semilla=3)
        a, b = np.array([0, 1, 2, 3]), np.array([4, 5, 6, 7])
        for _ in range(20):
            x, y = ga.cruzar(a, b)
            self.assertEqual(len(x), p.n_genes)
            self.assertTrue(np.all((x == a) | (x == b)))
            self.assertTrue(np.all((y == a) | (y == b)))
            self.assertTrue(p.en_dominio(x) and p.en_dominio(y))
            self.assertFalse(np.shares_memory(x, a))
            self.assertFalse(np.shares_memory(x, y))
        np.testing.assert_array_equal(a, [0, 1, 2, 3])
        np.testing.assert_array_equal(b, [4, 5, 6, 7])

    def test_mutaciones_movimiento_e_intercambio(self):
        p = problema()
        ga = AlgoritmoGenetico(p, semilla=8)
        a = np.arange(4, dtype=np.int32)
        movido = ga.mutar(a, 'mover')
        self.assertEqual(np.count_nonzero(movido != a), 1)
        cambiado = ga.mutar(a, 'intercambiar')
        self.assertEqual(np.count_nonzero(cambiado != a), 2)
        np.testing.assert_array_equal(np.sort(cambiado), a)
        self.assertTrue(p.en_dominio(movido) and p.en_dominio(cambiado))
        np.testing.assert_array_equal(a, np.arange(4))

    def test_intercambio_respeta_dominios_distintos(self):
        p = problema()
        p.dominios = [np.array([i], dtype=np.int32) for i in range(4)]
        ga = AlgoritmoGenetico(p, semilla=1)
        a = np.arange(4, dtype=np.int32)
        np.testing.assert_array_equal(ga.mutar(a, 'intercambiar'), a)
        np.testing.assert_array_equal(ga.mutar(a, 'mover'), a)

    def test_reparacion_dominios_y_conflictos(self):
        p = problema()
        ga = AlgoritmoGenetico(p, semilla=1)
        roto = np.array([-1, 999, 0, 0])
        reparado = ga.reparar(roto)
        self.assertTrue(p.en_dominio(reparado))
        self.assertEqual(p.contar_conflictos(reparado), 0)
        np.testing.assert_array_equal(roto, [-1, 999, 0, 0])
        for ind in ga.poblacion_inicial(20, 0):
            self.assertLessEqual(p.contar_conflictos(ga.reparar(ind)), p.contar_conflictos(ind))

    def test_formas_y_tipos_invalidos(self):
        ga = AlgoritmoGenetico(problema())
        for ind in ([1, 2], [[1, 2, 3, 4]], [0.0] * 4):
            with self.assertRaises(ValueError):
                ga.reparar(ind)
        with self.assertRaises(ValueError):
            ga.cruzar([-1] * 4, [0] * 4)
        with self.assertRaises(ValueError):
            ga.fitness_prueba([-1] * 4)

    def test_torneo_fitness_negativo_y_copia(self):
        ga = AlgoritmoGenetico(problema(), semilla=2)
        poblacion = ga.poblacion_inicial(3)
        elegido = ga.seleccionar(poblacion, [-9, -1, -4], torneo=3)
        np.testing.assert_array_equal(elegido, poblacion[1])
        self.assertFalse(np.shares_memory(elegido, poblacion[1]))

    def test_semilla_fitness_externo_y_elitismo(self):
        fitness = lambda ind: -float(ind.sum())
        a = AlgoritmoGenetico(problema(), fitness=fitness, semilla=42)
        b = AlgoritmoGenetico(problema(), fitness=fitness, semilla=42)
        ra = a.ejecutar(poblacion=7, generaciones=6, tasa_mutacion=1)
        rb = b.ejecutar(poblacion=7, generaciones=6, tasa_mutacion=1)
        np.testing.assert_array_equal(ra.mejor, rb.mejor)
        self.assertEqual(ra.historial, rb.historial)
        self.assertEqual(ra.fitness, fitness(ra.mejor))
        self.assertEqual(len(ra.historial), 7)
        self.assertEqual(sorted(ra.historial), list(ra.historial))

    def test_elitismo_conserva_mejores_en_poblacion(self):
        p = problema()
        vistos = []
        def fitness(ind):
            vistos.append(tuple(ind))
            return -float(ind.sum())
        ga = AlgoritmoGenetico(p, fitness=fitness, semilla=3)
        ga.ejecutar(poblacion=5, generaciones=1, elitismo=2, tasa_mutacion=1)
        mejores = sorted(vistos[:5], key=lambda ind: sum(ind))[:2]
        self.assertEqual(vistos[5:7], mejores)

    def test_paro_y_mejor_global_sin_elitismo(self):
        ga = AlgoritmoGenetico(problema(), fitness=lambda ind: 10, semilla=9)
        r = ga.ejecutar(poblacion=5, generaciones=3, elitismo=0)
        self.assertEqual(r.generaciones, 3)
        self.assertEqual(r.historial, (10, 10, 10, 10))
        r = ga.ejecutar(poblacion=5, generaciones=3, objetivo=10)
        self.assertEqual(r.generaciones, 0)

    def test_caso_imposible_sin_ocultar_conflictos(self):
        p = problema()
        # Datos locales válidos por gen, pero globalmente no hay slots suficientes.
        p.dominios = [np.array([0], dtype=np.int32) for _ in range(4)]
        ga = AlgoritmoGenetico(p, semilla=1)
        r = ga.ejecutar(poblacion=4, generaciones=2)
        self.assertFalse(r.factible)
        self.assertEqual(r.conflictos, 6)
        self.assertEqual(len(r.mejor), 4)

    def test_rechazo_de_datos_erroneos_y_dominios_vacios(self):
        p = problema(solo_un_slot=True)
        self.assertTrue(p.errores)
        with self.assertRaisesRegex(ValueError, 'Datos con errores'):
            AlgoritmoGenetico(p)
        p = problema()
        p.dominios[0] = np.array([], dtype=np.int32)
        with self.assertRaisesRegex(ValueError, 'Dominio vacío'):
            AlgoritmoGenetico(p)

    def test_parametros_invalidos_y_fitness_nan(self):
        ga = AlgoritmoGenetico(problema())
        for parametros in ({'poblacion': 1}, {'poblacion': 3.5}, {'elitismo': 40},
                           {'generaciones': -1}, {'torneo': 0}, {'tasa_cruce': -1},
                           {'tasa_mutacion': 2}, {'fraccion_heuristica': -1}):
            with self.assertRaises(ValueError):
                ga.ejecutar(**parametros)
        with self.assertRaises(ValueError):
            AlgoritmoGenetico(problema(), fitness=lambda ind: np.nan).ejecutar(poblacion=4)

    def test_cli_exito_y_error_de_datos(self):
        with patch('ga.cargar_problema', return_value=problema()), redirect_stdout(StringIO()):
            self.assertEqual(main(['demo.xlsx', '--poblacion', '4', '--generaciones', '2']), 0)
        with patch('ga.cargar_problema', side_effect=ValueError('PROF_SIN_DISP')), redirect_stdout(StringIO()):
            self.assertEqual(main(['demo.xlsx']), 1)

    def test_factible_contempla_max_diario(self):
        from ga import ResultadoGA
        ind = np.zeros(4, dtype=np.int32)
        self.assertTrue(ResultadoGA(ind, 0.0, (0.0,), 0, conflictos=0, max_diario=0).factible)
        self.assertFalse(ResultadoGA(ind, -1000.0, (-1000.0,), 0, conflictos=0, max_diario=1).factible)


if __name__ == '__main__':
    unittest.main()
