"""Pruebas de la lectura de la plantilla de Excel."""
import os
import tempfile
import unittest

import openpyxl

from datos import cargar_problema

PLANTILLA = os.path.join(os.path.dirname(os.path.abspath(__file__)), "Plantilla_Horarios.xlsx")


def cargar_modificada(cambio):
    """Aplica cambio(libro) a una copia de la plantilla y la carga."""
    libro = openpyxl.load_workbook(PLANTILLA)
    cambio(libro)
    with tempfile.TemporaryDirectory() as carpeta:
        ruta = os.path.join(carpeta, "copia.xlsx")
        libro.save(ruta)
        return cargar_problema(ruta)


class TestPlantilla(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = cargar_problema(PLANTILLA, estricto=True)

    def test_carga_completa_sin_pendientes(self):
        self.assertEqual((self.p.n_genes, len(self.p.fijos)), (303, 68))
        self.assertFalse(self.p.clases["pseudo"].any())
        self.assertIn("DATOS_DE_PRUEBA", {i.codigo for i in self.p.incidencias})

    def test_ninguna_materia_puede_caer_sobre_una_actividad_fija(self):
        ocupados = {(g, s) for g, s, _ in self.p.fijos}
        for gen, grupo in enumerate(self.p.sesiones["grupo"]):
            self.assertFalse(any((grupo, int(s)) in ocupados for s in self.p.dominios[gen]))

    def test_codigos_de_disponibilidad(self):
        profesor = self.p.sesiones["profesor"].iloc[0]
        for codigo, disponibles in (("D", 70), ("D*", 70), ("N", 0), ("N*", 0), (None, 0)):
            def cambio(libro):
                for fila in libro["Disponibilidad"].iter_rows(min_row=2):
                    if fila[0].value == profesor:
                        for celda in fila[2:]:
                            celda.value = codigo
            p = cargar_modificada(cambio)
            self.assertEqual(p.G_disp.degree("P:" + profesor), disponibles, codigo)

    def test_errores_de_captura(self):
        def codigo_malo(libro):
            libro["Disponibilidad"]["C2"] = "X"

        def profesor_mal_escrito(libro):
            libro["Materias"]["D2"] = "Nombre inexistente"

        for cambio, esperado in ((codigo_malo, "CODIGO_INVALIDO"),
                                 (profesor_mal_escrito, "PROF_DESCONOCIDO")):
            self.assertIn(esperado, {i.codigo for i in cargar_modificada(cambio).errores})


if __name__ == "__main__":
    unittest.main()
