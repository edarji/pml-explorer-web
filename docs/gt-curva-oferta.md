# GT v0.2 · Curva de oferta real AMM (Marimekko) — contrato borrador `gt-oferta-1`

Estado: **borrador, no conectado.** Ninguna fuente del AMM alimenta esta vista en el repositorio ni en producción.
El paquete público `gt-1` no cambia. Coordinación en edarji/edarji.net#8.

## Fuente auditada (solo metodología y conteos)

Se revisaron, de forma privada, el programa de despacho diario original (WEB) y una nueva versión (V1) de una misma
fecha de operación de diciembre de 2026. En el repositorio no hay filas, valores por unidad ni capturas.

**Hoja `LDM`.** Contiene 8 listas con los mismos 163 identificadores de bloque, cada una sin duplicados:

| Lista | Columnas | Orden |
|---|---|---|
| «Costos variables de centrales» (1) | Nemo, Planta, Potencia Disponible, Costo US$/MWh | ascendente por costo |
| «Precio de mercado de central…» por banda de demanda (7) | las mismas + `FPNE` | ascendente por precio |

- Bandas (hora GT de inicio) en la muestra: 00–05 mínima, 06–09 media, 10–12 máxima, 13–17 media, 18–20 máxima,
  21–22 media, 23 mínima. **No se fijan en código:** `gt_curva.bandas_de` las lee de la etiqueta de cada archivo
  («…_HH:00_HH:59») por fecha × versión y rechaza (`EstructuraNoReconocida`) etiquetas ilegibles, huecos o traslapes.
- En las 7 listas por banda, `precio = CVG ÷ FPNE` se cumple en 163/163 bloques de cada banda (FPNE = factor de
  pérdidas nodales; el precio queda referido al nodo). En la muestra, precio y CVG coinciden solo en los 26 bloques de costo 0.
- La potencia disponible por banda difiere de la diaria en parte de los bloques: **la disponibilidad es por banda, no
  diaria.** La curva de una hora usa la lista de su banda.
- En la lista base, 44 bloques tienen 0 MW (no dibujan banda) y 26 tienen costo 0; no hay costos negativos ni
  faltantes en la muestra.
- Al final de la hoja hay dos tablas que esta versión **no modela**: interconexiones (4 nodos, valor por banda) y
  centrales con tramos de carga parcial (4 centrales, costo por rango de MW).

**Mapeo con la hoja `PROGRAMA`** (fila de códigos de unidad, 165 columnas):

- 147 de 163 identificadores LDM tienen columna en `PROGRAMA`; en 145 de ellos la potencia disponible diaria de
  `LDM` coincide con `POT. DISP.` del programa.
- 16 identificadores LDM sin columna: 13 ofertas de agentes con código propio (no unidades físicas), 1 de
  interconexión y 2 agregados de central cuyas unidades aparecen separadas en `PROGRAMA`.
- 18 columnas de `PROGRAMA` sin identificador LDM: 8 unidades de esos agregados y 10 columnas que no son generación
  (totales, intercambios, demanda, reservas).

**Versiones.** En la muestra, WEB y V1 tienen `LDM` y `POT. DISP.` idénticos (1,304/1,304 pares bloque–banda) y
despacho distinto. Es una sola observación: no se asume que la oferta nunca cambie entre versiones; por eso la vista
selecciona versión explícitamente (orden por hora de emisión, igual que la conciliación del POE).

## Contrato `gt-oferta-1` (privado)

Archivo local `gt/oferta/curva_oferta.parquet`, excluido por `.gitignore` (`gt/**`). Una fila por fecha × versión ×
banda × bloque. `gt_curva.leer_privado` rechaza un archivo sin todas las columnas:

| columna | tipo | nota |
|---|---|---|
| fecha_operacion | date | día de operación |
| version_id | str | WEB, V#, R#_HHMM (del nombre del archivo) |
| emitido_ts | timestamp UTC | misma regla de emisión que el POE |
| banda | str | etiqueta literal de la lista LDM (de ella se leen las horas) |
| id | str | Nemo; vacío = «id_ausente», nunca un bloque |
| nombre | str | Planta generadora |
| tecnologia | str | grupo de PROGRAMA (fila de tecnologías); «Desconocida» si el bloque no tiene columna |
| mw_disponible | float | potencia disponible de la banda |
| cvg_usd_mwh | float | costo variable de la lista base |
| fpne | float | factor de la lista de banda |
| precio_nodo_usd_mwh | float | precio de la lista de banda |
| tipo_bloque | str | `generacion_nacional`, `oferta_comercial`, `interconexion`, `indeterminado` (ver abajo) |
| fuente_clasificacion | str | evidencia de la clasificación (columna de PROGRAMA, tabla de interconexiones…) |
| agregado_de | str | id LDM del agregado al que pertenece una unidad; vacío si no aplica |
| carga_parcial | bool | la central tiene tramos de carga parcial que esta versión no modela |

## Clasificación de bloques (P0, revisión del 2026-12-04)

`gt_curva.clasificar` asigna el tipo con evidencia de la propia fuente; nada se infiere por omisión:

| tipo | evidencia |
|---|---|
| generacion_nacional | el id tiene columna de unidad en `PROGRAMA`, o es un agregado de central cuyas unidades están todas en `PROGRAMA` y ninguna aparece también como bloque LDM |
| interconexion | el id está en la tabla de interconexiones de la hoja |
| oferta_comercial | el id está identificado en la fuente como oferta de un agente sin unidad en `PROGRAMA` |
| indeterminado | sin evidencia, evidencia contradictoria, o agregado cuyas unidades también son bloques LDM |

Ser agente **no** equivale a importación. Un tipo desconocido en el archivo se trata como `indeterminado`.

**Alcance** (`construir_curva(..., alcance=)`): la vista predeterminada «Parque nacional» dibuja solo
`generacion_nacional`. «Lista LDM completa» dibuja los cuatro tipos y se rotula como **no** MW físicos. Lo que queda
fuera se lista aparte con motivo `fuera_de_alcance`, su tipo y sus MW. La oferta comercial se incorporará al parque
nacional solo si se documenta un vínculo inequívoco con generación nacional sin duplicar capacidad.

**Doble conteo:** si un agregado es elegible (dibujado, o con MW pero sin costo), sus unidades (`agregado_de`) se
excluyen con motivo `incluida_en_agregado`. Si el agregado no es elegible (por ejemplo 0 MW), cuentan sus unidades.
Nunca se suman ambos, en ninguno de los dos alcances.

**Carga parcial:** en esta primera entrega privada las 4 centrales con tramos se dibujan con su CVG base y su MW
total una sola vez (no por tramo) y el resumen las declara. Modelar tramos ΔMW requiere acreditar antes que los
rangos son costos marginales incrementales.

## Versión anónima (decisión de Eduardo, 2026-12-05)

La versión que se publique **no lleva Nemo ni nombres** de planta o de agente. power-market-lab (`gt_oferta.py`) escribe aparte `data/gt/oferta/publico/curva_oferta.parquet`, con el mismo contrato `gt-oferta-1`:

- `id` es una etiqueta estable por tecnología: `HID-01`, `TER-07`, `SOL-03`… Las tres térmicas (vapor, gas y motores) usan `TER`; además hay `GEO`, `EOL`, `INT` (interconexión), `COM` (oferta comercial), `MIX` y `OTR`.
- `nombre` va vacío.
- La tabla de equivalencias queda solo en privado (`data/gt/oferta/etiquetas.csv`). Una etiqueta asignada no cambia, y la numeración no sigue el orden alfabético del Nemo.
- La app omite la columna y el tooltip de nombre cuando no hay nombres. Cada tecnología tiene un color fijo (Tableau 10).

## Activación (encendida 2026-12-05, decisión de Eduardo: versión anónima)

- `gt_curva.disponible()` muestra la vista cuando existe `gt/oferta/curva_oferta.parquet`. `GT_CURVA_OFERTA=0` la apaga.
- El archivo lo publica a diario `gt_publicar.sh` (power-market-lab). Solo se copia la versión anónima, y el publicador
  la valida con el lector público antes de hacer commit.
- `leer_privado()` rechaza cualquier archivo con Nemo o nombres, salvo en modo local con `GT_CURVA_OFERTA=1`.

## Pendiente

1. Respuesta de la AMM sobre redistribución (la página con la tabla LDM es pública; el correo sigue pendiente de envío).
2. El archivo WEB del 2026-12-04 trae la hoja LDM con fecha 2026-12-05: el parser lo rechaza. Revisar el manifiesto.
3. Tramos de carga parcial: auditar si son costos incrementales antes de modelarlos.
4. Formato .xls histórico (antes de 2019-06), si se requiere historia.
