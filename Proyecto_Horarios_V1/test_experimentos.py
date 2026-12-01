"""Pruebas del barrido experimental y sus archivos de salida."""
from pathlib import Path
import tempfile
import unittest
from contextlib import redirect_stdout
from io import StringIO

import pandas as pd

from experimentos import main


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
            self.assertEqual(len(resumen), 2)
            self.assertEqual(len(list(Path(carpeta).glob("convergencia_*.png"))), 2)
            self.assertIn("Dataset de las corridas: sintetico", salida.getvalue())


if __name__ == "__main__":
    unittest.main()
