import unittest
from pathlib import Path

from streamlit.testing.v1 import AppTest

BASE = Path(__file__).resolve().parents[1]


class InterfaceTests(unittest.TestCase):
    def test_empty_app_starts_and_cannot_execute(self):
        app = AppTest.from_file(str(BASE / "app.py"), default_timeout=15).run()
        self.assertEqual(len(app.exception), 0)
        start = next(b for b in app.button if b.label == "Iniciar Emissão Automática")
        self.assertTrue(start.disabled)

    def test_review_and_customer_enable_execution(self):
        app = AppTest.from_file(str(BASE / "app.py"), default_timeout=15)
        app.session_state["editor"] = (BASE / "examples/fluxo_demo.json").read_text(encoding="utf-8")
        app.run()
        self.assertEqual(len(app.exception), 0)
        values = {"CNPJ": "00000000000191", "Razão social": "Empresa teste", "Valor da nota": "1234,56",
                  "Referência da emissão (ex.: contrato-123 / competência 2026-11)": "test-ref"}
        for element in app.text_input:
            if element.label in values:
                element.set_value(values[element.label])
        next(e for e in app.text_area if e.label == "Descrição do serviço").set_value("Serviço teste")
        next(e for e in app.checkbox if e.label.startswith("Confirmo as URLs")).check()
        app.run()
        self.assertEqual(len(app.exception), 0)
        self.assertFalse(next(b for b in app.button if b.label == "Iniciar Emissão Automática").disabled)
        editor = next(e for e in app.text_area if e.label.startswith("JSON do fluxo"))
        editor.set_value(editor.value.replace("Demonstração local", "Fluxo alterado"))
        app.run()
        self.assertTrue(next(b for b in app.button if b.label == "Iniciar Emissão Automática").disabled)


if __name__ == "__main__":
    unittest.main()
