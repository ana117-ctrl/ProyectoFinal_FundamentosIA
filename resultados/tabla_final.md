# Análisis experimental y parámetros recomendados

## Alcance

Este análisis corresponde al barrido oficial sobre `excel:Plantilla_Horarios.xlsx`
(**11 grupos, 63 clases, 303 sesiones/genes, 68 actividades fijas, 70 slots**),
evaluando **8 configuraciones × 3 semillas (`41`, `42`, `43`) = 24 corridas**
con `generaciones_max = 35`, `elitismo = 2`, `torneo = 3`,
`fraccion_heuristica = 0.5` y las **6 restricciones duras** (`profesor_doble`,
`grupo_doble`, `disponibilidad`, `horas_incumplidas`, `max_diario`,
`actividad_fija`) más las **6 blandas** (`consecutivas`, `turno`, `huecos`,
`distribucion`, `balance`, `compactacion`).

El fitness se **maximiza** (`0` = penalización cero; cualquier valor `> -1000`
implica **0 violaciones duras**, es decir, horario factible).

> **Aviso de datos:** `Plantilla_Horarios.xlsx` incluye celdas de prueba
> (`D*`/`N*`) y un docente de prueba; cuando se sustituyan por disponibilidad
> real conviene repetir este mismo comando para recalibrar.

Comando exacto de reproducción:

```bash
python experimentos.py --excel Plantilla_Horarios.xlsx --poblaciones 20 35 --tasas-cruce 0.7 0.9 --tasas-mutacion 0.15 0.35 --generaciones 35 --semillas 41 42 43 --objetivos ninguno --salida resultados
```

## Comparación completa (`resultados/resumen.csv`)

Cada fila agrega 3 semillas (`41`, `42`, `43`). El tiempo es el promedio por corrida.

| # | Población | Cruce | Mutación | Factibles | Fitness promedio ± DE | Mejor fitness | Peor fitness | Huecos prom. (grupo) | Compactación prom. (prof.) | Consecutivas prom. | Tiempo prom. | Gráfica |
|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---:|---|
| 1 | 20 | 0.7 | 0.15 | 66.7 % (2/3) | -334.3832 ± 577.4604 | -0.9447 | -1001.1770 | 2.33 | 113.00 | 3.00 | 6.98 s | `convergencia_001.png` |
| 2 | 20 | 0.7 | 0.35 | 100.0 % (3/3) | -0.9528 ± 0.0957 | -0.8792 | -1.0610 | 3.33 | 122.33 | 1.67 | 7.14 s | `convergencia_002.png` |
| 3 | 20 | 0.9 | 0.15 | 100.0 % (3/3) | -1.0433 ± 0.1002 | -0.9562 | -1.1529 | 1.33 | 110.00 | 3.00 | 8.19 s | `convergencia_003.png` |
| 4 | 20 | 0.9 | 0.35 | 100.0 % (3/3) | -0.9927 ± 0.0597 | -0.9243 | -1.0343 | 3.33 | 122.00 | 2.33 | 8.02 s | `convergencia_004.png` |
| **5** | **35** | **0.7** | **0.15** | **100.0 % (3/3)** | **-0.9076 ± 0.0563** | **-0.8703** | **-0.9724** | **2.67** | **121.33** | **2.33** | **13.86 s** | **`convergencia_005.png`** |
| 6 | 35 | 0.7 | 0.35 | 100.0 % (3/3) | -0.9618 ± 0.0716 | -0.8978 | -1.0391 | 2.00 | 110.33 | 1.67 | 23.20 s | `convergencia_006.png` |
| 7 | 35 | 0.9 | 0.15 | 100.0 % (3/3) | -0.9216 ± 0.0710 | -0.8751 | -1.0033 | 2.00 | 115.33 | 1.00 | 31.05 s | `convergencia_007.png` |
| 8 | 35 | 0.9 | 0.35 | 100.0 % (3/3) | -0.9326 ± 0.0911 | -0.8771 | -1.0377 | 1.67 | 128.00 | 1.33 | 33.33 s | `convergencia_008.png` |

## Decisión y parámetros recomendados

- **Configuración recomendada (#5): `poblacion=35`, `tasa_cruce=0.7`, `tasa_mutacion=0.15`, `generaciones=35` (o `50+` para producción).**
  - Obtuvo **100 % de factibilidad** (0 violaciones duras en las 3 semillas), el **mejor fitness promedio (`-0.9076`)**, la **menor desviación estándar (`0.0563`)**, el **mejor peor-caso (`-0.9724`)** y el mejor fitness individual del barrido (`-0.8703`, semilla 42) en apenas **13.86 s** por corrida.
- **Por qué descartar población 20 con tasas bajas (#1):** fue la única configuración que dejó una corrida no factible (`semilla=41`, 1 violación dura, `fitness=-1001.18`), confirmando que una población pequeña con poca mutación puede estancarse en el espacio de 303 genes.
- **Alternativa rápida (#2):** `poblacion=20`, `cruce=0.7`, `mutacion=0.35` logró 100 % de factibilidad y `-0.9528` promedio en **7.14 s** (~2× más rápida), útil para pruebas rápidas.
- **Alternativa con menos `consecutivas` y huecos de grupo (#7):** `poblacion=35`, `cruce=0.9`, `mutacion=0.15` redujo las violaciones blandas de `consecutivas` a `1.00` y los huecos de grupo a `2.00`, aunque con mayor costo de cómputo (`31.05 s`).
- **Para generar el horario final (`salida.py`):** usar `poblacion=40..45`, `generaciones=50..70` y varias semillas (`--semillas 41 42 43`) permite bajar aún más las penalizaciones blandas (en pruebas con `P=40, G=50` se alcanzó `fitness=-0.7396` con solo **1 hueco** entre los 11 grupos).
