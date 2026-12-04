"""v0.11.1 · Franja superior «central y orquesta»: archivos servidos desde static/ y referenciados por la app."""
import re
import tomllib
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]


class TestFranja(unittest.TestCase):
    def test_static_serving_activo(self):
        config = tomllib.loads((RAIZ / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
        self.assertTrue(config["server"]["enableStaticServing"])

    def test_imagenes_existen_y_son_ligeras(self):
        fuente = (RAIZ / "app.py").read_text(encoding="utf-8")
        rutas = set(re.findall(r"app/static/([\w.-]+\.webp)", fuente))
        self.assertEqual(rutas, {"central-orquesta-800.webp", "central-orquesta-1600.webp"})
        for nombre in rutas:
            archivo = RAIZ / "static" / nombre
            self.assertTrue(archivo.is_file(), nombre)
            self.assertLess(archivo.stat().st_size, 150_000, nombre)

    def test_franja_decorativa(self):
        fuente = (RAIZ / "app.py").read_text(encoding="utf-8")
        self.assertIn('<div class="franja" aria-hidden="true"><img alt=""', fuente)
        self.assertIn("st.html(ESTILOS)\nfranja()\n", fuente)

    def test_cabecera_hasta_el_ticker(self):
        """v0.11.2 · El script mide hasta el ticker y va en el mismo bloque que ALTO_BARRA_JS. Sin etiquetas HTML en
        sus comentarios: un «<html>» dentro del script hace que Streamlit descarte el bloque entero."""
        import re as _re
        fuente = (RAIZ / "app.py").read_text(encoding="utf-8")
        script = _re.search(r'CABECERA_JS = """<script>(.*?)</script>"""', fuente, _re.S).group(1)
        self.assertIn("--alto-cabecera", script)
        self.assertIn(".st-key-ticker", script)
        self.assertNotRegex(script, r"<[a-zA-Z/]")
        self.assertIn('ALTO_BARRA_JS.replace("</script>", "") + CABECERA_JS.replace("<script>", "")', fuente)
        self.assertIn("height:var(--alto-cabecera", fuente)


if __name__ == "__main__":
    unittest.main()
