"""GT v0.2 · Curva de oferta (Marimekko). Solo datos sintéticos: ningún dato del AMM en el repositorio."""
import math
import os
import shutil
import sys
import tempfile
import unittest
from datetime import date, timedelta
from pathlib import Path
from unittest import mock

import pandas as pd

import gt_curva as gc

RAIZ = Path(__file__).resolve().parents[1]


def ofertas(ids, mw, precio):
    return pd.DataFrame({"id": ids, "mw": mw, "precio": precio})


class CasoBase(unittest.TestCase):
    """MW [100, 50, 0, 200] / precio [0, 0, 100, 75] → 350 MW; 150 MW a 0; 200 MW a 75; sin banda para 0 MW."""

    def setUp(self):
        self.c = gc.construir_curva(ofertas(["A", "B", "C", "D"], [100, 50, 0, 200], [0, 0, 100, 75]))

    def test_total(self):
        self.assertEqual(self.c.mw_total, 350)

    def test_escalones(self):
        self.assertEqual(gc.resumen(self.c)["por_precio"], [(0.0, 150.0), (75.0, 200.0)])

    def test_cero_mw_sin_banda(self):
        self.assertNotIn("C", list(self.c.bloques["id"]))
        self.assertEqual(self.c.excluidas.to_dict("records"), [{"id": "C", "mw": 0.0, "precio": 100.0, "motivo": "sin_mw"}])

    def test_orden_y_acumulados(self):
        b = self.c.bloques
        self.assertEqual(list(b["id"]), ["A", "B", "D"])
        self.assertEqual(list(b["x0"]), [0, 100, 150])
        self.assertEqual(list(b["x1"]), [100, 150, 350])

    def test_lista_igual_a_grafica(self):
        datos = self.c.bloques
        self.assertAlmostEqual(float((datos["x1"] - datos["x0"]).sum()), float(datos["mw"].sum()))
        self.assertAlmostEqual(float(datos["x1"].max()), self.c.mw_total)

    def test_cobertura_por_separado(self):
        r = gc.resumen(self.c)
        self.assertEqual((r["mw_costo_cero"], r["sin_mw"], r["faltantes"], r["mw_negativo"]), (150, 1, 0, 0))

    def test_lista_conserva_excluidos(self):
        l = gc.lista(self.c)
        self.assertEqual(list(l["id"]), ["A", "B", "D", "C"])
        self.assertEqual(l.iloc[-1]["motivo"], "sin_mw")
        self.assertAlmostEqual(float(l.loc[l["motivo"] == "", "mw"].sum()), self.c.mw_total)

    def test_costo_cero_sin_altura_ficticia(self):
        ceros = self.c.bloques[self.c.bloques["precio"] == 0]
        self.assertEqual(list(ceros["precio"]), [0, 0])
        self.assertEqual(float((ceros["x1"] - ceros["x0"]).sum()), 150)

    def test_precio_en(self):
        self.assertEqual(gc.precio_en(self.c, 120), 0)
        self.assertEqual(gc.precio_en(self.c, 150), 0)
        self.assertEqual(gc.precio_en(self.c, 150.1), 75)
        self.assertIsNone(gc.precio_en(self.c, 351))


class Reglas(unittest.TestCase):
    def test_proporcionalidad(self):
        b = gc.construir_curva(ofertas(["X", "Y"], [400, 50], [10, 20])).bloques
        anchos = (b["x1"] - b["x0"]).tolist()
        self.assertEqual(anchos[0] / anchos[1], 8)

    def test_precios_negativos(self):
        b = gc.construir_curva(ofertas(["P", "N"], [10, 5], [3, -20])).bloques
        self.assertEqual(list(b["id"]), ["N", "P"])
        self.assertEqual(b.iloc[0]["precio"], -20)

    def test_empates_por_id_sin_depender_del_orden(self):
        a = gc.construir_curva(ofertas(["Z", "M", "A"], [1, 2, 3], [5, 5, 5])).bloques
        b = gc.construir_curva(ofertas(["A", "Z", "M"], [3, 1, 2], [5, 5, 5])).bloques
        self.assertEqual(list(a["id"]), ["A", "M", "Z"])
        pd.testing.assert_frame_equal(a, b)

    def test_faltantes_no_se_imputan(self):
        c = gc.construir_curva(ofertas(["A", "B", "C"], [10, None, 5], [1, 2, float("nan")]))
        self.assertEqual(list(c.bloques["id"]), ["A"])
        self.assertEqual(c.mw_total, 10)
        self.assertEqual(dict(zip(c.excluidas["id"], c.excluidas["motivo"])), {"B": "faltante", "C": "sin_costo"})

    def test_texto_no_numerico_es_faltante(self):
        c = gc.construir_curva(ofertas(["A", "B"], [10, "IN"], [1, 2]))
        self.assertEqual(c.excluidas.iloc[0]["motivo"], "faltante")

    def test_mw_negativo_invalido(self):
        c = gc.construir_curva(ofertas(["A", "B"], [10, -5], [1, 2]))
        self.assertEqual(c.excluidas.iloc[0]["motivo"], "mw_negativo")
        self.assertEqual(c.mw_total, 10)

    def test_ids_duplicados(self):
        with self.assertRaises(ValueError):
            gc.construir_curva(ofertas(["A", "A"], [1, 2], [1, 2]))

    def test_columnas(self):
        with self.assertRaises(KeyError):
            gc.construir_curva(pd.DataFrame({"id": ["A"], "mw": [1]}))

    def test_vacia(self):
        c = gc.construir_curva(ofertas([], [], []))
        self.assertEqual(c.mw_total, 0)
        self.assertIsNone(gc.precio_en(c, 1))

    def test_demanda_invalida(self):
        c = gc.construir_curva(ofertas(["A"], [1], [1]))
        for v in (-1, math.nan, None):
            with self.assertRaises(ValueError):
                gc.precio_en(c, v)


# Etiquetas con la forma de la hoja LDM (sintéticas): las horas se leen de la etiqueta, no del código.
ETIQUETAS = ("DEMANDA MÍNIMA_00:00_05:59", "DEMANDA MEDIA_06:00_09:59", "DEMANDA MÁXIMA_10:00_12:59",
             "DEMANDA MEDIA_13:00_17:59", "DEMANDA MÁXIMA_18:00_20:59", "DEMANDA MEDIA_21:00_22:59",
             "DEMANDA MINIMA_23:00_23:59")


class BandasYVersiones(unittest.TestCase):
    def test_bandas_cubren_24_horas_sin_traslape(self):
        bandas = gc.bandas_de(reversed(ETIQUETAS))
        horas = [h for _, r in bandas for h in r]
        self.assertEqual(horas, list(range(24)))
        self.assertEqual(gc.banda_de_hora(0, bandas), gc.banda_de_hora(5, bandas))
        self.assertNotEqual(gc.banda_de_hora(5, bandas), gc.banda_de_hora(6, bandas))
        self.assertEqual(gc.banda_de_hora(23, bandas), "DEMANDA MINIMA_23:00_23:59")
        for malo in (-1, 24, 1.5, True):
            with self.assertRaises(ValueError):
                gc.banda_de_hora(malo, bandas)

    def test_otra_estructura_de_bandas_se_lee_del_archivo(self):
        bandas = gc.bandas_de(["BAJA_00:00_11:59", "ALTA_12:00_23:59"])
        self.assertEqual(gc.banda_de_hora(19, bandas), "ALTA_12:00_23:59")

    def test_estructura_no_reconocida_se_rechaza(self):
        for malas in (ETIQUETAS[:-1],                                     # hueco en la hora 23
                      ETIQUETAS + ("PUNTA_19:00_19:59",),                 # traslape
                      ETIQUETAS[:-1] + ("DEMANDA MINIMA 23 h",),          # sin horas legibles
                      ETIQUETAS[:-1] + ("X_23:30_23:59",)):               # media hora
            with self.assertRaises(gc.EstructuraNoReconocida):
                gc.bandas_de(malas)

    def _tabla(self):
        f = date(2030, 1, 2)
        filas = []
        for v, ts, mw_b in (("WEB", "2030-01-01T20:00Z", 50), ("V1", "2030-01-02T03:00Z", 80)):
            for banda in ETIQUETAS:
                filas += [dict(fecha_operacion=f, version_id=v, emitido_ts=pd.Timestamp(ts), banda=banda, id="A",
                               mw_disponible=100.0, precio_nodo_usd_mwh=10.0),
                          dict(fecha_operacion=f, version_id=v, emitido_ts=pd.Timestamp(ts), banda=banda, id="B",
                               mw_disponible=float(mw_b), precio_nodo_usd_mwh=20.0)]
        return f, pd.DataFrame(filas)

    def test_cambio_de_version(self):
        f, t = self._tabla()
        self.assertEqual(gc.versiones(t, f), ["WEB", "V1"])
        totales = {}
        for v in ("WEB", "V1"):
            sel = gc.seleccionar(t, f, 19, v)
            self.assertEqual(len(sel), 2)
            c = gc.construir_curva(sel, mw="mw_disponible", precio="precio_nodo_usd_mwh")
            totales[v] = c.mw_total
        self.assertEqual(totales, {"WEB": 150, "V1": 180})

    def test_vigente_al_corte(self):
        f, t = self._tabla()
        self.assertIsNone(gc.vigente(t, f, pd.Timestamp("2030-01-01T19:00Z")))
        self.assertEqual(gc.vigente(t, f, pd.Timestamp("2030-01-01T23:00Z")), "WEB")
        self.assertEqual(gc.vigente(t, f, pd.Timestamp("2030-01-02T03:00Z")), "V1")

    def test_activacion_por_archivo(self):
        self.assertFalse(gc.disponible(entorno={}, archivo="/no/existe.parquet"))
        self.assertFalse(gc.disponible(entorno={gc.VARIABLE_ACTIVACION: "1"}, archivo="/no/existe.parquet"))
        with tempfile.NamedTemporaryFile(suffix=".parquet") as f:
            self.assertTrue(gc.disponible(entorno={}, archivo=f.name))
            self.assertFalse(gc.disponible(entorno={gc.VARIABLE_ACTIVACION: "0"}, archivo=f.name))


class Clasificacion(unittest.TestCase):
    """P0: cada bloque se clasifica con evidencia de la fuente; nada se asume por omisión."""

    def setUp(self):
        self.t = gc.clasificar(
            ["U1", "U2", "AGR", "AGT", "INT", "RARO", "AGR2", "DOBLE"],
            unidades_programa={"U1", "U2", "AGR-1", "AGR-2", "AGR2-1", "DOBLE"},
            interconexiones={"INT", "DOBLE"},
            agregados={"AGR": ("AGR-1", "AGR-2"), "AGR2": ("AGR2-1", "U1")},
            agentes={"AGT"}).set_index("id")

    def test_tipos(self):
        self.assertEqual(self.t["tipo_bloque"].to_dict(), {
            "U1": gc.GENERACION_NACIONAL, "U2": gc.GENERACION_NACIONAL, "AGR": gc.GENERACION_NACIONAL,
            "AGT": gc.OFERTA_COMERCIAL, "INT": gc.INTERCONEXION, "RARO": gc.INDETERMINADO,
            "AGR2": gc.INDETERMINADO,   # su unidad U1 también es bloque LDM: contarla sumaría dos veces
            "DOBLE": gc.INDETERMINADO})  # interconexión y unidad a la vez: contradictorio

    def test_trazable(self):
        self.assertIn("2 unidades", self.t.loc["AGR", "fuente_clasificacion"])
        self.assertIn("contradictoria", self.t.loc["DOBLE", "fuente_clasificacion"])
        self.assertIn("doble conteo", self.t.loc["AGR2", "fuente_clasificacion"])

    def test_agente_no_es_importacion(self):
        t = gc.clasificar(["AGT"], unidades_programa=set(), agentes={"AGT"})
        self.assertNotEqual(t.iloc[0]["tipo_bloque"], gc.INTERCONEXION)

    def test_agregado_sin_unidades_verificadas(self):
        t = gc.clasificar(["AGR"], unidades_programa={"AGR-1"}, agregados={"AGR": ("AGR-1", "AGR-9")})
        self.assertEqual(t.iloc[0]["tipo_bloque"], gc.INDETERMINADO)


def ofertas_tipadas():
    """Nacional 100+50 (una a costo 0) + agregado 80 con dos hijas 40+40 + comercial 30 + interconexión 60 + ? 10."""
    return pd.DataFrame({
        "id":          ["N1", "N2", "AGR", "AGR-1", "AGR-2", "COM", "INT", "IND", "NC"],
        "mw":          [100, 50, 80, 40, 40, 30, 60, 10, 25],
        "precio":      [20, 0, 40, 40, 40, 10, 5, 1, None],
        "tipo_bloque": [gc.GENERACION_NACIONAL] * 5 + [gc.OFERTA_COMERCIAL, gc.INTERCONEXION, None,
                                                        gc.GENERACION_NACIONAL],
        "agregado_de": [None, None, None, "AGR", "AGR", None, None, None, None],
        "carga_parcial": [False, False, True, False, False, False, False, False, False]})


class AlcanceYDobleConteo(unittest.TestCase):
    def test_nacional_sin_comercial_ni_interconexion_ni_hijas(self):
        c = gc.construir_curva(ofertas_tipadas(), alcance="nacional")
        self.assertEqual(list(c.bloques["id"]), ["N2", "N1", "AGR"])
        self.assertEqual(c.mw_total, 230)
        m = dict(zip(c.excluidas["id"], c.excluidas["motivo"]))
        self.assertEqual(m, {"AGR-1": "incluida_en_agregado", "AGR-2": "incluida_en_agregado",
                             "COM": "fuera_de_alcance", "INT": "fuera_de_alcance", "IND": "fuera_de_alcance",
                             "NC": "sin_costo"})

    def test_ldm_completa_tampoco_suma_agregado_e_hijas(self):
        c = gc.construir_curva(ofertas_tipadas(), alcance="ldm_completa")
        self.assertNotIn("AGR-1", set(c.bloques["id"]))
        self.assertEqual(c.mw_total, 230 + 30 + 60 + 10)

    def test_hijas_cuentan_si_el_agregado_no_es_elegible(self):
        o = ofertas_tipadas()
        o.loc[o["id"] == "AGR", "mw"] = 0
        c = gc.construir_curva(o, alcance="nacional")
        self.assertEqual(c.mw_total, 150 + 80)
        self.assertIn("AGR-1", set(c.bloques["id"]))

    def test_tipo_desconocido_es_indeterminado(self):
        o = ofertas_tipadas().assign(tipo_bloque=lambda d: d["tipo_bloque"].replace(gc.OFERTA_COMERCIAL, "importacion"))
        c = gc.construir_curva(o, alcance="nacional")
        self.assertEqual(c.excluidas.set_index("id").loc["COM", "tipo_bloque"], gc.INDETERMINADO)

    def test_alcance_exige_tipo(self):
        with self.assertRaises(KeyError):
            gc.construir_curva(ofertas(["A"], [1], [1]), alcance="nacional")
        with self.assertRaises(ValueError):
            gc.construir_curva(ofertas_tipadas(), alcance="todo")

    def test_ids_ausentes_no_son_bloques(self):
        c = gc.construir_curva(ofertas(["A", None, "  ", float("nan")], [10, 5, 5, 5], [1, 1, 1, 1]))
        self.assertEqual(list(c.bloques["id"]), ["A"])
        self.assertEqual(list(c.excluidas["motivo"]), ["id_ausente"] * 3)

    def test_vacia_con_alcance(self):
        c = gc.construir_curva(ofertas_tipadas().iloc[0:0], alcance="nacional")
        r = gc.resumen(c)
        self.assertEqual((r["mw_total"], r["mw_elegibles"], r["cobertura"]), (0, 0, None))


class ResumenCobertura(unittest.TestCase):
    def test_mw_sin_costo_y_cobertura(self):
        r = gc.resumen(gc.construir_curva(ofertas_tipadas(), alcance="nacional"))
        self.assertEqual((r["mw_dibujados"], r["mw_sin_costo"], r["mw_elegibles"]), (230, 25, 255))
        self.assertAlmostEqual(r["cobertura"], 230 / 255)
        self.assertEqual(r["mw_costo_cero"], 50)
        self.assertEqual(r["fuera_de_alcance"], {gc.INDETERMINADO: {"bloques": 1, "mw": 10.0},
                                                 gc.INTERCONEXION: {"bloques": 1, "mw": 60.0},
                                                 gc.OFERTA_COMERCIAL: {"bloques": 1, "mw": 30.0}})
        self.assertEqual(r["motivos"]["incluida_en_agregado"], {"bloques": 2, "mw": 80.0})
        self.assertEqual(r["carga_parcial"], {"bloques": 1, "mw": 80.0})

    def test_mw_faltante_cuenta_cero(self):
        r = gc.resumen(gc.construir_curva(ofertas(["A", "B"], [10, None], [1, 2])))
        self.assertEqual(r["motivos"]["faltante"], {"bloques": 1, "mw": 0.0})
        self.assertEqual(r["mw_elegibles"], 10)


class Comparacion(unittest.TestCase):
    def test_dominio_comun_y_delta_por_nivel(self):
        a = gc.construir_curva(ofertas(["A", "B"], [100, 50], [10, 20]))
        b = gc.construir_curva(ofertas(["A", "B", "C"], [100, 80, 20], [10, 20, -5]))
        r = gc.comparar(a, b)
        self.assertEqual(r["dominio_x"], (0.0, 200.0))
        self.assertEqual(r["dominio_y"], (-5.0, 20.0))
        self.assertEqual(r["delta_total"], 50)
        self.assertEqual(r["niveles"].to_dict("records"), [
            {"precio": -5.0, "mw_base": 0.0, "mw_revisada": 20.0, "delta_mw": 20.0},
            {"precio": 10.0, "mw_base": 100.0, "mw_revisada": 100.0, "delta_mw": 0.0},
            {"precio": 20.0, "mw_base": 50.0, "mw_revisada": 80.0, "delta_mw": 30.0}])

    def test_curvas_vacias(self):
        v = gc.construir_curva(ofertas([], [], []))
        self.assertEqual(gc.comparar(v, v)["dominio_y"], (0.0, 1.0))

    def test_grafica_con_dominio_fijo(self):
        try:
            import altair  # noqa: F401
        except ImportError:
            self.skipTest("altair no instalado")
        a = gc.construir_curva(ofertas(["A"], [100], [10]))
        spec = gc.grafica(a, dominio_x=(0, 300), dominio_y=(-5, 40)).to_dict()
        capa = spec["layer"][0]["encoding"]
        self.assertEqual(capa["x"]["scale"]["domain"], [0, 300])
        self.assertEqual(capa["y"]["scale"]["domain"], [-5, 40])


class Anonima(unittest.TestCase):
    """Versión pública con etiquetas por tecnología (HID-01, TER-07…): sin columna ni tooltip de nombre."""

    def setUp(self):
        self.c = gc.construir_curva(pd.DataFrame({"id": ["HID-01", "TER-07"], "nombre": [None, None],
                                                  "tecnologia": ["Turbinas Hidráulicas", "Turbinas De Vapor"],
                                                  "mw": [100, 50], "precio": [0, 80]}))

    def test_lista_sin_nombre(self):
        self.assertNotIn("nombre", gc.lista(self.c).columns)
        self.assertEqual(list(gc.lista(self.c)["id"]), ["HID-01", "TER-07"])

    def test_tooltip_sin_central(self):
        try:
            import altair  # noqa: F401
        except ImportError:
            self.skipTest("altair no instalado")
        titulos = [t.get("title") for t in gc.grafica(self.c).to_dict()["layer"][0]["encoding"]["tooltip"]]
        self.assertNotIn("Central", titulos)
        self.assertIn("Bloque", titulos)


class Grafica(unittest.TestCase):
    def test_un_rectangulo_por_bloque(self):
        try:
            import altair  # noqa: F401
        except ImportError:
            self.skipTest("altair no instalado")
        c = gc.construir_curva(ofertas(["A", "B", "C", "D"], [100, 50, 0, 200], [0, 0, 100, 75]))
        spec = gc.grafica(c, demanda_mw=120, marginal_id="D").to_dict()
        datos = [v for v in spec["datasets"].values() if v and "x1" in v[0]][0]
        self.assertEqual(len(datos), 3)
        self.assertEqual({r["tecnologia"] for r in datos}, {gc.TECNOLOGIA_DESCONOCIDA})
        self.assertAlmostEqual(sum(r["x1"] - r["x0"] for r in datos), 350)


def tabla_privada(fecha=date(2030, 1, 2)):
    """Archivo gt-oferta-1 sintético: dos versiones (WEB, V1), 7 bandas, bloques de los cuatro tipos."""
    filas = []
    for v, ts, mw_b in (("WEB", "2030-01-01T20:00Z", 50.0), ("V1", "2030-01-02T03:00Z", 80.0)):
        for banda in ETIQUETAS:
            for i, mw, cvg, tipo, padre in (("A", 100.0, 0.0, gc.GENERACION_NACIONAL, None),
                                            ("B", mw_b, 20.0, gc.GENERACION_NACIONAL, None),
                                            ("B-1", mw_b, 20.0, gc.GENERACION_NACIONAL, "B"),
                                            ("C", 30.0, 10.0, gc.OFERTA_COMERCIAL, None),
                                            ("I", 60.0, 5.0, gc.INTERCONEXION, None),
                                            ("S", 25.0, None, gc.GENERACION_NACIONAL, None)):
                filas.append(dict(fecha_operacion=fecha, version_id=v, emitido_ts=pd.Timestamp(ts), banda=banda, id=i,
                                  nombre=f"Central {i}", tecnologia="Sintética", mw_disponible=mw, cvg_usd_mwh=cvg,
                                  fpne=1.0, precio_nodo_usd_mwh=cvg, tipo_bloque=tipo, fuente_clasificacion="prueba",
                                  agregado_de=padre, carga_parcial=False))
    return pd.DataFrame(filas)


try:
    import pyarrow  # noqa: F401
    from streamlit.testing.v1 import AppTest
    HAY_ST = True
except ImportError:
    HAY_ST = False


@unittest.skipUnless(HAY_ST, "requiere streamlit y pyarrow")
class FuentePrivada(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.archivo = self.tmp / "curva_oferta.parquet"
        tabla_privada().to_parquet(self.archivo, index=False)

    def tearDown(self):
        shutil.rmtree(self.tmp)

    def test_lee_y_rechaza_otra_estructura(self):
        local = {gc.VARIABLE_ACTIVACION: "1"}
        self.assertEqual(len(gc.leer_privado(self.archivo, entorno=local)), 2 * 7 * 6)
        tabla_privada().drop(columns=["tipo_bloque"]).to_parquet(self.archivo, index=False)
        with self.assertRaises(gc.EstructuraNoReconocida):
            gc.leer_privado(self.archivo, entorno=local)

    def test_publica_solo_anonima(self):
        with self.assertRaises(gc.EstructuraNoReconocida):   # trae «A», «B-1» y nombres: no es la versión anónima
            gc.leer_privado(self.archivo, entorno={})
        t = tabla_privada()
        t["id"] = t["id"].map({"A": "HID-01", "B": "TER-07", "B-1": "TER-08", "C": "COM-01", "I": "INT-01",
                               "S": "SOL-02"})
        t["nombre"] = None
        t["agregado_de"] = None
        t["fuente_clasificacion"] = "PROGRAMA: columna de unidad (solar)"   # frase que genera el parser
        t.to_parquet(self.archivo, index=False)
        self.assertTrue(gc.es_anonima(gc.leer_privado(self.archivo, entorno={})))
        t.loc[0, "nombre"] = "CENTRAL REAL"
        t.to_parquet(self.archivo, index=False)
        with self.assertRaises(gc.EstructuraNoReconocida):
            gc.leer_privado(self.archivo, entorno={})

    def test_huella_cambia_al_reescribir(self):
        antes = gc.huella(self.archivo)
        tabla_privada().iloc[:-1].to_parquet(self.archivo, index=False)
        self.assertNotEqual(gc.huella(self.archivo), antes)


@unittest.skipUnless(HAY_ST, "requiere streamlit y pyarrow")
class AppCurva(unittest.TestCase):
    """Recorrido de la tarjeta con la fuente privada sintética: reruns, hora, versión, altura, alcance, comparación."""

    def setUp(self):
        sys.path.insert(0, str(RAIZ / "tests"))
        import test_gt as tg
        import gt_datos as gd
        import streamlit as st
        self.tmp = Path(tempfile.mkdtemp())
        dias = {date(2026, 1, 1) + timedelta(days=i): [100.0] * 24 for i in range(30)}
        tg.escribir_paquete(self.tmp / "gt", tg.horario(dias))
        tabla_privada().to_parquet(self.tmp / "curva_oferta.parquet", index=False)
        self.parches = [mock.patch.object(gd, "GT_DIR", self.tmp / "gt"),
                        mock.patch.object(gc, "ARCHIVO_PRIVADO", self.tmp / "curva_oferta.parquet"),
                        mock.patch.dict(os.environ, {gc.VARIABLE_ACTIVACION: "1"})]
        for p in self.parches:
            p.start()
        st.cache_data.clear()

    def tearDown(self):
        for p in self.parches:
            p.stop()
        shutil.rmtree(self.tmp)

    def captions(self, at):
        return " ".join(c.value for c in at.caption)

    def test_recorrido(self):
        at = AppTest.from_file(str(RAIZ / "gt_app.py"), default_timeout=30).run()
        self.assertFalse(at.exception)
        # Nacional, V1, 19 h: A 100 + B 80 dibujados (B-1 dentro de B), S 25 sin costo; C e I fuera.
        t = self.captions(at)
        self.assertIn("dibujados 180.0", t)
        self.assertIn("sin costo 25.0 MW", t)
        self.assertIn("interconexion: 1 bloques, 60.0 MW", t)
        self.assertIn("oferta comercial: 1 bloques, 30.0 MW", t)
        at.selectbox(key="mo_version").select("WEB").run()
        self.assertIn("dibujados 150.0", self.captions(at))
        at.selectbox(key="mo_hora").select(3).run()
        self.assertIn("DEMANDA MÍNIMA_00:00_05:59", self.captions(at))
        at.selectbox(key="mo_precio").select("precio_nodo_usd_mwh").run()
        at.selectbox(key="mo_alcance").select("ldm_completa").run()
        self.assertFalse(at.exception)
        self.assertIn("dibujados 240.0", self.captions(at))
        at.selectbox(key="mo_version").select("V1").run()
        at.toggle(key="mo_comparar").set_value(True).run()
        self.assertFalse(at.exception)
        self.assertEqual(at.selectbox(key="mo_base").value, "WEB")
        textos = " ".join(m.value for m in at.markdown)
        self.assertIn("total +30.0 MW", textos)
        import json
        specs = [json.loads(e.proto.spec) for e in at.get("vega_lite_chart")]
        merito = [sp for sp in specs if sp.get("layer") and sp["layer"][0]["encoding"].get("x2")]
        self.assertEqual(len(merito), 2)   # base y revisada, con el mismo dominio X (0 → mayor total) y Y
        dominios = [sp["layer"][0]["encoding"]["x"]["scale"]["domain"] for sp in merito]
        self.assertEqual(dominios, [[0.0, 270.0], [0.0, 270.0]])   # WEB 240, V1 270 en LDM completa


@unittest.skipUnless(HAY_ST, "requiere streamlit y pyarrow")
class AppPublica(AppCurva):
    """Sin GT_CURVA_OFERTA: la app pública muestra solo la versión anónima y rechaza un archivo con nombres."""

    def setUp(self):
        super().setUp()
        self.parches[2].stop()
        self.parches[2] = mock.patch.dict(os.environ, {}, clear=False)
        self.parches[2].start()
        os.environ.pop(gc.VARIABLE_ACTIVACION, None)

    def test_recorrido(self):
        at = AppTest.from_file(str(RAIZ / "gt_app.py"), default_timeout=30).run()
        self.assertFalse(at.exception)
        self.assertTrue(any("versión anónima" in e.value for e in at.error))   # el sintético trae nombres
        t = tabla_privada()
        t["id"] = "OTR-" + t.groupby("id").ngroup().add(1).astype(str).str.zfill(2)
        t["nombre"] = None
        t["agregado_de"] = None
        t["fuente_clasificacion"] = "PROGRAMA: columna de unidad (solar)"   # frase que genera el parser
        t.to_parquet(self.tmp / "curva_oferta.parquet", index=False)
        import streamlit as st
        st.cache_data.clear()
        at = AppTest.from_file(str(RAIZ / "gt_app.py"), default_timeout=30).run()
        self.assertFalse(at.exception)
        self.assertFalse(at.error)
        self.assertIn("etiquetas anónimas", self.captions(at))


if __name__ == "__main__":
    unittest.main()


class EstructuraPublica(unittest.TestCase):
    """Guard completo de la versión pública (no solo id/nombre): columnas, frases de clasificación y formatos."""

    def tabla(self, **cambios):
        t = pd.DataFrame({"fecha_operacion": [date(2030, 1, 2)] * 2, "version_id": ["WEB", "R1_0901"],
                          "emitido_ts": [pd.Timestamp("2030-01-01T20:00Z")] * 2, "banda": ["DEMANDA MÍNIMA_00:00_23:59"] * 2,
                          "id": ["HID-01", "COM-01"], "nombre": [None, None], "tecnologia": ["Turbinas Hidráulicas", "Oferta comercial"],
                          "mw_disponible": [10.0, 5.0], "cvg_usd_mwh": [0.0, 80.0], "fpne": [1.0, 1.0],
                          "precio_nodo_usd_mwh": [0.0, 80.0], "tipo_bloque": [gc.GENERACION_NACIONAL, gc.OFERTA_COMERCIAL],
                          "fuente_clasificacion": ["PROGRAMA: columna de unidad (turbinas hidráulicas)",
                                                   "INTERCAMBIO: ofertas de oportunidad y contratos no firmes"],
                          "agregado_de": [None, None], "carga_parcial": [False, False], "archivo_sha256": ["a" * 64] * 2})
        for k, v in cambios.items():
            t[k] = v
        return t

    def test_valida(self):
        self.assertEqual(gc.problemas_publicos(self.tabla()), [])
        for tec in gc.COLORES_TECNOLOGIA:                       # todo el catálogo actual es válido
            self.assertEqual(gc.problemas_publicos(self.tabla(tecnologia=[tec, "Biomasa"])), [], tec)

    def test_rechazos(self):
        casos = {"mapa_equivalencias": ["U1", "U2"], "nombre": ["PLANTA", None], "agregado_de": ["AG", None],
                 "id": ["HID-01", "CHX-H"], "fuente_clasificacion": ["PROGRAMA: columna de unidad (x); CHX-H", None],
                 "version_id": ["WEB", "otra"], "archivo_sha256": ["a" * 64, "ruta/local.xlsx"],
                 "tecnologia": ["Turbinas Hidráulicas", "CHX-H"], "tipo_bloque": ["nacional", gc.OFERTA_COMERCIAL]}
        for col, val in casos.items():
            with self.subTest(col):
                self.assertTrue(gc.problemas_publicos(self.tabla(**{col: val})))
                self.assertFalse(gc.es_anonima(self.tabla(**{col: val})))

    def test_contradictoria_con_frases_permitidas(self):
        f = "evidencia contradictoria: PROGRAMA: columna del grupo INTERCAMBIOS; INTERCAMBIO: ofertas de oportunidad y contratos no firmes"
        self.assertEqual(gc.problemas_publicos(self.tabla(fuente_clasificacion=[f, None])), [])


class Frescura(unittest.TestCase):
    def meta(self, **kw):
        m = {"version_esquema": gc.VERSION_META, "estado": "completo", "generado_ts": "2030-01-02T14:35:00-06:00",
             "desde": "2030-01-01", "hasta": "2030-01-02", "dias": 2, "versiones": 2, "filas": 2,
             "versiones_por_dia": {"2030-01-02": ["R1_0901", "WEB"]}, "rechazos": []}
        m.update(kw)
        return m

    def test_coherencia_con_parquet(self):
        t = EstructuraPublica().tabla()
        self.assertTrue(gc.validar_metadatos(t, self.meta(), archivo="/no/existe"))
        for malo in (self.meta(filas=3), self.meta(versiones_por_dia={"2030-01-02": ["WEB"]}),
                     self.meta(version_esquema="otro")):
            with self.assertRaises(gc.EstructuraNoReconocida):
                gc.validar_metadatos(t, malo, archivo="/no/existe")
        self.assertIsNone(gc.leer_metadatos("/no/existe/metadata.json"))

    def test_texto_separado_del_poe(self):
        from datetime import datetime, timedelta, timezone
        ahora = datetime(2030, 1, 3, 14, 35, tzinfo=timezone(timedelta(hours=-6)))
        txt = gc.frescura(self.meta(rechazos=[{"fecha_operacion": "2030-01-02", "version_id": "WEB",
                                               "causa": "fecha_distinta", "sustituida_por_revision_anterior": True}]),
                          fecha_seleccionada=date(2030, 1, 1), ahora=ahora)
        self.assertIn("hace 24 h", txt)
        self.assertIn("mostrando 2030-01-01", txt)
        self.assertIn("1 archivos rechazados (1 sustituidos", txt)
        cons = gc.frescura(self.meta(estado="conservado", motivo_degradacion="la extracción de hoy no produjo filas",
                                     ultimo_intento_ts="2030-01-03T14:40:00-06:00"), ahora=ahora)
        self.assertIn("última curva válida", cons)
        self.assertIn("no se puede acreditar", gc.frescura(None))


class BandaPorVersion(unittest.TestCase):
    """Comparación entre versiones con estructuras de banda distintas: cada una con su banda, misma hora."""

    def test_misma_hora_distinta_banda(self):
        f = date(2030, 1, 2)
        filas = []
        for v, bandas in (("WEB", ("DEMANDA MÍNIMA_00:00_11:59", "DEMANDA MÁXIMA_12:00_23:59")),
                          ("V1", ("DEMANDA MÍNIMA_00:00_05:59", "DEMANDA MEDIA_06:00_23:59"))):
            for b in bandas:
                filas.append(dict(fecha_operacion=f, version_id=v, emitido_ts=pd.Timestamp("2030-01-01T20:00Z"),
                                  banda=b, id="A", mw_disponible=10.0, cvg_usd_mwh=1.0))
        t = pd.DataFrame(filas)
        a, b = gc.seleccionar(t, f, 8, "WEB"), gc.seleccionar(t, f, 8, "V1")
        self.assertEqual(a["banda"].iloc[0], "DEMANDA MÍNIMA_00:00_11:59")
        self.assertEqual(b["banda"].iloc[0], "DEMANDA MEDIA_06:00_23:59")
