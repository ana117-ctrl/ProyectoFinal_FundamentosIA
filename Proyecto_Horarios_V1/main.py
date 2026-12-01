"""Ejecución integrada del algoritmo genético para la generación de horarios."""
from __future__ import annotations

import argparse
from time import perf_counter

from datos import Problema, cargar_problema
from fitness import Evaluador
from ga import AlgoritmoGenetico, ResultadoGA


def ejecutar(problema: Problema, semilla: int, poblacion: int,
             generaciones: int) -> tuple[ResultadoGA, Evaluador, float]:
    """Ejecuta el AG con el fitness completo y devuelve su evaluación y duración."""
    evaluador = Evaluador(problema)
    algoritmo = AlgoritmoGenetico(
        problema, fitness=evaluador.fitness, semilla=semilla)
    inicio = perf_counter()
    resultado = algoritmo.ejecutar(
        poblacion=poblacion, generaciones=generaciones)
    duracion = perf_counter() - inicio
    return resultado, evaluador, duracion


def imprimir_resumen(resultado: ResultadoGA, evaluador: Evaluador,
                     duracion: float) -> bool:
    """Imprime las métricas del mejor individuo y devuelve si cumple duras."""
    violaciones = evaluador.contar_violaciones(resultado.mejor)
    factible = evaluador.es_factible(resultado.mejor)

    print("\n=== RESULTADO ===")
    fitness = resultado.fitness if resultado.fitness else 0.0
    print(f"Fitness (a maximizar): {fitness:.6f}")
    print(f"Penalización total:    {evaluador.penalizacion(violaciones):.6f}")
    print(f"Restricciones duras:   {violaciones['duras']}")
    print(f"Restricciones blandas: {violaciones['blandas']}")
    print(f"No evaluables:         {violaciones['no_evaluables']}")
    print(f"Pares en conflicto:    {resultado.conflictos}")
    print(f"Factible (sin duras):  {'sí' if factible else 'no'}")
    print(f"Generaciones:          {resultado.generaciones}")
    print(f"Tiempo de ejecución:   {duracion:.3f} s")
    return factible


def _parsear_aliases(items: list[str]) -> dict[str, str]:
    alias = {}
    for item in items:
        origen, separador, destino = item.partition("=")
        if not separador or not origen.strip() or not destino.strip():
            raise ValueError("Cada alias debe tener formato DISPONIBILIDAD=MATRIZ")
        alias[origen.strip()] = destino.strip()
    return alias


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("excel", help="Ruta al libro de horarios")
    parser.add_argument("--semilla", type=int, default=42)
    parser.add_argument("--poblacion", type=int, default=40)
    parser.add_argument("--generaciones", type=int, default=50)
    parser.add_argument(
        "--alias", action="append", default=[], metavar="DISPONIBILIDAD=MATRIZ",
        help="Equivalencia de nombres confirmada; se puede repetir",
    )
    args = parser.parse_args(argv)

    try:
        alias = _parsear_aliases(args.alias)
        problema = cargar_problema(args.excel, alias=alias, estricto=True)
        print(problema.resumen())
        resultado, evaluador, duracion = ejecutar(
            problema, args.semilla, args.poblacion, args.generaciones)
        factible = imprimir_resumen(resultado, evaluador, duracion)
        return 0 if factible else 2
    except (OSError, ValueError) as exc:
        print(f"No se pudo ejecutar el algoritmo genético: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
