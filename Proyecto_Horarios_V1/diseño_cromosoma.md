# Diseño de datos y cromosoma: horarios con algoritmos genéticos

Persona 1 · archivos: `datos.py` · datos reales: `Horarios_EneAbr18.xlsx` (hojas *Matriz ITI* y *Disponibilidad*)

## 1. Qué contiene el Excel

### Hoja «Matriz ITI»: qué hay que programar

| Zona | Contenido |
|---|---|
| Columna A | Encabezados de **cuatrimestre** («Segundo Cuatrimestre»), de **turno y grupos** («Matutino (ITI 2-1, ITI 2-2)») y el **nombre de la materia** |
| B `grupos` | Cuántos grupos llevan la materia (0 = no se programa aquí: Inglés, Valores del Ser, Lógica Computacional matutino) |
| C `Horas x materia` | Horas por semana **por grupo** (1 hora = 1 periodo de 55 min) |
| D / E | `B × C` y `Resta` (horas que aún no tienen profesor) |
| Fila 2, columnas F… | **Un profesor por columna** (31 profesores) |
| Celda materia × profesor | **Horas semanales totales** que ese profesor da de esa materia = `C × número de grupos que atiende` |

Ejemplo: «Fundamentos de Redes» (ITI 2-1 y 2-2) tiene `B=2, C=5`; la celda O19 = 5 y la S19 = 5 significan que dos profesores dan 5 h cada uno, **uno por grupo**. La celda L17 = 12 con `C=6` significa que un solo profesor da las dos.

Resultado de leerla: **11 grupos, 63 clases, 303 horas semanales (genes)**. Cada grupo ocupa entre 24 y 30 de sus 35 periodos semanales.

### Hoja «Disponibilidad»: cuándo puede cada profesor

- Un **bloque de 5 columnas (L M Mi J V) por profesor**, con el nombre en una celda combinada. Los bloques se reparten en dos bandas horizontales (filas 1–19 y 21–39) y hay 31 bloques.
- Filas = **14 periodos de 55 min** al día: 7:00–10:40 (4), 11:10–13:55 (3), 14:00–17:40 (4), 18:00–20:45 (3). Hay recesos entre 10:40–11:10 y 17:40–18:00. Los primeros 7 periodos son el turno **matutino** y los últimos 7 el **vespertino** → **70 slots por semana**.
- La disponibilidad está dada por el **color de relleno**, no por un número:

| Color | Interpretación usada | Evidencia |
|---|---|---|
| Verde | Disponible | Los 12 profesores de tiempo completo tienen ~40 de 70 periodos entre verde y clases |
| Blanco | No disponible | Idem: ~30 periodos blancos en los de tiempo completo |
| Rojo | No disponible (ocupado en otro lado) | Solo aparece en 4 profesores; **por confirmar** |
| Texto «ITI 4-1» o relleno de otro color | Clase ya colocada en un horario previo → se toma como **disponible** | El color identifica al grupo |

- Además de la disponibilidad, la hoja trae **un horario previo hecho a mano** sobre los mismos bloques. Para 23 de 29 profesores las celdas con texto coinciden exactamente con sus horas en la Matriz, así que sirve para validar emparejamientos, pero **no se usa como entrada** y tiene errores de captura (por ejemplo, ITI 2-2 aparece con 36 h y ITI 2-1 con 24 h cuando ambos deben tener 30).
- El bloque «PA» (probablemente «por asignar») no corresponde a ningún profesor de la Matriz y se ignora. Sus celdas son ITI 4-1 (4) e ITI 5-3 (3); las 4 de ITI 4-1 coinciden con las 4 h sin profesor de «Habilidades del Pensamiento».

### Cómo se relacionan las dos hojas

Solo por **nombre del profesor**, y los nombres no son idénticos («M.S.I. José Fidencio López Luna» ↔ «José Fidencio», «Dr. Jean-Michael Recher» ↔ «Jean-Michael Richer»). `datos.py` los empareja por similitud sin títulos ni acentos. Quedan **dos sin pareja automática** (ver §7).

## 2. Modelo en grafos

El problema se modela como **colorear un grafo**: cada periodo semanal de una clase es un nodo (*sesión*); dos sesiones se unen si **no pueden ocurrir al mismo tiempo** (mismo profesor o mismo grupo); los colores son los slots (día, periodo); cada sesión solo puede usar su *dominio*: slots donde el profesor está disponible y que caen en el turno del grupo.

| Grafo | Nodos | Aristas | Tamaño real |
|---|---|---|---|
| `G_asignacion` | profesores y grupos | profesor–grupo (`horas`, `materias`) | 28 profesores + 11 grupos |
| `G_disp` | profesores y slots | profesor–slot si está disponible | 30 profesores × 70 slots |
| `G_conflictos` | sesiones (genes) | sesión–sesión con profesor y/o grupo común (`motivo`) | 303 nodos, 5 089 aristas (densidad 0.11) |

Todos son `networkx.Graph`, accesibles desde el objeto `Problema`. Los dibujos de `G_asignacion` y `G_disp` se generan con `python datos.py archivo.xlsx --dibujar carpeta`.

## 3. Cromosoma

```
individuo = np.ndarray[int32] de longitud 303
individuo[i] = índice (en problema.slots) del slot asignado a la sesión i
```

Como el profesor, el grupo y la materia de cada sesión están fijos por la Matriz, **solo el slot evoluciona**. Así:

- La longitud es **fija**.
- Cada gen solo toma valores de su dominio (`problema.dominios[i]`; `problema.mascara[i]` en forma booleana). Los dominios tienen entre 5 y 35 slots, con mediana de 20.
- Cualquier cruce de un punto o uniforme entre dos individuos produce un individuo válido en horas, disponibilidad y turno.
- Mutación: cambiar el slot de un gen por otro de su dominio, o intercambiar los slots de dos genes si ambos lo permiten.
- Espacio de búsqueda: ~10³⁶⁴ individuos. Un individuo aleatorio tiene ~160 pares en conflicto, así que hay mucho que optimizar.

## 4. Restricciones

**Duras**

| ID | Restricción | Cómo se garantiza |
|---|---|---|
| H1 | El profesor solo da clase donde está disponible | Dominio del gen |
| H2 | El grupo solo tiene clase dentro de su turno | Dominio del gen |
| H3 | Horas semanales exactas por clase | Un gen por hora |
| H4 | Un profesor no puede estar en dos clases a la vez | Aristas `profesor`/`ambos` con el mismo slot |
| H5 | Un grupo no puede tener dos clases a la vez | Aristas `grupo`/`ambos` con el mismo slot |

Solo **H4 y H5** pueden violarse; `problema.contar_conflictos(ind, por_tipo=True)` las cuenta.

**Blandas** (las implementa la Persona 3)

| ID | Restricción | Datos útiles |
|---|---|---|
| S1 | Evitar huecos entre clases de un grupo | `slot_periodo`; los recesos no cuentan como hueco (`slot_bloque`) |
| S2 | Repartir las horas de una materia en días distintos | `slot_dia` |
| S3 | Evitar más de 2–3 horas seguidas de una materia | `slot_periodo`, `slot_bloque` |
| S4 | Compactar el horario del profesor (pocos huecos y pocos días) | idem |
| S5 | Balancear la carga diaria de cada grupo | `slot_dia` |

No se modelan aulas ni laboratorios: el Excel no los incluye.

## 5. Interfaz para el resto del equipo

```python
from datos import cargar_problema
p = cargar_problema("Horarios_EneAbr18.xlsx", alias={...})   # estricto=True aborta si hay errores

p.n_genes, p.n_slots                  # 303, 70
p.slots, p.slot_labels                # [(dia, minuto_inicio)], ["Lun 7:00-7:55", ...]
p.slot_dia, p.slot_periodo, p.slot_bloque, p.slot_turno   # arreglos por slot
p.sesiones                            # DataFrame: una fila por gen (profesor, grupo, materia, turno...)
p.dominios[i], p.mascara              # slots permitidos del gen i
p.aristas, p.motivo_aristas           # pares en conflicto y su tipo (0 profesor, 1 grupo, 2 ambos)
p.vecinos[i]                          # genes en conflicto con i (fitness incremental)
p.G_asignacion, p.G_disp, p.G_conflictos

ind = p.individuo_aleatorio(rng)      # Persona 2: población inicial
p.en_dominio(ind)                     # Persona 2: validar cruces y mutaciones
p.contar_conflictos(ind, por_tipo=True)   # Persona 3: base de H4 y H5
p.decodificar(ind)                    # Persona 5: tabla de horario
p.tabla(ind, grupo="ITI 2-1")         # Persona 5: cuadrícula periodo × día (o profesor="...")
```

## 6. Decisiones de modelado que conviene saber

1. **Qué profesor atiende a qué grupo** cuando una materia tiene 2 grupos y dos profesores (ej. Fundamentos de Redes 2-1/2-2): la Matriz no lo dice, pero el horario previo de Disponibilidad sí. `datos.py` reparte los grupos según ese horario previo (4 filas reasignadas: Inteligencia Emocional, Fundamentos de Redes, Estructura de Datos y Probabilidad y Estadística; aparecen como `INFO GRUPOS_REASIGNADOS`) y, si no hay evidencia, por orden de columna (aviso `REPARTO_GRUPOS_SIN_CONFIRMAR`). En Matemáticas Discretas (2-1/2-2) el horario previo etiqueta a las **dos** profesoras como «ITI 2-2» (error de captura en el Excel), así que no decide y se conserva el orden de columna, que coincide con la hoja ITI. Si hiciera falta, el reparto podría pasar a ser parte del cromosoma.
2. **Materias omitidas** (`grupos = 0` u horas = 0): Inglés I, II, IV, V, VII, VIII, Valores del Ser, Lógica Computacional (matutino) y las estancias. Aparecen como `INFO`.
3. **«Habilidades del Pensamiento» (ITI 4-1, 4 h)** no tiene profesor en la Matriz. Se programa solo con la restricción del grupo.
4. **Materia sin nombre** en la fila 17 (ITI 2-1/2-2, 6 h × 2, a cargo de Jorge A. Hernández): se carga como «(materia sin nombre, fila 17)».
5. La fórmula `D84` de la hoja suma desde la fila 15 y omite el primer cuatrimestre, por eso «Horas restantes» sale en −20. No afecta al programa.

## 7. Pendientes por confirmar con el equipo

1. **Leyenda de colores** de la hoja Disponibilidad. Se asume verde = disponible; blanco y rojo = no disponible. Se cambia en `COLOR_DISPONIBLE`, `COLOR_NO_DISPONIBLE` y `BLANCO_ES_DISPONIBLE`.
2. **Profesor de la Matriz sin bloque de disponibilidad** (con sus 12 h el programa marca error hasta resolverlo):
   - *M.I. Luis R. De la Fuente* ↔ bloque «Luis R. Flores»: **resuelto** en `ALIAS_PROFESORES`; sus celdas previas son ITI 4-1 e ITI 7-1 (6 h c/u), exactamente los grupos que la Matriz le asigna.
   - *Dr. Héctor Hugo Avilés Arriaga* (12 h) ↔ bloque «Raquel»: solo se deduce por descarte (es el único profesor de tiempo completo sin pareja), **sin confirmar**. Si es la misma persona: `alias={"Raquel": "Dr. Hector Hugo Avilés Arriaga"}` o `--alias` en la terminal.
3. **Oscar Romero de la Cruz** no tiene bloque de disponibilidad, pero tampoco horas, así que no afecta.
4. **Profesores con poca holgura** (avisos `PROF_AJUSTADO`): Jasso Luna y Marín Castro (5 h sobre 5 periodos disponibles en el vespertino), Trujillo (11/12), Flores Flores (15/16), López Luna (9/10). Si nadie más puede cubrir esas horas, no habrá solución sin choques para esos profesores.
5. **Inglés y demás materias con `grupos = 0`** no se programan aquí, pero en la hoja ITI aparecen ocupando periodos fijos del grupo (por ejemplo, ITI 2-2 tiene Inglés II de lunes a viernes a las 7:55). Si esos periodos deben respetarse, hay que bloquearlos para el grupo; si no, el algoritmo puede ponerle otra clase a esa misma hora.
6. **Celdas con relleno de color y sin texto cuyo color no corresponde a ningún grupo ITI** (18 en total, de «Raquel» y «Said P. Martagón»): hoy se toman como clase previa, es decir, disponibles. Si en realidad son compromisos en otros programas, serían no disponibles.

## 8. Validaciones incluidas

`ERROR`: profesor con horas pero sin disponibilidad, horas que no son múltiplo de las horas por grupo, una clase que necesita más periodos que los disponibles, un profesor con más horas que periodos libres en un turno, un grupo con más de 35 h.
`AVISO`: emparejamiento de nombres dudoso, clases sin profesor, materia sin nombre, grupos al más de 85 %, profesores al más de 75 % de su disponibilidad.
`INFO`: materias omitidas, profesores sin carga.

Estas validaciones descartan los casos imposibles más comunes, pero no garantizan que exista un horario sin choques.
