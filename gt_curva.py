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
COLUMNAS_OFERTA = ("fecha_operacion", "version_id", "emitido_ts", "banda", "id", "nombre", "mw_disponible",
                   "cvg_usd_mwh", "fpne", "precio_nodo_usd_mwh")
PRECIOS = {"precio_nodo_usd_mwh": "Precio referido al nodo (CVG ÷ FPNE)", "cvg_usd_mwh": "Costo variable declarado (CVG)"}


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
    """MW totales y MW por escalón de precio (precio, mw), en orden de mérito."""
    b = curva.bloques
    por_precio = b.groupby("precio", sort=True)["mw"].sum().reset_index()
    return {"mw_total": curva.mw_total, "bloques": int(len(b)), "excluidas": int(len(curva.excluidas)),
            "por_precio": list(map(tuple, por_precio.itertuples(index=False, name=None)))}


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


def disponible(entorno=None, archivo=ARCHIVO_PRIVADO):
    """La vista solo se activa con la variable explícita y el archivo privado local. En producción: False."""
    entorno = os.environ if entorno is None else entorno
    return entorno.get(VARIABLE_ACTIVACION) == "1" and Path(archivo).is_file()


def grafica(curva, color="#FFB000", demanda_mw=None, titulo_precio="USD/MWh"):
    """Marimekko: un rectángulo por bloque, de x0 a x1 y de 0 al precio (negativos bajo cero)."""
    import altair as alt

    d = curva.bloques.copy()
    d["base"] = 0.0
    tip = [alt.Tooltip("id:N", title="Bloque"), alt.Tooltip("mw:Q", title="MW", format=",.1f"),
           alt.Tooltip("precio:Q", title=titulo_precio, format=",.2f"),
           alt.Tooltip("x1:Q", title="MW acumulados", format=",.1f")]
    if "nombre" in d.columns:
        tip.insert(1, alt.Tooltip("nombre:N", title="Central"))
    capas = [alt.Chart(d).mark_rect(color=color, opacity=.85, stroke="#1b1b1b", strokeWidth=.5).encode(
        x=alt.X("x0:Q", title="MW acumulados"), x2="x1:Q",
        y=alt.Y("base:Q", title=titulo_precio), y2="precio:Q", tooltip=tip)]
    if demanda_mw is not None:
        capas.append(alt.Chart(pd.DataFrame({"x": [demanda_mw]})).mark_rule(strokeDash=[4, 3]).encode(x="x:Q"))
    return alt.layer(*capas).properties(height=340)
