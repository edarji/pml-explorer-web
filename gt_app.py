"""Guatemala Price Explorer v0.1 · POE del Mercado Mayorista de Guatemala (AMM).

App separada de PML Explorer (entrypoint propio, segunda app de Streamlit Community Cloud). Misma estructura visual
que app.py v0.9.x, sin modificarla: barra fija con marca, granularidad, rangos y «Fechas» en popover; ticker en su
franja; tarjeta grafito con gráfica y ficha. Reutiliza el tema (.streamlit/config.toml), las constantes de estilo de
app.py (leídas sin ejecutarla), `rangos.py` y la protección de fórmulas de `exportar.py`.
No lee `data/` ni `pnd/`: México queda intacto.

    .venv/bin/python -m streamlit run gt_app.py --server.address 127.0.0.1
"""
import ast
import base64
from functools import lru_cache
from datetime import datetime
from pathlib import Path

import altair as alt
import pandas as pd
import streamlit as st

import gt_curva as gcv
import gt_datos as gd
import gt_ticker as gtk
import rangos

VERSION_APP = "v0.2 beta"
RAIZ = Path(__file__).resolve().parent
ASSETS = RAIZ / "assets"
SITIO_MERCADOS = "https://edarji.net/mercados/"
AMBAR = "#FFB000"
DIAS_CON_MARCA_DIARIA = 62
RANGOS = {"Último día": "1D", "Últimos 7 días": "7D", "Mes en curso": "Mes", "Año en curso": "YTD"}
GRANULARIDAD = {"horaria": "Horaria", "diaria": "Diaria", "mensual": "Mensual"}
TITULO = {"horaria": "POE horario", "diaria": "POE promedio diario", "mensual": "POE promedio mensual"}


# ------------------------------------------------------------------ piezas compartidas con app.py

@lru_cache(maxsize=32)
def constante_de_app(nombre):
    """Una constante de texto de app.py (estilos compartidos) sin importar ni ejecutar la app de México."""
    arbol = ast.parse((RAIZ / "app.py").read_text(encoding="utf-8"))
    for nodo in arbol.body:
        if not isinstance(nodo, ast.Assign):
            continue
        destino = nodo.targets[0]
        if getattr(destino, "id", None) == nombre:
            return ast.literal_eval(nodo.value)
        if isinstance(destino, ast.Tuple) and isinstance(nodo.value, ast.Tuple):   # A, B = "x", "y"
            for d, v in zip(destino.elts, nodo.value.elts):
                if getattr(d, "id", None) == nombre:
                    return ast.literal_eval(v)
    return ""


# Colores de las gráficas: los vigentes de app.py (v0.11.x Dark Trading), leídos de la app MX para no divergir.
EJE = constante_de_app("EJE") or "#3A3A3C"
REJILLA = constante_de_app("REJILLA") or "#26262A"
TEXTO_2 = constante_de_app("TEXTO_GRAFITO_2") or "#A1A1A6"


def franja():
    """Misma franja decorativa de cabecera que app.franja (v0.11.1); la imagen se sirve desde static/."""
    st.html('<div class="franja" aria-hidden="true"><img alt="" decoding="async" '
            'src="app/static/central-orquesta-1600.webp" '
            'srcset="app/static/central-orquesta-800.webp 800w, app/static/central-orquesta-1600.webp 1600w" '
            'sizes="(max-width: 640px) 100vw, min(100vw, 1640px)" width="1600" height="533"></div>')


def logo():
    """Mismo logo animado que PML Explorer (marca común del Electricity Markets Monitor)."""
    svg = base64.b64encode((ASSETS / "logo_animado.svg").read_bytes()).decode()
    st.markdown(
        f'<img class="logo-pml" alt="Electricity Markets Monitor: logo del saxofón" src="data:image/svg+xml;base64,{svg}">'
        "<style>.logo-pml {width: 84px; max-width: 22vw; display: block; transition: transform .3s, filter .3s;}"
        ".logo-pml:hover {transform: scale(1.12) rotate(-3deg); filter: drop-shadow(0 0 10px #FFB000);}"
        "@media (prefers-reduced-motion: reduce) {.logo-pml, .logo-pml:hover {transition: none; transform: none;}}</style>",
        unsafe_allow_html=True)


def usd(x):
    return "—" if x is None or pd.isna(x) else f"{x:,.2f}"


def fila(etiqueta, valor):
    return f'<div class="fila"><span>{etiqueta}</span><span>{valor}</span></div>'


def barra_rango(etiqueta, minimo, maximo, marca):
    pos = 50 if maximo == minimo else max(0, min(100, (marca - minimo) / (maximo - minimo) * 100))
    return (f'<div class="rango"><div class="et">{etiqueta}</div><div class="barra"><span style="left:{pos:.1f}%">'
            f'</span></div><div class="ext"><span>{usd(minimo)}</span><span>{usd(maximo)}</span></div></div>')


def tramos(periodos, resolucion):
    """(tramo, aislado): misma regla que app.py v0.8.8 · la línea no cruza periodos sin dato."""
    f = pd.to_datetime(pd.Series(periodos)).reset_index(drop=True)
    if f.empty:
        return pd.Series(dtype=int), pd.Series(dtype=bool)
    if resolucion == "mensual":
        i = f.dt.year * 12 + f.dt.month
    elif resolucion == "diaria":
        i = (f - pd.Timestamp("2000-01-01")).dt.days
    else:
        i = (f - pd.Timestamp("2000-01-01")) // pd.Timedelta(hours=1)
    tramo = (i.diff().fillna(1) != 1).cumsum().astype(int)
    return tramo, tramo.map(tramo.value_counts()) == 1


def configurar(grafica):
    """Mismo estilo que app.configurar: fechas en español (LOCALE_ES de app.py) y texto legible sobre tarjeta clara."""
    return (grafica.configure_view(stroke=None).configure(locale=constante_de_app("LOCALE_ES"), background="transparent")
            .configure_axis(labelColor=TEXTO_2, titleColor=TEXTO_2))


def eje_tiempo(periodos, resolucion):
    """Igual que app.eje_tiempo (v0.8.6): marcas en días enteros (diaria) o meses enteros (mensual)."""
    estilo = dict(grid=False, domain=False, tickColor=EJE)
    fechas = pd.to_datetime(pd.Series(periodos)).dropna()
    if fechas.empty or resolucion == "horaria":
        return alt.Axis(**estilo)
    if resolucion == "diaria":
        dias = (fechas.max() - fechas.min()).days + 1
        if dias > DIAS_CON_MARCA_DIARIA:
            return alt.Axis(**estilo)
        paso = 1 if dias <= 10 else 2 if dias <= 20 else 7
        return alt.Axis(**estilo, tickCount={"interval": "day", "step": paso}, format="%d %b")
    meses = (fechas.max().year - fechas.min().year) * 12 + fechas.max().month - fechas.min().month + 1
    paso = next(p for p in (1, 2, 3, 6, 12, 24) if meses / p <= 12)
    return alt.Axis(**estilo, tickCount={"interval": "month", "step": paso}, format="%b %Y")


def grafica_poe(s, resolucion):
    tramo, aislado = tramos(s["periodo"], resolucion)
    d = s.assign(tramo=tramo.values, aislado=aislado.values)
    fmt = {"horaria": "%d %b %Y %H:%M", "diaria": "%d %b %Y", "mensual": "%b %Y"}[resolucion]
    x = alt.X("periodo:T", title=None, axis=eje_tiempo(s["periodo"], resolucion))
    y = alt.Y("poe:Q", title=None, axis=alt.Axis(orient="right", gridColor=REJILLA, domain=False, format=",.0f"))
    tip = [alt.Tooltip("periodo:T", title="Periodo", format=fmt),
           alt.Tooltip("poe:Q", title="POE (USD/MWh)", format=",.2f")]
    if resolucion == "horaria":
        tip.append(alt.Tooltip("generador_marginal:N", title="Generador marginal"))
    else:
        tip += [alt.Tooltip("minimo:Q", title="Mínimo horario", format=",.2f"),
                alt.Tooltip("maximo:Q", title="Máximo horario", format=",.2f"),
                alt.Tooltip("horas:Q", title="Horas con dato")]
    capas = []
    if resolucion != "horaria":   # banda mínimo–máximo horario de cada periodo, detrás de la línea
        capas.append(alt.Chart(d).mark_area(color=AMBAR, opacity=.14).encode(x=x, y="minimo:Q", y2="maximo:Q",
                                                                              detail="tramo:N"))
    capas.append(alt.Chart(d).mark_line(color=AMBAR, strokeWidth=2).encode(x=x, y=y, detail="tramo:N", tooltip=tip))
    capas.append(alt.Chart(d[d["aislado"]]).mark_point(color=AMBAR, filled=True, size=40).encode(x=x, y=y, tooltip=tip))
    capas.append(alt.Chart(d).mark_point(opacity=0, size=200).encode(x=x, y=y, tooltip=tip))
    return configurar(alt.layer(*capas).properties(height=320))


def grafica_perfil(p):
    x = alt.X("hora:O", title="Hora de inicio (GT)", axis=alt.Axis(labelAngle=0))
    y = alt.Y("promedio:Q", title=None, axis=alt.Axis(orient="right", gridColor=REJILLA, domain=False, format=",.0f"))
    tip = [alt.Tooltip("hora:O", title="Hora"), alt.Tooltip("promedio:Q", title="POE promedio", format=",.2f"),
           alt.Tooltip("dias:Q", title="Días con dato")]
    barras = alt.Chart(p).mark_bar(color=AMBAR, cornerRadiusTopLeft=2, cornerRadiusTopRight=2).encode(x=x, y=y, tooltip=tip)
    return configurar(barras.properties(height=220))


@st.cache_data(max_entries=1, show_spinner=False)
def leer_oferta(clave):
    """Fuente privada gt-oferta-1. `clave` = huella (mtime/tamaño) del archivo: reescribirlo invalida la caché."""
    return gcv.leer_privado()


def curva_de(ofertas, fecha, hora, version, col_precio, alcance):
    sel = gcv.seleccionar(ofertas, fecha, hora, version)
    return sel, gcv.construir_curva(sel, mw="mw_disponible", precio=col_precio, alcance=alcance)


def texto_cobertura(r):
    """MW elegibles, dibujados, sin costo, cobertura y lo que queda fuera, con motivo. Sin valores por unidad."""
    cob = "—" if r["cobertura"] is None else f"{r['cobertura']:.1%}"
    fuera = "; ".join(f"{t.replace('_', ' ')}: {v['bloques']} bloques, {v['mw']:,.1f} MW"
                      for t, v in r["fuera_de_alcance"].items()) or "ninguno"
    otros = ", ".join(f"{v['bloques']} {m.replace('_', ' ')}" for m, v in r["motivos"].items()
                      if m not in ("fuera_de_alcance", "sin_costo")) or "ninguno"
    parcial = r["carga_parcial"]
    return (f"MW elegibles {r['mw_elegibles']:,.1f} · dibujados {r['mw_dibujados']:,.1f} "
            f"({r['mw_costo_cero']:,.1f} a costo 0) · **sin costo {r['mw_sin_costo']:,.1f} MW** "
            f"({r['sin_costo']} bloques) · cobertura {cob} · fuera de alcance: {fuera} · otros descartes: {otros} · "
            f"{parcial['bloques']} bloques ({parcial['mw']:,.1f} MW) con tramos de carga parcial no modelados "
            "(se dibujan a CVG base). Nada se imputa.")


def banda_de(sel):
    """Etiqueta de banda de una selección (cada versión trae la suya; no se rotula una con la de otra)."""
    return sel["banda"].iloc[0] if len(sel) else "—"


def tarjeta_merito():
    """Merit Order (Marimekko) sincronizada con fecha / hora GT / versión. Solo con la fuente privada local.

    Sin caché: tiene widgets. Lo único cacheado es la lectura del archivo (leer_oferta, por huella).
    """
    with st.container(key="tarjeta_merito"):
        st.markdown("**Merit Order** · curva de oferta disponible por bloque · beta")
        try:
            ofertas = leer_oferta(gcv.huella())
        except (gcv.EstructuraNoReconocida, OSError) as e:
            st.error(f"La fuente privada de la curva no se pudo leer ({e}). No se muestra la curva.")
            return
        fechas = sorted(ofertas["fecha_operacion"].unique())
        c1, c2, c3, c4, c5 = st.columns(5)
        fecha = c1.selectbox("Fecha de operación", fechas, index=len(fechas) - 1, key="mo_fecha")
        hora = c2.selectbox("Hora GT (inicio)", list(range(24)), index=19, key="mo_hora",
                            format_func=lambda h: f"{h:02d}:00")
        vers = gcv.versiones(ofertas, fecha)
        version = c3.selectbox("Versión (por emisión)", vers, index=len(vers) - 1, key="mo_version")
        col_precio = c4.selectbox("Altura", list(gcv.PRECIOS), format_func=gcv.PRECIOS.get, key="mo_precio")
        alcance = c5.selectbox("Alcance", list(gcv.ALCANCES), format_func=gcv.ETIQUETA_ALCANCE.get, key="mo_alcance")
        comparar = len(vers) > 1 and st.toggle("Comparar con otra versión", key="mo_comparar")
        try:
            sel, curva = curva_de(ofertas, fecha, hora, version, col_precio, alcance)
            if comparar:
                otras = [v for v in vers if v != version]
                base = st.selectbox("Versión base", otras, index=0, key="mo_base")
                sel_b, curva_b = curva_de(ofertas, fecha, hora, base, col_precio, alcance)
        except gcv.EstructuraNoReconocida as e:
            st.error(f"Estructura de bandas no reconocida en esta versión ({e}). No se dibuja la curva.")
            return
        banda = banda_de(sel)
        rotulo = gcv.ETIQUETA_ALCANCE[alcance]
        fuente = "AMM · programa de despacho diario, hoja LDM"
        anonima = gcv.es_anonima(ofertas)
        if not comparar:
            contexto = {"banda": banda, "version": version, "emitido": sel["emitido_ts"].max() if len(sel) else None,
                        "fuente": fuente}
            lista_col, graf_col = st.columns([1, 2.4], gap="large")
            with graf_col:
                st.altair_chart(configurar(gcv.grafica(curva, titulo_precio=gcv.PRECIOS[col_precio],
                                                       contexto=contexto)), width="stretch")
            with lista_col:
                st.dataframe(gcv.lista(curva), hide_index=True, width="stretch", height=360,
                             column_config={"mw": st.column_config.NumberColumn("MW", format="%.1f"),
                                            "precio": st.column_config.NumberColumn("USD/MWh", format="%.2f"),
                                            "tecnologia": st.column_config.TextColumn("Tecnología", width="small"),
                                            "orden": st.column_config.NumberColumn("#", width="small")})
            st.caption(f"{rotulo} · {banda} · versión {version} emitida {contexto['emitido']} · "
                       + texto_cobertura(gcv.resumen(curva)))
        else:
            cmp_ = gcv.comparar(curva_b, curva)
            banda_b = banda_de(sel_b)
            if banda_b != banda:
                st.warning(f"Las versiones traen bandas distintas para la hora {hora:02d}:00: base «{banda_b}», "
                           f"revisada «{banda}». Se compara la misma hora de operación con la banda de cada versión.")
            for etiqueta, v, s_, c in (("Base", base, sel_b, curva_b), ("Revisada", version, sel, curva)):
                contexto = {"banda": banda_de(s_), "version": v, "emitido": s_["emitido_ts"].max() if len(s_) else None,
                            "fuente": fuente}
                st.markdown(f"**{etiqueta}** · versión {v} emitida {contexto['emitido']} · {contexto['banda']}")
                st.altair_chart(configurar(gcv.grafica(c, titulo_precio=gcv.PRECIOS[col_precio], contexto=contexto,
                                                       dominio_x=cmp_["dominio_x"], dominio_y=cmp_["dominio_y"],
                                                       alto=380)), width="stretch")
                st.caption(texto_cobertura(gcv.resumen(c)))
            st.markdown(f"**ΔMW por nivel de precio** (revisada − base) · total {cmp_['delta_total']:+,.1f} MW · "
                        f"{rotulo} · hora {hora:02d}:00 · "
                        + (banda if banda_b == banda else f"bandas: base {banda_b}, revisada {banda}"))
            st.dataframe(cmp_["niveles"], hide_index=True, width="stretch", height=240)
        st.caption(gcv.frescura(gcv.leer_metadatos(), fecha_seleccionada=fecha))
        st.caption(("Fuente: AMM, programa de despacho diario y sus versiones (hoja LDM), datos públicos preliminares. "
                    "Centrales y agentes con etiquetas anónimas por tecnología. " if anonima else
                    "Modo local con nombres (archivo privado). ") + "La curva no reproduce el despacho (restricciones, mínimos, reservas, intercambios y carga parcial "
                   "no modelados). La vista «Parque nacional» no suma interconexión ni oferta comercial; la lista "
                   "LDM completa no representa MW físicos.")


@st.cache_data(max_entries=2, show_spinner=False)
def cargar(clave):
    """Paquete validado. `clave` = huella de metadata.json + versión de app: una corrección invalida la caché."""
    return gd.leer(gd.GT_DIR)


# ------------------------------------------------------------------ estado y callbacks

def aplicar_rango(opcion):
    """Igual que app.aplicar_rango v0.9.1: cada rango vuelve a la granularidad predeterminada (la primera admitida)."""
    st.session_state.desde, st.session_state.hasta = rangos.rango_rapido(opcion, LIM)
    st.session_state.resolucion = rangos.resoluciones_permitidas(st.session_state.desde, st.session_state.hasta, LIM)[0]


def ajustar_resolucion():
    permitidas = rangos.resoluciones_permitidas(st.session_state.desde, st.session_state.hasta, LIM)
    if st.session_state.get("resolucion") not in permitidas:
        st.session_state.resolucion = permitidas[0]


def elegir_resolucion(resolucion):
    st.session_state.resolucion = resolucion


def ver_dia(dia):
    st.session_state.desde = st.session_state.hasta = dia
    st.session_state.resolucion = "horaria"


# ------------------------------------------------------------------ página
st.set_page_config(page_title="Guatemala Price Explorer", page_icon=str(ASSETS / "logo.svg"), layout="wide",
                   initial_sidebar_state="collapsed")
st.html(constante_de_app("ESTILOS"))
# GT: el ticker tiene 3 fichas fijas (sin pista que se desplace). En pantallas angostas bajan de renglón en lugar de
# quedar recortadas por el overflow de la cinta de app.py.
# app.py fija [class*="st-key-tk_copia_"] con !important (nowrap, max-content): hace falta más especificidad.
st.html("<style>@media (max-width:640px){.st-key-cinta:has(.st-key-tk_copia_a){overflow:visible;mask-image:none;"
        "-webkit-mask-image:none}.st-key-cinta .st-key-tk_copia_a.st-key-tk_copia_a{flex-wrap:wrap !important;"
        "width:auto !important;max-width:100% !important;flex:1 1 auto !important;row-gap:.4rem}}</style>")
franja()
st.markdown(f"[← Mercados · edarji.net]({SITIO_MERCADOS})")

barra = st.container(key="barra", horizontal=True, vertical_alignment="center", gap="medium")
with barra, st.container(key="marca", horizontal=True, vertical_alignment="center", gap="small"):
    logo()
    with st.container(key="marca_texto"):
        st.title("Guatemala Price Explorer")
        st.caption("POE · Mercado Mayorista (AMM) · USD/MWh")

if not (gd.GT_DIR / "metadata.json").is_file():
    st.info("Los datos públicos de Guatemala todavía no están disponibles en esta publicación.")
    st.stop()
try:
    P = cargar(gd.huella(gd.GT_DIR) + VERSION_APP)
except gd.PaqueteInvalido as e:
    st.error(f"El paquete de datos de Guatemala no pasó la validación ({e}). No se muestran cifras.")
    st.stop()
META, H = P["metadata"], P["poe_horario"]
LIM = gd.limites(META)

# Estado inicial: enlace (?desde&hasta&resolucion) o, sin él, los últimos 7 días.
if "desde" not in st.session_state:
    u_ini, u_fin, u_res = gd.leer_url(dict(st.query_params), LIM)
    st.session_state.desde, st.session_state.hasta = (u_ini, u_fin) if u_ini and u_fin else \
        rangos.rango_rapido("Últimos 7 días", LIM)
    st.session_state.resolucion = u_res
ajustar_resolucion()

estado, esperado = gd.frescura(META, datetime.now(gd.ZONA_GT))
with barra, st.container(key="controles", horizontal=True, vertical_alignment="center", gap="small"):
    permitidas = rangos.resoluciones_permitidas(st.session_state.desde, st.session_state.hasta, LIM)
    with st.container(key="periodo", gap="small", width="content"):
        with st.container(key="granularidad", horizontal=True, gap="small", width="content"):
            for res, etiqueta in GRANULARIDAD.items():
                no = res not in permitidas
                st.button(etiqueta, key=f"gran_{res}", on_click=elegir_resolucion, args=(res,), disabled=no,
                          type="primary" if st.session_state.resolucion == res else "secondary",
                          help="Mensual requiere más de 7 días; un solo día solo admite horaria." if no else
                          "Solo cambia la gráfica: los indicadores siempre son horarios.")
        with st.container(key="rangos", horizontal=True, gap="small", width="content"):
            actual = (st.session_state.desde, st.session_state.hasta)
            for opcion, corto in RANGOS.items():
                st.button(corto, key=f"rango_{corto}", on_click=aplicar_rango, args=(opcion,),
                          type="primary" if rangos.rango_rapido(opcion, LIM) == actual else "secondary",
                          help=f"{opcion} (ancla: último día publicado, {LIM['hasta']})")
    with st.popover("Fechas", icon=":material/calendar_month:", width="content"):
        st.date_input("Desde", key="desde", min_value=LIM["desde"], max_value=LIM["hasta"], on_change=ajustar_resolucion)
        st.date_input("Hasta", key="hasta", min_value=LIM["desde"], max_value=LIM["hasta"], on_change=ajustar_resolucion)
        st.caption(f"Datos disponibles del {LIM['desde']} al {LIM['hasta']}. 1D, 7D, Mes y YTD se anclan en el último "
                   "día publicado, no en el reloj.")
    aviso = "" if estado == "al_dia" else f'<span><b>atrasado</b>: se esperaba {esperado}</span>'
    st.markdown(f'<div class="estado-barra"><span class="activo">AMM · posdespacho · POE</span>'
                f'<span>{st.session_state.desde} → {st.session_state.hasta} · {st.session_state.resolucion}</span>'
                f'<span>último día publicado {LIM["hasta"]} · actualizado {gd.actualizado_gt(META)} (GT)</span>'
                f'{aviso}</div>', unsafe_allow_html=True)

f = gtk.ficha(P["poe_diario"])
if f:
    comparativo = f"vs {f['dia_previo']}" if f["estado"] != "sin_comparacion" else f"{f['dia_previo']} sin dato"
    with barra, st.container(key="ticker", horizontal=True, vertical_alignment="center", gap="small"):
        st.markdown(f'<div class="tk-et"><b>Guatemala · POE promedio diario (USD/MWh)</b>'
                    f'<span>{f["dia"]} {comparativo}<i class="tk-corto"> · AMM · preliminar</i></span>'
                    f'<span class="tk-largo">AMM · posdespacho preliminar · no tiempo real</span></div>',
                    unsafe_allow_html=True)
        with st.container(key="cinta"), st.container(key="tk_copia_a", horizontal=True, gap="small"):
            clase = f["direccion"] or "neutro"
            st.button(f"*POE* **{f['precio']:,.2f}** `{gtk.cambio(f)}`", key=f"tka_{clase}_poe", on_click=ver_dia,
                      args=(f["dia"],), help=gtk.descripcion(f) + f" Abre {f['dia']} en horaria.")
            st.button(f"*Mín. horario* **{f['minimo']:,.2f}**", key="tka_neutro_min", on_click=ver_dia,
                      args=(f["dia"],), help=f"Menor POE horario del {f['dia']} (USD/MWh). Abre ese día en horaria.")
            st.button(f"*Máx. horario* **{f['maximo']:,.2f}**", key="tka_neutro_max", on_click=ver_dia,
                      args=(f["dia"],), help=f"Mayor POE horario del {f['dia']} (USD/MWh). Abre ese día en horaria.")

inicio, fin, resolucion = st.session_state.desde, st.session_state.hasta, st.session_state.resolucion
if inicio > fin:
    st.error("La fecha «Desde» debe ser anterior a «Hasta».")
    st.stop()
st.query_params.update(gd.escribir_url(inicio, fin, resolucion))

e = gd.estadisticas(H, inicio, fin)
if e["horas"] == 0:
    st.warning("No hay datos publicados en el rango elegido.")
    st.stop()
s = gd.serie(H, inicio, fin, resolucion)
dia = gd.estadisticas(H, fin, fin)

with st.container(key="tarjeta"):
    izq, der = st.columns([3.2, 1], gap="large")
    with izq:
        st.markdown(f"**{TITULO[resolucion]} (USD/MWh)** · {inicio} a {fin}")
        st.altair_chart(grafica_poe(s, resolucion), width="stretch")
        if resolucion != "horaria":
            st.caption("Línea: promedio simple de las horas con dato. Banda: extremos horarios (mínimo y máximo) de cada "
                       "periodo, no un intervalo de confianza.")
    with der, st.container(key="ficha"):
        st.markdown(barra_rango("Rango horario del periodo", e["minimo"], e["maximo"], e["promedio"])
                    + (barra_rango(f"Rango del {fin}", dia["minimo"], dia["maximo"], dia["promedio"])
                       if dia["horas"] else ""), unsafe_allow_html=True)
        st.metric("Promedio horario", usd(e["promedio"]), help="Promedio simple de las horas con dato, en USD/MWh.")
        st.metric("Mediana horaria", usd(e["mediana"]))
        st.metric("Mínimo horario", usd(e["minimo"]))
        st.metric("Máximo horario", usd(e["maximo"]))
        st.metric("Horas con POE ≤ 0", f"{e['horas_cero_o_negativas']:,}")
        st.markdown(fila("Desv. estándar", usd(e["desviacion"])) + fila("Percentil 10", usd(e["p10"]))
                    + fila("Percentil 90", usd(e["p90"])) + fila("Cobertura", f"{e['cobertura_pct']}%"),
                    unsafe_allow_html=True)

datos, nombre = gd.csv(H, inicio, fin, resolucion)
c1, c2, c3 = st.columns([1.3, 1, 3])
c1.download_button(f"Descargar CSV · {GRANULARIDAD[resolucion].lower()}", datos, file_name=nombre, mime="text/csv",
                   icon=":material/download:")
with c2.popover("Enlace de esta consulta", icon=":material/link:"):
    st.code("?" + "&".join(f"{k}={v}" for k, v in gd.escribir_url(inicio, fin, resolucion).items()), language=None)
c3.caption(f"Indicadores sobre {e['horas']:,} de {e['horas_rango']:,} horas del rango, en USD/MWh. Hora = inicio "
           "del intervalo (00:00–01:00 … 23:00–24:00), hora de Guatemala (UTC−6). Nada se rellena.")
faltan = gd.dias_sin_dato(META, inicio, fin)
if faltan:
    st.info(f"{len(faltan)} días sin dato publicado en el rango: {', '.join(faltan[:10])}{' …' if len(faltan) > 10 else ''}")

with st.container(key="tarjeta_curvas"):
    perfil_col, marg_col = st.columns([1.6, 1], gap="large")
    with perfil_col:
        st.markdown("**Perfil horario** · POE promedio por hora del día en el rango (USD/MWh)")
        st.altair_chart(grafica_perfil(gd.perfil_horario(H, inicio, fin)), width="stretch")
    with marg_col:
        st.markdown("**Generador marginal** · frecuencia de marginalidad: proporción de las horas con dato en que cada "
                    "central fijó el POE (10 más frecuentes). No es participación en la generación.")
        st.dataframe(gd.marginales(H, inicio, fin).head(10), hide_index=True, width="stretch", height=230,
                     column_config={"generador_marginal": "Central", "horas": st.column_config.NumberColumn("Horas"),
                                    "pct_horas": st.column_config.ProgressColumn("% horas", format="%.1f%%",
                                                                                 min_value=0, max_value=100)})

if gcv.disponible():  # GT v0.2: aparece con gt/oferta/curva_oferta.parquet (versión anónima); GT_CURVA_OFERTA=0 la apaga
    tarjeta_merito()

with st.expander("Tabla de la gráfica"):
    st.dataframe(s.drop(columns=["generador_marginal"], errors="ignore"), hide_index=True, width="stretch")

fuente = META["fuente"]
st.markdown(f"**Fuente:** [{fuente['nombre']}]({fuente['url']}). {fuente['nota']}")
st.caption(f"Guatemala Price Explorer {VERSION_APP} · esquema {META['version_esquema']} · datos {LIM['desde']} a "
           f"{LIM['hasta']} · actualizado {gd.actualizado_gt(META)} (hora de Guatemala) · Electricity Markets Monitor")
# Scripts de la barra fija y de la cabecera de app.py (miden --alto-barra/--alto-cabecera y vuelven opaca la barra al
# pegarse). Sin ellos, los estilos v0.11.2 dejarían la barra transparente sobre el contenido.
_js = constante_de_app("ALTO_BARRA_JS").replace("</script>", "") + constante_de_app("CABECERA_JS").replace("<script>", "")
if _js.strip():
    st.html(_js, unsafe_allow_javascript=True)
