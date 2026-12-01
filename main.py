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


def imprimir_horario(problema: Problema, individuo, grupo: str) -> None:
    """Imprime día por día el horario de un grupo, con sus actividades fijas."""
    tabla = problema.tabla(individuo, grupo=grupo)
    print(f"\n=== HORARIO {grupo} ===")
    for dia in tabla.columns:
        print(dia)
        for periodo, celda in tabla[dia].dropna().items():
            print(f"  {periodo:<12} {celda}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("excel", nargs="?", default="Plantilla_Horarios.xlsx",
                        help="Plantilla de datos")
    parser.add_argument("--semilla", type=int, default=42)
    parser.add_argument("--poblacion", type=int, default=40)
    parser.add_argument("--generaciones", type=int, default=50)
    parser.add_argument("--grupo", action="append", default=[],
                        help="Muestra el horario de un grupo, p. ej. \"ITI 2-1\" (se puede repetir)")
    parser.add_argument("--exportar", default=None,
                        help="Exporta el horario y validación a un archivo Excel (.xlsx)")
    parser.add_argument("--separar-profesores", action="store_true",
                        help="Con --exportar, añade una hoja individual por profesor")
    parser.add_argument("--incluir-grafos", action="store_true",
                        help="Con --exportar, incrusta los grafos de asignación y disponibilidad")
    args = parser.parse_args(argv)

    try:
        problema = cargar_problema(args.excel, estricto=True)
        desconocidos = set(args.grupo) - set(problema.clases["grupo"])
        if desconocidos:
            raise ValueError(f"Grupo desconocido: {', '.join(sorted(desconocidos))}")
        print(problema.resumen())
        resultado, evaluador, duracion = ejecutar(
            problema, args.semilla, args.poblacion, args.generaciones)
        factible = imprimir_resumen(resultado, evaluador, duracion)
        for grupo in args.grupo:
            imprimir_horario(problema, resultado.mejor, grupo)
        if args.exportar:
            from salida import exportar_excel
            ruta_final = exportar_excel(
                problema,
                resultado.mejor,
                args.exportar,
                resultado=resultado,
                evaluador=evaluador,
                metadatos={
                    "excel": args.excel,
                    "semilla": args.semilla,
                    "poblacion": args.poblacion,
                    "generaciones_max": args.generaciones,
                    "duracion": duracion,
                },
                separar_profesores=args.separar_profesores,
                incluir_grafos=args.incluir_grafos,
            )
            print(f"\nExcel generado en: {ruta_final}")
        return 0 if factible else 2
    except (OSError, ValueError) as exc:
        print(f"No se pudo ejecutar el algoritmo genético: {exc}")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
