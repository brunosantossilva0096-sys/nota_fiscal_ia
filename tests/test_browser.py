"""Testes de navegador contra um portal fictício local, sem Gemini/portal fiscal."""
import json
import tempfile
import threading
import unittest
from functools import partial
from http.server import SimpleHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from rpa.customers import Customer
from rpa.jobs import Job
from rpa.runner import run_batch
from rpa.schema import Flow

BASE = Path(__file__).resolve().parents[1]


class Handler(SimpleHTTPRequestHandler):
    received = []

    def log_message(self, *args):
        pass

    def do_POST(self):
        payload = self.rfile.read(int(self.headers.get("Content-Length", "0")))
        self.received.append(json.loads(payload))
        self.send_response(200)
        self.end_headers()
        self.wfile.write(b"ok")


class BrowserTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.server = ThreadingHTTPServer(("127.0.0.1", 0), partial(Handler, directory=str(BASE / "examples")))
        cls.thread = threading.Thread(target=cls.server.serve_forever, daemon=True)
        cls.thread.start()

    @classmethod
    def tearDownClass(cls):
        cls.server.shutdown()
        cls.server.server_close()
        cls.thread.join()

    def setUp(self):
        Handler.received.clear()
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.customer = Customer("00000000000191", "Empresa teste", "teste@example.com", "Serviço teste", "1234.56")
        self.flow = Flow.model_validate_json((BASE / "examples/fluxo_demo.json").read_text(encoding="utf-8"))
        self.url = f"http://127.0.0.1:{self.server.server_port}/portal_demo.html?record=1"
        self.flow.initial_url = self.flow.repeat_url = self.url

    def run_flow(self, dry_run=False, customers=None):
        job = Job()
        job.start(run_batch, self.flow, customers or [self.customer], "test-ref", self.root,
                  dry_run=dry_run, headless=True, manual_login=False)
        job.thread.join(timeout=60)
        self.assertTrue(job.done.is_set(), "Worker não terminou no prazo.")
        self.assertFalse([e for e in job.events.queue if e["kind"] == "error"])
        return [event for event in list(job.events.queue) if event["kind"] == "result"]

    def test_real_path_and_duplicate_block(self):
        rows = self.run_flow()
        self.assertEqual(rows[0]["status"], "emitida")
        self.assertTrue(Path(rows[0]["print"]).is_file())
        self.assertEqual(Handler.received[0]["cnpj"], self.customer.cnpj_cliente)
        self.assertEqual(Handler.received[0]["amount"], "1234,56")
        rows = self.run_flow()
        self.assertEqual(rows[0]["status"], "bloqueado_duplicidade")
        self.assertEqual(len(Handler.received), 1)

    def test_simulation_does_not_submit(self):
        self.assertEqual(self.run_flow(dry_run=True)[0]["status"], "simulado_sem_emitir")
        self.assertEqual(Handler.received, [])
        self.assertEqual(self.run_flow()[0]["status"], "emitida")

    def test_success_timeout_is_unknown_and_never_retried(self):
        self.flow.repeat_url = self.url + "&no_success=1"
        self.assertEqual(self.run_flow()[0]["status"], "resultado_incerto")
        self.assertEqual(len(Handler.received), 1)
        self.assertEqual(self.run_flow()[0]["anterior"], "unknown")
        self.assertEqual(len(Handler.received), 1)

    def test_stale_success_prevents_submission(self):
        self.flow.repeat_url = self.url + "&stale=1"
        result = self.run_flow()[0]
        self.assertEqual(result["status"], "falha_antes_emissao")
        self.assertIn("já estava visível", result["erro"])
        self.assertEqual(Handler.received, [])

    def test_second_customer_uses_clean_form(self):
        other = Customer("11111111000111", "Outra empresa", "", "Outro serviço", "20.00")
        rows = self.run_flow(customers=[self.customer, other])
        self.assertEqual([r["status"] for r in rows], ["emitida", "emitida"])
        self.assertEqual(Handler.received[1]["cnpj"], other.cnpj_cliente)
        self.assertEqual(Handler.received[1]["description"], other.descricao_servico)


if __name__ == "__main__":
    unittest.main()
