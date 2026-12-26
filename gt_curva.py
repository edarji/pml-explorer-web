"""GT v0.2 · Curva de oferta (merit order / Marimekko) del Mercado Mayorista de Guatemala (AMM).

Borrador (edarji/edarji.net#8). Funciones puras: no leen archivos del AMM, no descargan nada y no tocan el paquete
público gt-1. La fuente real (hoja LDM del programa de despacho diario y sus versiones) se documenta en
docs/gt-curva-oferta.md y no está conectada: la vista solo se activa con un archivo privado local y una variable
de entorno explícita (ver `disponible`).
v0.2 (2026-12-05, decisión de Eduardo): se publica la versión anónima (etiquetas HID-01, TER-07…) en gt/oferta/;
la app pública rechaza cualquier archivo con Nemo o nombres. Sin esa fuente, esto se prueba únicamente con datos sintéticos.

Reglas de construcción:
- Cada oferta es un bloque (id, MW disponibles, precio USD/MWh). Ancho = MW, alto = precio.
- Orden: precio ascendente; empates por id ascendente (determinista, sin depender del orden del archivo).
- Alcance (contrato gt-oferta-1): cada bloque trae `tipo_bloque`. La vista predeterminada («nacional») dibuja solo
  generación nacional física; oferta comercial, interconexión e indeterminados quedan aparte con su motivo y sus MW.
  Una unidad cuyo agregado ya está en la curva se excluye («incluida_en_agregado»): nunca se suman ambos.
- MW = 0 no dibuja banda (motivo «sin_mw»). MW faltante: «faltante». MW conocido sin costo: «sin_costo».
  MW negativo: «mw_negativo». Id vacío: «id_ausente». Nunca se imputa ni se interpola. Precios negativos sí se aceptan.
- La suma de MW de la lista es igual al ancho total dibujado (invariante probado).
- Las horas de cada banda se leen de su etiqueta en el archivo; una estructura que no cubra 0–23 se rechaza.
"""
import math
import os
import re
from dataclasses import dataclass
from pathlib import Path

import pandas as pd

VERSION_CONTRATO = "gt-oferta-1"
# Versión anónima publicada por pml-bot (gt_publicar.sh); en local puede ser la privada con GT_CURVA_OFERTA=1.
ARCHIVO_PRIVADO = Path(__file__).resolve().parent / "gt" / "oferta" / "curva_oferta.parquet"
VARIABLE_ACTIVACION = "GT_CURVA_OFERTA"

COLUMNAS_OFERTA = ("fecha_operacion", "version_id", "emitido_ts", "banda", "id", "nombre", "tecnologia",
                   "mw_disponible", "cvg_usd_mwh", "fpne", "precio_nodo_usd_mwh",
                   "tipo_bloque", "fuente_clasificacion", "agregado_de", "carga_parcial")
# Especificación (#8): altura = CVG registrado. El precio referido al nodo queda como lectura alternativa.
PRECIOS = {"cvg_usd_mwh": "CVG declarado (USD/MWh)", "precio_nodo_usd_mwh": "Precio referido al nodo (CVG ÷ FPNE)"}
TECNOLOGIA_DESCONOCIDA = "Desconocida"
# Un color fijo por tecnología (paleta Tableau 10): la paleta por defecto del tema repetía colores entre grupos.
COLORES_TECNOLOGIA = {"Turbinas Hidráulicas": "#4E79A7", "Solar": "#F2CF5B", "Eólico": "#76B7B2",
                      "Geotérmico": "#E15759", "Turbinas De Vapor": "#9C755F", "Turbinas De Gas": "#B07AA1",
                      "Motores Reciprocantes": "#BAB0AC", "Mixta": "#EDC948", "Interconexión": "#59A14F",
                      "Oferta comercial": "#FF9DA7", TECNOLOGIA_DESCONOCIDA: "#79706E"}

# ------------------------------------------------------------------ clasificación de bloques (P0)

GENERACION_NACIONAL = "generacion_nacional"
OFERTA_COMERCIAL = "oferta_comercial"
INTERCONEXION = "interconexion"
INDETERMINADO = "indeterminado"
TIPOS = (GENERACION_NACIONAL, OFERTA_COMERCIAL, INTERCONEXION, INDETERMINADO)
ALCANCES = {
    "nacional": (GENERACION_NACIONAL,),
    "ldm_completa": TIPOS,
}
ETIQUETA_ALCANCE = {
    "nacional": "Parque nacional (generación física)",
    "ldm_completa": "Lista LDM completa (incluye oferta comercial e interconexión: no son MW físicos)",
}


def clasificar(ids, unidades_programa, interconexiones=(), agregados=None, agentes=()):
    """Tipo de cada identificador LDM, trazable a la evidencia de la fuente. Pura; no lee archivos.

    - `unidades_programa`: códigos de unidad de generación con columna en la hoja PROGRAMA.
    - `interconexiones`: ids de la tabla de interconexiones (o nodos de interconexión) de la misma hoja.
    - `agregados`: {id LDM: códigos de sus unidades en PROGRAMA} para centrales que LDM lista como un solo bloque.
    - `agentes`: ids identificados en la fuente como oferta de un agente sin unidad física propia.

    Nada se infiere por omisión: un id sin evidencia, o con evidencia contradictoria, queda «indeterminado».
    Ser agente no implica importación. Un agregado cuyas unidades también aparecen como bloque LDM queda
    indeterminado (contarlo sumaría dos veces la misma capacidad).
    """
    unidades, inter, ag = set(map(str, unidades_programa)), set(map(str, interconexiones)), set(map(str, agentes))
    agregados = {str(k): tuple(map(str, v)) for k, v in (agregados or {}).items()}
    ids = [str(i) for i in ids]
    en_ldm = set(ids)
    filas = []
    for i in ids:
        evid = [n for n, ok in (("interconexion", i in inter), ("programa", i in unidades),
                                ("agregado", i in agregados), ("agente", i in ag)) if ok]
        hijas = agregados.get(i, ())
        if len(evid) > 1:
            tipo, fuente = INDETERMINADO, "evidencia contradictoria: " + "+".join(evid)
        elif evid == ["interconexion"]:
            tipo, fuente = INTERCONEXION, "LDM: tabla de interconexiones"
        elif evid == ["programa"]:
            tipo, fuente = GENERACION_NACIONAL, "PROGRAMA: columna de unidad"
        elif evid == ["agregado"]:
            if not hijas or not set(hijas) <= unidades:
                tipo, fuente = INDETERMINADO, "agregado sin unidades verificadas en PROGRAMA"
            elif set(hijas) & en_ldm:
                tipo, fuente = INDETERMINADO, "agregado con unidades también listadas en LDM (doble conteo)"
            else:
                tipo, fuente = GENERACION_NACIONAL, f"PROGRAMA: agregado de {len(hijas)} unidades"
        elif evid == ["agente"]:
            tipo, fuente = OFERTA_COMERCIAL, "oferta de agente sin unidad en PROGRAMA"
        else:
            tipo, fuente = INDETERMINADO, "sin evidencia en la fuente"
        filas.append({"id": i, "tipo_bloque": tipo, "fuente_clasificacion": fuente})
    return pd.DataFrame(filas, columns=["id", "tipo_bloque", "fuente_clasificacion"])


# ------------------------------------------------------------------ bandas leídas del archivo

_HORAS_BANDA = re.compile(r"_(\d{2}):00_(\d{2}):59\s*$")


class EstructuraNoReconocida(ValueError):
    """La fuente cambió de estructura (bandas, columnas): se rechaza en lugar de adivinar."""


def bandas_de(etiquetas):
    """[(etiqueta, range de horas GT)] a partir de las etiquetas LDM («…_HH:00_HH:59»), en orden de hora.

    Rechaza (EstructuraNoReconocida) etiquetas sin horas legibles, huecos o traslapes: deben cubrir 0–23 una vez.
    """
    bandas = []
    for e in sorted(set(map(str, etiquetas))):
        m = _HORAS_BANDA.search(e)
        if not m:
            raise EstructuraNoReconocida(f"banda sin horas legibles: {e!r}")
        ini, fin = int(m.group(1)), int(m.group(2))
        if not 0 <= ini <= fin <= 23:
            raise EstructuraNoReconocida(f"banda con horas inválidas: {e!r}")
        bandas.append((e, range(ini, fin + 1)))
    bandas.sort(key=lambda b: b[1].start)
    horas = [h for _, r in bandas for h in r]
    if sorted(horas) != list(range(24)):
        raise EstructuraNoReconocida("las bandas no cubren 0–23 sin huecos ni traslapes: "
                                     + ", ".join(f"{e} ({r.start}–{r.stop - 1})" for e, r in bandas))
    return bandas


def banda_de_hora(hora, bandas):
    """Banda de demanda (de `bandas_de`) para una hora de inicio GT 0–23."""
    if not isinstance(hora, int) or isinstance(hora, bool) or not 0 <= hora <= 23:
        raise ValueError(f"hora fuera de 0–23: {hora!r}")
    for nombre, horas in bandas:
        if hora in horas:
            return nombre
    raise EstructuraNoReconocida(f"ninguna banda cubre la hora {hora}")


# ------------------------------------------------------------------ curva

@dataclass(frozen=True)
class Curva:
    bloques: pd.DataFrame   # id, mw, precio, x0, x1 (+ columnas extra de entrada), en orden de mérito
    excluidas: pd.DataFrame  # id, mw, precio, motivo (+ tipo_bloque si la entrada lo trae)

    @property
    def mw_total(self):
        return float(self.bloques["mw"].sum())


def _numero(v):
    try:
        x = float(v)
    except (TypeError, ValueError):
        return math.nan
    return x if math.isfinite(x) else math.nan


def _id_texto(v):
    if v is None or (isinstance(v, float) and math.isnan(v)) or v is pd.NA:
        return pd.NA
    s = str(v).strip()
    return s if s else pd.NA


def construir_curva(ofertas, mw="mw", precio="precio", ident="id", alcance=None):
    """Curva escalonada a partir de ofertas (DataFrame con id, MW y precio). Pura y determinista.

    Con `alcance` (clave de ALCANCES) la entrada debe traer `tipo_bloque`; los tipos fuera del alcance se excluyen
    con motivo «fuera_de_alcance» y conservan su tipo. Sin `alcance` no se filtra (datos sintéticos y pruebas).
    """
    faltan = [c for c in (ident, mw, precio) if c not in ofertas.columns]
    if alcance is not None:
        if alcance not in ALCANCES:
            raise ValueError(f"alcance desconocido: {alcance!r}")
        if "tipo_bloque" not in ofertas.columns:
            faltan.append("tipo_bloque")
    if faltan:
        raise KeyError(f"faltan columnas: {faltan}")
    d = ofertas.copy()
    d = d.rename(columns={ident: "id", mw: "mw", precio: "precio"})
    d["id"] = d["id"].map(_id_texto).astype("object")
    d["mw"] = d["mw"].map(_numero)
    d["precio"] = d["precio"].map(_numero)
    con_id = d["id"].notna()
    dup = d.loc[con_id, "id"]
    if dup.duplicated().any():
        raise ValueError(f"ids duplicados: {sorted(dup[dup.duplicated()].unique())}")
    if "tipo_bloque" in d.columns:
        d["tipo_bloque"] = d["tipo_bloque"].where(d["tipo_bloque"].isin(TIPOS), INDETERMINADO)

    motivo = pd.Series(pd.NA, index=d.index, dtype="object")
    motivo[~con_id] = "id_ausente"
    if alcance is not None:
        motivo[motivo.isna() & ~d["tipo_bloque"].isin(ALCANCES[alcance])] = "fuera_de_alcance"
    motivo[motivo.isna() & d["mw"].isna()] = "faltante"
    motivo[motivo.isna() & (d["mw"] < 0)] = "mw_negativo"
    motivo[motivo.isna() & (d["mw"] == 0)] = "sin_mw"
    motivo[motivo.isna() & d["precio"].isna()] = "sin_costo"
    if "agregado_de" in d.columns:  # una unidad cuyo agregado ya se dibuja no vuelve a sumar su capacidad
        padres = set(d.loc[motivo.isna() | (motivo == "sin_costo"), "id"])  # elegibles, dibujados o no
        hija = d["agregado_de"].map(_id_texto).isin(padres)
        motivo[(motivo.isna() | (motivo == "sin_costo")) & hija] = "incluida_en_agregado"
    cols_e = ["id", "mw", "precio", "motivo"] + (["tipo_bloque"] if "tipo_bloque" in d.columns else [])
    excl = d[motivo.notna()].assign(motivo=motivo[motivo.notna()])[cols_e]
    excl = excl.sort_values(["motivo", "id"], kind="mergesort", na_position="last").reset_index(drop=True)

    b = d[motivo.isna()].sort_values(["precio", "id"], kind="mergesort").reset_index(drop=True)
    b["x1"] = b["mw"].cumsum()
    b["x0"] = b["x1"] - b["mw"]
    orden = ["id", "mw", "precio", "x0", "x1"]
    return Curva(b[orden + [c for c in b.columns if c not in orden]], excl)


def _mw(serie):
    return float(serie.fillna(0).clip(lower=0).sum())


def resumen(curva):
    """Cobertura de la curva, por separado: MW dibujados, MW conocidos sin costo, elegibles, fuera de alcance, motivos.

    - mw_elegibles = MW válidos (> 0) dentro del alcance = mw_dibujados + mw_sin_costo.
    - cobertura = mw_dibujados / mw_elegibles (None si no hay MW elegibles).
    - fuera_de_alcance = {tipo: {"bloques", "mw"}}; motivos = {motivo: {"bloques", "mw"}} (MW faltantes cuentan 0).
    - carga_parcial: bloques dibujados cuya central tiene tramos de carga parcial no modelados (si viene la columna).
    """
    b, e = curva.bloques, curva.excluidas
    por_precio = b.groupby("precio", sort=True)["mw"].sum().reset_index()
    motivos = {m: {"bloques": int(len(g)), "mw": _mw(g["mw"])} for m, g in e.groupby("motivo", sort=True)}
    fuera = e[e["motivo"] == "fuera_de_alcance"]
    por_tipo = ({t: {"bloques": int(len(g)), "mw": _mw(g["mw"])} for t, g in fuera.groupby("tipo_bloque", sort=True)}
                if "tipo_bloque" in fuera.columns else {})
    mw_sin_costo = motivos.get("sin_costo", {}).get("mw", 0.0)
    elegibles = curva.mw_total + mw_sin_costo
    parcial = b[b["carga_parcial"].fillna(False).astype(bool)] if "carga_parcial" in b.columns else b.iloc[0:0]
    cuenta = lambda m: motivos.get(m, {}).get("bloques", 0)  # noqa: E731
    return {"mw_total": curva.mw_total, "mw_dibujados": curva.mw_total, "mw_sin_costo": mw_sin_costo,
            "mw_elegibles": elegibles, "cobertura": (curva.mw_total / elegibles) if elegibles > 0 else None,
            "mw_costo_cero": float(b.loc[b["precio"] == 0, "mw"].sum()),
            "bloques": int(len(b)), "excluidas": int(len(e)),
            "sin_mw": cuenta("sin_mw"), "faltantes": cuenta("faltante"), "sin_costo": cuenta("sin_costo"),
            "mw_negativo": cuenta("mw_negativo"), "id_ausente": cuenta("id_ausente"),
            "incluida_en_agregado": cuenta("incluida_en_agregado"),
            "fuera_de_alcance": por_tipo, "motivos": motivos,
            "carga_parcial": {"bloques": int(len(parcial)), "mw": _mw(parcial["mw"])},
            "por_precio": list(map(tuple, por_precio.itertuples(index=False, name=None)))}


COLUMNAS_LISTA = ("orden", "id", "nombre", "tecnologia", "mw", "precio", "tipo_bloque", "carga_parcial", "motivo")


def lista(curva):
    """Listado sincronizado: bloques en orden de mérito y, después, los excluidos con su motivo (no se pierden).

    Solo las columnas de lectura (COLUMNAS_LISTA presentes); `nombre` se omite si no trae ningún valor.
    """
    b = curva.bloques.assign(orden=range(1, len(curva.bloques) + 1), motivo="")
    e = curva.excluidas.assign(orden=pd.NA)
    t = pd.concat([b, e], ignore_index=True)
    if "nombre" in t.columns and t["nombre"].isna().all():
        t = t.drop(columns="nombre")
    return t[[c for c in COLUMNAS_LISTA if c in t.columns]]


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


# ------------------------------------------------------------------ comparación de versiones

def comparar(base, revisada):
    """Dos curvas de la misma fecha, banda, altura y alcance (cada una de una sola versión).

    Devuelve el dominio común (X de 0 al mayor total de MW; Y que contiene ambas alturas y el 0), el ΔMW por nivel
    de precio (revisada − base, niveles de cualquiera de las dos) y el ΔMW total. Sin porcentajes ni reescalas.
    """
    niveles = (pd.DataFrame(resumen(base)["por_precio"], columns=["precio", "mw_base"])
               .merge(pd.DataFrame(resumen(revisada)["por_precio"], columns=["precio", "mw_revisada"]),
                      on="precio", how="outer").fillna({"mw_base": 0.0, "mw_revisada": 0.0})
               .sort_values("precio", kind="mergesort").reset_index(drop=True))
    niveles["delta_mw"] = niveles["mw_revisada"] - niveles["mw_base"]
    precios = pd.concat([base.bloques["precio"], revisada.bloques["precio"]])
    y = (min(0.0, float(precios.min())), max(0.0, float(precios.max()))) if len(precios) else (0.0, 1.0)
    return {"dominio_x": (0.0, max(base.mw_total, revisada.mw_total)), "dominio_y": y, "niveles": niveles,
            "delta_total": revisada.mw_total - base.mw_total}


# ------------------------------------------------------------------ selección y fuente privada

def bandas_version(ofertas, fecha, version_id):
    """Bandas de una fecha y versión, leídas de sus etiquetas (cada archivo trae las suyas)."""
    f = ofertas[(ofertas["fecha_operacion"] == fecha) & (ofertas["version_id"] == version_id)]
    return bandas_de(f["banda"].unique())


def seleccionar(ofertas, fecha, hora, version_id):
    """Ofertas de una fecha de operación, versión y hora GT (vía su banda, leída del archivo). No mezcla versiones."""
    banda = banda_de_hora(hora, bandas_version(ofertas, fecha, version_id))
    return ofertas[(ofertas["fecha_operacion"] == fecha) & (ofertas["version_id"] == version_id)
                   & (ofertas["banda"] == banda)]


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


def huella(archivo=None):
    """Clave de caché del archivo privado: cambia si el archivo se reescribe (mtime en ns y tamaño)."""
    s = Path(archivo or ARCHIVO_PRIVADO).stat()
    return f"{s.st_mtime_ns}-{s.st_size}"


_ETIQUETA_ANONIMA = re.compile(r"^[A-Z]{3}-\d{2,}$")
# Estructura completa de la versión pública: ninguna columna fuera de esta lista (ni mapas de equivalencias ni campos
# libres nuevos). `archivo_sha256` es la huella del archivo público del AMM, para trazabilidad.
COLUMNAS_PUBLICAS = frozenset(COLUMNAS_OFERTA) | {"archivo_sha256"}
_VERSION = re.compile(r"^(WEB|V\d+|R\d+_\d{4})$")
_TECNOLOGIA = re.compile(r"^[A-ZÁÉÍÓÚÑ][a-záéíóúñ]+( [A-ZÁÉÍÓÚÑa-záéíóúñ][a-záéíóúñ]*)*$")
_SHA = re.compile(r"^([0-9a-f]{64})?$")
# Frases que genera power-market-lab (gt_oferta.clasificar). Solo hojas, grupos y conteos: nunca un Nemo.
_FUENTES = (re.compile(r"^PROGRAMA: columna de unidad \([a-záéíóúñ ]+\)$"),
            re.compile(r"^PROGRAMA: agregado de \d+ unidades$"),
            re.compile(r"^agregado con unidades también listadas en LDM \(doble conteo\)$"),
            re.compile(r"^PROGRAMA: columna del grupo INTERCAMBIOS$"),
            re.compile(r"^INTERCAMBIO: ofertas de oportunidad y contratos no firmes$"),
            re.compile(r"^INTERCAMBIO: transacciones programadas con México$"),
            re.compile(r"^sin evidencia en el archivo$"))


def _fuente_valida(texto):
    if texto is None or (isinstance(texto, float) and math.isnan(texto)):
        return True
    partes = str(texto).removeprefix("evidencia contradictoria: ").split("; ")
    return all(any(p.match(x) for p in _FUENTES) for x in partes)


def problemas_publicos(t):
    """Lista de incumplimientos de la versión pública (vacía si cumple). Solo nombres de reglas, nunca valores."""
    p = []
    extra = sorted(set(t.columns) - COLUMNAS_PUBLICAS)
    if extra:
        p.append(f"columnas no permitidas: {extra}")
    for c in ("nombre", "agregado_de"):
        if c in t.columns and not t[c].isna().all():
            p.append(f"{c} no vacío")
    if "id" in t.columns and not t["id"].dropna().astype(str).map(lambda i: bool(_ETIQUETA_ANONIMA.match(i))).all():
        p.append("id que no es etiqueta anónima")
    if "fuente_clasificacion" in t.columns and not t["fuente_clasificacion"].map(_fuente_valida).all():
        p.append("fuente_clasificacion fuera de las frases permitidas")
    if "tipo_bloque" in t.columns and not t["tipo_bloque"].isin(TIPOS).all():
        p.append("tipo_bloque desconocido")
    # Grupo de tecnología de PROGRAMA en palabras (un grupo nuevo del AMM pasa); nunca un código con dígitos o guiones.
    if "tecnologia" in t.columns and not t["tecnologia"].dropna().astype(str).map(
            lambda v: bool(_TECNOLOGIA.match(v))).all():
        p.append("tecnología que no es un grupo en palabras")
    if "version_id" in t.columns and not t["version_id"].astype(str).map(lambda v: bool(_VERSION.match(v))).all():
        p.append("version_id con otro formato")
    if "archivo_sha256" in t.columns and not t["archivo_sha256"].fillna("").astype(str).map(
            lambda v: bool(_SHA.match(v))).all():
        p.append("archivo_sha256 con otro formato")
    return p


def es_anonima(t):
    """True si la tabla es la versión pública: estructura completa permitida, ids «HID-01»… y sin nombres."""
    return not problemas_publicos(t)


# ------------------------------------------------------------------ frescura y cobertura (gt-oferta-meta-1)

VERSION_META = "gt-oferta-meta-1"


def leer_metadatos(archivo=None):
    """metadata.json junto a la curva (publicado por gt_publicar.sh), o None si no existe."""
    ruta = Path(archivo) if archivo else ARCHIVO_PRIVADO.with_name("metadata.json")
    if not ruta.is_file():
        return None
    import json
    return json.loads(ruta.read_text(encoding="utf-8"))


def validar_metadatos(t, meta=None, archivo=None):
    """Coherencia metadata ↔ parquet: esquema, filas, (fecha, versión) y huella. Lanza EstructuraNoReconocida."""
    import hashlib
    meta = leer_metadatos() if meta is None else meta
    if meta is None:
        raise EstructuraNoReconocida("falta metadata.json de la curva de oferta")
    if meta.get("version_esquema") != VERSION_META:
        raise EstructuraNoReconocida(f"metadata con esquema {meta.get('version_esquema')!r}")
    if meta.get("filas") != len(t):
        raise EstructuraNoReconocida("metadata y parquet no coinciden en filas")
    pares = {(str(f), str(v)) for f, v in t[["fecha_operacion", "version_id"]].drop_duplicates().itertuples(index=False)}
    meta_pares = {(f, v) for f, vs in meta.get("versiones_por_dia", {}).items() for v in vs}
    if pares != meta_pares:
        raise EstructuraNoReconocida("metadata y parquet no coinciden en fechas y versiones")
    ruta = Path(archivo or ARCHIVO_PRIVADO)
    if meta.get("sha256_parquet") and ruta.is_file() and \
            hashlib.sha256(ruta.read_bytes()).hexdigest() != meta["sha256_parquet"]:
        raise EstructuraNoReconocida("la huella del parquet no coincide con metadata")
    return True


def frescura(meta, fecha_seleccionada=None, ahora=None):
    """Texto de estado de la curva, separado del POE: datos al, extracción, versiones, rechazos y degradación."""
    if not meta:
        return "Curva de oferta sin metadata de frescura: no se puede acreditar su actualización."
    from datetime import datetime
    gen = datetime.fromisoformat(meta["generado_ts"]) if meta.get("generado_ts") else None
    ahora = ahora or (datetime.now(gen.tzinfo) if gen else None)
    partes = [f"Curva de oferta: operación {meta.get('desde')} a {meta.get('hasta')} "
              f"({meta.get('dias')} días, {meta.get('versiones')} versiones)"]
    if gen:
        horas = (ahora - gen).total_seconds() / 3600 if ahora else None
        partes.append(f"extraída {gen:%Y-%m-%d %H:%M}" + (f" (hace {horas:,.0f} h)" if horas is not None else ""))
    if fecha_seleccionada is not None:
        partes.append(f"mostrando {fecha_seleccionada}")
    rech = meta.get("rechazos") or []
    if rech:
        sust = sum(1 for r in rech if r.get("sustituida_por_revision_anterior"))
        partes.append(f"{len(rech)} archivos rechazados ({sust} sustituidos por su revisión anterior válida)")
    estado = meta.get("estado")
    if estado == "conservado":
        partes.append(f"**se muestra la última curva válida**: {meta.get('motivo_degradacion')} "
                      f"(intento {meta.get('ultimo_intento_ts')})")
    elif estado == "parcial":
        partes.append("**cobertura parcial**: faltan versiones rechazadas")
    return " · ".join(partes) + "."


def leer_privado(archivo=None, entorno=None):
    """Lee el archivo gt-oferta-1 y rechaza una estructura distinta (columnas faltantes).

    Fuera del modo local (GT_CURVA_OFERTA=1) solo acepta la versión anónima: un archivo con Nemo o nombres
    nunca se muestra en la app pública.
    """
    entorno = os.environ if entorno is None else entorno
    t = pd.read_parquet(archivo or ARCHIVO_PRIVADO)
    faltan = [c for c in COLUMNAS_OFERTA if c not in t.columns]
    if faltan:
        raise EstructuraNoReconocida(f"el archivo no cumple {VERSION_CONTRATO}; faltan columnas: {faltan}")
    if entorno.get(VARIABLE_ACTIVACION) != "1" and not es_anonima(t):
        raise EstructuraNoReconocida("el archivo trae Nemo o nombres; la app pública solo muestra la versión anónima")
    return t


def disponible(entorno=None, archivo=None):
    """La vista aparece si existe el archivo (publicado por pml-bot en gt/oferta/). GT_CURVA_OFERTA=0 la apaga.

    GT_CURVA_OFERTA=1 es el modo local: admite el archivo privado con nombres (ver `leer_privado`).
    """
    entorno = os.environ if entorno is None else entorno
    return entorno.get(VARIABLE_ACTIVACION) != "0" and Path(archivo or ARCHIVO_PRIVADO).is_file()


# ------------------------------------------------------------------ gráfica

def grafica(curva, demanda_mw=None, marginal_id=None, titulo_precio="CVG (USD/MWh)", contexto=None,
            dominio_x=None, dominio_y=None, alto=460):
    """Marimekko: rectángulo por bloque de x0 a x1 (MW acumulados, eje lineal) y de 0 al precio (negativos bajo cero).

    Bajo el eje, una franja fuera de la escala de precios identifica la tecnología de cada bloque, para que los de
    costo 0 (altura exactamente 0, sin altura ficticia) sigan visibles y con tooltip. `contexto` agrega al tooltip
    banda, versión y fuente. La línea de demanda es opcional; la unidad marginal oficial se resalta si se indica.
    `dominio_x` / `dominio_y` fijan escalas comunes al comparar versiones. `alto` es el total de la figura (Streamlit
    ajusta el área de precios dentro de él, descontando ejes y leyenda).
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
    if "nombre" in d.columns and d["nombre"].notna().any():   # la versión anónima (HID-01…) no trae nombres
        tip.insert(1, alt.Tooltip("nombre:N", title="Central"))
    tip += [alt.Tooltip(f"{k}:N", title=k.capitalize()) for k in (contexto or {})]
    esc_x = alt.Scale(zero=True, nice=False, domain=list(dominio_x)) if dominio_x else alt.Scale(zero=True, nice=False)
    esc_y = alt.Scale(domain=list(dominio_y)) if dominio_y else alt.Undefined
    # Eje X desplazado hacia abajo para dejar sitio a la franja de tecnología entre el área de precios y el eje.
    x = alt.X("x0:Q", title="MW acumulados", scale=esc_x, axis=alt.Axis(offset=16))
    presentes = sorted(d["tecnologia"].unique())
    rango = [COLORES_TECNOLOGIA.get(t, COLORES_TECNOLOGIA[TECNOLOGIA_DESCONOCIDA]) for t in presentes]
    color = alt.Color("tecnologia:N", title="Tecnología", legend=alt.Legend(orient="bottom"),
                      scale=alt.Scale(domain=presentes, range=rango))
    capas = [alt.Chart(d).mark_rect(opacity=.85, clip=True).encode(
        x=x, x2="x1:Q", y=alt.Y("base:Q", title=titulo_precio, scale=esc_y), y2="precio:Q", color=color, tooltip=tip,
        stroke=alt.condition("datum.marginal", alt.value("#16262D"), alt.value("#F4F3EF")),  # v0.12.0 muro claro
        strokeWidth=alt.condition("datum.marginal", alt.value(2), alt.value(.5))),
        # Franja fuera de la escala de precios (en píxeles bajo el área): bloques a costo 0 visibles y con tooltip.
        alt.Chart(d).mark_rect().encode(x=x, x2="x1:Q", y=alt.value({"expr": "height + 3"}),
                                         y2=alt.value({"expr": "height + 13"}), color=color,
                                         tooltip=tip)]
    if demanda_mw is not None:
        capas.append(alt.Chart(pd.DataFrame({"x0": [demanda_mw]})).mark_rule(strokeDash=[4, 3]).encode(x="x0:Q"))
    # Una sola vista (no vconcat) para que el ancho «stretch» de Streamlit no desborde la tarjeta.
    return alt.layer(*capas).properties(height=alto)
