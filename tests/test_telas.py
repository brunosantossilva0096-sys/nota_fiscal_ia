"""Fluxo de preenchimento com os rótulos da gravação. Não usa o portal nem dados pessoais."""
import html
import json
import unittest
from pathlib import Path

from playwright.sync_api import sync_playwright

from rpa.nacional import Nacional
from rpa.planilha import Nota

PERFIL = json.loads((Path(__file__).resolve().parents[1] / "perfil_nacional.json").read_text("utf-8"))
N = Nota(2, "teste", "00000000000191", "12345678900", "Cliente de teste", "Procedimento teste", "1234.56", "01/12/2026", "", "")


def select(label, value):
    ident = label.replace(" ", "_")
    return f"<label for='{ident}'>{label}</label><select id='{ident}'><option></option><option>{html.escape(value)}</option></select>"


def radio(titulo, valor, checked=False):
    return f"<section><p>{titulo}</p><label><input type=radio {'checked' if checked else ''}>{valor}</label></section>"


def avancar(tela):
    return f"<button onclick=\"location.href='{tela}'\">Avançar</button>"


def linha(key, value):
    return f"<div><b>{key}:</b> <span>{value}</span></div>"


def telas(valor):
    return {
        "Pessoas": ('<label>Data de Competência<input></label>' +
            radio("Você irá emitir esta NFS-e como?", "Prestador/Fornecedor", True) +
            f"<label>CNPJ<input disabled value='{N.emitente}'></label>" +
            select("Regime de Apuração dos Tributos no Simples Nacional", PERFIL["regime"]) +
            '<section><h2>Tomador/Adquirente do Serviço</h2><label><input type=radio checked>Brasil</label>' +
            '<label for="doc">CPF/CNPJ</label><div class="input-group"><input id="doc">' +
            f"""<button onclick="document.querySelector('#nm').value='{N.nome}'"><i class="fa-search"></i></button></div>""" +
            '<label>Nome/Razão Social<input id="nm" disabled></label></section>' + avancar("Servico")),
        "Servico": (select("Município", PERFIL["municipio"]) + select("Código de Tributação Nacional", PERFIL["tributacao"]) +
            radio("O serviço/fornecimento prestado é um caso de: imunidade, exportação de serviço ou não incidência do ISSQN?", "Não") +
            select("Item da NBS correspondente ao serviço/fornecimento prestado", PERFIL["nbs"]) +
            "<label>Descrição do Serviço/Fornecimento<textarea></textarea></label>" + avancar("Tributacao")),
        "Tributacao": ("<label>Valor da operação/serviço prestado<input></label>" +
            radio("Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", "Não") +
            select("Situação Tributária do PIS/COFINS", PERFIL["pis"]) +
            select("Tipo de retenção do PIS/COFINS/CSLL", PERFIL["retencao"]) +
            radio("Valor aproximado dos tributos", "Informar alíquota do Simples Nacional") +
            "<label>Alíquota no Simples Nacional<input></label>" + avancar("EmitirNFSe")),
        "EmitirNFSe": ("<section><h2>Tomador/Adquirente do Serviço</h2>" + linha("Nome/Razão Social", N.nome) +
            linha("CPF", "123.456.789-00") + "</section>" + linha("Descrição do Serviço/Fornecimento", N.descricao) +
            linha("Local de Fornecimento/Prestação do Serviço", PERFIL["municipio"]) +
            linha("Item da NBS correspondente ao serviço/fornecimento prestado", PERFIL["nbs"]) +
            linha("Tributação do ISSQN sobre o serviço prestado", "Operação Tributável") +
            linha("Regime Especial de Tributação", "Nenhum") + linha("Valor da operação/serviço prestado", valor) +
            linha("Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", "Não") +
            "<button onclick='window.enviou=true'>Emitir NFS-e</button>"),
    }


class TelasTests(unittest.TestCase):
    def test_previa_e_valor_divergente(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch()
            p = browser.new_page()
            site = telas("R$ 1.234,56")
            def route(req):
                name = req.request.url.rsplit("/", 1)[-1]
                if name in site:
                    req.fulfill(body=site[name], content_type="text/html; charset=utf-8")
                else:
                    req.abort()
            p.route("**/*", route)
            p.goto("https://www.nfse.gov.br/EmissorNacional/DPS/Pessoas")
            a = Nacional(p, lambda _: None, PERFIL)
            a.preencher(N)
            self.assertEqual(a.etapa, "EmitirNFSe")
            site.update(telas("R$ 1.200,00"))
            p.reload()
            with self.assertRaisesRegex(ValueError, "Prévia divergente"):
                a.revisar(N)
            self.assertFalse(p.evaluate("Boolean(window.enviou)"))
            browser.close()
