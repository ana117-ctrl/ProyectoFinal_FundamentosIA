"""Pruebas unitarias del módulo de salida, validación y exportación Excel (Persona 5)."""
from __future__ import annotations

from contextlib import redirect_stdout
from io import StringIO
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import numpy as np
import openpyxl
import pandas as pd

from datos import _norm, cargar_problema, construir_problema
from fitness import Evaluador
from ga import AlgoritmoGenetico
from salida import (
    _nombre_hoja_unico,
    ejecutar_mejor_corrida,
    exportar_excel,
    formatear_reporte_validacion,
    main,
    validar_horario,
)

PLANTILLA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Plantilla_Horarios.xlsx")

# 4 periodos de mañana (con receso tras el periodo 1) y 1 de tarde: 5 días × 5 periodos = 25 slots.
PERIODOS = [(420, 475), (475, 530), (550, 605), (605, 660), (840, 895)]
TODOS = {(d, ini) for d in range(5) for ini, _ in PERIODOS}
EXCEPTO_VIERNES = {s for s in TODOS if s[0] != 4}


def S(dia: int, periodo: int) -> int:
    return dia * 5 + periodo


def fila(prof, grupo, materia, horas=2, turno="matutino", pseudo=False):
    return dict(
        profesor=prof,
        grupo=grupo,
        grado=1,
        turno=turno,
        materia=materia,
        horas=horas,
        cuatrimestre="Primero",
        pseudo=pseudo,
    )


def crear_problema_controlado(filas=None, libres=None, fijos=None):
    filas = filas or [fila("P", "A", "X"), fila("P", "B", "X"), fila("Q", "A", "Y")]
    libres = libres or {}
    disp = {}
    for f in filas:
        disp[_norm(f["profesor"])] = dict(
            nombre=f["profesor"],
            slots=libres.get(f["profesor"], TODOS),
            pseudo=bool(f["pseudo"]),
        )
    return construir_problema(pd.DataFrame(filas), disp, PERIODOS, fijos=fijos)


# Horario base sin violaciones duras ni blandas para el problema por defecto.
BASE = [S(0, 0), S(1, 0), S(2, 0), S(3, 0), S(2, 0), S(3, 0)]


def ind_base(**cambios) -> np.ndarray:
    a = np.array(BASE, dtype=np.int32)
    for k, slot in cambios.items():
        a[int(k[1:])] = slot
    return a


class TestValidacion(unittest.TestCase):
    def setUp(self):
        self.p = crear_problema_controlado()

    def test_horario_valido_sin_violaciones(self):
        rep = validar_horario(self.p, ind_base())
        self.assertTrue(rep["valido"])
        self.assertTrue(rep["coincide_con_evaluador"])
        self.assertEqual(sum(rep["duras"].values()), 0)
        self.assertEqual(sum(rep["blandas"].values()), 0)
        self.assertEqual(rep["fitness"], 0.0)
        self.assertEqual(rep["detalles"], [])
        self.assertEqual(len(rep["por_grupo"]), 2)
        self.assertEqual(len(rep["por_profesor"]), 2)
        texto = formatear_reporte_validacion(rep)
        self.assertIn("VÁLIDO", texto)

    def test_detecta_empalmes_profesor_y_grupo(self):
        rep_p = validar_horario(self.p, ind_base(g2=S(0, 0)))
        self.assertFalse(rep_p["valido"])
        self.assertTrue(rep_p["coincide_con_evaluador"])
        self.assertEqual(rep_p["duras"]["profesor_doble"], 1)
        self.assertEqual(rep_p["duras"]["grupo_doble"], 0)
        self.assertTrue(any("H4" in d["regla"] for d in rep_p["detalles"]))

        rep_g = validar_horario(self.p, ind_base(g4=S(0, 0)))
        self.assertFalse(rep_g["valido"])
        self.assertTrue(rep_g["coincide_con_evaluador"])
        self.assertEqual(rep_g["duras"]["grupo_doble"], 1)
        self.assertTrue(any("H5" in d["regla"] for d in rep_g["detalles"]))

    def test_detecta_fuera_de_disponibilidad(self):
        p = crear_problema_controlado(libres={"Q": EXCEPTO_VIERNES})
        rep = validar_horario(p, ind_base(g4=S(4, 0)))
        self.assertFalse(rep["valido"])
        self.assertTrue(rep["coincide_con_evaluador"])
        self.assertEqual(rep["duras"]["disponibilidad"], 1)
        self.assertTrue(any("H1" in d["regla"] for d in rep["detalles"]))

    def test_detecta_traslape_con_actividad_fija_y_fuera_de_dominio(self):
        p = crear_problema_controlado(fijos={"A": {(0, 475): "Inglés I"}})
        rep = validar_horario(p, ind_base(g0=S(0, 1)))
        self.assertFalse(rep["valido"])
        self.assertEqual(rep["duras"]["traslape_fijas"], 1)
        self.assertEqual(rep["duras"]["fuera_dominio"], 1)
        self.assertTrue(any("H2 Actividad fija" in d["regla"] for d in rep["detalles"]))

    def test_detecta_horas_incumplidas_y_slot_invalido(self):
        rep = validar_horario(self.p, ind_base(g3=-1))
        self.assertFalse(rep["valido"])
        self.assertTrue(rep["coincide_con_evaluador"])
        self.assertEqual(rep["slots_invalidos"], 1)
        self.assertEqual(rep["duras"]["horas_incumplidas"], 1)

    def test_detecta_exceso_maximo_diario(self):
        p = crear_problema_controlado([fila("P", "A", "X", horas=3)])
        rep = validar_horario(p, np.array([S(0, 0), S(0, 1), S(0, 2)], dtype=np.int32))
        self.assertFalse(rep["valido"])
        self.assertTrue(rep["coincide_con_evaluador"])
        self.assertEqual(rep["duras"]["max_diario"], 1)
        self.assertTrue(any("H6" in d["regla"] for d in rep["detalles"]))

    def test_entradas_invalidas(self):
        for malo in ([0, 1], [[0] * 6], [0.5] * 6):
            with self.assertRaises(ValueError):
                validar_horario(self.p, malo)


class TestExportacionExcel(unittest.TestCase):
    def test_nombres_hoja_largos_y_con_caracteres_especiales(self):
        usados: set[str] = set()
        n1 = _nombre_hoja_unico("Docente: prueba [Habilidades/del*Pensamiento?]", usados, prefijo="P_")
        n2 = _nombre_hoja_unico("Docente: prueba [Habilidades/del*Pensamiento?]", usados, prefijo="P_")
        self.assertLessEqual(len(n1), 31)
        self.assertLessEqual(len(n2), 31)
        self.assertNotEqual(n1.lower(), n2.lower())
        for ch in ":\\/?*[]":
            self.assertNotIn(ch, n1)
            self.assertNotIn(ch, n2)

    def test_exportar_excel_sintetico_completo_con_graficas_y_enlaces(self):
        p = crear_problema_controlado(fijos={"A": {(0, 475): "Inglés I"}})
        pack = ejecutar_mejor_corrida(p, semillas=[1, 2], poblacion=6, generaciones=2)
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "horario_test.xlsx"
            salida = exportar_excel(
                p,
                pack["resultado"].mejor,
                ruta,
                resultado=pack["resultado"],
                evaluador=pack["evaluador"],
                metadatos={"excel": "sintetico", "semilla": pack["semilla"], "duracion": 0.123},
                separar_profesores=True,
                historiales_semillas=pack["historiales"],
                incluir_grafos=True,
            )
            self.assertTrue(salida.exists())
            wb = openpyxl.load_workbook(salida)
            for hoja in ("Resumen", "Validacion", "Graficas", "Horario_General", "A", "B", "Profesores", "P_P", "P_Q"):
                self.assertIn(hoja, wb.sheetnames)

            # Verificar acento en Miércoles, actividad fija, receso, leyenda y tabla de materias en A
            ws_a = wb["A"]
            celdas_a = [str(c.value) for row in ws_a.iter_rows() for c in row if c.value is not None]
            self.assertIn("Miércoles", celdas_a)
            self.assertTrue(any("Inglés I" in txt for txt in celdas_a))
            self.assertTrue(any("Receso" in txt for txt in celdas_a))
            self.assertTrue(any("Materias asignadas a A" in txt for txt in celdas_a))
            self.assertEqual(ws_a["A1"].value, "← Volver a Resumen")
            self.assertIsNotNone(ws_a["A1"].hyperlink)

            # Verificar hipervínculos en Resumen hacia grupos y profesores
            enlaces_res = [
                c.hyperlink.target for row in wb["Resumen"].iter_rows() for c in row
                if c.hyperlink is not None
            ]
            self.assertTrue(any("'A'!A1" in e for e in enlaces_res))
            self.assertTrue(any("'P_P'!A1" in e for e in enlaces_res))

            # Verificar que la hoja Graficas contiene las 3 gráficas + 2 grafos del problema
            self.assertEqual(len(wb["Graficas"]._images), 5)

            # Verificar ancho limpio de la columna C (Violaciones) en Validacion
            self.assertLessEqual(wb["Validacion"].column_dimensions["C"].width, 20)
            self.assertIn("HORARIO VÁLIDO", str(wb["Validacion"]["A3"].value))

            celdas_gen = [
                str(c.value) for row in wb["Horario_General"].iter_rows() for c in row if c.value is not None
            ]
            self.assertIn("Actividad fija", celdas_gen)

    def test_exportar_excel_con_plantilla_real(self):
        p = cargar_problema(PLANTILLA, estricto=True)
        ev = Evaluador(p, estricto=True)
        ga = AlgoritmoGenetico(p, fitness=ev.fitness, semilla=42)
        res = ga.ejecutar(poblacion=6, generaciones=2)
        rep = validar_horario(p, res.mejor, evaluador=ev, estricto=True)
        self.assertTrue(rep["coincide_con_evaluador"])
        self.assertTrue(rep["es_datos_de_prueba"])

        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "real.xlsx"
            exportar_excel(
                p,
                res.mejor,
                ruta,
                resultado=res,
                evaluador=ev,
                metadatos={"excel": "Plantilla_Horarios.xlsx", "semilla": 42},
            )
            wb = openpyxl.load_workbook(ruta)
            for grupo in sorted(p.clases["grupo"].unique()):
                self.assertIn(grupo, wb.sheetnames)
            for hoja in ("Resumen", "Validacion", "Graficas", "Horario_General", "Profesores"):
                self.assertIn(hoja, wb.sheetnames)
            self.assertEqual(len(wb["Graficas"]._images), 3)
            self.assertIn("datos de prueba", str(wb["Resumen"]["A2"].value).lower())


class TestCLISalida(unittest.TestCase):
    def test_cli_genera_excel_multicorrida_y_solo_validar(self):
        p = crear_problema_controlado()
        with tempfile.TemporaryDirectory() as carpeta:
            ruta = Path(carpeta) / "out.xlsx"
            buf = StringIO()
            with patch("salida.cargar_problema", return_value=p), redirect_stdout(buf):
                codigo = main([
                    "demo.xlsx", "--salida", str(ruta), "--semillas", "1", "2",
                    "--poblacion", "6", "--generaciones", "2",
                ])
            self.assertEqual(codigo, 0)
            self.assertTrue(ruta.exists())
            self.assertIn("Semillas evaluadas", buf.getvalue())
            self.assertIn("Excel generado en:", buf.getvalue())

            buf2 = StringIO()
            ruta2 = Path(carpeta) / "no_crear.xlsx"
            with patch("salida.cargar_problema", return_value=p), redirect_stdout(buf2):
                codigo2 = main([
                    "demo.xlsx", "--salida", str(ruta2), "--solo-validar",
                    "--semilla", "1", "--poblacion", "6", "--generaciones", "2",
                ])
            self.assertEqual(codigo2, 0)
            self.assertFalse(ruta2.exists())
            self.assertIn("VALIDACIÓN INDEPENDIENTE", buf2.getvalue())

    def test_cli_error_de_datos(self):
        buf = StringIO()
        with patch("salida.cargar_problema", side_effect=ValueError("PROF_SIN_DISP")), redirect_stdout(buf):
            codigo = main(["demo.xlsx"])
        self.assertEqual(codigo, 1)
        self.assertIn("PROF_SIN_DISP", buf.getvalue())

    def test_cli_archivo_abierto_muestra_mensaje_claro(self):
        p = crear_problema_controlado()
        buf = StringIO()
        with (
            patch("salida.cargar_problema", return_value=p),
            patch("openpyxl.Workbook.save", side_effect=PermissionError("locked")),
            redirect_stdout(buf),
        ):
            codigo = main([
                "demo.xlsx", "--salida", "abierto.xlsx",
                "--semilla", "1", "--poblacion", "6", "--generaciones", "2",
            ])
        self.assertEqual(codigo, 1)
        self.assertIn("está abierto", buf.getvalue())
        self.assertIn("--salida", buf.getvalue())


if __name__ == "__main__":
    unittest.main()
