"""Módulo de salida, validación independiente y exportación a Excel (Persona 5).

Genera un libro Excel (.xlsx) formateado con:
  - Resumen ejecutivo con hipervínculos clicables a cada grupo y profesor
  - Validación independiente (verificación H1-H6, actividades fijas, ventanas y cruce con fitness.py)
  - Gráficas embebidas (convergencia del AG, carga/huecos por grupo y por profesor)
  - Horario general en formato tabular con filtros (clases + actividades fijas)
  - Cuadrículas de horarios por grupo (una hoja por grupo con leyenda y tabla de materias)
  - Cuadrículas de horarios por profesor (hoja consolidada + opcional 1 hoja por profesor)

No modifica ningún módulo del resto del equipo: consume las interfaces públicas
de ``datos.py``, ``fitness.py`` y ``ga.py``.

Uso:
    python salida.py
    python salida.py --semillas 42 43 44 --poblacion 50 --generaciones 80
    python salida.py --salida mi_horario.xlsx --separar-profesores
    python salida.py --solo-validar
"""
from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime
from io import BytesIO
from math import ceil, comb
from pathlib import Path
import re
import tempfile
from time import perf_counter
from typing import Any

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import openpyxl
from openpyxl.cell.rich_text import CellRichText, TextBlock
from openpyxl.cell.text import InlineFont
from openpyxl.drawing.image import Image as XLImage
from openpyxl.styles import Alignment, Border, Font, PatternFill, Side
from openpyxl.utils import get_column_letter

from datos import (
    MAX_HORAS_MATERIA_DIA,
    Problema,
    cargar_problema,
    dibujar_asignacion,
    dibujar_disponibilidad,
)
from fitness import PESOS_BLANDAS, PESOS_DURAS, Evaluador
from ga import AlgoritmoGenetico, ResultadoGA

# Etiquetas con acentos correctos para visualización y reportes
_DIAS_EXCEL = ["Lunes", "Martes", "Miércoles", "Jueves", "Viernes", "Sábado"]

# ----------------------------------------------------------------------------
# Estilos de Excel
# ----------------------------------------------------------------------------
_BORDE_FINO = Side(border_style="thin", color="BFBFBF")
_BORDE_MEDIO = Side(border_style="medium", color="1F4E78")
_BORDE_CELDA = Border(left=_BORDE_FINO, right=_BORDE_FINO, top=_BORDE_FINO, bottom=_BORDE_FINO)
_BORDE_ENCABEZADO = Border(left=_BORDE_FINO, right=_BORDE_FINO, top=_BORDE_MEDIO, bottom=_BORDE_MEDIO)

_FILL_TITULO = PatternFill("solid", fgColor="1F4E78")
_FILL_SUBTITULO = PatternFill("solid", fgColor="D9E1F2")
_FILL_ENCABEZADO = PatternFill("solid", fgColor="2F5597")
_FILL_OK = PatternFill("solid", fgColor="E2EFDA")
_FILL_ERROR = PatternFill("solid", fgColor="FCE4D6")
_FILL_AVISO = PatternFill("solid", fgColor="FFF2CC")
_FILL_FIJA = PatternFill("solid", fgColor="E7E6E6")
_FILL_RECESO = PatternFill("solid", fgColor="F2F2F2")
_FILL_CEBRA = PatternFill("solid", fgColor="F9FAFC")
_FILL_TOTAL = PatternFill("solid", fgColor="EDF2F8")

_FONT_TITULO = Font(name="Calibri", size=14, bold=True, color="FFFFFF")
_FONT_SUBTITULO = Font(name="Calibri", size=11, bold=True, color="1F4E78")
_FONT_ENCABEZADO = Font(name="Calibri", size=10, bold=True, color="FFFFFF")
_FONT_NORMAL = Font(name="Calibri", size=10, color="1F1F1F")
_FONT_NEGRITA = Font(name="Calibri", size=10, bold=True, color="1F1F1F")
_FONT_OK = Font(name="Calibri", size=10, bold=True, color="274E13")
_FONT_ERROR = Font(name="Calibri", size=10, bold=True, color="9C0006")
_FONT_AVISO = Font(name="Calibri", size=10, bold=True, color="7F6000")
_FONT_FIJA = Font(name="Calibri", size=9, italic=True, color="333333")
_FONT_RECESO = Font(name="Calibri", size=9, italic=True, color="595959")
_FONT_LINK = Font(name="Calibri", size=10, bold=True, color="0563C1", underline="single")
_FONT_VOLVER = Font(name="Calibri", size=9, italic=True, color="0563C1", underline="single")

_INLINE_MATERIA = InlineFont(rFont="Calibri", sz=9, b=True, color="1F1F1F")
_INLINE_DETALLE = InlineFont(rFont="Calibri", sz=8.5, b=False, color="404040")

_ALIGN_IZQ = Alignment(horizontal="left", vertical="center", wrap_text=True)
_ALIGN_CENTRO = Alignment(horizontal="center", vertical="center", wrap_text=True)
_ALIGN_DER = Alignment(horizontal="right", vertical="center", wrap_text=True)

# Paleta pastel armónica (sin grises: el gris queda reservado para actividades fijas)
_PALETA_MATERIAS = [
    "DDEBF7",  # azul cielo
    "E2EFDA",  # verde menta
    "FFF2CC",  # crema
    "E4DFEC",  # lavanda
    "FDE9D9",  # durazno
    "DAEEF3",  # turquesa
    "F2DCDB",  # rosa suave
    "EBF1DE",  # lima suave
    "D9E1F2",  # azul pastel
    "FCE4D6",  # salmón claro
    "E0F2F1",  # agua
    "F3E5F5",  # lila
]

_CARACTERES_PROHIBIDOS_HOJA = re.compile(r"[:\\/?*\[\]]")
_ANCHO_COL_DIA = 29.0


def _dia_etiqueta(dia: int) -> str:
    if 0 <= dia < len(_DIAS_EXCEL):
        return _DIAS_EXCEL[dia]
    return f"Día {dia + 1}"


def _mapa_colores_materias(materias: list[str] | set[str]) -> dict[str, PatternFill]:
    """Asigna colores pastel distintos y ordenados a cada materia de un grupo/profesor."""
    unicas = sorted({str(m) for m in materias})
    return {
        mat: PatternFill("solid", fgColor=_PALETA_MATERIAS[i % len(_PALETA_MATERIAS)])
        for i, mat in enumerate(unicas)
    }


def _nombre_hoja_unico(nombre: str, usados_lower: set[str], prefijo: str = "") -> str:
    """Genera un nombre de hoja válido en Excel (≤31 caracteres y único)."""
    limpio = _CARACTERES_PROHIBIDOS_HOJA.sub(" ", str(nombre))
    limpio = re.sub(r"\s+", " ", limpio).strip(" '")
    base = f"{prefijo}{limpio}" if prefijo else limpio
    if not base:
        base = "Hoja"
    candidato = base[:31].rstrip(" '")
    if not candidato:
        candidato = "Hoja"
    if candidato.lower() not in usados_lower:
        usados_lower.add(candidato.lower())
        return candidato
    contador = 2
    while True:
        sufijo = f"_{contador}"
        recortado = base[: 31 - len(sufijo)].rstrip(" '")
        candidato = f"{recortado}{sufijo}"
        if candidato.lower() not in usados_lower:
            usados_lower.add(candidato.lower())
            return candidato
        contador += 1


def _altura_fila_texto(textos: list[str], ancho_col: float, pts_linea: float = 14.0, minimo: float = 24.0) -> float:
    """Calcula la altura necesaria en puntos considerando el ajuste automático de línea."""
    caracteres_por_linea = max(8.0, ancho_col - 3.0)
    max_lineas = 1
    for texto in textos:
        lineas = 0
        for parrafo in str(texto).splitlines() or [""]:
            lineas += max(1, ceil(len(parrafo) / caracteres_por_linea))
        max_lineas = max(max_lineas, lineas)
    return max(minimo, max_lineas * pts_linea + 10.0)


def _enlace_hoja(hoja: str, celda: str = "A1") -> str:
    escapado = hoja.replace("'", "''")
    return f"#'{escapado}'!{celda}"


# ----------------------------------------------------------------------------
# Validación independiente del horario
# ----------------------------------------------------------------------------
def _validar_array_individuo(problema: Problema, individuo) -> np.ndarray:
    a = np.asarray(individuo)
    if a.shape != (problema.n_genes,) or not np.issubdtype(a.dtype, np.integer):
        raise ValueError(
            f"El individuo debe ser un vector entero de longitud {problema.n_genes}."
        )
    return a.astype(np.int64, copy=False)


def _huecos_por_dias(ocupacion_por_dia: dict[int, set[int]]) -> int:
    """Cuenta periodos libres entre la primera y la última clase en cada día."""
    total = 0
    for periodos in ocupacion_por_dia.values():
        if len(periodos) >= 2:
            total += max(periodos) - min(periodos) + 1 - len(periodos)
    return total


def validar_horario(
    problema: Problema,
    individuo,
    evaluador: Evaluador | None = None,
    estricto: bool = True,
) -> dict[str, Any]:
    """Valida de forma independiente todas las restricciones duras y métricas del horario.

    Comprueba directamente sobre ``problema`` e ``individuo``:
      - Slots dentro de rango válido
      - H1: Disponibilidad confirmada del profesor (G_disp)
      - H2: Dominio permitido del gen (ventana horaria del grupo y actividades fijas)
      - H3: Cobertura exacta de horas semanales por clase
      - H4: Sin empalmes de profesor
      - H5: Sin empalmes de grupo
      - H6: Máximo 2 horas por día de una misma materia en un grupo

    Además realiza una verificación cruzada contra ``fitness.Evaluador`` para
    confirmar consistencia y recolectar las métricas blandas.
    """
    a = _validar_array_individuo(problema, individuo)
    ev = evaluador if evaluador is not None else Evaluador(problema, estricto=estricto)

    n_slots = problema.n_slots
    sesiones = problema.sesiones
    clases_idx = problema.clases.set_index("clase_id")
    fijos_map = {(g, int(s)): act for g, s, act in problema.fijos}

    detalles: list[dict[str, str]] = []
    slots_invalidos = 0
    viol_disponibilidad = 0
    viol_fuera_dominio = 0
    viol_traslape_fijas = 0

    por_prof_slot: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    por_grupo_slot: dict[tuple[str, int], list[dict[str, Any]]] = defaultdict(list)
    por_clase_slots: dict[int, set[int]] = defaultdict(set)
    por_mat_dia: dict[tuple[str, str, int], list[int]] = defaultdict(list)

    ocupacion_grupo: dict[str, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    ocupacion_prof: dict[str, dict[int, set[int]]] = defaultdict(lambda: defaultdict(set))
    fuera_turno_grupo: dict[str, int] = defaultdict(int)
    fuera_disp_prof: dict[str, int] = defaultdict(int)
    horas_prof: dict[str, int] = defaultdict(int)
    grupos_prof: dict[str, set[str]] = defaultdict(set)

    # Registrar actividades fijas como periodos ocupados del grupo
    fijas_por_grupo: dict[str, int] = defaultdict(int)
    for g, s, _act in problema.fijos:
        fijas_por_grupo[g] += 1
        ocupacion_grupo[g][int(problema.slot_dia[s])].add(int(problema.slot_periodo[s]))

    # Recorrido gen por gen (sesión por sesión)
    for i, row in enumerate(sesiones.itertuples(index=False)):
        s = int(a[i])
        clase_id = int(row.clase_id)
        es_pseudo = bool(clases_idx.loc[clase_id, "pseudo"])
        grupo = str(row.grupo)
        profesor = str(row.profesor)
        materia = str(row.materia)

        if s < 0 or s >= n_slots:
            slots_invalidos += 1
            detalles.append({
                "tipo": "Dura",
                "regla": "H3 / Slot inválido",
                "entidad": f"{grupo} - {materia}",
                "horario": f"slot={s}",
                "descripcion": f"La sesión {i} ({profesor}) tiene un índice de slot fuera de rango.",
            })
            continue

        etiqueta = problema.slot_labels[s]
        dia = int(problema.slot_dia[s])
        periodo = int(problema.slot_periodo[s])

        # H1: Disponibilidad del profesor en G_disp
        if not es_pseudo:
            nodo_p = "P:" + profesor
            if nodo_p in problema.G_disp:
                if not problema.G_disp.has_edge(nodo_p, f"S:{s}"):
                    viol_disponibilidad += 1
                    fuera_disp_prof[profesor] += 1
                    detalles.append({
                        "tipo": "Dura",
                        "regla": "H1 Disponibilidad",
                        "entidad": profesor,
                        "horario": etiqueta,
                        "descripcion": f"{profesor} asignado a {materia} ({grupo}) fuera de su disponibilidad.",
                    })

        # H2: Traslape con actividad fija y pertenencia al dominio
        if (grupo, s) in fijos_map:
            viol_traslape_fijas += 1
            detalles.append({
                "tipo": "Dura",
                "regla": "H2 Actividad fija",
                "entidad": grupo,
                "horario": etiqueta,
                "descripcion": f"{materia} se encima con la actividad fija '{fijos_map[(grupo, s)]}'.",
            })
        if not bool(problema.mascara[i, s]):
            viol_fuera_dominio += 1
            if (grupo, s) not in fijos_map and (es_pseudo or (
                ("P:" + profesor) in problema.G_disp
                and problema.G_disp.has_edge("P:" + profesor, f"S:{s}")
            )):
                detalles.append({
                    "tipo": "Dura",
                    "regla": "H2 Ventana del grupo",
                    "entidad": grupo,
                    "horario": etiqueta,
                    "descripcion": f"{materia} quedó fuera de la ventana de horas permitida para {grupo}.",
                })

        registro = {
            "gen": i,
            "clase_id": clase_id,
            "profesor": profesor,
            "grupo": grupo,
            "materia": materia,
            "pseudo": es_pseudo,
        }
        por_grupo_slot[(grupo, s)].append(registro)
        if not es_pseudo:
            por_prof_slot[(profesor, s)].append(registro)
            ocupacion_prof[profesor][dia].add(periodo)
            horas_prof[profesor] += 1
            grupos_prof[profesor].add(grupo)

        por_clase_slots[clase_id].add(s)
        por_mat_dia[(grupo, materia, dia)].append(periodo)
        ocupacion_grupo[grupo][dia].add(periodo)

        if problema.slot_turno[s] != str(row.turno):
            fuera_turno_grupo[grupo] += 1

    # H4: Empalmes de profesor
    viol_prof_doble = 0
    choques_por_prof: dict[str, int] = defaultdict(int)
    for (profesor, s), items in sorted(por_prof_slot.items()):
        if len(items) > 1:
            pares = comb(len(items), 2)
            viol_prof_doble += pares
            choques_por_prof[profesor] += pares
            clases_txt = ", ".join(f"{x['materia']} ({x['grupo']})" for x in items)
            detalles.append({
                "tipo": "Dura",
                "regla": "H4 Profesor doble",
                "entidad": profesor,
                "horario": problema.slot_labels[s],
                "descripcion": f"{len(items)} clases simultáneas ({pares} par/es): {clases_txt}.",
            })

    # H5: Empalmes de grupo
    viol_grupo_doble = 0
    choques_por_grupo: dict[str, int] = defaultdict(int)
    for (grupo, s), items in sorted(por_grupo_slot.items()):
        if len(items) > 1:
            pares = comb(len(items), 2)
            viol_grupo_doble += pares
            choques_por_grupo[grupo] += pares
            clases_txt = ", ".join(f"{x['materia']} ({x['profesor']})" for x in items)
            detalles.append({
                "tipo": "Dura",
                "regla": "H5 Grupo doble",
                "entidad": grupo,
                "horario": problema.slot_labels[s],
                "descripcion": f"{len(items)} sesiones simultáneas ({pares} par/es): {clases_txt}.",
            })

    # H3: Horas semanales requeridas por clase
    viol_horas = 0
    for clase_id, row in clases_idx.iterrows():
        req = int(row["horas"])
        cubiertas = len(por_clase_slots.get(int(clase_id), set()))
        if cubiertas < req:
            faltan = req - cubiertas
            viol_horas += faltan
            detalles.append({
                "tipo": "Dura",
                "regla": "H3 Horas incumplidas",
                "entidad": f"{row['grupo']} - {row['materia']}",
                "horario": "Semana",
                "descripcion": f"Requiere {req} h, pero solo tiene {cubiertas} h efectivas ({row['profesor']}).",
            })

    # H6: Máximo diario por materia y grupo
    viol_max_diario = 0
    max_diario_por_grupo: dict[str, int] = defaultdict(int)
    for (grupo, materia, dia), periodos in sorted(por_mat_dia.items()):
        if len(periodos) > MAX_HORAS_MATERIA_DIA:
            exceso = len(periodos) - MAX_HORAS_MATERIA_DIA
            viol_max_diario += exceso
            max_diario_por_grupo[grupo] += exceso
            detalles.append({
                "tipo": "Dura",
                "regla": "H6 Máximo diario",
                "entidad": f"{grupo} - {materia}",
                "horario": _dia_etiqueta(dia),
                "descripcion": (
                    f"{len(periodos)} h en un mismo día (máximo permitido: {MAX_HORAS_MATERIA_DIA})."
                ),
            })

    # Verificación cruzada con Evaluador (fitness.py)
    ev_viol = ev.contar_violaciones(a)
    penalizacion = float(ev.penalizacion(ev_viol))
    fitness_val = float(ev.fitness(a))
    if fitness_val == 0:
        fitness_val = 0.0

    duras_indep = {
        "profesor_doble": viol_prof_doble,
        "grupo_doble": viol_grupo_doble,
        "disponibilidad": viol_disponibilidad,
        "horas_incumplidas": viol_horas,
        "max_diario": viol_max_diario,
        "traslape_fijas": viol_traslape_fijas,
        "fuera_dominio": viol_fuera_dominio,
    }
    coincide = all(
        duras_indep[clave] == ev_viol["duras"][clave]
        for clave in ("profesor_doble", "grupo_doble", "disponibilidad", "horas_incumplidas", "max_diario")
    )
    valido = (
        slots_invalidos == 0
        and all(v == 0 for v in duras_indep.values())
        and ev.es_factible(a)
    )

    # Resumen por grupo
    por_grupo: list[dict[str, Any]] = []
    for grupo, df_g in problema.clases.groupby("grupo", sort=True):
        horas_clase = int(df_g["horas"].sum())
        fijas = int(fijas_por_grupo.get(grupo, 0))
        occ = ocupacion_grupo.get(grupo, {})
        por_grupo.append({
            "grupo": str(grupo),
            "turno": str(df_g["turno"].iloc[0]),
            "horas_clase": horas_clase,
            "actividades_fijas": fijas,
            "total_periodos": horas_clase + fijas,
            "dias_activos": sum(1 for ps in occ.values() if ps),
            "huecos": _huecos_por_dias(occ),
            "fuera_turno": int(fuera_turno_grupo.get(grupo, 0)),
            "choques_grupo": int(choques_por_grupo.get(grupo, 0)),
            "exceso_max_diario": int(max_diario_por_grupo.get(grupo, 0)),
        })

    # Resumen por profesor (solo profesores reales con carga)
    profs_reales = sorted(problema.clases.loc[~problema.clases["pseudo"], "profesor"].unique())
    por_profesor: list[dict[str, Any]] = []
    for prof in profs_reales:
        occ = ocupacion_prof.get(prof, {})
        por_profesor.append({
            "profesor": str(prof),
            "horas": int(horas_prof.get(prof, 0)),
            "grupos": len(grupos_prof.get(prof, set())),
            "dias_activos": sum(1 for ps in occ.values() if ps),
            "huecos": _huecos_por_dias(occ),
            "fuera_disponibilidad": int(fuera_disp_prof.get(prof, 0)),
            "choques_profesor": int(choques_por_prof.get(prof, 0)),
        })

    incidencias_datos = [
        {"nivel": i.nivel, "codigo": i.codigo, "mensaje": i.mensaje}
        for i in sorted(
            problema.incidencias,
            key=lambda x: ("ERROR", "AVISO", "INFO").index(x.nivel)
            if x.nivel in ("ERROR", "AVISO", "INFO") else 3,
        )
    ]
    es_datos_de_prueba = any(i["codigo"] == "DATOS_DE_PRUEBA" for i in incidencias_datos)

    return {
        "valido": valido,
        "coincide_con_evaluador": coincide,
        "fitness": fitness_val,
        "penalizacion": penalizacion,
        "slots_invalidos": slots_invalidos,
        "duras": duras_indep,
        "blandas": dict(ev_viol["blandas"]),
        "no_evaluables": dict(ev_viol["no_evaluables"]),
        "detalles": detalles,
        "por_grupo": por_grupo,
        "por_profesor": por_profesor,
        "es_datos_de_prueba": es_datos_de_prueba,
        "incidencias_datos": incidencias_datos,
    }


def formatear_reporte_validacion(reporte: dict[str, Any]) -> str:
    """Genera un resumen textual legible del reporte de validación."""
    estado = "VÁLIDO (cumple todas las restricciones duras)" if reporte["valido"] else "CON VIOLACIONES DURAS"
    lineas = [
        "=== VALIDACIÓN INDEPENDIENTE DEL HORARIO ===",
        f"Estado global         : {estado}",
        f"Coincide con fitness  : {'sí' if reporte['coincide_con_evaluador'] else 'NO (revisar)'}",
        f"Fitness / Penalización: {reporte['fitness']:.6f} / {reporte['penalizacion']:.6f}",
        f"Restricciones duras   : {reporte['duras']}",
        f"Restricciones blandas : {reporte['blandas']}",
        f"No evaluables         : {reporte['no_evaluables']}",
    ]
    if reporte["es_datos_de_prueba"]:
        lineas.append("Aviso                 : Generado con datos de prueba (D*/N*); no es oficial.")
    if reporte["detalles"]:
        lineas.append(f"Violaciones detalladas ({len(reporte['detalles'])}):")
        for d in reporte["detalles"][:20]:
            lineas.append(f"  - [{d['regla']}] {d['entidad']} @ {d['horario']}: {d['descripcion']}")
        if len(reporte["detalles"]) > 20:
            lineas.append(f"  ... y {len(reporte['detalles']) - 20} más.")
    return "\n".join(lineas)


# ----------------------------------------------------------------------------
# Gráficas embebidas para la hoja Graficas
# ----------------------------------------------------------------------------
def _fig_a_imagen_excel(fig, ancho_px: int = 720) -> XLImage:
    buf = BytesIO()
    fig.savefig(buf, format="png", dpi=150, bbox_inches="tight")
    plt.close(fig)
    buf.seek(0)
    img = XLImage(buf)
    if img.width and img.width > ancho_px:
        escala = ancho_px / img.width
        img.width = int(img.width * escala)
        img.height = int(img.height * escala)
    return img


def _grafica_convergencia(
    historiales: list[tuple[str, tuple[float, ...]]],
    ganadora: str | None = None,
) -> XLImage:
    fig, ax = plt.subplots(figsize=(8.2, 4.0))
    for etiqueta, hist in historiales:
        es_ganadora = ganadora is None or etiqueta == ganadora
        ax.plot(
            range(len(hist)),
            hist,
            linewidth=2.4 if es_ganadora else 1.2,
            alpha=1.0 if es_ganadora else 0.5,
            marker="o" if len(hist) <= 30 else None,
            markersize=3.5,
            color="#1F4E78" if es_ganadora and len(historiales) == 1 else None,
            label=f"{etiqueta} (final: {hist[-1]:.4f})" if hist else etiqueta,
        )
    ax.set_title("Convergencia del Algoritmo Genético (Mejor fitness acumulado)", fontsize=11, fontweight="bold")
    ax.set_xlabel("Generación")
    ax.set_ylabel("Fitness (mayor es mejor, 0 = óptimo)")
    ax.grid(True, linestyle="--", alpha=0.4)
    ax.legend(fontsize=8.5, loc="lower right")
    fig.tight_layout()
    return _fig_a_imagen_excel(fig, ancho_px=740)


def _grafica_grupos(por_grupo: list[dict[str, Any]]) -> XLImage:
    grupos = [g["grupo"] for g in por_grupo]
    clases = np.array([g["horas_clase"] for g in por_grupo])
    fijas = np.array([g["actividades_fijas"] for g in por_grupo])
    huecos = np.array([g["huecos"] for g in por_grupo])
    x = np.arange(len(grupos))

    fig, ax = plt.subplots(figsize=(8.2, 4.0))
    ax.bar(x, clases, width=0.55, label="Horas de clase", color="#2F5597")
    ax.bar(x, fijas, width=0.55, bottom=clases, label="Actividades fijas", color="#9DC3E6")
    ax.bar(x + 0.30, huecos, width=0.22, label="Huecos (blanda)", color="#ED7D31")
    ax.set_xticks(x)
    ax.set_xticklabels(grupos, rotation=30, ha="right", fontsize=8.5)
    ax.set_ylabel("Periodos por semana")
    ax.set_title("Carga horaria, actividades fijas y huecos por grupo", fontsize=11, fontweight="bold")
    ax.grid(True, axis="y", linestyle="--", alpha=0.4)
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    return _fig_a_imagen_excel(fig, ancho_px=740)


def _imagen_desde_png_bytes(datos_png: bytes, ancho_px: int = 740) -> XLImage:
    buf = BytesIO(datos_png)
    img = XLImage(buf)
    if img.width and img.width > ancho_px:
        escala = ancho_px / img.width
        img.width = int(img.width * escala)
        img.height = int(img.height * escala)
    return img


def _grafos_problema_a_imagenes(problema: Problema) -> list[XLImage]:
    """Genera las imágenes de los grafos de asignación y disponibilidad de datos.py."""
    imagenes: list[XLImage] = []
    with tempfile.TemporaryDirectory() as carpeta:
        ruta_asig = str(Path(carpeta) / "grafo_asignacion.png")
        ruta_disp = str(Path(carpeta) / "grafo_disponibilidad.png")
        dibujar_asignacion(problema, ruta_asig)
        dibujar_disponibilidad(problema, ruta_disp)
        imagenes.append(_imagen_desde_png_bytes(Path(ruta_asig).read_bytes(), ancho_px=740))
        imagenes.append(_imagen_desde_png_bytes(Path(ruta_disp).read_bytes(), ancho_px=740))
    return imagenes


def _grafica_profesores(por_profesor: list[dict[str, Any]]) -> XLImage:
    ordenados = sorted(por_profesor, key=lambda p: (p["huecos"], p["horas"]), reverse=True)[:15]
    ordenados.reverse()
    nombres = [
        p["profesor"] if len(p["profesor"]) <= 30 else p["profesor"][:28] + "…"
        for p in ordenados
    ]
    horas = np.array([p["horas"] for p in ordenados])
    huecos = np.array([p["huecos"] for p in ordenados])
    y = np.arange(len(nombres))

    fig, ax = plt.subplots(figsize=(8.2, max(3.8, 0.32 * len(nombres) + 1.2)))
    ax.barh(y - 0.18, horas, height=0.35, label="Horas asignadas", color="#2F5597")
    ax.barh(y + 0.18, huecos, height=0.35, label="Huecos del profesor", color="#ED7D31")
    ax.set_yticks(y)
    ax.set_yticklabels(nombres, fontsize=8)
    ax.set_xlabel("Periodos por semana")
    titulo = (
        "Top 15 profesores con más huecos vs. horas asignadas"
        if len(por_profesor) > 15
        else "Horas asignadas y huecos por profesor"
    )
    ax.set_title(titulo, fontsize=11, fontweight="bold")
    ax.grid(True, axis="x", linestyle="--", alpha=0.4)
    ax.legend(fontsize=8.5)
    fig.tight_layout()
    return _fig_a_imagen_excel(fig, ancho_px=740)


# ----------------------------------------------------------------------------
# Utilidades de formato para openpyxl
# ----------------------------------------------------------------------------
def _configurar_pagina(ws, horizontal: bool = True) -> None:
    ws.views.sheetView[0].showGridLines = True
    ws.page_setup.orientation = ws.ORIENTATION_LANDSCAPE if horizontal else ws.ORIENTATION_PORTRAIT
    ws.page_setup.paperSize = ws.PAPERSIZE_LETTER
    ws.sheet_properties.pageSetUpPr.fitToPage = True
    ws.page_setup.fitToWidth = 1
    ws.page_setup.fitToHeight = 0


def _escribir_banner(ws, fila: int, col_fin: int, texto: str, fill=_FILL_TITULO, font=_FONT_TITULO) -> int:
    ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=col_fin)
    celda = ws.cell(row=fila, column=1, value=texto)
    celda.fill = fill
    celda.font = font
    celda.alignment = _ALIGN_IZQ
    ws.row_dimensions[fila].height = 26 if fill is _FILL_TITULO else 21
    return fila + 1


def _escribir_link_volver(ws, fila: int, col: int = 1, hoja_resumen: str = "Resumen") -> int:
    c = ws.cell(row=fila, column=col, value="← Volver a Resumen")
    c.hyperlink = _enlace_hoja(hoja_resumen, "A1")
    c.font = _FONT_VOLVER
    c.alignment = _ALIGN_IZQ
    ws.row_dimensions[fila].height = 17
    return fila + 1


def _escribir_tabla(
    ws,
    fila_inicio: int,
    encabezados: list[str],
    filas: list[list[Any]],
    alineaciones: list[Alignment] | None = None,
    anchos_hint: list[float] | None = None,
) -> int:
    for col, titulo in enumerate(encabezados, start=1):
        c = ws.cell(row=fila_inicio, column=col, value=titulo)
        c.fill = _FILL_ENCABEZADO
        c.font = _FONT_ENCABEZADO
        c.alignment = _ALIGN_CENTRO
        c.border = _BORDE_ENCABEZADO
    ws.row_dimensions[fila_inicio].height = 22

    fila = fila_inicio + 1
    for idx, valores in enumerate(filas):
        alt = 19.0
        for col, val in enumerate(valores, start=1):
            c = ws.cell(row=fila, column=col, value=val)
            c.font = _FONT_NORMAL
            c.border = _BORDE_CELDA
            c.alignment = alineaciones[col - 1] if alineaciones else _ALIGN_IZQ
            if idx % 2 == 1:
                c.fill = _FILL_CEBRA
            if anchos_hint and col - 1 < len(anchos_hint) and val is not None:
                alt = max(alt, _altura_fila_texto([str(val)], anchos_hint[col - 1], pts_linea=13.5, minimo=19.0))
        ws.row_dimensions[fila].height = alt
        fila += 1
    return fila


def _ajustar_anchos(ws, min_ancho: int = 10, max_ancho: int = 44) -> None:
    anchos: dict[int, int] = {}
    for row in ws.iter_rows():
        for cell in row:
            if cell.value is None or cell.coordinate in ws.merged_cells:
                continue
            lineas = str(cell.value).splitlines() or [""]
            largo = max(len(ln) for ln in lineas) + 3
            col = cell.column
            if largo > anchos.get(col, 0):
                anchos[col] = largo
    for col, ancho in anchos.items():
        ws.column_dimensions[get_column_letter(col)].width = max(min_ancho, min(max_ancho, ancho))


def _estructura_periodos(problema: Problema) -> tuple[list[int], list[str], dict[int, int], list[int]]:
    """Extrae días ordenados, etiquetas de periodo ordenadas y su bloque contiguo."""
    dias = sorted({int(d) for d in problema.slot_dia})
    periodo_etiqueta: dict[int, str] = {}
    periodo_bloque: dict[int, int] = {}
    for s, etiqueta in enumerate(problema.slot_labels):
        per = int(problema.slot_periodo[s])
        if per not in periodo_etiqueta:
            periodo_etiqueta[per] = etiqueta.split(" ", 1)[1] if " " in etiqueta else etiqueta
            periodo_bloque[per] = int(problema.slot_bloque[s])
    periodos_ord = sorted(periodo_etiqueta)
    etiquetas_per = [periodo_etiqueta[p] for p in periodos_ord]
    return dias, etiquetas_per, periodo_bloque, periodos_ord


def _escribir_leyenda(ws, fila: int) -> int:
    c0 = ws.cell(row=fila, column=1, value="Leyenda:")
    c0.font = _FONT_NEGRITA
    c0.alignment = _ALIGN_DER

    items = [
        (2, "Clase programada (color por materia)", PatternFill("solid", fgColor=_PALETA_MATERIAS[0]), _FONT_NORMAL),
        (3, "Actividad fija (Inglés / Valores / CAI)", _FILL_FIJA, _FONT_FIJA),
        (4, "Receso entre bloques", _FILL_RECESO, _FONT_RECESO),
        (5, "Conflicto / empalme", _FILL_ERROR, _FONT_ERROR),
    ]
    for col, texto, fill, font in items:
        c = ws.cell(row=fila, column=col, value=texto)
        c.fill = fill
        c.font = font
        c.alignment = _ALIGN_CENTRO
        c.border = _BORDE_CELDA
    ws.row_dimensions[fila].height = 20
    return fila + 1


def _escribir_cuadricula(
    ws,
    fila_inicio: int,
    titulo: str,
    subtitulo: str,
    dias: list[int],
    periodos_ord: list[int],
    etiquetas_per: list[str],
    periodo_bloque: dict[int, int],
    celdas: dict[tuple[int, int], list[dict[str, Any]]],
    colores_materia: dict[str, PatternFill],
    periodos_visibles: list[int] | None = None,
) -> int:
    """Dibuja una cuadrícula periodo × día formateada y devuelve la siguiente fila libre."""
    col_fin = 1 + len(dias)
    fila = _escribir_banner(ws, fila_inicio, col_fin, titulo, fill=_FILL_TITULO, font=_FONT_TITULO)
    if subtitulo:
        fila = _escribir_banner(ws, fila, col_fin, subtitulo, fill=_FILL_SUBTITULO, font=_FONT_SUBTITULO)

    # Encabezados de columna: Periodo + días
    c0 = ws.cell(row=fila, column=1, value="Horario")
    c0.fill = _FILL_ENCABEZADO
    c0.font = _FONT_ENCABEZADO
    c0.alignment = _ALIGN_CENTRO
    c0.border = _BORDE_ENCABEZADO
    for idx_d, d in enumerate(dias, start=2):
        cd = ws.cell(row=fila, column=idx_d, value=_dia_etiqueta(d))
        cd.fill = _FILL_ENCABEZADO
        cd.font = _FONT_ENCABEZADO
        cd.alignment = _ALIGN_CENTRO
        cd.border = _BORDE_ENCABEZADO
    ws.row_dimensions[fila].height = 22
    fila += 1

    per_a_etiq = dict(zip(periodos_ord, etiquetas_per))
    lista_per = periodos_visibles if periodos_visibles is not None else periodos_ord

    bloque_anterior = None
    for per in lista_per:
        bloque_actual = periodo_bloque[per]
        if bloque_anterior is not None and bloque_actual != bloque_anterior:
            ws.merge_cells(start_row=fila, start_column=1, end_row=fila, end_column=col_fin)
            cr = ws.cell(row=fila, column=1, value="— Receso —")
            cr.fill = _FILL_RECESO
            cr.font = _FONT_RECESO
            cr.alignment = _ALIGN_CENTRO
            for col in range(1, col_fin + 1):
                ws.cell(row=fila, column=col).border = _BORDE_CELDA
            ws.row_dimensions[fila].height = 17
            fila += 1
        bloque_anterior = bloque_actual

        cp = ws.cell(row=fila, column=1, value=per_a_etiq[per])
        cp.fill = _FILL_SUBTITULO
        cp.font = _FONT_NEGRITA
        cp.alignment = _ALIGN_CENTRO
        cp.border = _BORDE_CELDA

        textos_fila: list[str] = []
        for idx_d, d in enumerate(dias, start=2):
            items = celdas.get((d, per), [])
            cell = ws.cell(row=fila, column=idx_d)
            cell.border = _BORDE_CELDA
            cell.alignment = _ALIGN_CENTRO
            if not items:
                cell.value = ""
                continue

            if len(items) > 1:
                plano = "\n---\n".join(it["plano"] for it in items)
                cell.value = plano
                cell.fill = _FILL_ERROR
                cell.font = _FONT_ERROR
                textos_fila.append(plano)
            elif items[0]["fija"]:
                cell.value = items[0]["plano"]
                cell.fill = _FILL_FIJA
                cell.font = _FONT_FIJA
                textos_fila.append(items[0]["plano"])
            else:
                it = items[0]
                cell.value = CellRichText(
                    TextBlock(_INLINE_MATERIA, it["titulo"]),
                    "\n",
                    TextBlock(_INLINE_DETALLE, it["sub"]),
                )
                cell.fill = colores_materia.get(it["materia"], PatternFill("solid", fgColor=_PALETA_MATERIAS[0]))
                textos_fila.append(it["plano"])

        ws.row_dimensions[fila].height = (
            _altura_fila_texto(textos_fila, _ANCHO_COL_DIA, pts_linea=13.5, minimo=26.0)
            if textos_fila else 24.0
        )
        fila += 1

    ws.column_dimensions["A"].width = 14
    for idx_d in range(2, col_fin + 1):
        col_letra = get_column_letter(idx_d)
        actual = ws.column_dimensions[col_letra].width or 0
        ws.column_dimensions[col_letra].width = max(actual, _ANCHO_COL_DIA)

    return fila


# ----------------------------------------------------------------------------
# Exportación principal a Excel
# ----------------------------------------------------------------------------
def exportar_excel(
    problema: Problema,
    individuo,
    ruta: str | Path,
    resultado: ResultadoGA | None = None,
    evaluador: Evaluador | None = None,
    metadatos: dict[str, Any] | None = None,
    separar_profesores: bool = False,
    historiales_semillas: list[tuple[str, tuple[float, ...]]] | None = None,
    incluir_grafos: bool = False,
) -> Path:
    """Exporta el horario, validación independiente y gráficas a un libro Excel formateado.

    Hojas generadas:
      1. ``Resumen``: métricas, restricciones y tablas clicables por grupo/profesor.
      2. ``Validacion``: chequeos independientes H1-H6, violaciones e incidencias de datos.
      3. ``Graficas``: curva de convergencia (si hay historial) y gráficas de grupos/profesores.
      4. ``Horario_General``: tabla plana filtrable (clases y actividades fijas).
      5. Una hoja individual por cada grupo (cuadrícula, leyenda y tabla de materias).
      6. ``Profesores``: cuadrículas consolidadas de todos los profesores con carga
         (+ una pestaña individual por profesor si ``separar_profesores=True``).
    """
    a = _validar_array_individuo(problema, individuo)
    ev = evaluador if evaluador is not None else Evaluador(problema, estricto=False)
    reporte = validar_horario(problema, a, evaluador=ev, estricto=False)
    meta = dict(metadatos or {})

    wb = openpyxl.Workbook()
    usados: set[str] = set()

    # ---- 1. Hoja Resumen ---------------------------------------------------
    ws_res = wb.active
    nombre_resumen = _nombre_hoja_unico("Resumen", usados)
    ws_res.title = nombre_resumen
    _configurar_pagina(ws_res, horizontal=True)

    fila = _escribir_banner(
        ws_res, 1, 7, "Reporte de Horarios Universitarios — Algoritmo Genético"
    )
    if reporte["es_datos_de_prueba"]:
        fila = _escribir_banner(
            ws_res,
            fila,
            7,
            "AVISO: Generado con datos de prueba (D*/N* o docente inventado). Este horario NO es oficial.",
            fill=_FILL_AVISO,
            font=_FONT_AVISO,
        )

    info_general = [
        ["Fecha de generación", datetime.now().strftime("%Y-%m-%d %H:%M:%S")],
        ["Archivo de entrada", str(meta.get("excel", "No especificado"))],
        ["Estado de validación", "VÁLIDO (0 violaciones duras)" if reporte["valido"] else "CON VIOLACIONES DURAS"],
        ["Coincidencia con Evaluador", "Sí" if reporte["coincide_con_evaluador"] else "No"],
        ["Fitness (a maximizar)", round(reporte["fitness"], 6)],
        ["Penalización total", round(reporte["penalizacion"], 6)],
        ["Grupos / Profesores con carga", f"{len(reporte['por_grupo'])} / {len(reporte['por_profesor'])}"],
        ["Sesiones (genes) / Actividades fijas", f"{problema.n_genes} / {len(problema.fijos)}"],
    ]
    if resultado is not None:
        info_general.append(["Generaciones ejecutadas", int(resultado.generaciones)])
        info_general.append(["Conflictos H4-H5 (ResultadoGA)", int(resultado.conflictos)])
    for clave, etiqueta in (
        ("semilla", "Semilla ganadora"),
        ("semillas_evaluadas", "Semillas evaluadas"),
        ("poblacion", "Tamaño de población"),
        ("generaciones_max", "Límite de generaciones"),
        ("tasa_cruce", "Tasa de cruce"),
        ("tasa_mutacion", "Tasa de mutación"),
        ("duracion", "Tiempo de optimización (s)"),
    ):
        if clave in meta and meta[clave] is not None:
            val = round(float(meta[clave]), 3) if clave == "duracion" else meta[clave]
            info_general.append([etiqueta, val])

    fila += 1
    fila = _escribir_banner(ws_res, fila, 7, "1. Información general y métricas", _FILL_SUBTITULO, _FONT_SUBTITULO)
    fila = _escribir_tabla(ws_res, fila, ["Indicador", "Valor"], info_general, [_ALIGN_IZQ, _ALIGN_IZQ])

    for r in range(1, fila):
        if ws_res.cell(row=r, column=1).value == "Estado de validación":
            c_val = ws_res.cell(row=r, column=2)
            c_val.fill = _FILL_OK if reporte["valido"] else _FILL_ERROR
            c_val.font = _FONT_OK if reporte["valido"] else _FONT_ERROR

    # Tabla de restricciones duras y blandas
    fila += 1
    fila = _escribir_banner(ws_res, fila, 7, "2. Resumen de restricciones", _FILL_SUBTITULO, _FONT_SUBTITULO)
    filas_rest = []
    for k, v in reporte["duras"].items():
        peso = PESOS_DURAS.get(k, "Dominio")
        filas_rest.append(["Dura", k, v, peso, "CUMPLE" if v == 0 else "NO CUMPLE"])
    for k, v in reporte["blandas"].items():
        filas_rest.append(["Blanda", k, v, PESOS_BLANDAS.get(k, "-"), "Óptimo" if v == 0 else "Mejorable"])
    fila_ini_rest = fila + 1
    fila = _escribir_tabla(
        ws_res,
        fila,
        ["Tipo", "Restricción", "Violaciones", "Peso", "Estado"],
        filas_rest,
        [_ALIGN_CENTRO, _ALIGN_IZQ, _ALIGN_DER, _ALIGN_DER, _ALIGN_CENTRO],
    )
    for r in range(fila_ini_rest, fila):
        tipo = ws_res.cell(row=r, column=1).value
        estado_celda = ws_res.cell(row=r, column=5)
        if tipo == "Dura":
            ok = estado_celda.value == "CUMPLE"
            estado_celda.fill = _FILL_OK if ok else _FILL_ERROR
            estado_celda.font = _FONT_OK if ok else _FONT_ERROR
        elif estado_celda.value == "Óptimo":
            estado_celda.fill = _FILL_OK
            estado_celda.font = _FONT_OK

    # Tabla resumen por grupo (guardamos fila de cada grupo para asignar hipervínculos)
    fila += 1
    fila = _escribir_banner(
        ws_res, fila, 7, "3. Resumen por grupo (clic en el grupo para abrir su horario)",
        _FILL_SUBTITULO, _FONT_SUBTITULO,
    )
    filas_grupos = [
        [
            g["grupo"], g["turno"], g["horas_clase"], g["actividades_fijas"],
            g["total_periodos"], g["huecos"], g["fuera_turno"],
        ]
        for g in reporte["por_grupo"]
    ]
    fila_ini_grupos = fila + 1
    fila = _escribir_tabla(
        ws_res,
        fila,
        ["Grupo", "Turno", "Horas clase", "Act. fijas", "Total periodos", "Huecos", "Fuera de turno"],
        filas_grupos,
        [_ALIGN_IZQ, _ALIGN_CENTRO, _ALIGN_DER, _ALIGN_DER, _ALIGN_DER, _ALIGN_DER, _ALIGN_DER],
    )
    filas_celda_grupo = {
        g["grupo"]: fila_ini_grupos + idx for idx, g in enumerate(reporte["por_grupo"])
    }

    # Tabla resumen por profesor (guardamos fila de cada profesor para hipervínculos)
    fila += 1
    fila = _escribir_banner(
        ws_res, fila, 7, "4. Resumen por profesor (clic en el nombre para ir a su horario)",
        _FILL_SUBTITULO, _FONT_SUBTITULO,
    )
    filas_profs = [
        [
            pr["profesor"], pr["horas"], pr["grupos"], pr["dias_activos"],
            pr["huecos"], pr["fuera_disponibilidad"], pr["choques_profesor"],
        ]
        for pr in reporte["por_profesor"]
    ]
    fila_ini_profs = fila + 1
    _escribir_tabla(
        ws_res,
        fila,
        ["Profesor", "Horas", "Grupos", "Días con clase", "Huecos", "Fuera disp.", "Choques"],
        filas_profs,
        [_ALIGN_IZQ, _ALIGN_DER, _ALIGN_DER, _ALIGN_DER, _ALIGN_DER, _ALIGN_DER, _ALIGN_DER],
    )
    filas_celda_prof = {
        pr["profesor"]: fila_ini_profs + idx for idx, pr in enumerate(reporte["por_profesor"])
    }
    _ajustar_anchos(ws_res)

    # ---- 2. Hoja Validacion ------------------------------------------------
    ws_val = wb.create_sheet(_nombre_hoja_unico("Validacion", usados))
    _configurar_pagina(ws_val, horizontal=True)

    fval = _escribir_link_volver(ws_val, 1, 1, nombre_resumen)
    fval = _escribir_banner(ws_val, fval, 5, "Reporte de Validación Independiente")
    banner_estado = (
        "RESULTADO: HORARIO VÁLIDO — Cumple todas las restricciones duras (H1–H6, dominios y actividades fijas)."
        if reporte["valido"]
        else "RESULTADO: HORARIO CON VIOLACIONES DURAS — Revisar el detalle abajo."
    )
    fval = _escribir_banner(
        ws_val,
        fval,
        5,
        banner_estado,
        fill=_FILL_OK if reporte["valido"] else _FILL_ERROR,
        font=_FONT_OK if reporte["valido"] else _FONT_ERROR,
    )

    chequeos = [
        ["H1", "Disponibilidad del profesor", reporte["duras"]["disponibilidad"],
         "CUMPLE" if reporte["duras"]["disponibilidad"] == 0 else "NO CUMPLE",
         "Cada sesión real cae en un slot disponible en G_disp."],
        ["H2a", "No traslape con actividades fijas", reporte["duras"]["traslape_fijas"],
         "CUMPLE" if reporte["duras"]["traslape_fijas"] == 0 else "NO CUMPLE",
         "Ninguna clase se encima con Inglés, Valores del Ser o CAI."],
        ["H2b", "Dominio y ventana del grupo", reporte["duras"]["fuera_dominio"],
         "CUMPLE" if reporte["duras"]["fuera_dominio"] == 0 else "NO CUMPLE",
         "Todas las sesiones pertenecen a problema.mascara (ventana, disponibilidad y fijas)."],
        ["H3", "Horas semanales por materia", reporte["duras"]["horas_incumplidas"],
         "CUMPLE" if reporte["duras"]["horas_incumplidas"] == 0 else "NO CUMPLE",
         "Cada clase cubre exactamente sus horas requeridas en slots distintos."],
        ["H4", "Sin empalmes de profesor", reporte["duras"]["profesor_doble"],
         "CUMPLE" if reporte["duras"]["profesor_doble"] == 0 else "NO CUMPLE",
         "Ningún profesor atiende dos grupos en el mismo slot."],
        ["H5", "Sin empalmes de grupo", reporte["duras"]["grupo_doble"],
         "CUMPLE" if reporte["duras"]["grupo_doble"] == 0 else "NO CUMPLE",
         "Ningún grupo tiene dos clases en el mismo slot."],
        ["H6", f"Máximo {MAX_HORAS_MATERIA_DIA} h/día por materia", reporte["duras"]["max_diario"],
         "CUMPLE" if reporte["duras"]["max_diario"] == 0 else "NO CUMPLE",
         "Ninguna materia excede el límite diario en un mismo grupo."],
        ["Cruce", "Coherencia con fitness.Evaluador", 0 if reporte["coincide_con_evaluador"] else 1,
         "CUMPLE" if reporte["coincide_con_evaluador"] else "NO CUMPLE",
         "Los conteos independientes coinciden con Evaluador.contar_violaciones()."],
    ]
    anchos_val = [12.0, 34.0, 14.0, 14.0, 58.0]
    fval += 1
    fval = _escribir_banner(ws_val, fval, 5, "1. Lista de verificación de restricciones duras", _FILL_SUBTITULO, _FONT_SUBTITULO)
    fval_ini = fval + 1
    fval = _escribir_tabla(
        ws_val,
        fval,
        ["ID", "Regla verificada", "Violaciones", "Estado", "Criterio"],
        chequeos,
        [_ALIGN_CENTRO, _ALIGN_IZQ, _ALIGN_DER, _ALIGN_CENTRO, _ALIGN_IZQ],
        anchos_hint=anchos_val,
    )
    for r in range(fval_ini, fval):
        c_est = ws_val.cell(row=r, column=4)
        ok = c_est.value == "CUMPLE"
        c_est.fill = _FILL_OK if ok else _FILL_ERROR
        c_est.font = _FONT_OK if ok else _FONT_ERROR

    fval += 1
    fval = _escribir_banner(ws_val, fval, 5, "2. Detalle de violaciones encontradas", _FILL_SUBTITULO, _FONT_SUBTITULO)
    if reporte["detalles"]:
        filas_det = [
            [d["tipo"], d["regla"], d["entidad"], d["horario"], d["descripcion"]]
            for d in reporte["detalles"]
        ]
        fval = _escribir_tabla(
            ws_val,
            fval,
            ["Tipo", "Regla", "Entidad", "Horario", "Descripción"],
            filas_det,
            [_ALIGN_CENTRO, _ALIGN_IZQ, _ALIGN_IZQ, _ALIGN_CENTRO, _ALIGN_IZQ],
            anchos_hint=anchos_val,
        )
    else:
        fval = _escribir_banner(
            ws_val, fval, 5, "Sin violaciones duras detectadas.", fill=_FILL_OK, font=_FONT_OK
        )

    # Sección 3: Incidencias usando C:E combinadas para no deformar la columna Violaciones
    fval += 1
    fval = _escribir_banner(ws_val, fval, 5, "3. Incidencias de los datos de entrada", _FILL_SUBTITULO, _FONT_SUBTITULO)
    if reporte["incidencias_datos"]:
        for col, titulo in ((1, "Nivel"), (2, "Código"), (3, "Mensaje")):
            c = ws_val.cell(row=fval, column=col, value=titulo)
            c.fill = _FILL_ENCABEZADO
            c.font = _FONT_ENCABEZADO
            c.alignment = _ALIGN_CENTRO
            c.border = _BORDE_ENCABEZADO
        ws_val.merge_cells(start_row=fval, start_column=3, end_row=fval, end_column=5)
        for col in (4, 5):
            ws_val.cell(row=fval, column=col).border = _BORDE_ENCABEZADO
        ws_val.row_dimensions[fval].height = 22
        fval += 1

        ancho_msg = sum(anchos_val[2:])
        for idx, inc in enumerate(reporte["incidencias_datos"]):
            c_niv = ws_val.cell(row=fval, column=1, value=inc["nivel"])
            c_cod = ws_val.cell(row=fval, column=2, value=inc["codigo"])
            c_msg = ws_val.cell(row=fval, column=3, value=inc["mensaje"])
            ws_val.merge_cells(start_row=fval, start_column=3, end_row=fval, end_column=5)

            c_niv.alignment, c_cod.alignment, c_msg.alignment = _ALIGN_CENTRO, _ALIGN_IZQ, _ALIGN_IZQ
            c_niv.font, c_cod.font, c_msg.font = _FONT_NORMAL, _FONT_NORMAL, _FONT_NORMAL
            if idx % 2 == 1:
                c_cod.fill = c_msg.fill = _FILL_CEBRA
            if inc["nivel"] == "ERROR":
                c_niv.fill, c_niv.font = _FILL_ERROR, _FONT_ERROR
            elif inc["nivel"] == "AVISO":
                c_niv.fill, c_niv.font = _FILL_AVISO, _FONT_AVISO
            for col in range(1, 6):
                ws_val.cell(row=fval, column=col).border = _BORDE_CELDA
            ws_val.row_dimensions[fval].height = _altura_fila_texto([inc["mensaje"]], ancho_msg, 13.5, 19.0)
            fval += 1
    else:
        _escribir_banner(ws_val, fval, 5, "Sin incidencias en los datos de entrada.", _FILL_OK, _FONT_OK)

    for col_i, ancho in enumerate(anchos_val, start=1):
        ws_val.column_dimensions[get_column_letter(col_i)].width = ancho

    # ---- 3. Hoja Graficas --------------------------------------------------
    ws_graf = wb.create_sheet(_nombre_hoja_unico("Graficas", usados))
    _configurar_pagina(ws_graf, horizontal=True)
    fg = _escribir_link_volver(ws_graf, 1, 1, nombre_resumen)
    fg = _escribir_banner(ws_graf, fg, 12, "Análisis Visual — Convergencia y Distribución de Horarios")

    fila_img = fg + 1
    series_hist: list[tuple[str, tuple[float, ...]]] = []
    if historiales_semillas:
        series_hist = list(historiales_semillas)
    elif resultado is not None and resultado.historial:
        etiq = f"Semilla {meta['semilla']}" if "semilla" in meta else "Corrida AG"
        series_hist = [(etiq, tuple(resultado.historial))]

    if series_hist:
        etiq_ganadora = f"Semilla {meta['semilla']}" if "semilla" in meta else None
        img_conv = _grafica_convergencia(series_hist, ganadora=etiq_ganadora)
        ws_graf.add_image(img_conv, f"A{fila_img}")
        fila_img += 21

    if reporte["por_grupo"]:
        img_grupos = _grafica_grupos(reporte["por_grupo"])
        ws_graf.add_image(img_grupos, f"A{fila_img}")
        fila_img += 21

    if reporte["por_profesor"]:
        img_profs = _grafica_profesores(reporte["por_profesor"])
        ws_graf.add_image(img_profs, f"A{fila_img}")
        fila_img += 25

    if incluir_grafos:
        for img_grafo in _grafos_problema_a_imagenes(problema):
            ws_graf.add_image(img_grafo, f"A{fila_img}")
            fila_img += 26

    # ---- 4. Hoja Horario_General -------------------------------------------
    ws_gen = wb.create_sheet(_nombre_hoja_unico("Horario_General", usados))
    _configurar_pagina(ws_gen, horizontal=True)
    fgen = _escribir_link_volver(ws_gen, 1, 1, nombre_resumen)
    fgen = _escribir_banner(ws_gen, fgen, 7, "Horario General — Todas las sesiones y actividades fijas")

    turno_grupo = {g["grupo"]: g["turno"] for g in reporte["por_grupo"]}
    registros_gen: list[tuple[str, int, int, list[Any]]] = []
    for i, row in enumerate(problema.sesiones.itertuples(index=False)):
        s = int(a[i])
        if 0 <= s < problema.n_slots:
            dia_i = int(problema.slot_dia[s])
            per_i = int(problema.slot_periodo[s])
            etiq = problema.slot_labels[s].split(" ", 1)[1] if " " in problema.slot_labels[s] else problema.slot_labels[s]
            registros_gen.append((
                str(row.grupo), dia_i, per_i,
                [str(row.grupo), str(row.turno), _dia_etiqueta(dia_i), etiq, str(row.materia), str(row.profesor), "Clase"],
            ))
    for g, s, act in problema.fijos:
        dia_i = int(problema.slot_dia[s])
        per_i = int(problema.slot_periodo[s])
        etiq = problema.slot_labels[s].split(" ", 1)[1] if " " in problema.slot_labels[s] else problema.slot_labels[s]
        registros_gen.append((
            str(g), dia_i, per_i,
            [str(g), turno_grupo.get(str(g), ""), _dia_etiqueta(dia_i), etiq, str(act), "—", "Actividad fija"],
        ))
    registros_gen.sort(key=lambda x: (x[0], x[1], x[2], x[3][6]))

    _escribir_tabla(
        ws_gen,
        fgen,
        ["Grupo", "Turno", "Día", "Periodo", "Materia / Actividad", "Profesor", "Tipo"],
        [r[3] for r in registros_gen],
        [_ALIGN_CENTRO, _ALIGN_CENTRO, _ALIGN_CENTRO, _ALIGN_CENTRO, _ALIGN_IZQ, _ALIGN_IZQ, _ALIGN_CENTRO],
    )
    ws_gen.freeze_panes = f"A{fgen + 1}"
    ws_gen.auto_filter.ref = f"A{fgen}:G{fgen + len(registros_gen)}"
    _ajustar_anchos(ws_gen)

    # Preparar datos para cuadrículas de grupos y profesores
    dias, etiquetas_per, periodo_bloque, periodos_ord = _estructura_periodos(problema)
    celdas_grupo: dict[str, dict[tuple[int, int], list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    celdas_prof: dict[str, dict[tuple[int, int], list[dict[str, Any]]]] = defaultdict(lambda: defaultdict(list))
    periodos_dom_grupo: dict[str, set[int]] = defaultdict(set)
    materias_por_grupo: dict[str, set[str]] = defaultdict(set)
    materias_por_prof: dict[str, set[str]] = defaultdict(set)

    clases_idx = problema.clases.set_index("clase_id")
    for i, row in enumerate(problema.sesiones.itertuples(index=False)):
        g = str(row.grupo)
        mat = str(row.materia)
        prof = str(row.profesor)
        materias_por_grupo[g].add(mat)
        for sd in problema.dominios[i]:
            periodos_dom_grupo[g].add(int(problema.slot_periodo[int(sd)]))
        s = int(a[i])
        if 0 <= s < problema.n_slots:
            dia_i = int(problema.slot_dia[s])
            per_i = int(problema.slot_periodo[s])
            periodos_dom_grupo[g].add(per_i)
            es_pseudo = bool(clases_idx.loc[int(row.clase_id), "pseudo"])
            celdas_grupo[g][(dia_i, per_i)].append({
                "materia": mat,
                "titulo": mat,
                "sub": f"({prof})",
                "plano": f"{mat}\n({prof})",
                "fija": False,
            })
            if not es_pseudo:
                materias_por_prof[prof].add(mat)
                celdas_prof[prof][(dia_i, per_i)].append({
                    "materia": mat,
                    "titulo": mat,
                    "sub": f"[{g}]",
                    "plano": f"{mat}\n[{g}]",
                    "fija": False,
                })

    for g, s, act in problema.fijos:
        dia_i = int(problema.slot_dia[s])
        per_i = int(problema.slot_periodo[s])
        periodos_dom_grupo[str(g)].add(per_i)
        celdas_grupo[str(g)][(dia_i, per_i)].append({
            "materia": str(act),
            "titulo": f"[Fija] {act}",
            "sub": "",
            "plano": f"[Fija] {act}",
            "fija": True,
        })

    # ---- 5. Hojas individuales por grupo -----------------------------------
    info_g_map = {g["grupo"]: g for g in reporte["por_grupo"]}
    hojas_grupo: dict[str, str] = {}
    for grupo in sorted(info_g_map):
        nombre_hoja_g = _nombre_hoja_unico(grupo, usados)
        hojas_grupo[grupo] = nombre_hoja_g
        ws_g = wb.create_sheet(nombre_hoja_g)
        _configurar_pagina(ws_g, horizontal=True)
        ig = info_g_map[grupo]
        colores_g = _mapa_colores_materias(materias_por_grupo[grupo])

        fg_row = _escribir_link_volver(ws_g, 1, 1, nombre_resumen)
        sub = (
            f"Turno: {ig['turno']} | Clases: {ig['horas_clase']} h | "
            f"Actividades fijas: {ig['actividades_fijas']} h | Huecos: {ig['huecos']}"
        )
        p_set = periodos_dom_grupo.get(grupo, set(periodos_ord))
        if p_set:
            p_min, p_max = min(p_set), max(p_set)
            visibles = [p for p in periodos_ord if p_min <= p <= p_max]
        else:
            visibles = periodos_ord

        fila_fin = _escribir_cuadricula(
            ws_g, fg_row, f"Horario del Grupo {grupo}", sub,
            dias, periodos_ord, etiquetas_per, periodo_bloque,
            celdas_grupo[grupo], colores_g, periodos_visibles=visibles,
        )
        ws_g.freeze_panes = "B5"

        # Leyenda + tabla resumen de materias del grupo
        fila_fin += 1
        fila_fin = _escribir_leyenda(ws_g, fila_fin)
        fila_fin += 1
        fila_fin = _escribir_banner(
            ws_g, fila_fin, 4, f"Materias asignadas a {grupo}", _FILL_SUBTITULO, _FONT_SUBTITULO
        )
        df_clases_g = problema.clases[problema.clases["grupo"] == grupo].sort_values("materia")
        filas_mat = [
            ["", str(r.materia), str(r.profesor), int(r.horas)]
            for r in df_clases_g.itertuples(index=False)
        ]
        fila_ini_mat = fila_fin + 1
        fila_fin = _escribir_tabla(
            ws_g,
            fila_fin,
            ["Color", "Materia", "Profesor", "Horas / semana"],
            filas_mat,
            [_ALIGN_CENTRO, _ALIGN_IZQ, _ALIGN_IZQ, _ALIGN_DER],
            anchos_hint=[14.0, _ANCHO_COL_DIA, _ANCHO_COL_DIA, _ANCHO_COL_DIA],
        )
        for idx_m, r_mat in enumerate(df_clases_g.itertuples(index=False)):
            c_col = ws_g.cell(row=fila_ini_mat + idx_m, column=1)
            c_col.fill = colores_g.get(str(r_mat.materia), PatternFill("solid", fgColor=_PALETA_MATERIAS[0]))
        # Fila total
        c_tot_lbl = ws_g.cell(row=fila_fin, column=2, value="Total horas de clase (+ actividades fijas)")
        c_tot_val = ws_g.cell(row=fila_fin, column=4, value=f"{ig['horas_clase']} h (+ {ig['actividades_fijas']} fijas)")
        for col_t in range(1, 5):
            ct = ws_g.cell(row=fila_fin, column=col_t)
            ct.fill = _FILL_TOTAL
            ct.font = _FONT_NEGRITA
            ct.border = _BORDE_CELDA
        c_tot_lbl.alignment, c_tot_val.alignment = _ALIGN_IZQ, _ALIGN_DER
        ws_g.row_dimensions[fila_fin].height = 20

    # ---- 6. Hoja consolidada de profesores (+ individuales opcionales) -----
    nombre_hoja_profs = _nombre_hoja_unico("Profesores", usados)
    ws_p = wb.create_sheet(nombre_hoja_profs)
    _configurar_pagina(ws_p, horizontal=True)
    fila_p = _escribir_link_volver(ws_p, 1, 1, nombre_resumen)
    fila_p = _escribir_leyenda(ws_p, fila_p) + 1

    info_p_map = {pr["profesor"]: pr for pr in reporte["por_profesor"]}
    destino_prof: dict[str, tuple[str, str]] = {}

    for prof in sorted(info_p_map):
        ip = info_p_map[prof]
        colores_p = _mapa_colores_materias(materias_por_prof[prof])
        sub = (
            f"Carga: {ip['horas']} h | Grupos: {ip['grupos']} | "
            f"Días activos: {ip['dias_activos']} | Huecos: {ip['huecos']}"
        )
        p_usados = {per for _, per in celdas_prof[prof].keys()}
        if p_usados:
            p_min, p_max = min(p_usados), max(p_usados)
            visibles = [p for p in periodos_ord if p_min <= p <= p_max]
        else:
            visibles = periodos_ord

        fila_inicio_este_prof = fila_p
        fila_p = _escribir_cuadricula(
            ws_p, fila_p, f"Profesor: {prof}", sub,
            dias, periodos_ord, etiquetas_per, periodo_bloque,
            celdas_prof[prof], colores_p, periodos_visibles=visibles,
        )
        fila_p += 1

        if separar_profesores:
            hoja_pi = _nombre_hoja_unico(prof, usados, prefijo="P_")
            ws_pi = wb.create_sheet(hoja_pi)
            _configurar_pagina(ws_pi, horizontal=True)
            fpi = _escribir_link_volver(ws_pi, 1, 1, nombre_resumen)
            _escribir_cuadricula(
                ws_pi, fpi, f"Horario — {prof}", sub,
                dias, periodos_ord, etiquetas_per, periodo_bloque,
                celdas_prof[prof], colores_p, periodos_visibles=visibles,
            )
            ws_pi.freeze_panes = "B5"
            destino_prof[prof] = (hoja_pi, "A1")
        else:
            destino_prof[prof] = (nombre_hoja_profs, f"A{fila_inicio_este_prof}")

    # Conectar hipervínculos clicables en Resumen -> Hojas de Grupo y Profesor
    for grupo, fila_r in filas_celda_grupo.items():
        celda_g = ws_res.cell(row=fila_r, column=1)
        celda_g.hyperlink = _enlace_hoja(hojas_grupo[grupo], "A1")
        celda_g.font = _FONT_LINK

    for prof, fila_r in filas_celda_prof.items():
        hoja_dest, ref_dest = destino_prof[prof]
        celda_p = ws_res.cell(row=fila_r, column=1)
        celda_p.hyperlink = _enlace_hoja(hoja_dest, ref_dest)
        celda_p.font = _FONT_LINK

    destino = Path(ruta)
    destino.parent.mkdir(parents=True, exist_ok=True)
    try:
        wb.save(destino)
    except PermissionError as exc:
        raise PermissionError(
            f"No se pudo guardar '{destino}' porque el archivo está abierto en otro "
            "programa (p. ej. Excel) o no tiene permisos de escritura. "
            "Ciérralo o indica otra ruta con --salida."
        ) from exc
    return destino


# ----------------------------------------------------------------------------
# Ejecución con una o varias semillas
# ----------------------------------------------------------------------------
def ejecutar_mejor_corrida(
    problema: Problema,
    semillas: list[int],
    poblacion: int = 40,
    generaciones: int = 50,
    tasa_cruce: float = 0.8,
    tasa_mutacion: float = 0.2,
    elitismo: int = 2,
    torneo: int = 3,
    evaluador: Evaluador | None = None,
) -> dict[str, Any]:
    """Ejecuta el AG para cada semilla y devuelve la mejor solución junto con sus historiales."""
    if not semillas:
        raise ValueError("Se requiere al menos una semilla.")
    ev = evaluador if evaluador is not None else Evaluador(problema, estricto=True)

    mejor_pack: dict[str, Any] | None = None
    historiales: list[tuple[str, tuple[float, ...]]] = []
    duracion_total = 0.0

    for semilla in semillas:
        algoritmo = AlgoritmoGenetico(problema, fitness=ev.fitness, semilla=semilla)
        inicio = perf_counter()
        res = algoritmo.ejecutar(
            poblacion=poblacion,
            generaciones=generaciones,
            tasa_cruce=tasa_cruce,
            tasa_mutacion=tasa_mutacion,
            elitismo=elitismo,
            torneo=torneo,
        )
        dur = perf_counter() - inicio
        duracion_total += dur
        rep = validar_horario(problema, res.mejor, evaluador=ev, estricto=True)
        historiales.append((f"Semilla {semilla}", tuple(res.historial)))

        clave = (1 if rep["valido"] else 0, float(rep["fitness"]), -sum(rep["duras"].values()))
        if mejor_pack is None or clave > mejor_pack["clave"]:
            mejor_pack = {
                "clave": clave,
                "semilla": semilla,
                "resultado": res,
                "reporte": rep,
                "duracion_semilla": dur,
            }

    assert mejor_pack is not None
    mejor_pack["evaluador"] = ev
    mejor_pack["historiales"] = historiales
    mejor_pack["duracion_total"] = duracion_total
    return mejor_pack


# ----------------------------------------------------------------------------
# CLI integrada de Persona 5
# ----------------------------------------------------------------------------
def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("excel", nargs="?", default="Plantilla_Horarios.xlsx",
                        help="Plantilla de entrada (por defecto: Plantilla_Horarios.xlsx)")
    parser.add_argument("--salida", type=Path, default=Path("horario_generado.xlsx"),
                        help="Ruta del archivo Excel de salida")
    parser.add_argument("--semilla", type=int, default=42,
                        help="Semilla única (se ignora si se pasa --semillas)")
    parser.add_argument("--semillas", nargs="+", type=int, default=None,
                        help="Lista de semillas; exporta automáticamente el mejor horario")
    parser.add_argument("--poblacion", type=int, default=40)
    parser.add_argument("--generaciones", type=int, default=50)
    parser.add_argument("--tasa-cruce", type=float, default=0.8)
    parser.add_argument("--tasa-mutacion", type=float, default=0.2)
    parser.add_argument("--elitismo", type=int, default=2)
    parser.add_argument("--torneo", type=int, default=3)
    parser.add_argument("--separar-profesores", action="store_true",
                        help="Crea además una hoja individual por cada profesor")
    parser.add_argument("--incluir-grafos", action="store_true",
                        help="Incrusta también los grafos de asignación y disponibilidad en Graficas")
    parser.add_argument("--solo-validar", action="store_true",
                        help="Ejecuta el AG y muestra el reporte de validación sin generar Excel")
    args = parser.parse_args(argv)

    semillas = list(args.semillas) if args.semillas else [args.semilla]

    try:
        problema = cargar_problema(args.excel, estricto=True)
        print(problema.resumen())

        pack = ejecutar_mejor_corrida(
            problema=problema,
            semillas=semillas,
            poblacion=args.poblacion,
            generaciones=args.generaciones,
            tasa_cruce=args.tasa_cruce,
            tasa_mutacion=args.tasa_mutacion,
            elitismo=args.elitismo,
            torneo=args.torneo,
        )
        reporte = pack["reporte"]
        resultado = pack["resultado"]
        evaluador = pack["evaluador"]

        if len(semillas) > 1:
            print(f"\nSemillas evaluadas    : {semillas} -> mejor: {pack['semilla']}")
        print()
        print(formatear_reporte_validacion(reporte))
        print(f"Tiempo de optimización: {pack['duracion_total']:.3f} s")

        if not args.solo_validar:
            metadatos: dict[str, Any] = {
                "excel": args.excel,
                "semilla": pack["semilla"],
                "poblacion": args.poblacion,
                "generaciones_max": args.generaciones,
                "tasa_cruce": args.tasa_cruce,
                "tasa_mutacion": args.tasa_mutacion,
                "duracion": pack["duracion_total"],
            }
            if len(semillas) > 1:
                metadatos["semillas_evaluadas"] = ", ".join(map(str, semillas))

            ruta_final = exportar_excel(
                problema,
                resultado.mejor,
                args.salida,
                resultado=resultado,
                evaluador=evaluador,
                metadatos=metadatos,
                separar_profesores=args.separar_profesores,
                historiales_semillas=pack["historiales"],
                incluir_grafos=args.incluir_grafos,
            )
            print(f"\nExcel generado en: {ruta_final}")

        return 0 if reporte["valido"] else 2
    except (OSError, ValueError) as exc:
        print(f"No se pudo generar la salida: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
