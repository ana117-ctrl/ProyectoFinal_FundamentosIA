# Análisis y parámetros recomendados

## Alcance

Este análisis usa `sintetico-integracion (2 grupos, 8 sesiones)`, con 64
corridas, 32 configuraciones y las semillas 41 y 42. El fitness se maximiza;
`0` equivale a penalización cero. Los resultados no validan parámetros para el
libro real, que todavía no carga porque el profesor Héctor Hugo tiene 12 horas
sin disponibilidad confirmada.

## Comparación

Cada estadística compara dos semillas. El tiempo es el promedio por corrida.

| Configuración | Población | Cruce | Mutación | Criterio de paro | Fitness promedio ± DE | Peor fitness | Generaciones promedio | Tiempo promedio |
|---|---:|---:|---:|---|---:|---:|---:|---:|
| Tasas bajas exploradas | 8 | 0.6 | 0.1 | Límite 6 | -0.250 ± 0.354 | -0.500 | 6.0 | 0.0097 s |
| Alternativa ligera | 8 | 0.9 | 0.4 | Objetivo 0; límite 6 | 0.000 ± 0.000 | 0.000 | 0.5 | 0.0021 s |
| Sin paro anticipado | 12 | 0.9 | 0.4 | Límite 6 | 0.000 ± 0.000 | 0.000 | 6.0 | 0.0208 s |
| **Recomendada** | **12** | **0.9** | **0.4** | **Objetivo 0; límite 6** | **0.000 ± 0.000** | **0.000** | **1.0** | **0.0044 s** |

## Decisión

- **Población 12:** tuvo fitness `0` en todas sus 16 configuraciones agregadas
  (32 corridas). La población 8 fue más rápida, pero concentró las cuatro
  corridas no óptimas del barrido en la combinación de tasas bajas y la semilla
  41. Se prefiere 12 para reducir sensibilidad al ajuste.
- **Cruce 0.9 y mutación 0.4:** fueron las tasas con mejor resultado agregado
  en el barrido; con la población elegida ambas semillas terminaron en fitness
  `0`.
- **Paro:** objetivo de fitness `0`, con un máximo de 6 generaciones. En el
  sintético se detuvo tras 1 generación en promedio; el límite deja margen si
  no se alcanza el objetivo.
- **Semillas de referencia:** 41 y 42, las dos semillas realmente evaluadas.
  La desviación estándar fue `0` para la configuración elegida. Dos semillas
  son una comprobación corta, no una estimación estadística sólida; ampliar a
  más semillas antes de afirmar generalización.

Estos parámetros son una recomendación **provisional para el sintético**. El
problema real tiene 303 sesiones y no se pudo evaluar; al corregir la
disponibilidad se debe repetir el barrido con más semillas y un presupuesto de
generaciones adecuado al tamaño real.
