# Diseño de datos y cromosoma: horarios con algoritmos genéticos

Persona 1 · archivos: `datos.py` · datos: `Plantilla_Horarios.xlsx`

## 1. Qué contiene la plantilla

| Hoja | Columnas que lee el programa |
|---|---|
| `Periodos` | Periodo, Inicio, Fin, Turno |
| `Grupos` | Grupo, Cuatrimestre, Turno, Primera hora, Última hora |
| `Profesores` | Profesor |
| `Materias` | Grupo, Materia, Horas por semana, Profesor |
| `Actividades_fijas` | Grupo, Actividad, Día, Inicio |
| `Disponibilidad` | Profesor, Inicio, Lunes … Viernes (`D`, `N`, `D*`, `N*` o vacío) |

Hay 14 periodos de 55 min al día (70 slots por semana), con recesos entre
10:40–11:10 y 17:40–18:00. En total: 11 grupos, 63 clases, 303 horas semanales
(genes) y 68 periodos de actividades fijas. Una hora = un periodo.

`D*` y `N*` son datos inventados para probar el programa.

## 2. Modelo en grafos

El problema se modela como **colorear un grafo**: cada periodo semanal de una clase es un nodo (*sesión*); dos sesiones se unen si **no pueden ocurrir al mismo tiempo** (mismo profesor o mismo grupo); los colores son los slots (día, periodo); cada sesión solo puede usar su *dominio*: slots donde el profesor está disponible, dentro de la ventana de horas del grupo y fuera de sus actividades fijas.

| Grafo | Nodos | Aristas | Tamaño real |
|---|---|---|---|
| `G_asignacion` | profesores y grupos | profesor–grupo (`horas`, `materias`) | 29 profesores + 11 grupos |
| `G_disp` | profesores y slots | profesor–slot si está disponible | 32 profesores × 70 slots |
| `G_conflictos` | sesiones (genes) | sesión–sesión con profesor y/o grupo común (`motivo`) | 303 nodos, 5 089 aristas (densidad 0.11) |

Todos son `networkx.Graph`, accesibles desde el objeto `Problema`. Los dibujos de `G_asignacion` y `G_disp` se generan con `python datos.py archivo.xlsx --dibujar carpeta`.

## 3. Cromosoma

```
individuo = np.ndarray[int32] de longitud 303
individuo[i] = índice (en problema.slots) del slot asignado a la sesión i
```

Como el profesor, el grupo y la materia de cada sesión están fijos por la hoja `Materias`, **solo el slot evoluciona**. Así:

- La longitud es **fija**.
- Cada gen solo toma valores de su dominio (`problema.dominios[i]`; `problema.mascara[i]` en forma booleana).
- Cualquier cruce de un punto o uniforme entre dos individuos produce un individuo válido en horas, disponibilidad, ventana y actividades fijas.
- Mutación: cambiar el slot de un gen por otro de su dominio, o intercambiar los slots de dos genes si ambos lo permiten.

## 4. Restricciones

**Duras**

| ID | Restricción | Cómo se garantiza |
|---|---|---|
| H1 | El profesor solo da clase donde está disponible | Dominio del gen |
| H2 | El grupo solo tiene clase dentro de su ventana de horas y nunca sobre una actividad fija | Dominio del gen |
| H3 | Horas semanales exactas por clase | Un gen por hora |
| H4 | Un profesor no puede estar en dos clases a la vez | Aristas `profesor`/`ambos` con el mismo slot |
| H5 | Un grupo no puede tener dos clases a la vez | Aristas `grupo`/`ambos` con el mismo slot |
| H6 | Máximo 2 horas de una materia por grupo y día | Fitness (`max_diario`) y reparación del AG |

**H4, H5 y H6** pueden violarse; de H4 y H5 lleva la cuenta `problema.contar_conflictos(ind, por_tipo=True)`.

**Blandas** (`fitness.py`)

| ID | Restricción | Datos útiles |
|---|---|---|
| S1 | Evitar huecos entre clases de un grupo | `slot_periodo`; los recesos no cuentan como hueco (`slot_bloque`) |
| S2 | Repartir las horas de una materia en días distintos | `slot_dia` |
| S3 | Si una materia tiene 2 horas en un día, que vayan seguidas | `slot_periodo`, `slot_bloque` |
| S4 | Compactar el horario del profesor (evitar huecos entre clases en un día) | `slot_periodo`, `slot_bloque` |
| S5 | Balancear la carga diaria de cada grupo | `slot_dia` |
| S6 | Mantener las sesiones dentro del turno del grupo (`matutino`/`vespertino`) | `slot_turno` |

No se modelan aulas ni laboratorios: el Excel no los incluye.

## 5. Interfaz para el resto del equipo

```python
from datos import cargar_problema
p = cargar_problema("Plantilla_Horarios.xlsx")   # estricto=True aborta si hay errores

p.n_genes, p.n_slots                  # 303, 70
p.slots, p.slot_labels                # [(dia, minuto_inicio)], ["Lun 7:00-7:55", ...]
p.slot_dia, p.slot_periodo, p.slot_bloque, p.slot_turno   # arreglos por slot
p.sesiones                            # DataFrame: una fila por gen (profesor, grupo, materia, turno...)
p.dominios[i], p.mascara              # slots permitidos del gen i
p.aristas, p.motivo_aristas           # pares en conflicto y su tipo (0 profesor, 1 grupo, 2 ambos)
p.vecinos[i]                          # genes en conflicto con i (fitness incremental)
p.G_asignacion, p.G_disp, p.G_conflictos
p.fijos                               # [(grupo, slot, actividad)]

ind = p.individuo_aleatorio(rng)      # Persona 2: población inicial
p.en_dominio(ind)                     # Persona 2: validar cruces y mutaciones
p.contar_conflictos(ind, por_tipo=True)   # Persona 3: base de H4 y H5
p.decodificar(ind)                    # Persona 5: tabla de horario
p.tabla(ind, grupo="ITI 2-1")         # Persona 5: cuadrícula periodo × día (o profesor="...")
```

## 6. Decisiones de modelado que conviene saber

1. **Profesor por grupo**: la hoja `Materias` lo indica de forma explícita; ya no se deduce.
2. **Actividades fijas** (Inglés, Valores del Ser, CAI): no son genes; se excluyen del dominio del grupo. Sus horas salen de la hoja ITI del libro original.
3. **Ventana por grupo**: ITI 2-3 e ITI 7-1 inician a las 13:00.
4. **Estancias** (0 h) no se capturan.
5. ITI 2-1, 2-2, 5-1 y 5-2 usan el 100 % de sus periodos libres: no admiten huecos.

## 7. Pendientes

Ver «Pendientes por confirmar» en el [README](README.md).

## 8. Validaciones incluidas

`ERROR`: nombres de grupo o profesor desconocidos, códigos u horas inválidos, renglones repetidos, profesor con horas pero sin disponibilidad, clase o profesor que necesita más periodos que los posibles, grupo con más horas que periodos libres.
`AVISO`: datos de prueba, periodos sin dato, materias sin profesor, grupos al más de 85 %, profesores al más de 75 % de sus periodos posibles.
`INFO`: profesores sin carga.

Estas validaciones descartan los casos imposibles más comunes, pero no garantizan que exista un horario sin choques.
