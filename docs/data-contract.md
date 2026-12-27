# Contrato de datos públicos — esquemas v1 y v2

Contrato v1 fechado **2026-10-25**; ampliación v2 (componentes) del **2026-10-30**. Revisión de estado: **2026-11-01**.

**Estado vigente:** el paquete publicado en `data/` es **esquema v2** desde el 2026-10-31 (commit `c62aa39` de `pml-bot`); antes, del 2026-10-26 al 2026-10-30, era v1. El lector acepta ambos. El número de esquema es independiente de la versión de la aplicación (v0.5.1 beta) y de la fecha del paquete, que se lee en `generado_utc`. Los ejemplos de metadata de este documento describen el formato y **no acreditan una entrega ni sus conteos**.

Fuente: **CENACE SW-PML, MDA, SIN**. Unidades: **MXN/MWh**. Parquet con compresión **zstd**, filas ordenadas por `nodo`.

**`data/` solo lo escribe el pipeline del Mac mini, autor `pml-bot`.** El visor y el validador no crean, editan ni borran archivos ahí.

## Archivos

- `hourly/AAAA-MM-DD.parquet`: un archivo por día, ventana de los últimos 365 días.
- `daily/AAAA-MM.parquet`: un archivo por mes desde 2023-01; el mes en curso se reescribe cada día.
- `nodes.parquet`: catálogo de nodos y fechas observadas.
- `metadata.json`: rangos, conteos y SHA-256; el pipeline lo escribe al final.

Los nombres del manifiesto son relativos a `data/`, sin rutas locales, equipos ni usuarios. Cada archivo del paquete debe estar enumerado en `archivos`, incluyendo `nodes.parquet`. La lista debe coincidir con las particiones de los rangos declarados; un extracto ilustrativo del JSON no es un manifiesto completo.

## Esquemas Parquet

| Archivo | Columna | Tipo |
| --- | --- | --- |
| hourly | `fecha` | DATE |
| hourly | `hora` | INTEGER, 1..24 |
| hourly | `nodo` | VARCHAR |
| hourly | `pml` | DOUBLE |
| daily | `fecha` | DATE |
| daily | `nodo` | VARCHAR |
| daily | `horas_validas` | INTEGER, 0..24 |
| daily | `suma_pml` | DOUBLE |
| daily | `suma_pml_cuadrado` | DOUBLE |
| daily | `pml_min` | DOUBLE |
| daily | `pml_max` | DOUBLE |
| daily | `horas_negativas` | INTEGER |
| nodes | `nodo` | VARCHAR |
| nodes | `primera_fecha` | DATE |
| nodes | `ultima_fecha` | DATE |

La correspondencia Arrow que verifica el lector es DATE=date32, INTEGER=int32, VARCHAR=string y DOUBLE=float64. Se comprueban las columnas exactas; no se aceptan alias de otra versión.

La hora es **hora final**: hora 1 representa 00:00–01:00. La gráfica conserva la coordenada inicial del intervalo (`fecha + hora - 1`) de la vista validada. No es una conversión a UTC.

Una fila horaria por `(nodo, fecha, hora)` y una diaria por `(nodo, fecha)`. No hay columna de promedio: se deriva de suma y horas válidas. Los precios horarios conservan los valores publicados por CENACE. No se redondean previamente las sumas ni las sumas de cuadrados.

Un nodo solo tiene filas desde que existe. Una fila faltante significa sin dato, nunca precio cero. Una fila diaria con cero horas tampoco aporta observaciones: el lector la excluye de agregados y extremos. El validador exige en ese caso cero horas negativas, sumas cero o nulas y extremos nulos, para no representar precios inexistentes. Para filas con horas válidas, todos los acumuladores y extremos deben ser finitos y no nulos.

`primera_fecha` y `ultima_fecha` son el primer/último día **con dato**, no altas/bajas oficiales. El catálogo debe tener claves únicas y coincidir con las fechas observadas del histórico diario.

## Esquema v2: componentes del PML (2026-10-30)

Aditivo sobre v1, con `version_esquema = "2"`. El lector acepta v1 y v2; con v1 la vista 3 muestra «pendiente».

| Archivo | Columna | Tipo | Significado |
| --- | --- | --- | --- |
| hourly | `energia`, `perdidas`, `congestion` | DOUBLE | Componentes publicados por CENACE (`pml_ene`, `pml_per`, `pml_cng`), con su signo |
| daily | `suma_energia`, `suma_perdidas`, `suma_congestion` | DOUBLE | Sumas sobre las mismas `horas_validas` que `suma_pml` |
| daily | `horas_congestion_positiva`, `horas_congestion_negativa` | INTEGER | Horas con congestión > 0 y < 0 |
| daily | `descuadre_max` | DOUBLE | Máximo de \|PML − (energía + pérdidas + congestión)\| en el día |
| daily | `horas_descuadre` | INTEGER | Horas con descuadre redondeado a 6 decimales > 0.02 MXN/MWh |

Toda hora con PML debe traer los tres componentes, finitos y no nulos: misma base de observaciones. Los validadores cuadran en todo el solapamiento las sumas, los conteos y el descuadre máximo diario contra el horario.

## Metadata

| Campo | Valor o significado |
| --- | --- |
| `version_esquema` | Cadena `"1"` o `"2"` (v2 con componentes) |
| `generado_utc` | Instante ISO 8601 con zona UTC de generación del paquete |
| `fuente` | `CENACE SW-PML, MDA, SIN` |
| `unidades` | `MXN/MWh` |
| `convencion_hora` | `1-24 hora final` |
| `horario_desde`, `horario_hasta` | Fechas ISO inclusivas de la ventana horaria |
| `diario_desde`, `diario_hasta` | Fechas ISO inclusivas del histórico diario |
| `nodos` | Número de nodos del catálogo |
| `archivos` | Mapa de ruta relativa → `filas` (entero) y `sha256` (64 dígitos hexadecimales) |

La interfaz obtiene **todos los límites de fechas de metadata**, sin fechas fijas en código ni inferencia desde el reloj. El reloj solo elige el valor inicial de los selectores (el día de la consulta en Ciudad de México, acotado a esos límites). Muestra `generado_utc` convertido con la zona IANA `America/Mexico_City`. Por ejemplo, el instante ilustrativo `2026-10-26T05:00:12Z` corresponde a `2026-10-25 23:00:12 CST`. Esa es la actualización del paquete; no se presenta como el instante de extracción original de CENACE.

## Reglas de consulta

- Rango completo dentro de `horario_desde..horario_hasta`: usar hourly; todas las estadísticas de la vista 1.
- Cualquier otro rango dentro del histórico diario: usar daily; solo gráfica diaria/mensual; mediana, P10 y P90 requieren datos horarios.
- `n = SUM(horas_validas)`; promedio `SUM(suma_pml)/n`; extremos `MIN(pml_min)` y `MAX(pml_max)`; negativas `SUM(horas_negativas)`.
- Desviación muestral: `SQRT((SUM(suma_pml_cuadrado)-SUM(suma_pml)^2/n)/(n-1))`, definida para n > 1.
- Cobertura: `n / ((fin-inicio+1)*24)`, presentada como porcentaje.
- Serie diaria: suma/horas; serie mensual: suma de acumuladores/suma de horas por mes. No se promedian promedios diarios.

La lista de nodos viene de `nodes.parquet`. Nunca se unen ambas fuentes para contar dos veces el solapamiento. Los cuantiles no se estiman desde el diario.

## Verificación de solo lectura

Al cargar una nueva versión, `inspeccionar_paquete` comprueba metadata v1/v2, inventario completo, SHA-256, conteos de filas/nodos, columnas, tipos y compresión. Una discrepancia detiene la vista. La caché incluye metadata y la lista/tamaño/fecha de modificación de los archivos; los hashes se comprueban cuando esa versión se carga.

`scripts/validar_datos.py` añade comprobación de filas: orden por nodo, claves, fechas, horas, valores finitos, acumuladores, primeras/últimas observaciones y cuadre de horario contra diario en todo el solapamiento. Los hashes verifican consistencia con el manifiesto, no autentican por sí solos la procedencia oficial.

Claude publica un paquete consistente, con metadata al final, en un único commit. Conserva exportación, revisión de seguridad, deploy key, commit/push y automatización. Work mantiene el visor. La prueba integral y la de paquete dañado se ejecutaron sobre la entrega real antes del primer despliegue ([informe](validation-delivery-2026-10-25.md)); se repiten cuando cambia el esquema.

## Catálogo de NodosP (referencia, v0.6.0)

El catálogo geográfico es **información de referencia**, separada del paquete de precios: vive en `referencia/`, no en `data/`, no aparece en `metadata.json` y no lo escribe pml-bot. Se publica por PR revisado.

| Archivo | Contenido |
| --- | --- |
| `referencia/nodos_catalogo.parquet` | Una fila por NodoP del SIN: `nodo`, `nombre`, `region_control`, `zona_carga`, `tension_kv`, `estado_inegi`, `estado` (entidad federativa INEGI donde CENACE ubica el nodo; filtro paralelo desde v0.6.0) |
| `referencia/nodos_catalogo.json` | Procedencia: fuente, página, versión del catálogo, SHA-256 del Excel y del Parquet, filas, nodos sin región, reglas de limpieza |

Se genera con `scripts/preparar_catalogo.py` a partir del Excel oficial de [CENACE](https://www.cenace.gob.mx/Paginas/SIM/NodosP.aspx), descargado a mano (la nube no puede entrar a cenace.gob.mx). El script requiere `openpyxl`, que la app no necesita. Reglas: solo SIN; espacios recortados; «No Aplica» → vacío; claves y nombres sin corregir.

- La versión del catálogo **no es la vigencia** de cada NodoP (lo aclara CENACE). La clasificación corresponde a esa versión y no se aplica hacia atrás.
- La app une la lista de nodos del paquete con el catálogo mediante un *left join* por clave: ningún nodo con precios desaparece. Sin fila o sin región = «sin clasificación verificada».
- El catálogo nunca entra en un cálculo: las vistas reciben solo la clave elegida.
- `catalogo.cargar()` valida columnas, claves únicas sin espacios, región y zona juntas, filas y SHA-256. Si falla, la app debe seguir funcionando solo con claves.

### Ciclo de actualización (v0.6.1)

Se automatiza la **detección y la validación**, no la aprobación.

1. **Revisión semanal** (`scripts/revisar_catalogo.py`, lunes 08:15 en el Mac mini, desde un clon de solo lectura y sin credenciales). Detecta en tres niveles: versión en el nombre del archivo más reciente de la página de CENACE, SHA-256 del Excel y huella del contenido limpio (`catalogo_diferencias.huella_contenido`).
2. **Validación y comparación** con el catálogo aprobado en `referencia/` y con `data/nodes.parquet`. Bloquean la propuesta: formato o contrato inválido, versión de la hoja distinta a la del archivo, un nodo con precios que sale del catálogo, un nodo clasificado que pasa a «No Aplica», un internacional que recibe región o estado, y más de 2 % de nodos con región, zona o estado distinto. Son advertencias: altas, bajas o reclasificaciones que «Control de Cambios» no menciona, y cambios de nombre o tensión.
3. **Propuesta**: si nada bloquea, escribe `~/catalogo-nodosp/pendiente/` (Parquet, manifiesto e `informe.md`) y `PENDIENTE_DE_REVISION.txt`. Nada sale del Mac mini.
4. **Aprobación humana**: Lalo revisa el informe; los archivos se suben a una rama `catalogo/vAAAA-MM-DD` y se publican por PR, que se fusiona solo con su aprobación expresa.

`--simular RUTA.xlsx` corre todo sin internet con un Excel local; también es el respaldo manual si la página de CENACE cambia. Resultados: `sin_cambios`, `archivo_distinto_mismo_contenido`, `propuesta`, `bloqueado`, `error`.

## Exportación CSV (v0.6.2)

El CSV que descarga la aplicación es un derivado de este contrato, no forma parte del paquete `data/`: se arma en el navegador del usuario a partir de los resultados ya calculados (`exportar.py`) y nunca se escribe en el repositorio. Columnas y reglas: [metodología](methodology.md#exportación-csv-v062).

## Precio de zona de carga · contrato PND v1 (v0.7.0, en revisión)

Carril separado del PML (decisiones A–H, 2026-11-13). Vive en la carpeta pública `pnd/` en la raíz del repo, **nunca en `data/`**: `inspeccionar_paquete` rechaza cualquier Parquet de `data/` que no esté en el manifiesto PML. Lo genera `power-market-lab/scripts/exportar_pnd.py`, y `validar_pnd.py` lo revisa antes de publicarlo. Si `pnd/` falta o no cumple este contrato, la app no ofrece la modalidad PND y PML queda exactamente igual.

| Archivo | Contenido |
|---|---|
| `pnd/hourly/AAAA-MM-DD.parquet` | `sistema`, `mercado`, `zona_carga` (VARCHAR), `fecha` (DATE), `hora` (INTEGER 1–24, hora final), `pnd`, `energia`, `perdidas`, `congestion` (DOUBLE, MXN/MWh). Un archivo por día con todas las zonas y comprimido con zstd. |
| `pnd/zonas.parquet` | `zona_carga`, `primera_fecha`, `ultima_fecha` (observadas en el paquete). |
| `pnd/metadata.json` | `version_esquema` "1", `generado_utc`, `fuente`, `desde`, `hasta`, `zonas`, `dias_corregidos`, `dias_sin_dato`, `archivos` {ruta: {filas, sha256}}. |

Reglas:
- **Filas.** Cada día con archivo trae exactamente las zonas de la referencia (`config/zonas_pnd_sin.txt`, Catálogo de NodosP v2026-10-23, 101 zonas) y 24 horas por zona. Los cuatro precios son finitos y |pnd − (energía + pérdidas + congestión)| ≤ 0.02.
- **Días sin dato** (decisión de producto, 2026-11-20). Contrato único con power-market-lab (`docs/pnd-contrato.md`, 4442f62).
  - `metadata.dias_sin_dato` es obligatorio. Cada entrada es la copia exacta de `config/pnd_dias_sin_dato.json`: `{fecha, estado, decision, consultas: [{consultado_utc, url, http, status, respuesta, sha256_respuesta}], notas}`.
  - Cada consulta debe cumplir todo esto:
    - `http` 200 y `status` `ZERO_RESULTS`. Un 500, un ERROR, un timeout o un 204/404 no cuentan.
    - `consultado_utc` en ISO, terminado en Z.
    - URL de SW-PEND con `/AAAA/MM/DD/` del mismo día.
    - `respuesta` no vacía.
  - No es una ausencia permanente: significa «sin dato disponible en la consulta verificada», y el pipeline lo reintenta.
  - Invalidan el paquete:
    - un hueco no declarado;
    - una declaración sin esa evidencia;
    - un día declarado que sí tiene archivo, uno repetido o uno en un extremo del rango.
  - Si cualquier dato de metadata viene malformado (tipos o campos), la app deshabilita solo PND; PML sigue igual.
- **Días corregidos.** Son los días que CENACE cambió después de la primera descarga. El paquete trae la versión nueva y el laboratorio conserva el crudo anterior.
- **URL.** `?modalidad=pnd&zona=<ZONA>&desde=&hasta=&resolucion=`. Un enlace sin `modalidad` es PML, como siempre.
- **CSV.** El archivo es `pnd_historico_<zona>_<desde>[_<hasta>]_<resolución>.csv` con las columnas de tiempo, `zona_carga`, `pnd`, `energia`, `perdidas` y `congestion`. Un periodo sin dato no tiene fila.

## Demanda · contrato demanda v1 (v0.10.0, Issue #32)

- **Dónde:** rama `datos-demanda` de este repositorio, carpeta `demanda/`. Es una rama solo de datos: no tiene la app y Streamlit Cloud no la despliega. La publica `pml-bot` desde el Mac mini cada hora.
- **Archivos:** `demanda/AAAA-MM-DD.csv` (un día, 10 gerencias × 24 horas) y `demanda/metadata.json` (`contrato`, `dias`, `ultima_lectura`, `generado_utc`, gerencias, estados, fuente y aviso). La app lee el último día de `dias`.
- **Columnas:** `fecha`, `gerencia`, `hora` (1–24), `demanda_mw`, `pronostico_mw`, `generacion_mw`, `enlace_mw`, `estado_demanda` (`ok` · `pendiente` · `sin_dato` · `no_acreditada`), `consultado_utc`. Celda vacía = sin dato, nunca 0. `consultado_utc` es la última lectura válida de esa gerencia y puede variar entre gerencias; al empezar el día pueden faltar gerencias completas.
- **Validación en la app (`demanda.py`):** contrato «demanda v1», columnas exactas, un solo día, gerencias y estados del contrato, horas 1–24 sin repetir, y `demanda_mw` presente si y solo si `estado_demanda = ok` (nunca ≤ 0). Si algo falla, no se muestra ninguna cifra.
- **Contrato completo y colector:** `edarji/power-market-lab`, `docs/demanda-contrato.md` y `scripts/descargar_demanda.py`.

