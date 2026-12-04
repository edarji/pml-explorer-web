"""GT v0.2 · Curva de oferta (merit order / Marimekko) del Mercado Mayorista de Guatemala (AMM).

Borrador (edarji/edarji.net#8). Funciones puras: no leen archivos del AMM, no descargan nada y no tocan el paquete
público gt-1. La fuente real (hoja LDM del programa de despacho diario y sus versiones) se documenta en
docs/gt-curva-oferta.md y no está conectada: la vista solo se activa con un archivo privado local y una variable
de entorno explícita (ver `disponible`). Sin esa fuente, esto se prueba únicamente con datos sintéticos.

Reglas de construcción:
- Cada oferta es un bloque (id, MW disponibles, precio USD/MWh). Ancho = MW, alto = precio.
- Orden: precio ascendente; empates por id ascendente (determinista, sin depender del orden del archivo).
- MW = 0 no dibuja banda (queda en `excluidas` con motivo «sin_mw»).
- MW o precio faltante: se excluye con motivo «faltante». Nunca se imputa ni se interpola.
- MW negativo: dato inválido, se excluye con motivo «mw_negativo». Precios negativos sí se aceptan y ordenan.
- La suma de MW de la lista es igual al ancho total dibujado (invariante probado).
"""
import math
import os
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

VERSION_CONTRATO = "gt-oferta-0"
ARCHIVO_PRIVADO = Path(__file__).resolve().parent / "gt" / "oferta" / "curva_oferta.parquet"  # ignorado por git
VARIABLE_ACTIVACION = "GT_CURVA_OFERTA"

# Bandas de demanda de la hoja LDM (hora de inicio GT, UTC−6). Cubren 0–23 sin huecos ni traslapes.
BANDAS = (
    ("DEMANDA MÍNIMA_00:00_05:59", range(0, 6)),
    ("DEMANDA MEDIA_06:00_09:59", range(6, 10)),
    ("DEMANDA MÁXIMA_10:00_12:59", range(10, 13)),
    ("DEMANDA MEDIA_13:00_17:59", range(13, 18)),
    ("DEMANDA MÁXIMA_18:00_20:59", range(18, 21)),
    ("DEMANDA MEDIA_21:00_22:59", range(21, 23)),
    ("DEMANDA MINIMA_23:00_23:59", range(23, 24)),
)
COLUMNAS_OFERTA = ("fecha_operacion", "version_id", "emitido_ts", "banda", "id", "nombre", "tecnologia",
                   "mw_disponible", "cvg_usd_mwh", "fpne", "precio_nodo_usd_mwh")
# Especificación (#8): altura = CVG registrado. El precio referido al nodo queda como lectura alternativa.
PRECIOS = {"cvg_usd_mwh": "CVG declarado (USD/MWh)", "precio_nodo_usd_mwh": "Precio referido al nodo (CVG ÷ FPNE)"}
TECNOLOGIA_DESCONOCIDA = "Desconocida"


def banda_de_hora(hora):
    """Banda de demanda LDM para una hora de inicio GT 0–23."""
    if not isinstance(hora, int) or isinstance(hora, bool) or not 0 <= hora <= 23:
        raise ValueError(f"hora fuera de 0–23: {hora!r}")
    for nombre, horas in BANDAS:
        if hora in horas:
            return nombre
    raise AssertionError("BANDAS no cubre todas las horas")  # pragma: no cover


@dataclass(frozen=True)
class Curva:
    bloques: pd.DataFrame   # id, mw, precio, x0, x1 (+ columnas extra de entrada), en orden de mérito
    excluidas: pd.DataFrame  # id, mw, precio, motivo

    @property
    def mw_total(self):
        return float(self.bloques["mw"].sum())


def _numero(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return math.nan
    return x if math.isfinite(x) else math.nan


def construir_curva(ofertas, mw="mw", precio="precio", ident="id"):
    """Curva escalonada a partir de ofertas (DataFrame con id, MW y precio). Pura y determinista."""
    faltan = [c for c in (ident, mw, precio) if c not in ofertas.columns]
    if faltan:
        raise KeyError(f"faltan columnas: {faltan}")
    d = ofertas.copy()
    d = d.rename(columns={ident: "id", mw: "mw", precio: "precio"})
    d["id"] = d["id"].astype(str)
    d["mw"] = d["mw"].map(_numero)
    d["precio"] = d["precio"].map(_numero)
    if d["id"].duplicated().any():
        raise ValueError(f"ids duplicados: {sorted(d.loc[d['id'].duplicated(), 'id'].unique())}")

    motivo = pd.Series(pd.NA, index=d.index, dtype="object")
    motivo[d["mw"].isna() | d["precio"].isna()] = "faltante"
    motivo[motivo.isna() & (d["mw"] < 0)] = "mw_negativo"
    motivo[motivo.isna() & (d["mw"] == 0)] = "sin_mw"
    excl = d[motivo.notna()].assign(motivo=motivo[motivo.notna()])[["id", "mw", "precio", "motivo"]]
    excl = excl.sort_values("id", kind="mergesort").reset_index(drop=True)

    b = d[motivo.isna()].sort_values(["precio", "id"], kind="mergesort").reset_index(drop=True)
    b["x1"] = b["mw"].cumsum()
    b["x0"] = b["x1"] - b["mw"]
    orden = ["id", "mw", "precio", "x0", "x1"]
    return Curva(b[orden + [c for c in b.columns if c not in orden]], excl)


def resumen(curva):
    """Cobertura de la curva: MW totales, MW con costo 0, escalones (precio, mw) y descartes por motivo, por separado."""
    b, e = curva.bloques, curva.excluidas
    por_precio = b.groupby("precio", sort=True)["mw"].sum().reset_index()
    motivos = e["motivo"].value_counts()
    return {"mw_total": curva.mw_total, "mw_costo_cero": float(b.loc[b["precio"] == 0, "mw"].sum()),
            "bloques": int(len(b)), "excluidas": int(len(e)),
            "sin_mw": int(motivos.get("sin_mw", 0)), "faltantes": int(motivos.get("faltante", 0)),
            "mw_negativo": int(motivos.get("mw_negativo", 0)),
            "por_precio": list(map(tuple, por_precio.itertuples(index=False, name=None)))}


def lista(curva):
    """Listado sincronizado: bloques en orden de mérito y, después, los excluidos con su motivo (no se pierden)."""
    b = curva.bloques.assign(orden=range(1, len(curva.bloques) + 1), motivo="")
    e = curva.excluidas.assign(orden=pd.NA)
    return pd.concat([b, e], ignore_index=True)


def precio_en(curva, demanda_mw):
    """Precio del escalón que cubre `demanda_mw` (cota superior inclusiva); None si la demanda excede la oferta.

    Lectura de la curva, no el POE oficial: el POE del AMM considera restricciones, intercambios y carga parcial que
    esta curva no modela.
    """
    if demanda_mw is None or not math.isfinite(demanda_mw) or demanda_mw < 0:
        raise ValueError(f"demanda inválida: {demanda_mw!r}")
    b = curva.bloques
    cubre = b[b["x1"] >= demanda_mw]
    if cubre.empty:
        return None
    return float(cubre.iloc[0]["precio"])


def seleccionar(ofertas, fecha, hora, version_id):
    """Ofertas de una fecha de operación, versión y hora GT (vía su banda). No mezcla versiones."""
    banda = banda_de_hora(hora)
    f = ofertas[(ofertas["fecha_operacion"] == fecha) & (ofertas["version_id"] == version_id)
                & (ofertas["banda"] == banda)]
    return f


def versiones(ofertas, fecha):
    """Versiones disponibles de una fecha, por hora de emisión."""
    v = ofertas[ofertas["fecha_operacion"] == fecha][["version_id", "emitido_ts"]].drop_duplicates()
    return list(v.sort_values(["emitido_ts", "version_id"])["version_id"])


def vigente(ofertas, fecha, corte_ts):
    """Versión vigente al corte: la de mayor hora de emisión anterior o igual al corte. None si no hay."""
    v = ofertas[(ofertas["fecha_operacion"] == fecha) & (ofertas["emitido_ts"] <= corte_ts)]
    if v.empty:
        return None
    return v.sort_values(["emitido_ts", "version_id"]).iloc[-1]["version_id"]


def disponible(entorno=None, archivo=ARCHIVO_PRIVADO):
    """La vista solo se activa con la variable explícita y el archivo privado local. En producción: False."""
    entorno = os.environ if entorno is None else entorno
    return entorno.get(VARIABLE_ACTIVACION) == "1" and Path(archivo).is_file()


def grafica(curva, demanda_mw=None, marginal_id=None, titulo_precio="CVG (USD/MWh)", contexto=None):
    """Marimekko: rectángulo por bloque de x0 a x1 (MW acumulados, eje lineal) y de 0 al precio (negativos bajo cero).

    Bajo el eje, una franja fuera de la escala de precios identifica la tecnología de cada bloque, para que los de
    costo 0 (altura exactamente 0, sin altura ficticia) sigan visibles y con tooltip. `contexto` agrega al tooltip
    banda, versión y fuente. La línea de demanda es opcional; la unidad marginal oficial se resalta si se indica.
    """
    import altair as alt

    d = curva.bloques.copy()
    d["base"] = 0.0
    if "tecnologia" not in d.columns:
        d["tecnologia"] = TECNOLOGIA_DESCONOCIDA
    d["tecnologia"] = d["tecnologia"].fillna(TECNOLOGIA_DESCONOCIDA).astype(str)
    d["marginal"] = d["id"] == marginal_id if marginal_id is not None else False
    for k, v in (contexto or {}).items():
        d[k] = str(v)
    tip = [alt.Tooltip("id:N", title="Bloque"), alt.Tooltip("tecnologia:N", title="Tecnología"),
           alt.Tooltip("mw:Q", title="MW disponibles", format=",.1f"),
           alt.Tooltip("precio:Q", title=titulo_precio, format=",.2f"),
           alt.Tooltip("x1:Q", title="MW acumulados", format=",.1f")]
    if "nombre" in d.columns:
        tip.insert(1, alt.Tooltip("nombre:N", title="Central"))
    tip += [alt.Tooltip(f"{k}:N", title=k.capitalize()) for k in (contexto or {})]
    x = alt.X("x0:Q", title="MW acumulados", scale=alt.Scale(zero=True, nice=False))
    color = alt.Color("tecnologia:N", title="Tecnología", legend=alt.Legend(orient="bottom"))
    capas = [alt.Chart(d).mark_rect(opacity=.85).encode(
        x=x, x2="x1:Q", y=alt.Y("base:Q", title=titulo_precio), y2="precio:Q", color=color, tooltip=tip,
        stroke=alt.condition("datum.marginal", alt.value("#FFFFFF"), alt.value("#1b1b1b")),
        strokeWidth=alt.condition("datum.marginal", alt.value(2), alt.value(.5)))]
    if demanda_mw is not None:
        capas.append(alt.Chart(pd.DataFrame({"x0": [demanda_mw]})).mark_rule(strokeDash=[4, 3]).encode(x="x0:Q"))
    curva_alt = alt.layer(*capas).properties(height=320)
    franja = alt.Chart(d).mark_rect().encode(x=alt.X("x0:Q", title=None, axis=None), x2="x1:Q", color=color,
                                              tooltip=tip).properties(height=12)
    return alt.vconcat(curva_alt, franja, spacing=2).resolve_scale(x="shared", color="shared")
