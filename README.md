# Horarios universitarios con algoritmos genéticos 🐈️

Proyecto final de Fundamentos de IA: resolver el problema de horarios (*University Timetabling*) con algoritmos genéticos en Python.

## Estado del proyecto

| Módulo | Estado | Archivo |
|---|---|---|
| Datos y modelado en grafos (Persona 1) | Listo | `datos.py`, `test_datos.py`, `diseno_cromosoma.md` |
| Núcleo del algoritmo genético (Oswaldo / Persona 2) | Implementado y probado | `ga.py`, `test_ga.py` |
| Restricciones y fitness (Valeria / Persona 3) | Implementado y probado | `fitness.py`, `test_fitness.py` |
| Ejecución y ajuste de parámetros (Emmanuel / Persona 4) | Implementado y probado | `main.py`, `experimentos.py`, `test_main.py`, `test_experimentos.py` |
| Salida, validación y documentación (Liliana / Persona 5) | Implementado y probado | `salida.py`, `test_salida.py` |

`datos.py` lee la plantilla de Excel, valida los datos y los representa con grafos. El diseño completo (plantilla, grafos, cromosoma y restricciones) está en [`diseno_cromosoma.md`](diseno_cromosoma.md).

## Requisitos

- **Python 3.9 o superior** (revisa con `python3 --version`)
- **pip** y el módulo **venv**
- El archivo de datos `Plantilla_Horarios.xlsx` (incluido en el repositorio)

Librerías de Python (se instalan con el paso 3):

| Librería | Para qué se usa |
|---|---|
| `openpyxl` | Leer la plantilla de Excel |
| `pandas` | Tablas de clases y sesiones |
| `numpy` | Cromosoma y operaciones sobre los genes |
| `networkx` | Los grafos del problema |
| `matplotlib` | Dibujar los grafos (solo con `--dibujar`) |

## Instalación

**Importante: el proyecto se ejecuta dentro de un entorno virtual (`venv`).** Así las librerías quedan aisladas del sistema y todos en el equipo usan lo mismo. No instales las librerías con `pip` fuera del entorno.

### 1. Clonar el repositorio

```bash
git clone <URL-DEL-REPOSITORIO>
cd <NOMBRE-DE-LA-CARPETA>
```

### 2. Crear y activar el entorno virtual

**Linux / macOS**
```bash
python3 -m venv venv
source venv/bin/activate
```

En Ubuntu o Pop!_OS, si falla la creación del entorno, instala antes:
```bash
sudo apt install python3-venv python3-pip
```

**Windows (PowerShell)**
```powershell
python -m venv venv
venv\Scripts\Activate.ps1
```

**Windows (CMD)**
```cmd
python -m venv venv
venv\Scripts\activate.bat
```

Sabrás que el entorno está activo porque la terminal muestra `(venv)` al inicio de la línea. **Cada vez que abras una terminal nueva** tienes que activarlo otra vez.

### 3. Instalar las librerías

Con el entorno activo:
```bash
pip install -r requirements.txt
```

## Datos: `Plantilla_Horarios.xlsx`

> **Contiene datos de prueba.** La disponibilidad marcada con `*` y el «Docente de
> prueba (Habilidades del Pensamiento)» son inventados. Ningún horario generado
> con ellos es oficial.

| Hoja | Contenido |
|---|---|
| `Instrucciones` | Cómo llenar el libro |
| `Periodos` | 14 periodos y su turno |
| `Grupos` | Turno y ventana de horas de cada grupo |
| `Profesores` | Nombre y origen de sus datos |
| `Materias` | Grupo, materia, horas por semana y profesor |
| `Actividades_fijas` | Inglés, Valores del Ser y CAI: periodos que el grupo ya tiene ocupados |
| `Disponibilidad` | Por profesor: 14 periodos x 5 días con `D`, `N`, `D*` o `N*` |
| `Resumen` | Fórmulas que revisan cargas y capacidad |

`D` = disponible, `N` = no disponible, `D*`/`N*` = inventado para pruebas, vacío =
sin dato (se toma como no disponible y se avisa). Para usar datos reales se
reemplazan los `D*`/`N*` por `D`/`N`.

Los datos reales se convirtieron así desde `Horarios EneAbr18.xlsx` (se conserva
como referencia; el programa ya no lo lee): verde y cualquier otro color = `D`,
rojo = `N`, blanco = sin dato (rellenado con `D*`/`N*`).

## Cómo ejecutar

### Ejecución integrada — `main.py`

`main.py` conecta la carga de la plantilla, el fitness completo de `fitness.py` y
el algoritmo de `ga.py`. El fitness se maximiza (es el negativo de la
penalización). El resumen informa las restricciones duras y blandas, elementos no
evaluables, generaciones ejecutadas y tiempo de optimización.

```bash
python main.py --semilla 42 --poblacion 40 --generaciones 50
python main.py --grupo "ITI 2-1"        # además imprime el horario del grupo
python main.py --exportar horario.xlsx  # además exporta el Excel formateado y validado
python main.py otra_plantilla.xlsx        # sin ruta usa Plantilla_Horarios.xlsx
python -m unittest -v                     # todas las pruebas
```

Los errores de datos se muestran y detienen la ejecución.

### Experimentación y ajuste — `experimentos.py`

El barrido ejecuta combinaciones de población, cruce, mutación, límite de
generaciones y paro por objetivo de fitness, cada una con varias semillas. Escribe
las corridas y el resumen estadístico en CSV, y genera una gráfica de convergencia
por configuración en PNG. Las salidas incluyen la etiqueta del dataset.
En `resultados/` se guardan `corridas.csv`, `resumen.csv` y
`convergencia_NNN.png`; `tabla_final.md` documenta el análisis del barrido
oficial sobre `Plantilla_Horarios.xlsx` y los parámetros recomendados.

```bash
python experimentos.py --excel Plantilla_Horarios.xlsx --poblaciones 20 35 --tasas-cruce 0.7 0.9 --tasas-mutacion 0.15 0.35 --generaciones 35 --semillas 41 42 43 --objetivos ninguno --salida resultados
python experimentos.py --sintetico --poblaciones 8 16 --tasas-cruce 0.7 0.9 --tasas-mutacion 0.1 0.3 --generaciones 10 20 --semillas 1 2 --objetivos ninguno 0 --salida resultados_sintetico
python -m unittest test_experimentos -v
```

Sin `--sintetico`, el script usa `Plantilla_Horarios.xlsx` (o `--excel ruta`).
`--objetivos ninguno` ejecuta hasta el límite de generaciones; un número añade el
paro anticipado al alcanzar ese fitness. También admite `--elitismo`, `--torneo`
y `--fraccion-heuristica`. Los CSV incluyen factibilidad, violaciones duras y
blandas por semilla y el resumen por configuración.

### Salida, validación y exportación — Liliana

`salida.py` valida de forma independiente el horario generado y lo exporta a un
libro de Excel formateado (`.xlsx`) sin modificar ninguno de los módulos
anteriores.

```bash
python salida.py                                                                # genera horario_generado.xlsx
python salida.py --semillas 42 43 44 --poblacion 45 --generaciones 70           # compara semillas y exporta la mejor
python salida.py --salida mi_horario.xlsx --separar-profesores                  # añade 1 hoja individual por profesor
python salida.py --incluir-grafos                                               # incrusta también los grafos de datos.py
python salida.py --solo-validar                                                 # solo muestra el reporte de validación
python -m unittest test_salida -v                                               # pruebas del módulo
```

**Validación independiente (`validar_horario`).** Comprueba directamente sobre
el cromosoma y `datos.Problema` las restricciones duras **H1–H6**
(disponibilidad, dominios/ventana del grupo, no traslape con actividades fijas,
horas semanales exactas, empalmes de profesor, empalmes de grupo y máximo
diario por materia), y verifica que los conteos coincidan con
`fitness.Evaluador`.

**Hojas del libro Excel generado (`exportar_excel`):**

| Hoja | Contenido |
|---|---|
| `Resumen` | Aviso si usa datos de prueba, métricas del AG, resumen de restricciones y tablas por grupo y por profesor con hipervínculos clicables a cada horario |
| `Validacion` | Lista de verificación independiente H1–H6, detalle de violaciones (si hubiera) e incidencias de los datos de entrada |
| `Graficas` | Curva de convergencia del AG, carga horaria/huecos por grupo y carga/huecos de profesores |
| `Horario_General` | Tabla plana con filtros de todas las sesiones programadas y actividades fijas |
| `ITI 1-1` … `ITI 8-2` | Una hoja por cada grupo con cuadrícula periodo × día, colores únicos por materia, recesos, actividades fijas, leyenda y tabla resumen de materias |
| `Profesores` | Cuadrículas de los profesores con carga (y hojas individuales `P_...` con `--separar-profesores`) |

### Núcleo del AG — Oswaldo

Desde la carpeta del proyecto y con las dependencias instaladas:

```bash
python ga.py --semilla 42 --poblacion 40 --generaciones 50
python -m unittest test_ga -v
```

`ga.py` reutiliza el cromosoma definido en `diseno_cromosoma.md`: un vector NumPy
`int32`, con un índice de slot por sesión. Los profesores, grupos y materias se
mantienen fijos, y cada hora conserva su posición. No se copia la representación
distinta del proyecto anterior de backtracking.

Incluye población inicial mixta (aleatoria y voraz), torneo, elitismo, cruce
uniforme, mutación por movimiento e intercambio compatible, y reparación de
dominios y choques mediante conflictos mínimos. Los operadores devuelven copias
para no modificar padres ni compartir memoria. La semilla usa un generador local.

```python
from datos import cargar_problema
from ga import AlgoritmoGenetico

p = cargar_problema("Plantilla_Horarios.xlsx", estricto=True)
ga = AlgoritmoGenetico(p, semilla=42)
# Fitness completo de Valeria (ver sección «Restricciones y fitness»):
#   from fitness import crear_fitness; ga.fitness = crear_fitness(p)
r = ga.ejecutar(poblacion=40, generaciones=50, elitismo=2)
print(r.fitness, r.conflictos, r.generaciones)
if r.factible:
    tabla = p.decodificar(r.mejor)
```

El fitness se **maximiza**. El que trae `ga.py` por defecto es de prueba,
`-p.contar_conflictos(individuo)`: cero significa sin pares en conflicto, pero no
certifica restricciones que no estén modeladas. El fitness completo, con pesos, es `fitness.py` (ver más abajo). La reparación es heurística y puede
dejar choques; éstos siempre se informan en `r.conflictos`.

Parámetros de `ejecutar`: `poblacion`, `generaciones`, `tasa_cruce` (por pareja),
`tasa_mutacion` (por hijo), `elitismo`, `torneo`, `fraccion_heuristica` y `objetivo`.
Sin objetivo se ejecutan todas las generaciones. La demo usa objetivo cero porque
conoce el fitness de prueba. El resultado conserva el mejor individuo global y
su historial de fitness acumulado (incluye la población inicial). El ajuste de
parámetros, curvas y exportación final quedan para las otras etapas.

### Restricciones y fitness — Valeria

`fitness.py` evalúa un cromosoma con restricciones duras y blandas y devuelve
el valor a **maximizar** (negativo de la penalización total). No modifica
`ga.py`: se conecta con la interfaz que ya existe.

```bash
python -m unittest test_fitness -v      # pruebas del módulo
python -m unittest test_ga test_fitness # todas las pruebas
```

```python
from datos import cargar_problema
from ga import AlgoritmoGenetico
from fitness import crear_fitness, contar_violaciones

p = cargar_problema("Plantilla_Horarios.xlsx", estricto=True)
fitness = crear_fitness(p)            # fitness(individuo) -> float
ga = AlgoritmoGenetico(p, semilla=42)
ga.fitness = fitness
r = ga.ejecutar(poblacion=40, generaciones=50)
print(contar_violaciones(p, r.mejor))   # {"duras": {...}, "blandas": {...}, "no_evaluables": {...}}
```

| Tipo | Restricción | Clave en el diccionario | Peso |
|---|---|---|---|
| Dura | Profesor en dos grupos en el mismo slot | `profesor_doble` | 1000 por par |
| Dura | Grupo con dos materias en el mismo slot | `grupo_doble` | 1000 por par |
| Dura | Profesor fuera de su disponibilidad | `disponibilidad` | 1000 por sesión |
| Dura | Horas semanales de la hoja Materias no cubiertas | `horas_incumplidas` | 1000 por hora |
| Dura | Más de 2 horas de una materia a un grupo en un día | `max_diario` | 1000 por hora |
| Dura | Sesión encimada sobre una actividad fija (Inglés, Valores, CAI) | `actividad_fija` | 1000 por sesión |
| Blanda | 2 horas de una materia el mismo día que no van seguidas | `consecutivas` | 10 (en su peor caso) |
| Blanda | Huecos entre clases de un grupo en un día | `huecos` | 5 (en su peor caso) |
| Blanda | Materia concentrada en un solo día | `distribucion` | 3 (en su peor caso) |
| Blanda | Sesión fuera del turno del grupo | `turno` | 10 (en su peor caso) |
| Blanda | Huecos entre clases de un profesor en un día (compactación) | `compactacion` | 2 (en su peor caso) |
| Blanda | Carga diaria despareja de un grupo (balance) | `balance` | 3 (en su peor caso) |

**Criterio de los pesos.** Las duras se cuentan por violación (constantes
`PESO_DURA_*`). Cada blanda se mide como fracción de su peor caso posible
(0 = perfecto, 1 = lo peor) y se multiplica por su peso (`PESO_BLANDA_*`). Las
seis blandas suman 33 como máximo, así que **una sola violación dura (1000)
cuesta más que cualquier combinación de blandas**, sin importar el tamaño del
problema. Para cambiar prioridades se editan las constantes al inicio de
`fitness.py`.

Funciones: `crear_fitness(p)` (la que se asigna al AG), `Evaluador` (precalcula y
expone `contar_violaciones`, `penalizacion`, `fitness`, `es_factible`),
`contar_violaciones(p, individuo)` (atajo de una vez) y `auditar_horas(p)`.

**Qué evalúa y qué no (supuestos).**

- Las actividades fijas (Inglés, Valores del Ser, CAI) no se programan: se quitan
  de los periodos posibles del grupo y cuentan como ocupadas en `huecos` y
  `balance`.
- ITI 2-3 e ITI 7-1 pueden iniciar a las 13:00 (así aparece en la hoja ITI
  original); usar ese periodo penaliza un poco en `turno`.
- Un profesor sin disponibilidad capturada detiene la ejecución en modo estricto;
  una materia sin profesor sólo cuenta para las restricciones del grupo.
- Una sesión con slot inválido (p. ej. `-1`) cuenta como hora incumplida; dos
  sesiones de la misma materia y grupo en un slot pierden una hora efectiva
  (además de contar como `grupo_doble`).
- «Seguidas» significa periodos contiguos sin receso entre ellos.
- No se modelan aulas ni laboratorios.

### Carga y validación de datos

```bash
python datos.py                       # o: python datos.py otra_plantilla.xlsx
python datos.py --dibujar graficos    # además guarda los grafos en PNG
python -m unittest test_datos -v
```

Imprime un resumen del problema y las incidencias (`ERROR`, `AVISO` e `INFO`).

### Uso desde Python

```python
from datos import cargar_problema

p = cargar_problema("Plantilla_Horarios.xlsx")   # estricto=True aborta si hay errores de datos
print(p.resumen())

ind = p.individuo_aleatorio()                    # un cromosoma aleatorio válido
p.en_dominio(ind)                                # ¿respeta disponibilidad, ventana y actividades fijas?
p.contar_conflictos(ind, por_tipo=True)          # choques de profesor y de grupo
p.tabla(ind, grupo="ITI 2-1")                    # horario de un grupo, con Inglés incluido
```

La lista completa de atributos y funciones está en la sección 5 de [`diseno_cromosoma.md`](diseno_cromosoma.md).

## Supuestos confirmados

- ITI 2-1 tiene ocupado Inglés I a las 7:55 (aunque su hoja original diga «SIN INGLES»).
- CAI ocupa su hora.
- ITI 2-3 e ITI 7-1 pueden empezar a las 13:00.
- La materia sin nombre de la matriz es Lógica Computacional.

## Pendientes por confirmar

- **Datos inventados**: sustituir los `D*`/`N*` y el docente de prueba por datos reales.
- **Dr. Héctor Hugo Avilés Arriaga**: se usa el bloque de disponibilidad que el
  libro original rotula «Héctor A. Arriaga».

## Problemas frecuentes

| Mensaje | Causa y solución |
|---|---|
| `ModuleNotFoundError: No module named 'openpyxl'` (o `pandas`, `networkx`...) | El entorno no está activo o no se instalaron las librerías. Activa `venv` y ejecuta `pip install -r requirements.txt` |
| `FileNotFoundError` | El nombre o la ruta del Excel no coinciden. Revisa con `ls` (o `dir` en Windows) |
| `error: externally-managed-environment` | Estás instalando fuera del entorno virtual. Actívalo y repite |
| `No existe la hoja '...'` o `faltan los encabezados` | El archivo no sigue la plantilla: no cambies nombres de hojas ni encabezados |
| `PROF_DESCONOCIDO` | El nombre en `Materias` no coincide con el de `Profesores` |

## Estructura del repositorio

```
.
├── datos.py                 # lectura de la plantilla, validación, grafos y cromosoma
├── ga.py                    # núcleo del algoritmo genético
├── fitness.py               # restricciones duras/blandas, pesos y fitness
├── main.py                  # ejecución integrada
├── experimentos.py          # barrido de parámetros
├── salida.py                # validación independiente y exportación a Excel
├── test_*.py                # pruebas
├── Plantilla_Horarios.xlsx  # datos que usa el programa (con datos de prueba)
├── Horarios EneAbr18.xlsx   # libro original, sólo como referencia
├── diseno_cromosoma.md      # documento de diseño
├── resultados/              # salidas del barrido experimental sobre Plantilla_Horarios.xlsx
├── Proyecto_Horarios_V1/    # respaldo histórico de la versión anterior (no se ejecuta)
├── requirements.txt
└── README.md
```
