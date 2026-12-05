import re
import subprocess
import tempfile
import unittest
from pathlib import Path
from unittest.mock import Mock

from openpyxl import Workbook, load_workbook
from playwright.sync_api import sync_playwright

from rpa.arquivos import conferir
from rpa.lote import processar
from rpa.nacional import Nacional
from rpa.planilha import Planilha

COLS = "ID_Nota;Emitente_CNPJ;CPF_CNPJ;Razao_Social;Descricao;Valor;Competencia"
ROW = "exemplo-1;00000000000191;00000000000;Cliente ficticio;Servico teste;19,00;02/11/2026"
KEY = "1" * 50
XML = f'''<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse"><infNFSe Id="NFS{KEY}"><nNFSe>372</nNFSe><dhProc>2026-12-01T18:10:00-03:00</dhProc><emit><CNPJ>00000000000191</CNPJ></emit><DPS><infDPS><dCompet>2026-11-02</dCompet><toma><CPF>00000000000</CPF></toma><serv><cServ><xDescServ>Servico teste</xDescServ></cServ></serv><valores><vServPrest><vServ>19.00</vServ></vServPrest></valores></infDPS></DPS></infNFSe></NFSe>'''


class AssistenteTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.csv = self.root / "lote.csv"
        self.csv.write_text(COLS + "\n" + ROW + "\n", "utf-8")
        self.portal = Mock()
        self.portal.chave_recibo.return_value = KEY
        self.portal.baixar.side_effect = self.download

    def download(self, folder):
        xml = folder / "nota.xml"
        xml.write_text(XML, "utf-8")
        subprocess.run(["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
                        str(Path(__file__).with_name("assinar_fixture.ps1")), str(xml)],
                       capture_output=True, check=True, timeout=30)
        (folder / "nota.pdf").write_bytes(b"%PDF-1.4\nfixture")

    def run_sheet(self, sheet=None):
        processar(sheet or Planilha(self.csv), self.portal, self.root / "dest", self.root / "db", lambda _: None, lambda: None)

    def test_signed_pair_and_original_csv(self):
        self.run_sheet()
        self.run_sheet()
        self.portal.emitir.assert_called_once()
        self.assertEqual(Planilha(self.csv).notas[0].status, "Emitida")
        name = "2026-12-01 - Cliente ficticio - NF 372"
        folder = self.root / "dest" / "2026-12"
        self.assertEqual(sorted(p.stem for p in folder.iterdir()), [name, name])
        xml = folder / (name + ".xml")
        xml.write_text(xml.read_text("utf-8-sig").replace(">19.00<", ">20.00<"), "utf-8")
        with self.assertRaisesRegex(ValueError, "Assinatura"):
            conferir(xml, folder / (name + ".pdf"), Planilha(self.csv).notas[0])

    def test_uncertain_stops_without_second_click(self):
        self.portal.emitir.side_effect = TimeoutError()
        with self.assertRaises(TimeoutError):
            self.run_sheet()
        with self.assertRaisesRegex(ValueError, "envio anterior"):
            self.run_sheet()
        self.portal.emitir.assert_called_once()
        self.assertEqual(Planilha(self.csv).notas[0].status, "")

    def test_sheet_changed_after_fill(self):
        self.portal.preencher.side_effect = lambda n: self.csv.write_text(COLS + "\n", "utf-8")
        with self.assertRaisesRegex(ValueError, "mudou"):
            self.run_sheet()
        self.portal.emitir.assert_not_called()

    def test_download_recovery_preserves_xlsx(self):
        path = self.root / "dados.xlsx"
        wb = Workbook()
        wb.active.append(COLS.split(";"))
        wb.active.append(ROW.split(";"))
        wb.create_sheet("Controles")["A1"] = "=1+1"
        wb.save(path)
        self.portal.baixar.side_effect = OSError()
        with self.assertRaises(OSError):
            self.run_sheet(Planilha(path))
        self.portal.baixar.side_effect = self.download
        self.run_sheet(Planilha(path))
        wb = load_workbook(path)
        self.assertEqual(wb["Controles"]["A1"].value, "=1+1")
        self.assertEqual(wb.active["H2"].value, "Emitida")
        self.portal.emitir.assert_called_once()

    def test_emitir_assinar_downloads_offline(self):
        # Intercepta TODAS as URLs; este Chromium não chega ao portal fiscal.
        base = "https://www.nfse.gov.br/EmissorNacional/DPS/"
        pages = {
            "EmitirNFSe": "<span>Emitir NFS-e</span><button onclick=\"location.href='Assinar'\">Emitir NFS-e</button>",
            "Assinar": "<button onclick=\"location.href='NFSe/Index'\">Assinar</button>",
            "NFSe/Index": f"<p>A NFS-e foi gerada com sucesso</p><p>{KEY}</p><a download='nota.xml' href='data:text/xml,%3Cfixture/%3E'>Baixar XML</a><a download='nota.pdf' href='data:application/pdf,%25PDF-1.4'>Baixar DANFSe</a>",
        }
        with sync_playwright() as pw:
            perfil = self.root / "perfil_chromium_de_teste"
            owner = pw.chromium.launch_persistent_context(str(perfil), headless=True,
                        args=["--remote-debugging-port=0", "--remote-debugging-address=127.0.0.1"])
            port = (perfil / "DevToolsActivePort").read_text().splitlines()[0]
            b = pw.chromium.connect_over_cdp("http://127.0.0.1:" + port)
            page = b.contexts[0].pages[0]
            def route(req):
                url = req.request.url
                if url[len(base):] in pages:
                    req.fulfill(content_type="text/html; charset=utf-8", body=pages[url[len(base):]])
                elif url.endswith(("/xml", "/pdf")):
                    req.fulfill(content_type="application/octet-stream", body=b"fixture")
                else:
                    req.abort()
            page.route("**/*", route)
            page.goto(base + "EmitirNFSe")
            adapter = Nacional(page, lambda _: None, {"assinatura": {"tela":"Assinar","botao":"Assinar"}})
            adapter.tela("EmitirNFSe")
            adapter.emitir()
            self.assertEqual(adapter.chave_recibo(), KEY)
            adapter.baixar(self.root)
            self.assertTrue((self.root / "nota.pdf").is_file())
            self.assertTrue((self.root / "nota.xml").is_file())
            owner.close()
