# Horarios universitarios con algoritmos genéticos 🐈️

Proyecto final de Fundamentos de IA: resolver el problema de horarios (*University Timetabling*) con algoritmos genéticos en Python.

## Estado del proyecto

| Módulo | Estado | Archivo |
|---|---|---|
| Datos y modelado en grafos (Persona 1) | Listo | `datos.py`, `diseno_cromosoma.md` |
| Núcleo del algoritmo genético (Oswaldo / Persona 2) | Implementado y probado | `ga.py`, `test_ga.py` |
| Restricciones y fitness (Valeria / Persona 3) | Implementado y probado | `fitness.py`, `test_fitness.py` |
| Ejecución y ajuste de parámetros (Emmanuel / Persona 4) | Implementado y probado | `main.py`, `experimentos.py`, `test_main.py`, `test_experimentos.py` |
| Salida, validación y documentación (Persona 5) | Pendiente | |

`datos.py` lee el Excel, valida los datos y los representa con grafos. El diseño completo (estructura del Excel, grafos, cromosoma y restricciones) está en [`diseno_cromosoma.md`](diseno_cromosoma.md).

## Requisitos

- **Python 3.9 o superior** (revisa con `python3 --version`)
- **pip** y el módulo **venv**
- El archivo de datos `Horarios EneAbr18.xlsx` con las hojas *Matriz ITI* y *Disponibilidad*

Librerías de Python (se instalan con el paso 3):

| Librería | Para qué se usa |
|---|---|
| `openpyxl` | Leer el Excel, incluidos los colores de la hoja *Disponibilidad* |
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

## Cómo ejecutar

### Ejecución integrada — `main.py`

`main.py` conecta la carga del libro, el fitness completo de `fitness.py` y el
algoritmo de `ga.py`. El fitness se maximiza (es el negativo de la penalización).
El resumen informa las restricciones duras y blandas, elementos no evaluables,
generaciones ejecutadas y tiempo de optimización.

```bash
python main.py "Horarios EneAbr18.xlsx" --semilla 42 --poblacion 40 --generaciones 50
python -m unittest test_main test_ga test_fitness -v
```

Las equivalencias de nombres sólo se deben indicar cuando estén confirmadas:
`--alias "DISPONIBILIDAD=MATRIZ"`. Los errores de datos se muestran y detienen
la ejecución; no se asigna disponibilidad por suposición.

### Experimentación y ajuste — `experimentos.py`

El barrido ejecuta combinaciones de población, cruce, mutación, límite de
generaciones y paro por objetivo de fitness, cada una con varias semillas. Escribe
las corridas y el resumen estadístico en CSV, y genera una gráfica de convergencia
por configuración en PNG. Las salidas incluyen la etiqueta del dataset.
En `resultados/` se guardan `corridas.csv`, `resumen.csv` y
`convergencia_NNN.png`; `tabla_final.md` documenta el análisis de la tanda
sintética actual y su recomendación provisional.

```bash
python experimentos.py --sintetico --poblaciones 8 16 --tasas-cruce 0.7 0.9 --tasas-mutacion 0.1 0.3 --generaciones 10 20 --semillas 1 2 --objetivos ninguno 0 --salida resultados
python -m unittest test_experimentos -v
```

Sin `--sintetico`, el script intenta cargar `Horarios EneAbr18.xlsx` en modo
estricto; por tanto, el profesor sin disponibilidad confirmada detiene el barrido
en vez de cambiar de dataset silenciosamente. `--objetivos ninguno` ejecuta hasta
el límite de generaciones; un número añade el paro anticipado al alcanzar ese
fitness. Los CSV incluyen los resultados por semilla y el resumen por configuración.
La recomendación de `resultados/tabla_final.md` sólo aplica al problema sintético:
el libro real sigue detenido por la disponibilidad no confirmada del profesor
con 12 horas asignadas.

### Núcleo del AG — Oswaldo

Desde la carpeta del proyecto y con las dependencias instaladas:

```bash
python ga.py "Horarios EneAbr18.xlsx" --semilla 42 --poblacion 40 --generaciones 50
python -m unittest test_ga -v
```

**El Excel actual no permite iniciar el AG**: Héctor Hugo tiene 12 horas sin
bloque de disponibilidad confirmado. Se conserva esta incidencia. No se aplica
automáticamente la posible equivalencia con «Raquel». `ga.py` carga en modo
estricto y explica el error; los operadores se verifican con datos controlados.
`--alias "DISPONIBILIDAD=MATRIZ"` sólo debe usarse con equivalencias confirmadas.

`ga.py` reutiliza el cromosoma definido en `diseño_cromosoma.md`: un vector NumPy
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

p = cargar_problema("Horarios EneAbr18.xlsx", estricto=True)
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
certifica restricciones que no estén modeladas ni resuelve la materia sin
profesor real. El fitness completo, con pesos, es `fitness.py` (ver más abajo). La reparación es heurística y puede
dejar choques; éstos siempre se informan en `r.conflictos`.

Parámetros de `ejecutar`: `poblacion`, `generaciones`, `tasa_cruce` (por pareja),
`tasa_mutacion` (por hijo), `elitismo`, `torneo`, `fraccion_heuristica` y `objetivo`.
Sin objetivo se ejecutan todas las generaciones. La demo usa objetivo cero porque
conoce el fitness de prueba. El resultado conserva el mejor individuo global y
su historial de fitness acumulado (incluye la población inicial). El ajuste de
parámetros, curvas y exportación final quedan para las otras etapas.

El archivo `.gitignore` activa las reglas que antes estaban en `gitignore`
(sin punto). Los archivos del entorno que ya estaban versionados permanecen así;
los nuevos paquetes locales y cachés se excluyen.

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

p = cargar_problema("Horarios EneAbr18.xlsx", estricto=True)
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
| Dura | Horas semanales de la Matriz no cubiertas | `horas_incumplidas` | 1000 por hora |
| Blanda | Huecos entre clases de un grupo en un día | `huecos` | 5 (en su peor caso) |
| Blanda | Materia concentrada en un solo día | `distribucion` | 3 (en su peor caso) |
| Blanda | Sesión fuera del turno del grupo | `turno` | 10 (en su peor caso) |

**Criterio de los pesos.** Las duras se cuentan por violación (constantes
`PESO_DURA_*`). Cada blanda se mide como fracción de su peor caso posible
(0 = perfecto, 1 = lo peor) y se multiplica por su peso (`PESO_BLANDA_*`). Las
tres blandas suman 18 como máximo, así que **una sola violación dura (1000)
cuesta más que cualquier combinación de blandas**, sin importar el tamaño del
problema. Para cambiar prioridades se editan las constantes al inicio de
`fitness.py`.

Funciones: `crear_fitness(p)` (la que se asigna al AG), `Evaluador` (precalcula y
expone `contar_violaciones`, `penalizacion`, `fitness`, `es_factible`),
`contar_violaciones(p, individuo)` (atajo de una vez), `auditar_horas(p)` y
`auditar_libro(ruta)` (compara los totales del libro con lo verificable).

**Qué evalúa y qué no (supuestos).**

- **Disponibilidad** = la de `datos.py` (verde = disponible; blanco y rojo = no
  disponible; celda con clase ya dibujada = disponible). Sigue pendiente de confirmar.
- **Héctor Hugo Avilés Arriaga** no tiene bloque confirmado: no se le inventa
  disponibilidad ni se asume la equivalencia con «Raquel». Por defecto
  (`estricto=True`) `crear_fitness` lanza `ValueError` con su nombre; con
  `estricto=False` sus sesiones salen en `no_evaluables` y no suman penalización.
  Además, `ga.py` ya rechaza el Excel actual por ese error de datos.
- **Sesiones sin profesor** (Habilidades del Pensamiento, ITI 4-1, 4 h): sólo
  cuentan para las restricciones del grupo; salen en `no_evaluables`.
- **Inglés** no se programa (la matriz marca 0 grupos): no hay genes para sus
  horas y sus periodos fijos del horario previo no se bloquean.
- Una sesión con slot inválido (p. ej. `-1`) cuenta como hora incumplida; dos
  sesiones de la misma materia y grupo en un slot pierden una hora efectiva
  (además de contar como `grupo_doble`).

**Discrepancia de horas del libro.** El renglón «Totales» muestra 279 h
requeridas frente a 299 «Horas Cubiertas» (restantes = −20). No son comparables:
`D84` es `=SUM(D15:D82)` y omite las filas 4–14 (24 h). Lo verificable en las
celdas es **303 h requeridas** (grupos × horas por materia; coincide con los 303
genes), **299 h asignadas a profesores** y **4 h sin profesor**. El libro no
tiene fórmulas sin valor calculado; si en otra versión las hubiera,
`auditar_libro` las lista en `formulas_sin_valor` y no las usa.

```python
from fitness import auditar_libro
print(auditar_libro("Horarios EneAbr18.xlsx")["notas"])
```

### Carga y validación de datos

Coloca el Excel en la carpeta del proyecto (o usa su ruta completa) y, con el entorno activo:

```bash
python datos.py "Horarios EneAbr18.xlsx"
```

Las comillas son necesarias porque el nombre del archivo tiene un espacio. Si lo renombras sin espacios, no hacen falta.

Debe imprimir un resumen como este:

```
=== RESUMEN DEL PROBLEMA ===
Profesores con carga : 28
Grupos               : 11
Clases               : 63  (1 sin profesor)
Genes (periodos)     : 303
Slots (dia, periodo) : 70
Aristas de conflicto : 5089  (densidad 0.111)
...
```

Después del resumen aparece la lista de incidencias (`ERROR`, `AVISO` e `INFO`).

### Opciones

| Opción | Qué hace |
|---|---|
| `--dibujar carpeta` | Guarda en esa carpeta los dibujos de los grafos de asignación y disponibilidad (PNG) |
| `--alias "NOMBRE EN DISPONIBILIDAD=NOMBRE EN MATRIZ"` | Empareja a mano a un profesor cuyo nombre no coincide entre las dos hojas (se puede repetir) |

Ejemplo con las dos:
```bash
python datos.py "Horarios EneAbr18.xlsx" --dibujar graficos --alias "Raquel=Dr. Hector Hugo Avilés Arriaga"
```

### Uso desde Python

```python
from datos import cargar_problema

p = cargar_problema("Horarios EneAbr18.xlsx")   # estricto=True aborta si hay errores de datos
print(p.resumen())

ind = p.individuo_aleatorio()                    # un cromosoma aleatorio válido
p.en_dominio(ind)                                # ¿respeta disponibilidad y turno?
p.contar_conflictos(ind, por_tipo=True)          # choques de profesor y de grupo
p.tabla(ind, grupo="ITI 2-1")                    # horario de un grupo (periodo x día)
```

`datos.py` debe estar en la misma carpeta que el script que lo importa. El Excel puede estar en cualquier carpeta. La lista completa de atributos y funciones está en la sección 5 de [`diseno_cromosoma.md`](diseno_cromosoma.md).

## Pendientes por confirmar

- **Héctor Hugo Avilés Arriaga** tiene horas en la matriz pero no tiene bloque en *Disponibilidad*. Se supone que corresponde al bloque «Raquel». Mientras no se confirme, el programa marca un `ERROR` y ese profesor no tiene periodos posibles.
- **Colores de la hoja *Disponibilidad***: se asume verde = disponible; blanco y rojo = no disponible.
- **Inglés** no se programa (la matriz marca 0 grupos), pero en el horario previo ocupa periodos fijos de algunos grupos.

- **Horas del libro**: el total «279» de la Matriz ITI omite 24 h por un rango de
  fórmula truncado (`=SUM(D15:D82)`). Se trabaja con los 303 h verificables
  (detalle en «Restricciones y fitness»).

El detalle está en la sección 7 de [`diseno_cromosoma.md`](diseno_cromosoma.md).

## Problemas frecuentes

| Mensaje | Causa y solución |
|---|---|
| `ModuleNotFoundError: No module named 'openpyxl'` (o `pandas`, `networkx`...) | El entorno no está activo o no se instalaron las librerías. Activa `venv` y ejecuta `pip install -r requirements.txt` |
| `FileNotFoundError: ... 'Horarios_EneAbr18.xlsx'` | El nombre o la ruta del Excel no coinciden. Revisa con `ls` (o `dir` en Windows) y usa comillas si tiene espacios |
| `error: externally-managed-environment` | Estás instalando fuera del entorno virtual. Actívalo y repite |
| `No existe la hoja 'Matriz ITI'` | El Excel no es el correcto o cambiaron los nombres de las hojas |

## Estructura del repositorio

```
.
├── datos.py              # lectura del Excel, validación, grafos y cromosoma
├── ga.py                 # núcleo AG de Oswaldo y demo por consola
├── test_ga.py            # pruebas de operadores, reparación y evolución
├── fitness.py            # restricciones duras/blandas, pesos y función fitness
├── test_fitness.py       # pruebas de fitness y auditoría de horas
├── diseno_cromosoma.md   # documento de diseño
├── requirements.txt      # librerías necesarias
├── README.md
└── Horarios EneAbr18.xlsx
```
