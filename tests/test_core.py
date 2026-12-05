import io
import json
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path

import pandas as pd

from rpa.customers import Customer, parse_amount, read_customers
from rpa.journal import Journal
from rpa.schema import Flow, origin

BASE = Path(__file__).resolve().parents[1]


class CoreTests(unittest.TestCase):
    def test_money(self):
        for raw in ["1.234,56", "R$ 1234,56", "1234.56"]:
            self.assertEqual(parse_amount(raw), Decimal("1234.56"))
        for raw in ["1.234", "NaN", "0", "-1", "1e3", "1,234", "1.23,45"]:
            with self.assertRaises(ValueError):
                parse_amount(raw)

    def test_csv_keeps_zero_and_formats(self):
        clients = read_customers((BASE / "examples/clientes.csv").read_bytes(), "clientes.csv")
        self.assertEqual(clients[0].cnpj_cliente, "00000000000191")
        self.assertEqual(clients[0].value("valor_nota", "brl"), "150,00")

    def test_xlsx_keeps_zero(self):
        row = dict(CNPJ="00000000000191", Razao_Social="Teste", Email="", Descricao="Teste", Valor="10.05")
        data = io.BytesIO()
        pd.DataFrame([row]).to_excel(data, index=False, engine="openpyxl")
        self.assertEqual(read_customers(data.getvalue(), "test.xlsx")[0].cnpj_cliente, row["CNPJ"])

    def test_invalid_row_rejects_whole_batch(self):
        data = b"CNPJ;Razao_Social;Email;Descricao;Valor\n1;Teste;;Teste;10,00\n"
        with self.assertRaisesRegex(ValueError, "Linha 2"):
            read_customers(data, "a.csv")

    def test_flow_incomplete_and_unknown_action(self):
        flow = Flow.model_validate_json((BASE / "examples/fluxo_demo.json").read_text(encoding="utf-8"))
        self.assertEqual(flow.execution_issues(), [])
        flow.success_target = None
        self.assertTrue(flow.execution_issues())
        payload = json.loads((BASE / "examples/fluxo_demo.json").read_text(encoding="utf-8"))
        payload["steps"][0]["action"] = "eval"
        with self.assertRaises(ValueError):
            Flow.model_validate(payload)

    def test_mapping_and_submission_order(self):
        flow = Flow.model_validate_json((BASE / "examples/fluxo_demo.json").read_text(encoding="utf-8"))
        flow.steps = [flow.steps[-1], *flow.steps[:-1]]
        self.assertTrue(any("antes de emitir" in x for x in flow.execution_issues()))

    def test_url_rejects_nonweb_and_credentials(self):
        for url in ["file:///etc/passwd", "javascript:alert(1)", "https://user:secret@example.com", "https://host:bad"]:
            with self.assertRaises(ValueError):
                origin(url)

    def test_journal_blocks_uncertain_and_success(self):
        with tempfile.TemporaryDirectory() as tmp:
            a = Journal(Path(tmp) / "state.db")
            b = Journal(Path(tmp) / "state.db")
            try:
                self.assertIsNone(a.claim("one", "ref"))
                self.assertEqual(b.claim("one", "ref"), "running")
                a.update("one", "unknown")
                self.assertEqual(b.claim("one", "ref"), "unknown")
                a.update("one", "success")
                self.assertEqual(b.claim("one", "ref"), "success")
                a.claim("two", "ref")
                a.update("two", "failed_before_submit")
                self.assertIsNone(b.claim("two", "ref"))
            finally:
                a.close()
                b.close()


if __name__ == "__main__":
    unittest.main()
