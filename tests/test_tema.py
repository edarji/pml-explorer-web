"""v0.12.0 · «Muro abierto»: el tema es claro, sus letras existen y todo texto normal llega a 4.5:1 sobre su fondo."""
import tomllib
import unittest
from pathlib import Path

RAIZ = Path(__file__).resolve().parents[1]
TEMA = tomllib.loads((RAIZ / ".streamlit" / "config.toml").read_text(encoding="utf-8"))["theme"]


def luminancia(color):
    canales = [int(color[i:i + 2], 16) / 255 for i in (1, 3, 5)]
    r, g, b = [c / 12.92 if c <= .03928 else ((c + .055) / 1.055) ** 2.4 for c in canales]
    return .2126 * r + .7152 * g + .0722 * b


def contraste(a, b):
    claro, oscuro = sorted((luminancia(a), luminancia(b)), reverse=True)
    return (claro + .05) / (oscuro + .05)


class TestTema(unittest.TestCase):
    def test_letras_servidas_por_la_app(self):
        for letra in TEMA["fontFaces"]:
            self.assertTrue((RAIZ / letra["url"].replace("app/static/", "static/")).is_file(), letra["url"])

    def test_contraste_de_texto(self):
        muro, panel = TEMA["backgroundColor"], TEMA["secondaryBackgroundColor"]
        self.assertEqual(TEMA["base"], "light")
        pares = [(t, f) for t in (TEMA["textColor"], "#4D5B5E", TEMA["linkColor"], TEMA["redColor"], TEMA["greenColor"])
                 for f in (muro, panel)]
        pares += [("#FFFFFF", TEMA["primaryColor"]), ("#FFFFFF", TEMA["redColor"]), ("#FFFFFF", TEMA["greenColor"]),
                  ("#5E3A10", "#F0E8DC")]
        for texto, fondo in pares:
            with self.subTest(texto=texto, fondo=fondo):
                self.assertGreaterEqual(contraste(texto, fondo), 4.5)


if __name__ == "__main__":
    unittest.main()
