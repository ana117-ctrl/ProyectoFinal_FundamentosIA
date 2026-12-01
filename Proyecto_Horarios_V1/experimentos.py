"""Barrido reproducible de parámetros del algoritmo genético."""
from __future__ import annotations

import argparse
from itertools import product
from pathlib import Path
from time import perf_counter

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt
import numpy as np
import pandas as pd

from datos import Problema, cargar_problema, construir_problema
from fitness import Evaluador
from ga import AlgoritmoGenetico


_COLUMNAS_GRUPO = [
    "dataset", "poblacion", "tasa_cruce", "tasa_mutacion",
    "generaciones_max", "criterio_paro", "objetivo",
]


def crear_problema_sintetico() -> Problema:
    """Crea un caso pequeño y válido para probar el flujo experimental sin Excel."""
    filas = [
        dict(profesor="P", grupo=grupo, grado=1, turno="matutino",
             materia="X", horas=4, cuatrimestre="Primero", pseudo=False)
        for grupo in ("A", "B")
    ]
    periodos = [(420, 475), (475, 530), (530, 585)]
    slots = {(dia, inicio) for dia in range(5) for inicio, _ in periodos}
    return construir_problema(
        pd.DataFrame(filas),
        {"p": {"nombre": "P", "slots": slots}},
        periodos,
    )


def _validar_barrido(poblaciones, tasas_cruce, tasas_mutacion, generaciones,
                     semillas, objetivos) -> None:
    if not poblaciones or any(p < 2 for p in poblaciones):
        raise ValueError("Cada tamaño de población debe ser al menos 2.")
    if not generaciones or any(g < 0 for g in generaciones):
        raise ValueError("Las generaciones máximas deben ser enteros no negativos.")
    if not semillas or any(seed < 0 for seed in semillas):
        raise ValueError("Indica semillas enteras no negativas.")
    if not tasas_cruce or any(not 0 <= t <= 1 for t in tasas_cruce):
        raise ValueError("Las tasas de cruce deben estar entre 0 y 1.")
    if not tasas_mutacion or any(not 0 <= t <= 1 for t in tasas_mutacion):
        raise ValueError("Las tasas de mutación deben estar entre 0 y 1.")
    if not objetivos or any(
        objetivo is not None and not np.isfinite(objetivo)
        for objetivo in objetivos
    ):
        raise ValueError("Los objetivos deben ser finitos o 'ninguno'.")


def ejecutar_barrido(problema: Problema, dataset: str, poblaciones: list[int],
                     tasas_cruce: list[float], tasas_mutacion: list[float],
                     generaciones: list[int], semillas: list[int],
                     objetivos: list[float | None], salida: Path) -> tuple[pd.DataFrame, pd.DataFrame]:
    """Ejecuta combinaciones de parámetros, resume las corridas y guarda CSV/PNG."""
    _validar_barrido(
        poblaciones, tasas_cruce, tasas_mutacion, generaciones, semillas, objetivos)
    salida.mkdir(parents=True, exist_ok=True)

    combinaciones = list(product(
        poblaciones, tasas_cruce, tasas_mutacion, generaciones, objetivos))
    total_corridas = len(combinaciones) * len(semillas)
    detalle = []
    historiales = {}
    numero = 0
    evaluador = Evaluador(problema)

    for poblacion, cruce, mutacion, max_generaciones, objetivo in combinaciones:
        criterio = "generaciones" if objetivo is None else "objetivo_fitness"
        objetivo_texto = "ninguno" if objetivo is None else f"{objetivo:g}"
        clave = (poblacion, cruce, mutacion, max_generaciones, criterio, objetivo_texto)
        historiales[clave] = []

        for semilla in semillas:
            numero += 1
            algoritmo = AlgoritmoGenetico(
                problema, fitness=evaluador.fitness, semilla=semilla)
            inicio = perf_counter()
            resultado = algoritmo.ejecutar(
                poblacion=poblacion,
                generaciones=max_generaciones,
                tasa_cruce=cruce,
                tasa_mutacion=mutacion,
                elitismo=min(2, poblacion - 1),
                objetivo=objetivo,
            )
            segundos = perf_counter() - inicio
            fitness = float(resultado.fitness)
            if fitness == 0:
                fitness = 0.0
            historial = tuple(
                0.0 if valor == 0 else float(valor)
                for valor in resultado.historial
            )

            print(
                f"Corrida {numero}/{total_corridas} | dataset={dataset} "
                f"| semilla={semilla} | poblacion={poblacion} "
                f"| cruce={cruce:g} | mutacion={mutacion:g} "
                f"| paro={criterio}:{objetivo_texto} "
                f"| fitness={fitness:.6f} "
                f"| generaciones={resultado.generaciones} | {segundos:.3f} s"
            )
            detalle.append({
                "dataset": dataset,
                "semilla": semilla,
                "poblacion": poblacion,
                "tasa_cruce": cruce,
                "tasa_mutacion": mutacion,
                "generaciones_max": max_generaciones,
                "criterio_paro": criterio,
                "objetivo": objetivo_texto,
                "generaciones_ejecutadas": resultado.generaciones,
                "fitness": fitness,
                "conflictos": resultado.conflictos,
                "segundos": segundos,
            })
            historiales[clave].append((semilla, historial))

    detalle_df = pd.DataFrame(detalle)
    resumen_df = _resumir(detalle_df)
    detalle_df.to_csv(salida / "corridas.csv", index=False, encoding="utf-8-sig")
    resumen_df.to_csv(salida / "resumen.csv", index=False, encoding="utf-8-sig")
    _graficar_convergencia(historiales, dataset, salida)

    print("\n=== RESUMEN POR CONFIGURACIÓN ===")
    print(resumen_df.to_string(index=False, float_format=lambda valor: f"{valor:.4f}"))
    print(f"\nDetalle: {salida / 'corridas.csv'}")
    print(f"Resumen: {salida / 'resumen.csv'}")
    print(f"Gráficas de convergencia: {salida}")
    return detalle_df, resumen_df


def _resumir(detalle: pd.DataFrame) -> pd.DataFrame:
    filas = []
    for _, grupo in detalle.groupby(_COLUMNAS_GRUPO, sort=False, dropna=False):
        mejores = grupo["fitness"].to_numpy(dtype=float)
        generaciones = grupo["generaciones_ejecutadas"].to_numpy(dtype=float)
        tiempos = grupo["segundos"].to_numpy(dtype=float)
        indice_mejor = int(np.argmax(mejores))
        fila = {columna: grupo.iloc[0][columna] for columna in _COLUMNAS_GRUPO}
        fila.update({
            "corridas": len(grupo),
            "fitness_promedio": float(np.mean(mejores)),
            "fitness_desviacion": float(np.std(mejores, ddof=1)) if len(mejores) > 1 else 0.0,
            "fitness_mejor": float(np.max(mejores)),
            "fitness_peor": float(np.min(mejores)),
            "semilla_mejor": int(grupo.iloc[indice_mejor]["semilla"]),
            "generaciones_promedio": float(np.mean(generaciones)),
            "segundos_promedio": float(np.mean(tiempos)),
        })
        filas.append(fila)
    return pd.DataFrame(filas)


def _graficar_convergencia(historiales: dict, dataset: str, salida: Path) -> None:
    for numero, (clave, corridas) in enumerate(historiales.items(), start=1):
        poblacion, cruce, mutacion, max_generaciones, criterio, objetivo = clave
        fig, ax = plt.subplots(figsize=(8, 5))
        max_puntos = max(len(historial) for _, historial in corridas)
        promedio = [
            float(np.mean([
                historial[generacion]
                for _, historial in corridas if generacion < len(historial)
            ]))
            for generacion in range(max_puntos)
        ]
        for semilla, historial in corridas:
            ax.plot(
                range(len(historial)), historial, marker=".", alpha=0.55,
                linewidth=1.2, label=f"Semilla {semilla}",
            )
        ax.plot(
            range(len(promedio)), promedio, color="black", marker="o",
            linewidth=2.5, label="Promedio",
        )
        ax.set(
            xlabel="Generación",
            ylabel="Mejor fitness acumulado (mayor es mejor)",
            title=(
                f"Convergencia | {dataset}\n"
                f"P={poblacion}, cruce={cruce:g}, mutación={mutacion:g}, "
                f"límite={max_generaciones}, paro={criterio}:{objetivo}"
            ),
        )
        ax.grid(True, linestyle="--", alpha=0.4)
        ax.legend()
        fig.tight_layout()
        fig.savefig(salida / f"convergencia_{numero:03d}.png", dpi=160)
        plt.close(fig)


def _objetivo_argumento(valor: str) -> float | None:
    if valor.lower() in {"ninguno", "none"}:
        return None
    try:
        return float(valor)
    except ValueError as exc:
        raise argparse.ArgumentTypeError(
            "Usa un valor numérico o 'ninguno'.") from exc


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    origen = parser.add_mutually_exclusive_group()
    origen.add_argument("--excel", help="Libro de horarios (por defecto, el del proyecto)")
    origen.add_argument(
        "--sintetico", action="store_true",
        help="Usa un problema sintético pequeño; no necesita el libro Excel",
    )
    parser.add_argument("--alias", action="append", default=[], metavar="DISPONIBILIDAD=MATRIZ")
    parser.add_argument("--poblaciones", nargs="+", type=int, default=[20, 40])
    parser.add_argument("--tasas-cruce", nargs="+", type=float, default=[0.8])
    parser.add_argument("--tasas-mutacion", nargs="+", type=float, default=[0.2])
    parser.add_argument("--generaciones", nargs="+", type=int, default=[50])
    parser.add_argument("--semillas", nargs="+", type=int, default=[42, 43, 44])
    parser.add_argument(
        "--objetivos", nargs="+", type=_objetivo_argumento, default=[None],
        metavar="FITNESS|ninguno",
        help="Criterios de paro por objetivo; 'ninguno' ejecuta el límite de generaciones",
    )
    parser.add_argument("--salida", type=Path, default=Path("resultados"))
    args = parser.parse_args(argv)

    try:
        if args.sintetico:
            problema = crear_problema_sintetico()
            dataset = "sintetico-integracion (2 grupos, 8 sesiones)"
        else:
            ruta_excel = args.excel or "Horarios EneAbr18.xlsx"
            alias = {}
            for item in args.alias:
                origen, separador, destino = item.partition("=")
                if not separador or not origen.strip() or not destino.strip():
                    raise ValueError(
                        "Cada alias debe tener formato DISPONIBILIDAD=MATRIZ.")
                alias[origen.strip()] = destino.strip()
            problema = cargar_problema(ruta_excel, alias=alias, estricto=True)
            dataset = f"excel:{ruta_excel}"

        print(f"Dataset de las corridas: {dataset}")
        ejecutar_barrido(
            problema=problema,
            dataset=dataset,
            poblaciones=args.poblaciones,
            tasas_cruce=args.tasas_cruce,
            tasas_mutacion=args.tasas_mutacion,
            generaciones=args.generaciones,
            semillas=args.semillas,
            objetivos=args.objetivos,
            salida=args.salida,
        )
        return 0
    except (OSError, ValueError) as exc:
        print(f"No se pudieron ejecutar los experimentos: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
