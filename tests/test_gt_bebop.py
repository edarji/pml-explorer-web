"""GT · Charlie Parker's Bebop del POE (Issue #60): vista estacional del POE de Guatemala en USD/MWh.

- Datos: los acumuladores diarios salen del horario validado y concilian con `poe_diario` publicado y con la serie
  diaria (paquete real `gt/`, si está); el KPI Y vs Y−1 se recalcula a mano sobre las horas de las fechas comunes.
- Lógica pura con horarios sintéticos: Y fuera de su banda, n < 2 sin banda, huecos sin cero ni relleno, cero y
  negativos conservados, año inicial sin banda, 29 de febrero fuera, días parciales.
- Enlaces `?vista=estacional&anio=AAAA`, CSV `gt_poe_bebop_<año>.csv` y la app con un paquete gt-1 ficticio.
Las regresiones del Bebop PML/PND están en tests/test_estacional.py y tests/test_estacional_pnd.py.
"""
from datetime import date, timedelta
import io
from pathlib import Path
import shutil
import sys
import tempfile
import unittest
from unittest import mock

import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
import estacional as es  # noqa: E402
import gt_datos as gd  # noqa: E402
from test_gt import HAY_PARQUET, HAY_ST, RAIZ, escribir_paquete, horario  # noqa: E402

HAY_GT = (gd.GT_DIR / "metadata.json").is_file() and HAY_PARQUET


def fila(t, mes_dia):
    return t[t["mes_dia"] == mes_dia].iloc[0]


def tabla(precios, anio):
    a = gd.acumulados_diarios(horario(precios))
    return es.tabla(a, anio), a


@unittest.skipUnless(HAY_GT, "Sin paquete público en gt/")
class PaquetePublicado(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.p = gd.leer()
        cls.h = cls.p["poe_horario"]
        cls.a = gd.acumulados_diarios(cls.h)

    def test_concilia_con_poe_diario_y_serie_diaria(self):
        d = self.p["poe_diario"].set_index("fecha")
        a = self.a.set_index("fecha")
        self.assertEqual(list(a.index), list(d.index))
        self.assertEqual(a["horas_validas"].tolist(), d["horas_validas"].tolist())
        self.assertLess((a["promedio"] - d["promedio"]).abs().max(), 1e-9)
        lim = gd.limites(self.p["metadata"])
        s = gd.serie(self.h, lim["desde"], lim["hasta"], "diaria")
        self.assertLess((a["promedio"].to_numpy() - s["poe"].to_numpy()).__abs__().max(), 1e-9)

    def test_2026_usa_2021_a_2025_y_kpi_sobre_horas_comunes(self):
        lim = gd.limites(self.p["metadata"])
        inicio, fin = es.rango_consulta(2026, lim)
        self.assertEqual(inicio, date(2021, 1, 1))
        a = gd.acumulados_diarios(self.h, inicio, fin)
        t = es.tabla(a, 2026)
        r = es.resumen(t, a, 2026)
        self.assertEqual(r["anios_referencia"], [2021, 2022, 2023, 2024, 2025])
        self.assertTrue((t["n"] <= 5).all())
        # KPI a mano: horas de 2026 y 2025 en las mismas fechas de calendario con dato en los dos años (sin 29-feb)
        h = self.h.assign(md=pd.to_datetime(self.h["fecha"]).dt.strftime("%m-%d"),
                          anio=pd.to_datetime(self.h["fecha"]).dt.year)
        h = h[h["md"] != "02-29"]
        comunes = set(h[h["anio"] == 2026]["md"]) & set(h[h["anio"] == 2025]["md"])
        for anio, clave in ((2026, "promedio_y"), (2025, "promedio_y_1")):
            sel = h[(h["anio"] == anio) & h["md"].isin(comunes)]["poe_usd_mwh"]
            self.assertAlmostEqual(r[clave], round(sel.mean(), 2), places=2)
        self.assertEqual(r["dias_comunes"], len(comunes))

    def test_y_termina_en_el_ultimo_dia_publicado(self):
        lim = gd.limites(self.p["metadata"])
        t = es.tabla(self.a, lim["hasta"].year)
        despues = t[t["eje"].dt.strftime("%m-%d") > lim["hasta"].strftime("%m-%d")]
        self.assertTrue(despues["y"].isna().all())  # nada se completa a futuro


class LogicaPOE(unittest.TestCase):
    def test_y_fuera_de_su_propia_banda(self):
        t, _ = tabla({date(2024, 3, 5): [50.0] * 24, date(2025, 3, 5): [80.0] * 24, date(2026, 3, 5): [200.0] * 24},
                     2026)
        marzo = fila(t, "03-05")
        self.assertEqual((marzo["banda_min"], marzo["banda_max"], marzo["n"]), (50.0, 80.0, 2))  # 200 no entra
        self.assertEqual(marzo["fuera"], "arriba")

    def test_menos_de_dos_anios_sin_banda_ni_fuera(self):
        t, _ = tabla({date(2025, 3, 5): [80.0] * 24, date(2026, 3, 5): [200.0] * 24}, 2026)
        marzo = fila(t, "03-05")
        self.assertEqual(int(marzo["n"]), 1)
        self.assertTrue(pd.isna(marzo["banda_min"]))
        self.assertIsNone(marzo["fuera"])

    def test_hueco_cero_y_negativos(self):
        t, _ = tabla({date(2026, 4, 1): [10.0] * 24, date(2026, 4, 3): [0.0] * 24, date(2026, 4, 4): [-5.0] * 24},
                     2026)
        self.assertTrue(pd.isna(fila(t, "04-02")["y"]))  # sin dato: ni cero ni copia
        self.assertEqual((fila(t, "04-03")["y"], fila(t, "04-04")["y"]), (0.0, -5.0))
        tramos = es.tramos(t, "y")
        self.assertNotEqual(tramos[t["mes_dia"] == "04-01"].iloc[0], tramos[t["mes_dia"] == "04-03"].iloc[0])

    def test_anio_inicial_sin_banda_ni_anios_previos(self):
        t, _ = tabla({date(2019, 6, 1): [81.0] * 24, date(2019, 6, 2): [63.0] * 24}, 2019)
        self.assertEqual(int(t["n"].max()), 0)
        self.assertTrue(t["banda_min"].isna().all() and t["y_1"].isna().all() and t["y_2"].isna().all())

    def test_29_de_febrero_fuera_sin_desplazar_marzo(self):
        t, _ = tabla({date(2024, 2, 28): [1.0] * 24, date(2024, 2, 29): [2.0] * 24, date(2024, 3, 1): [3.0] * 24},
                     2024)
        self.assertEqual(len(t), 365)
        self.assertNotIn("02-29", set(t["mes_dia"]))
        self.assertEqual((fila(t, "02-28")["y"], fila(t, "03-01")["y"]), (1.0, 3.0))

    def test_dia_parcial_promedia_sus_horas_y_lo_dice(self):
        t, a = tabla({date(2026, 5, 1): [10.0] * 12 + [30.0] * 6}, 2026)  # 18 horas con dato
        mayo = fila(t, "05-01")
        self.assertAlmostEqual(mayo["y"], (120 + 180) / 18)
        self.assertEqual(int(mayo["horas_y"]), 18)  # el recuadro lo marca «18/24 · día parcial»
        self.assertEqual(a["suma_poe"].item(), 300.0)

    def test_suma_poe_y_promedio_sin_redondear(self):
        a = gd.acumulados_diarios(horario({date(2026, 1, 2): [1.0, 2.0, 2.0] + [None] * 21}))
        self.assertEqual((a["horas_validas"].item(), a["suma_poe"].item()), (3, 5.0))
        self.assertAlmostEqual(es.precio_diario(a).item(), 5 / 3)  # el promedio publicado, no redondeado a 2
        self.assertEqual(es.suma(a).item(), 5.0)
        with self.assertRaises(KeyError):
            es.suma(pd.DataFrame({"horas_validas": [1]}))


class EnlaceYCSV(unittest.TestCase):
    ANIOS = [2026, 2025, 2024]

    def test_leer_vista(self):
        self.assertEqual(gd.leer_vista({"vista": "estacional", "anio": "2025"}, self.ANIOS), ("estacional", 2025))
        self.assertEqual(gd.leer_vista({"vista": "estacional", "anio": "2018"}, self.ANIOS), ("estacional", None))
        self.assertEqual(gd.leer_vista({"vista": "estacional", "anio": "x"}, self.ANIOS), ("estacional", None))
        self.assertEqual(gd.leer_vista({"desde": "2026-03-01"}, self.ANIOS), ("historico", None))
        self.assertEqual(gd.leer_vista({"vista": "otra"}, self.ANIOS), ("historico", None))

    def test_escribir_url_historico_de_siempre_y_bebop(self):
        self.assertEqual(gd.escribir_url(date(2026, 3, 1), date(2026, 3, 31), "diaria"),
                         {"desde": "2026-03-01", "hasta": "2026-03-31", "resolucion": "diaria"})
        self.assertEqual(gd.escribir_url(date(2026, 3, 1), date(2026, 3, 31), "diaria", "estacional", 2026),
                         {"vista": "estacional", "anio": "2026"})

    def test_csv(self):
        t, _ = tabla({date(2025, 3, 5): [80.123] * 24, date(2024, 3, 5): [50.0] * 24,
                      date(2026, 3, 5): [200.456] * 24}, 2026)
        datos, nombre = gd.csv_bebop(t, 2026)
        self.assertEqual(nombre, "gt_poe_bebop_2026.csv")
        self.assertTrue(datos.startswith("\ufeff".encode("utf-8")))
        c = pd.read_csv(io.BytesIO(datos), encoding="utf-8-sig")
        self.assertEqual(len(c), 365)
        self.assertEqual(list(c.columns), ["fecha_calendario", "poe_usd_mwh_2026", "horas_2026", "poe_usd_mwh_2025",
                                           "poe_usd_mwh_2024", "banda_min", "banda_max", "banda_n_anios",
                                           "banda_anios", "fuera_de_banda"])
        marzo = c[c["fecha_calendario"] == "03-05"].iloc[0]
        self.assertEqual((marzo["poe_usd_mwh_2026"], marzo["horas_2026"], marzo["banda_max"], marzo["banda_n_anios"]),
                         (200.46, 24, 80.12, 2))
        self.assertTrue(pd.isna(c[c["fecha_calendario"] == "03-06"].iloc[0]["poe_usd_mwh_2026"]))


@unittest.skipUnless(HAY_ST, "requiere streamlit y pyarrow")
class App(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        dias = {date(2023, 1, 1) + timedelta(days=i): [50.0 + (i % 40)] * 24 for i in range(1426)}  # a 2026-11-26
        escribir_paquete(self.tmp, horario(dias))
        self.p = mock.patch.object(gd, "GT_DIR", self.tmp)
        self.p.start()
        import streamlit as st
        st.cache_data.clear()

    def tearDown(self):
        self.p.stop()
        shutil.rmtree(self.tmp)

    def app(self, **params):
        from streamlit.testing.v1 import AppTest
        at = AppTest.from_file(str(RAIZ / "gt_app.py"), default_timeout=60)
        for k, v in params.items():
            at.query_params[k] = v
        at.run()
        self.assertFalse(at.exception, at.exception)
        return at

    def test_enlace_bebop(self):
        at = self.app(vista="estacional", anio="2025")
        self.assertEqual(at.subheader[0].value, "Charlie Parker's Bebop · POE · 2025")
        ficha = {m.label: m.value for m in at.metric}
        self.assertEqual(ficha["Años en la banda"], "2 de 5")  # 2023 y 2024: el paquete empieza en 2023
        self.assertIn("Promedio 2025 vs 2024", ficha)
        textos = " ".join(m.value for m in at.markdown)
        self.assertIn("POE promedio diario (USD/MWh)", textos)
        self.assertIn("Banda Mín–Máx 2020–2024: 2 de 5 años con dato (2023, 2024)", textos)
        self.assertNotIn("MXN", textos)
        captions = " ".join(c.value for c in at.caption)
        self.assertIn("gt_poe_bebop_2025.csv", captions)
        self.assertIn("no un intervalo de confianza", captions)
        self.assertEqual(dict(at.query_params), {"vista": "estacional", "anio": "2025"})

    def test_anio_invalido_usa_el_mas_reciente_y_cambiar_anio(self):
        at = self.app(vista="estacional", anio="2010")
        self.assertEqual(at.subheader[0].value, "Charlie Parker's Bebop · POE · 2026")
        at.radio(key="anio_gt").set_value(2023).run()
        self.assertEqual({m.label: m.value for m in at.metric}["Años en la banda"], "0 de 5")
        self.assertEqual(at.query_params["anio"], "2023")

    def test_volver_al_historico_y_enlaces_de_siempre(self):
        at = self.app(vista="estacional", anio="2026")
        at.radio(key="vista_gt").set_value("Histórico").run()
        self.assertNotIn("vista", at.query_params)
        self.assertIn("desde", at.query_params)
        at = self.app(desde="2026-03-01", hasta="2026-03-31", resolucion="diaria")
        self.assertEqual(at.session_state.vista_gt, "Histórico")
        self.assertEqual((at.session_state.desde, at.session_state.resolucion), (date(2026, 3, 1), "diaria"))
        self.assertEqual(at.download_button[0].proto.label, "Descargar CSV · diaria")


if __name__ == "__main__":
    unittest.main()
