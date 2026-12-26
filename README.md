# PML Explorer

Módulo de **Electricity Markets Monitor** para consultar el Precio Marginal Local (PML) por nodo: histórico, spread entre nodos y componentes, Mercado del Día en Adelanto (MDA), Sistema Interconectado Nacional (SIN) de México. Fuente: CENACE. Unidades: MXN/MWh.

**Estado al 24 de diciembre de 2026:** la versión en `main` es **v0.11.3 beta**. Publicación verificada: la app pública https://pml-explorer.streamlit.app/ mostraba v0.11.3 beta el 24 de diciembre de 2026 a las 15:22 (Ciudad de México), con PML y PND del 2023-01-01 al 2026-12-24 (comprobación en navegador, Issue #19, comentario 8046741357). La app es un tablero del mercado (PML por nodo y PND por zona, por separado) con el detalle del nodo o zona elegido arriba, en la misma página; «Elige el solista» a la izquierda con pestañas Nodos (PML) y Zonas (PND); ticker PND en la barra fija (v0.8.5); eje de fechas por resolución (v0.8.6); y drill-down del histograma PND: tocar una barra lista sus zonas de carga (v0.8.7). v0.8.8: pulido visual (línea sin un punto por periodo y sin unir faltantes, contenido hasta 1640 px). v0.8.9: **Comparar YoY** (mismo periodo un año antes en PML histórico y PND). v0.8.10: tras YTD, 1D, 7D y Mes vuelven a la resolución horaria. v0.9.0: **Charlie Parker's Bebop** (vista estacional PML: año Y sobre la banda Mín–Máx de sus 5 años anteriores; Issue #42). v0.9.1: pastillas **Horaria · Diaria · Mensual** sobre 1D · 7D · Mes · YTD (1D solo horaria, 7D horaria o diaria, Mes y YTD las tres). v0.9.2: **Charlie Parker's Bebop PND** (la vista estacional también por zona de carga, en azul PND; Issue #46). v0.10.0: **Operación · Demanda** (panel derecho con la demanda real y el pronóstico del día por región y SEN, leídos de la rama `datos-demanda` que publica el Mac mini cada hora; Issue #32). v0.11.0: **Dark Trading** (vuelve el negro de v0.6.3 sobre la app vigente, en continuidad con la portada y /mercados/ de edarji.net; solo presentación; Issue #49). v0.11.1: franja superior con la toma «central y orquesta». v0.11.2: la toma baja hasta la línea del ticker (solo presentación; Issue #19). v0.11.3: la vista estacional se llama **Charlie Parker's Bebop** (antes Chaly's Bebop; solo el nombre visible, la URL `vista=estacional` y los CSV no cambian). v0.12.0 (en revisión): look **Muro abierto** en PML Explorer y Guatemala (muro claro y texto petróleo en lugar del negro, letras IBM Plex Sans y Barlow Condensed servidas desde `static/f/`; solo presentación). Sin cambios de precios, paquetes ni CSV. Tres vistas PML (histórico, spread entre nodos y componentes), histórico PND por zona, enlaces compartibles, descarga CSV y búsqueda de nodos por Región de Control, Estado, Zona de carga, clave o nombre oficial (Catálogo de NodosP de CENACE), enlazada desde [edarji.net/mercados](https://edarji.net/mercados/). Datos PML con **esquema v2**, actualizados cada noche por `pml-bot` (23:00, Ciudad de México); la fecha de cada paquete aparece en la aplicación. Ver [metodología](docs/methodology.md) y [validación](docs/validation.md).

**Guatemala Price Explorer** (edarji/edarji.net#8): app separada `gt_app.py` sobre el paquete `gt/` (POE del AMM). Ver [contrato gt-1](docs/gt-data-contract.md). No modifica la app de México. v0.2: curva de oferta (Merit Order). **v0.3 beta (Issue #60):** vista **Charlie Parker's Bebop · POE (USD/MWh)** junto al histórico: año Y sobre la banda Mín–Máx de los POE promedio diarios de Y−5 a Y−1, con Y−1 y Y−2; enlace `?vista=estacional&anio=AAAA` y CSV `gt_poe_bebop_<año>.csv`. Reutiliza el horario publicado (sin descarga nueva) y la lógica de `estacional.py`.

## Estructura aprobada

```text
app.py                     # explorer.py adaptado, misma vista 1
enlaces.py                 # enlaces compartibles: lee y escribe vista y filtros en la URL
escena.py                  # v0.8.0: escena inicial ENSEMBLE/SOLO y URL del tablero
ensemble.py                # v0.8.0: ranking del día por nodo (PML) y por zona (PND), misma fórmula que SOLO; v0.8.7: intervalos del histograma PND (réplica del bin de Vega-Lite)
yoy.py                     # v0.8.9: comparar con el mismo periodo un año antes (fechas, resta y curva movida un año)
estacional.py              # v0.9.0: Charlie Parker's Bebop, banda Mín–Máx por fecha de calendario y Y, Y−1, Y−2
vista1.py                  # consultas validadas + lectura del resumen diario
requirements.txt
.streamlit/config.toml
.gitignore
README.md
docs/methodology.md

data/                      # solo lo escribe el pipeline de Claude / pml-bot
  hourly/AAAA-MM-DD.parquet # ventana móvil de hasta 365 días
  daily/AAAA-MM.parquet     # histórico diario desde enero de 2023
  nodes.parquet
  metadata.json
```

`docs/data-contract.md`, `docs/deployment.md` y `docs/validation.md` registran la interfaz de integración, el procedimiento de despliegue y las pruebas/pendientes. `scripts/validar_datos.py` es un verificador de solo lectura; `tests/` comprueba las fórmulas sin generar precios ficticios.

**Work no crea, edita, elimina ni versiona cambios de `data/`.** No incluye muestras ni exporta datos operativos. Las carpetas y archivos de datos de la estructura los creará exclusivamente el pipeline. Los dos archivos heredados `data/README.md` y `data/public/.gitkeep` se conservaron intactos para respetar esa separación; su contrato anterior queda reemplazado por [docs/data-contract.md](docs/data-contract.md). El visor ya no lee `data/public/`.

## Ejecución

Usar un entorno independiente con Python 3.14, versión de referencia del visor original:

```bash
python3.14 -m venv .venv
.venv/bin/python -m pip install -r requirements.txt
.venv/bin/python -m streamlit run app.py --server.address 127.0.0.1
```

Las cuatro versiones fijadas corresponden al entorno validado. No se requiere base DuckDB persistente, conexión al equipo de origen ni secretos. Las rutas se resuelven respecto al código. La nube ejecutará su propia copia; el Mac mini no recibe conexiones entrantes.

## Integrar la entrega de Claude

1. Recibir la carpeta temporal del pipeline conforme al [contrato v1](docs/data-contract.md). El lector verifica esquemas, conteos y SHA-256; toma los rangos de metadata y muestra su actualización en hora de Ciudad de México.
2. Validar la carpeta temporal **sin copiarla al repositorio**:

   ```bash
   .venv/bin/python scripts/validar_datos.py --data-dir /ruta/al/paquete-publico
   ```

3. Comparar contra los resultados de Claude en tres nodos, incluido uno de alta posterior; probar la vista y medir recursos. El validador no equivale a comprobar toda la procedencia ni a la revisión de seguridad del pipeline.
4. Claude realiza la revisión de seguridad y el primer push de datos con la aprobación acordada. A partir de ahí, `data/` solo se actualiza mediante `pml-bot`.
5. Solicitar aprobación de Lalo para el primer despliegue público. Los campos de Community Cloud están en [despliegue](docs/deployment.md).

## Reglas de interpretación

El promedio siempre es simple por hora válida, sin ponderación de demanda. El diario permite reconstruir promedio, extremos, conteo de horas negativas y desviación muestral; **mediana/P10/P90 solo se muestran si todo el rango cae dentro de `horario_desde..horario_hasta`**. Fuera de esa ventana se ofrecen gráfica diaria/mensual y estadísticas reconstruibles, sin imputar precios ni estimar cuantiles. Consultar [metodología y limitaciones](docs/methodology.md).

Los cambios económicos se validan primero en `power-market-lab`; después se trasladan aquí con sus pruebas. Este repositorio no modifica el laboratorio privado ni contiene su configuración operativa.

La aplicación se enlaza desde [edarji.net/mercados](https://edarji.net/mercados/) y ofrece el regreso «← Mercados · edarji.net».
