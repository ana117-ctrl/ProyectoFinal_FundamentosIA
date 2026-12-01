"""Pruebas del módulo fitness: usan Problema real construido con datos controlados."""
import os
import tempfile
import unittest

import numpy as np
import openpyxl
import pandas as pd

from datos import _norm, construir_problema
from fitness import (PESOS_BLANDAS, PESOS_DURAS, Evaluador, auditar_horas,
                     auditar_libro, contar_violaciones, crear_fitness)
from ga import AlgoritmoGenetico

# 4 periodos de mañana y 1 de tarde (14:00) por día: 5 días x 5 periodos = 25 slots.
PERIODOS = [(420, 475), (475, 530), (530, 585), (585, 640), (840, 895)]
TODOS = {(d, ini) for d in range(5) for ini, _ in PERIODOS}
EXCEPTO_VIERNES = {s for s in TODOS if s[0] != 4}


def S(dia, periodo):
    """Índice de slot: los slots se ordenan por (día, inicio)."""
    return dia * 5 + periodo


def fila(prof, grupo, materia, horas=2, turno="matutino", pseudo=False):
    return dict(profesor=prof, grupo=grupo, grado=1, turno=turno, materia=materia,
                horas=horas, cuatrimestre="Primero", pseudo=pseudo)


def problema(filas=None, libres=None, sin_bloque=()):
    """Por defecto: P da X a A y B; Q da Y a A. Genes: 0-1 (P,A,X) 2-3 (P,B,X) 4-5 (Q,A,Y)."""
    filas = filas or [fila("P", "A", "X"), fila("P", "B", "X"), fila("Q", "A", "Y")]
    libres = libres or {}
    disp = {}
    for f in filas:
        if f["pseudo"]:
            disp[_norm(f["profesor"])] = dict(nombre=f["profesor"], slots=TODOS, pseudo=True)
        elif f["profesor"] not in sin_bloque:
            disp[_norm(f["profesor"])] = dict(nombre=f["profesor"],
                                              slots=libres.get(f["profesor"], TODOS))
    return construir_problema(pd.DataFrame(filas), disp, PERIODOS)


# Horario sin ninguna violación (dura ni blanda) para el problema por defecto.
BASE = [S(0, 0), S(1, 0), S(2, 0), S(3, 0), S(0, 1), S(1, 1)]


def individuo(**cambios):
    """BASE con cambios {'g2': slot} (g<índice de gen>)."""
    a = np.array(BASE, dtype=np.int32)
    for k, slot in cambios.items():
        a[int(k[1:])] = slot
    return a


class TestFitness(unittest.TestCase):
    def setUp(self):
        self.p = problema()
        self.ev = Evaluador(self.p)

    def viol(self, ind):
        return self.ev.contar_violaciones(ind)

    def test_sesion_sin_conflicto(self):
        v = self.viol(individuo())
        self.assertEqual(sum(v["duras"].values()), 0)
        self.assertEqual(sum(v["blandas"].values()), 0)
        self.assertEqual(self.ev.fitness(individuo()), 0)
        self.assertTrue(self.ev.es_factible(individuo()))

    def test_profesor_doble(self):
        v = self.viol(individuo(g2=S(0, 0)))       # P en A y B a la vez
        self.assertEqual(v["duras"]["profesor_doble"], 1)
        self.assertEqual(v["duras"]["grupo_doble"], 0)
        self.assertEqual(self.ev.fitness(individuo(g2=S(0, 0))), -PESOS_DURAS["profesor_doble"])

    def test_grupo_doble(self):
        v = self.viol(individuo(g4=S(0, 0)))       # A con X (P) y Y (Q) a la vez
        self.assertEqual(v["duras"]["grupo_doble"], 1)
        self.assertEqual(v["duras"]["profesor_doble"], 0)
        self.assertFalse(self.ev.es_factible(individuo(g4=S(0, 0))))

    def test_profesor_fuera_de_disponibilidad(self):
        p = problema(libres={"Q": EXCEPTO_VIERNES})
        ev = Evaluador(p)
        self.assertEqual(ev.contar_violaciones(individuo())["duras"]["disponibilidad"], 0)
        v = ev.contar_violaciones(individuo(g4=S(4, 0)))   # Q el viernes
        self.assertEqual(v["duras"]["disponibilidad"], 1)
        self.assertEqual(v["duras"]["profesor_doble"] + v["duras"]["grupo_doble"], 0)

    def test_horas_incumplidas(self):
        v = self.viol(individuo(g3=-1))            # una sesión sin asignar
        self.assertEqual(v["duras"]["horas_incumplidas"], 1)
        self.assertEqual(v["duras"]["profesor_doble"] + v["duras"]["grupo_doble"], 0)
        # Dos sesiones de la misma materia y grupo encimadas: una hora efectiva menos.
        v = self.viol(individuo(g1=S(0, 0)))
        self.assertEqual(v["duras"]["horas_incumplidas"], 1)
        self.assertEqual(v["duras"]["grupo_doble"], 1)

    def test_hueco(self):
        v = self.viol(individuo(g4=S(0, 2)))       # grupo A: periodos 0 y 2 el lunes
        self.assertEqual(v["blandas"]["huecos"], 1)
        self.assertEqual(sum(v["duras"].values()), 0)
        self.assertLess(self.ev.fitness(individuo(g4=S(0, 2))), 0)

    def test_turno(self):
        v = self.viol(individuo(g2=S(2, 4)))       # grupo B (matutino) a las 14:00
        self.assertEqual(v["blandas"]["turno"], 1)
        self.assertEqual(sum(v["duras"].values()), 0)

    def test_distribucion(self):
        v = self.viol(individuo(g1=S(0, 3)))       # X de A: 2 sesiones el mismo día
        self.assertEqual(v["blandas"]["distribucion"], 1)

    def test_duras_pesan_mas_que_cualquier_combinacion_de_blandas(self):
        self.assertGreaterEqual(min(PESOS_DURAS.values()), 1000)
        self.assertLessEqual(max(PESOS_BLANDAS.values()), 10)
        self.assertLess(sum(PESOS_BLANDAS.values()), min(PESOS_DURAS.values()))
        self.assertLess(self.ev.penalizacion_blanda_maxima, min(PESOS_DURAS.values()))
        # Muy malo en blandas (5 de 6 sesiones fuera de turno) y sin duras...
        malo_blando = np.array([S(0, 4), S(1, 4), S(2, 4), S(3, 4), S(4, 4), S(0, 3)], dtype=np.int32)
        v = self.viol(malo_blando)
        self.assertEqual(sum(v["duras"].values()), 0)
        self.assertGreater(v["blandas"]["turno"], 0)
        # ...sigue siendo mejor que un solo choque con todo lo demás perfecto.
        self.assertGreater(self.ev.fitness(malo_blando), self.ev.fitness(individuo(g2=S(0, 0))))
        # Con muestras aleatorias, las blandas nunca superan su máximo teórico.
        rng = np.random.default_rng(0)
        for _ in range(200):
            ind = rng.integers(0, self.p.n_slots, size=self.p.n_genes).astype(np.int32)
            v = self.viol(ind)
            blanda = self.ev.penalizacion(dict(duras={k: 0 for k in v["duras"]}, blandas=v["blandas"]))
            self.assertLessEqual(blanda, self.ev.penalizacion_blanda_maxima + 1e-9)

    def test_coherente_con_contar_conflictos_de_datos(self):
        rng = np.random.default_rng(1)
        for _ in range(100):
            ind = self.p.individuo_aleatorio(rng)
            c = self.p.contar_conflictos(ind, por_tipo=True)
            d = self.viol(ind)["duras"]
            self.assertEqual(d["profesor_doble"], c["profesor"] + c["ambos"])
            self.assertEqual(d["grupo_doble"], c["grupo"] + c["ambos"])

    def test_profesor_sin_bloque_no_se_inventa(self):
        filas = [fila("P", "A", "X"), fila("Z", "B", "X")]
        p = problema(filas, sin_bloque=("Z",))
        with self.assertRaisesRegex(ValueError, "Z"):
            Evaluador(p)                            # estricto por defecto
        ev = Evaluador(p, estricto=False)
        self.assertEqual(ev.profesores_sin_disponibilidad, ["Z"])
        v = ev.contar_violaciones(np.array([S(0, 0), S(1, 0), S(2, 0), S(3, 0)], dtype=np.int32))
        self.assertEqual(v["no_evaluables"]["disponibilidad_no_confirmada"], 2)
        self.assertEqual(v["duras"]["disponibilidad"], 0)

    def test_sesion_sin_profesor_solo_restringe_al_grupo(self):
        filas = [fila("P", "A", "X"), fila("(sin asignar: Y / A)", "A", "Y", pseudo=True)]
        ev = Evaluador(problema(filas))
        v = ev.contar_violaciones(np.array([S(0, 0), S(1, 0), S(2, 0), S(2, 0)], dtype=np.int32))
        self.assertEqual(v["no_evaluables"]["sesiones_sin_profesor"], 2)
        self.assertEqual(v["duras"]["profesor_doble"], 0)   # el pseudo-profesor no existe
        self.assertEqual(v["duras"]["grupo_doble"], 1)

    def test_entradas_invalidas(self):
        for ind in ([1, 2], [[0] * 6], [0.0] * 6):
            with self.assertRaises(ValueError):
                self.ev.fitness(ind)

    def test_conectar_al_algoritmo_genetico(self):
        ga = AlgoritmoGenetico(self.p, semilla=3)
        fitness = crear_fitness(self.p)
        ga.fitness = fitness
        r = ga.ejecutar(poblacion=10, generaciones=5)
        self.assertTrue(np.isfinite(r.fitness))
        self.assertEqual(r.fitness, fitness(r.mejor))
        self.assertEqual(contar_violaciones(self.p, r.mejor)["duras"]["profesor_doble"]
                         + contar_violaciones(self.p, r.mejor)["duras"]["grupo_doble"], r.conflictos)


class TestAuditoria(unittest.TestCase):
    def test_auditar_horas(self):
        a = auditar_horas(problema())
        self.assertEqual((a["horas_requeridas"], a["horas_sin_profesor"], a["genes"]), (6, 0, 6))
        self.assertTrue(a["coincide_con_genes"])

    def test_formulas_sin_calcular_se_senalan(self):
        # openpyxl guarda fórmulas sin valor calculado: simula un libro sin recalcular.
        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Matriz ITI"
        ws.append([None])
        ws.append([None, "grupos", "Horas x materia", "Horas x Semana", "Resta", "Prof A", "Horas Cubiertas"])
        ws.append(["Horas Asignadas", None, None, None, None, "=SUM(F4:F5)", "=SUM(F3:F3)"])
        ws.append(["Algoritmos", 1, 6, "=C4*B4", "=D4-SUM(F4:F4)", 6])
        ws.append(["Bases", 1, 4, "=C5*B5", "=D5-SUM(F5:F5)", 4])
        ws.append(["Totales", 2, None, "=SUM(D4:D5)"])
        ws.append(["Horas restantes", None, None, "=D6-G3"])
        with tempfile.TemporaryDirectory() as d:
            ruta = os.path.join(d, "sin_calcular.xlsx")
            wb.save(ruta)
            a = auditar_libro(ruta)
        self.assertIn("D4", a["formulas_sin_valor"])
        self.assertEqual(a["horas_requeridas_verificables"], 10)   # B x C, no la fórmula
        self.assertIsNone(a["total_libro"])
        self.assertTrue(any("sin valor calculado" in n for n in a["notas"]))

    @unittest.skipUnless(os.path.exists("Horarios EneAbr18.xlsx"), "falta el libro de datos")
    def test_discrepancia_de_horas_del_libro_real(self):
        a = auditar_libro("Horarios EneAbr18.xlsx")
        self.assertEqual(a["total_libro"], 279)                     # lo que dice el libro
        self.assertEqual(a["horas_cubiertas_libro"], 299)
        self.assertEqual(a["horas_requeridas_verificables"], 303)   # lo verificable
        self.assertEqual(a["horas_asignadas_verificables"], 299)
        self.assertEqual(a["horas_sin_cubrir"], 4)
        self.assertEqual(a["formulas_sin_valor"], [])
        self.assertTrue(any("omite" in n for n in a["notas"]))


if __name__ == "__main__":
    unittest.main()
