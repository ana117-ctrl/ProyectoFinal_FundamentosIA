# Horarios universitarios con algoritmos genéticos 🐈️

Proyecto final de Fundamentos de IA: resolver el problema de horarios (*University Timetabling*) con algoritmos genéticos en Python.

## Estado del proyecto

| Módulo | Estado | Archivo |
|---|---|---|
| Datos y modelado en grafos (Persona 1) | Listo | `datos.py`, `diseno_cromosoma.md` |
| Núcleo del algoritmo genético (Persona 2) | Pendiente | |
| Restricciones y fitness (Persona 3) | Pendiente | |
| Ejecución y ajuste de parámetros (Persona 4) | Pendiente | |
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
├── diseno_cromosoma.md   # documento de diseño
├── requirements.txt      # librerías necesarias
├── README.md
└── Horarios EneAbr18.xlsx
```
