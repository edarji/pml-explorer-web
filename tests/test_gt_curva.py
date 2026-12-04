"""GT v0.2 · Curva de oferta (Marimekko). Solo datos sintéticos: ningún dato del AMM en el repositorio."""
import math
import unittest
from datetime import date

import pandas as pd

import gt_curva as gc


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
        self.assertEqual(sorted(c.excluidas["motivo"]), ["faltante", "faltante"])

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


class BandasYVersiones(unittest.TestCase):
    def test_bandas_cubren_24_horas_sin_traslape(self):
        horas = [h for _, r in gc.BANDAS for h in r]
        self.assertEqual(sorted(horas), list(range(24)))
        self.assertEqual(gc.banda_de_hora(0), gc.banda_de_hora(5))
        self.assertNotEqual(gc.banda_de_hora(5), gc.banda_de_hora(6))
        self.assertEqual(gc.banda_de_hora(23), "DEMANDA MINIMA_23:00_23:59")
        for malo in (-1, 24, 1.5, True):
            with self.assertRaises(ValueError):
                gc.banda_de_hora(malo)

    def _tabla(self):
        f = date(2030, 1, 2)
        filas = []
        for v, ts, mw_b in (("WEB", "2030-01-01T20:00Z", 50), ("V1", "2030-01-02T03:00Z", 80)):
            for banda, _ in gc.BANDAS:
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

    def test_activacion_apagada_por_defecto(self):
        self.assertFalse(gc.disponible(entorno={}))
        self.assertFalse(gc.disponible(entorno={gc.VARIABLE_ACTIVACION: "1"}, archivo="/no/existe.parquet"))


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


if __name__ == "__main__":
    unittest.main()
