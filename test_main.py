"""Pruebas de integración para el punto de entrada main.py."""
from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import openpyxl
import pandas as pd

from datos import construir_problema
from main import main

PLANTILLA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Plantilla_Horarios.xlsx")


def problema_prueba():
    filas = [
        dict(profesor="P", grupo=grupo, grado=1, turno="matutino",
             materia="X", horas=2, cuatrimestre="Primero", pseudo=False)
        for grupo in ("A", "B")
    ]
    periodos = [(420, 475), (475, 530), (530, 585)]
    slots = {(dia, inicio) for dia in range(5) for inicio, _ in periodos}
    return construir_problema(
        pd.DataFrame(filas),
        {"p": {"nombre": "P", "slots": slots}},
        periodos,
    )


class TestMain(unittest.TestCase):
    def test_integra_carga_fitness_y_algoritmo_genetico(self):
        salida = StringIO()
        with patch("main.cargar_problema", return_value=problema_prueba()) as cargar:
            with redirect_stdout(salida):
                codigo = main([
                    "demo.xlsx", "--semilla", "42", "--poblacion", "6",
                    "--generaciones", "2",
                ])

        cargar.assert_called_once_with("demo.xlsx", estricto=True)
        self.assertEqual(codigo, 0)
        self.assertIn("Fitness (a maximizar):", salida.getvalue())
        self.assertIn("Restricciones duras:", salida.getvalue())
        self.assertIn("Penalización total:", salida.getvalue())
        self.assertIn("Generaciones:          2", salida.getvalue())
        self.assertIn("Tiempo de ejecución:", salida.getvalue())

    def test_muestra_el_horario_de_un_grupo(self):
        salida = StringIO()
        with patch("main.cargar_problema", return_value=problema_prueba()):
            with redirect_stdout(salida):
                codigo = main(["demo.xlsx", "--poblacion", "6", "--generaciones", "2", "--grupo", "A"])
        self.assertEqual(codigo, 0)
        self.assertIn("=== HORARIO A ===", salida.getvalue())
        self.assertIn("X - P", salida.getvalue())

    def test_exporta_a_excel_desde_main(self):
        salida = StringIO()
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "desde_main.xlsx"
            with patch("main.cargar_problema", return_value=problema_prueba()):
                with redirect_stdout(salida):
                    codigo = main([
                        "demo.xlsx", "--poblacion", "6", "--generaciones", "2",
                        "--exportar", str(ruta),
                    ])
            self.assertEqual(codigo, 0)
            self.assertTrue(ruta.exists())
            wb = openpyxl.load_workbook(ruta)
            self.assertIn("Resumen", wb.sheetnames)
            self.assertIn("Validacion", wb.sheetnames)
            self.assertIn("Excel generado en:", salida.getvalue())

    def test_ejecucion_real_con_plantilla(self):
        salida = StringIO()
        with redirect_stdout(salida):
            codigo = main([PLANTILLA, "--semilla", "42", "--poblacion", "4", "--generaciones", "1"])
        self.assertIn(codigo, (0, 2))
        self.assertIn("Fitness (a maximizar):", salida.getvalue())

    def test_informa_error_de_datos_y_no_ejecuta_el_algoritmo(self):
        salida = StringIO()
        with patch("main.cargar_problema", side_effect=ValueError("PROF_SIN_DISP")):
            with redirect_stdout(salida):
                codigo = main(["demo.xlsx"])

        self.assertEqual(codigo, 1)
        self.assertIn("PROF_SIN_DISP", salida.getvalue())


if __name__ == "__main__":
    unittest.main()
