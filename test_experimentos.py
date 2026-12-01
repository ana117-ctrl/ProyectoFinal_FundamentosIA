"""Pruebas del barrido experimental y sus archivos de salida."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest

import pandas as pd

from experimentos import _promedio_historiales, main

PLANTILLA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Plantilla_Horarios.xlsx")


class TestExperimentos(unittest.TestCase):
    def test_barrido_sintetico_exporta_tablas_y_curvas(self):
        with tempfile.TemporaryDirectory() as carpeta:
            salida = StringIO()
            with redirect_stdout(salida):
                codigo = main([
                    "--sintetico",
                    "--poblaciones", "4",
                    "--tasas-cruce", "0.8",
                    "--tasas-mutacion", "0.2",
                    "--generaciones", "2",
                    "--semillas", "42",
                    "--objetivos", "ninguno", "0",
                    "--elitismo", "1",
                    "--torneo", "2",
                    "--fraccion-heuristica", "0.5",
                    "--salida", carpeta,
                ])

            self.assertEqual(codigo, 0)
            detalle = pd.read_csv(Path(carpeta) / "corridas.csv")
            resumen = pd.read_csv(Path(carpeta) / "resumen.csv")
            self.assertEqual(len(detalle), 2)
            self.assertEqual(set(detalle["dataset"]), {
                "sintetico-integracion (2 grupos, 8 sesiones)"})
            self.assertEqual(set(detalle["criterio_paro"]), {
                "generaciones", "objetivo_fitness"})
            for col in ("factible", "duras_total", "max_diario", "huecos", "compactacion", "consecutivas"):
                self.assertIn(col, detalle.columns)
            for col in ("tasa_factibles", "huecos_promedio", "compactacion_promedio", "consecutivas_promedio"):
                self.assertIn(col, resumen.columns)
            self.assertEqual(len(resumen), 2)
            self.assertEqual(len(list(Path(carpeta).glob("convergencia_*.png"))), 2)
            self.assertIn("Dataset de las corridas: sintetico", salida.getvalue())

    def test_promedio_historiales_extiende_semillas_con_paro_anticipado(self):
        # Semilla 1 para en gen 1 con fitness 0.0; semilla 2 sigue hasta gen 3.
        prom = _promedio_historiales([
            (1, (-10.0, 0.0)),
            (2, (-10.0, -4.0, -2.0, -1.0)),
        ])
        self.assertEqual(prom, [-10.0, -2.0, -1.0, -0.5])
        # El promedio acumulado nunca debe bajar.
        self.assertEqual(prom, sorted(prom))

    def test_barrido_con_plantilla_real(self):
        with tempfile.TemporaryDirectory() as carpeta:
            salida = StringIO()
            with redirect_stdout(salida):
                codigo = main([
                    "--excel", PLANTILLA,
                    "--poblaciones", "4",
                    "--tasas-cruce", "0.8",
                    "--tasas-mutacion", "0.2",
                    "--generaciones", "1",
                    "--semillas", "42",
                    "--salida", carpeta,
                ])
            self.assertEqual(codigo, 0)
            detalle = pd.read_csv(Path(carpeta) / "corridas.csv")
            self.assertEqual(len(detalle), 1)
            self.assertEqual(detalle.iloc[0]["dataset"], "excel:Plantilla_Horarios.xlsx")


if __name__ == "__main__":
    unittest.main()
