"""Testes dos novos recursos: CNPJ padrão, modo sem download, perfis, aprendizado e interface."""
from __future__ import annotations

import html
import json
import tempfile
import tkinter as tk
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

import httpx
from google import genai
from google.genai import types
from openpyxl import load_workbook
from playwright.sync_api import sync_playwright

from assistente import AssistenteApp
from rpa.aprendizado_perfil import (
    CampoExtraAprendido,
    PerfilAprendido,
    aprender_por_imagens,
    aprender_por_video,
    listar_modelos_gemini,
    mesclar_perfil,
)
from rpa.lote import aplicar_modo_janela, extrair_numero_chave, processar
from rpa.nacional import Nacional
from rpa.perfis import (
    CNPJ_PADRAO,
    PERFIL_PADRAO_NOME,
    GerenciadorEstado,
    formatar_cnpj,
    gerar_modelo_xlsx,
    normalizar_perfil,
)
from rpa.planilha import Nota, Planilha
from simular_teste import executar_simulacao

BASE = Path(__file__).resolve().parents[1]
COLS_SEM_EMITENTE = "ID_Nota;CPF_CNPJ;Razao_Social;Descricao;Valor;Competencia"
ROW_SEM_EMITENTE = "sem-dl-1;00000000000;Cliente teste;Consulta teste;190,00;05/12/2026"


class NovosRecursosTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name)

    def test_cnpj_padrao_e_planilha_sem_coluna_emitente(self):
        perfil = json.loads((BASE / "perfil_nacional.json").read_text("utf-8"))
        self.assertEqual(perfil["emitente_cnpj"], "30890541000101")
        self.assertEqual(formatar_cnpj(CNPJ_PADRAO), "30.890.541/0001-01")

        csv_path = self.root / "sem_emitente.csv"
        csv_path.write_text(COLS_SEM_EMITENTE + "\n" + ROW_SEM_EMITENTE + "\n", encoding="utf-8")
        planilha = Planilha(csv_path, emitente_padrao=CNPJ_PADRAO)
        self.assertEqual(planilha.notas[0].emitente, "30890541000101")

    def test_emissao_sem_download_registra_numero_e_nao_baixa(self):
        csv_path = self.root / "lote.csv"
        csv_path.write_text(COLS_SEM_EMITENTE + "\n" + ROW_SEM_EMITENTE + "\n", encoding="utf-8")
        chave_50 = f"21075062230890541000101{372:013d}26120000000000"
        self.assertEqual(len(chave_50), 50)
        self.assertEqual(extrair_numero_chave(chave_50), "372")

        portal = Mock()
        portal.chave_recibo.return_value = chave_50
        eventos_linha = []
        processar(
            Planilha(csv_path, emitente_padrao=CNPJ_PADRAO),
            portal,
            self.root / "dest",
            self.root / "db",
            lambda _m: None,
            lambda: None,
            baixar_notas=False,
            callback_linha=lambda n, st, _d: eventos_linha.append((n.id, st)),
        )
        portal.emitir.assert_called_once()
        portal.baixar.assert_not_called()
        self.assertEqual(eventos_linha[-1][1], "Emitida sem download (NF 372)")

        linhas = csv_path.read_text("utf-8").splitlines()
        self.assertIn("Status_NF", linhas[0])
        self.assertIn("Emitida", linhas[1])
        self.assertIn("372", linhas[1])

        # Reexecução não reemite.
        processar(
            Planilha(csv_path, emitente_padrao=CNPJ_PADRAO),
            portal,
            self.root / "dest",
            self.root / "db",
            lambda _m: None,
            lambda: None,
            baixar_notas=False,
        )
        portal.emitir.assert_called_once()

    def test_perfil_editavel_e_campos_extras_no_playwright(self):
        perfil = normalizar_perfil(
            {
                "emitente_cnpj": "30890541000101",
                "municipio": "São Luís/MA",
                "regime": "Regime de apuração dos tributos federais e municipal pelo Simples Nacional",
                "tributacao": "04.01.01 - Medicina e biomedicina.",
                "imunidade_issqn": "Sim",
                "nbs": "123011000 - Serviços médicos",
                "retencao_issqn": "Sim",
                "pis": "00 - Nenhum",
                "retencao": "0 - PIS/COFINS/CSLL Não Retidos",
                "modo_tributos": "Informar alíquota do Simples Nacional",
                "aliquota": "6,00",
                "tributacao_issqn_previa": "Imunidade",
                "regime_especial_previa": "Nenhum",
                "campos_extras": [
                    {
                        "etapa": "Servico",
                        "rotulo": "Informações complementares",
                        "acao": "fill",
                        "valor": "Atendimento ambulatorial",
                        "busca": "",
                    }
                ],
            }
        )
        nota = Nota(2, "EX-1", "30890541000101", "12345678900", "Paciente Extra", "Consulta médica", "250.00", "05/12/2026", "", "")

        def sel(label, val):
            ident = label.replace(" ", "_").replace("/", "_")
            return f"<label for='{ident}'>{label}</label><select id='{ident}'><option></option><option>{val}</option></select>"

        site = {
            "Pessoas": (
                "<label>Data de Competência<input></label>"
                "<section><p>Você irá emitir esta NFS-e como?</p><label><input type=radio checked>Prestador/Fornecedor</label></section>"
                "<label>CNPJ<input disabled value='30.890.541/0001-01'></label>"
                + sel("Regime de Apuração dos Tributos no Simples Nacional", perfil["regime"])
                + "<section><h2>Tomador/Adquirente do Serviço</h2><label><input type=radio checked>Brasil</label>"
                "<label for='doc'>CPF/CNPJ</label><div class='input-group'><input id='doc'>"
                "<button onclick=\"document.querySelector('#nm').value='Paciente Extra'\"><i class='fa-search'></i></button></div>"
                "<label>Nome/Razão Social<input id='nm' disabled></label></section>"
                "<button onclick=\"location.href='Servico'\">Avançar</button>"
            ),
            "Servico": (
                sel("Município", perfil["municipio"])
                + sel("Código de Tributação Nacional", perfil["tributacao"])
                + "<section><p>O serviço/fornecimento prestado é um caso de: imunidade, exportação de serviço ou não incidência do ISSQN?</p>"
                "<label><input type=radio name='im'>Não</label><label><input type=radio name='im'>Sim</label></section>"
                + sel("Item da NBS correspondente ao serviço/fornecimento prestado", perfil["nbs"])
                + "<label>Descrição do Serviço/Fornecimento<textarea></textarea></label>"
                + "<label>Informações complementares<textarea id='extra_info'></textarea></label>"
                + "<button onclick=\"if(document.querySelector('#extra_info').value==='Atendimento ambulatorial') location.href='Tributacao'\">Avançar</button>"
            ),
            "Tributacao": (
                "<label>Valor da operação/serviço prestado<input></label>"
                "<section><p>Há retenção do ISSQN pelo Tomador ou pelo Intermediário?</p>"
                "<label><input type=radio name='ret'>Não</label><label><input type=radio name='ret'>Sim</label></section>"
                + sel("Situação Tributária do PIS/COFINS", perfil["pis"])
                + sel("Tipo de retenção do PIS/COFINS/CSLL", perfil["retencao"])
                + "<section><p>Valor aproximado dos tributos</p><label><input type=radio>Informar alíquota do Simples Nacional</label></section>"
                + "<label>Alíquota no Simples Nacional<input></label>"
                + "<button onclick=\"location.href='EmitirNFSe'\">Avançar</button>"
            ),
            "EmitirNFSe": (
                "<section><h2>Tomador/Adquirente do Serviço</h2><div><b>Nome/Razão Social:</b> <span>Paciente Extra</span></div>"
                "<div><b>CPF:</b> <span>123.456.789-00</span></div></section>"
                "<div><b>Descrição do Serviço/Fornecimento:</b> <span>Consulta médica</span></div>"
                f"<div><b>Local de Fornecimento/Prestação do Serviço:</b> <span>{perfil['municipio']}</span></div>"
                f"<div><b>Item da NBS correspondente ao serviço/fornecimento prestado:</b> <span>{perfil['nbs']}</span></div>"
                "<div><b>Tributação do ISSQN sobre o serviço prestado:</b> <span>Imunidade</span></div>"
                "<div><b>Regime Especial de Tributação:</b> <span>Nenhum</span></div>"
                "<div><b>Valor da operação/serviço prestado:</b> <span>R$ 250,00</span></div>"
                "<div><b>Há retenção do ISSQN pelo Tomador ou pelo Intermediário?:</b> <span>Sim</span></div>"
                "<button>Emitir NFS-e</button>"
            ),
        }
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            page = browser.new_page()
            page.route("**/*", lambda req: req.fulfill(body=site[req.request.url.rsplit("/", 1)[-1]], content_type="text/html; charset=utf-8") if req.request.url.rsplit("/", 1)[-1] in site else req.abort())
            page.goto("https://www.nfse.gov.br/EmissorNacional/DPS/Pessoas")
            adapter = Nacional(page, lambda _m: None, perfil)
            adapter.preencher(nota)
            self.assertEqual(adapter.etapa, "EmitirNFSe")
            browser.close()

    def test_aprendizado_por_imagens_video_e_mesclagem(self):
        img1 = self.root / "passo1.png"
        img2 = self.root / "passo2.jpg"
        img1.write_bytes(b"\x89PNG\r\n\x1a\nfake1")
        img2.write_bytes(b"\xff\xd8\xff\xe0fake2")

        aprendido_esperado = PerfilAprendido(
            nome_sugerido="Consultas Médicas",
            emitente_cnpj="",
            tributacao="04.01.01 - Medicina e biomedicina.",
            nbs="123011000 - Serviços médicos",
            aliquota="6,00",
            campos_extras=[
                CampoExtraAprendido(etapa="Servico", rotulo="Observação fixa", acao="fill", valor="Isento de retenção")
            ],
            resumo_passos=["Passo 1: selecionou 04.01.01", "Passo 2: definiu alíquota 6,00"],
        )

        client = MagicMock()
        client.models.generate_content.return_value = SimpleNamespace(text=aprendido_esperado.model_dump_json())

        with patch("rpa.aprendizado_perfil.genai.Client", return_value=client):
            res_img = aprender_por_imagens([img1, img2], "fake-key", model="gemini-2.5-flash")
        self.assertEqual(res_img.nome_sugerido, "Consultas Médicas")
        client.close.assert_called_once()
        parts = client.models.generate_content.call_args.kwargs["contents"][0].parts
        self.assertIn("Passo 1 de 2", parts[0].text)
        self.assertIn("Passo 2 de 2", parts[2].text)

        # Testa também vídeo com upload/delete garantido.
        vid = self.root / "demo.mp4"
        vid.write_bytes(b"fake video")
        client_v = MagicMock()
        client_v.files.upload.return_value = SimpleNamespace(
            name="files/vid1", uri="https://example.com/v", mime_type="video/mp4", state=SimpleNamespace(name="ACTIVE")
        )
        client_v.models.generate_content.return_value = SimpleNamespace(text=aprendido_esperado.model_dump_json())
        with patch("rpa.aprendizado_perfil.genai.Client", return_value=client_v):
            res_vid = aprender_por_video(vid, "fake-key", model="gemini-2.5-flash", fps=2.0)
        self.assertEqual(res_vid.aliquota, "6,00")
        client_v.files.delete.assert_called_once_with(name="files/vid1")

        # Mesclagem deve preservar CNPJ padrão 30890541000101 quando não vier nas imagens.
        base = json.loads((BASE / "perfil_nacional.json").read_text("utf-8"))
        mesclado = mesclar_perfil(base, res_img, preservar_ausentes=True)
        self.assertEqual(mesclado["emitente_cnpj"], "30890541000101")
        self.assertEqual(mesclado["tributacao"], "04.01.01 - Medicina e biomedicina.")
        self.assertEqual(mesclado["aliquota"], "6,00")
        self.assertEqual(len(mesclado["campos_extras"]), 1)

    def test_sdk_serializa_schema_perfil_aprendido(self):
        requests = []
        answer = PerfilAprendido(nome_sugerido="Exames", aliquota="8,50").model_dump_json()

        def respond(request):
            requests.append(request)
            return httpx.Response(
                200,
                json={"candidates": [{"content": {"role": "model", "parts": [{"text": answer}]}, "finishReason": "STOP"}]},
            )

        client = genai.Client(
            api_key="fake-key",
            http_options=types.HttpOptions(client_args={"transport": httpx.MockTransport(respond)}),
        )
        try:
            resp = client.models.generate_content(
                model="gemini-2.5-flash",
                contents="teste",
                config=types.GenerateContentConfig(response_mime_type="application/json", response_schema=PerfilAprendido),
            )
            self.assertIsInstance(resp.parsed, PerfilAprendido)
            self.assertEqual(resp.parsed.aliquota, "8,50")
            self.assertIn(b"responseSchema", requests[0].content)
        finally:
            client.close()

    def test_gerenciador_estado_e_modelo_xlsx(self):
        estado = GerenciadorEstado(BASE, estado_dir=self.root / "estado_app")
        self.assertIn(PERFIL_PADRAO_NOME, estado.nomes_perfis())
        self.assertEqual(estado.perfil_ativo()["emitente_cnpj"], "30890541000101")

        novo = estado.salvar_e_aprovar_perfil("Consultas", {"tributacao": "04.01.01 - Medicina", "aliquota": "6,00"})
        self.assertEqual(novo["emitente_cnpj"], "30890541000101")
        self.assertTrue(estado.perfil_aprovado("Consultas"))

        modelo = gerar_modelo_xlsx(self.root / "modelo.xlsx", emitente_cnpj=CNPJ_PADRAO)
        wb = load_workbook(modelo)
        self.assertEqual(wb["Notas"]["A2"].number_format, "@")
        self.assertEqual(wb["Notas"]["B2"].number_format, "@")
        self.assertEqual(wb["Notas"]["C2"].number_format, "@")
        self.assertIn("30.890.541/0001-01", wb["Instrucoes"]["B3"].value)

    def test_simulacao_offline_com_e_sem_download(self):
        sim1, out1 = executar_simulacao(headless=True, baixar_notas=True, log=lambda _m: None, sim_dir=self.root / "sim1")
        wb1 = load_workbook(sim1)
        self.assertEqual(wb1.active["B2"].value, "30890541000101")
        self.assertEqual(wb1.active["I2"].value, "Emitida")
        self.assertTrue(len(list((out1 / "2026-12").glob("*.xml"))) == 2)
        self.assertTrue(len(list((out1 / "2026-12").glob("*.pdf"))) == 2)

        sim2, out2 = executar_simulacao(headless=True, baixar_notas=False, log=lambda _m: None, sim_dir=self.root / "sim2")
        wb2 = load_workbook(sim2)
        self.assertEqual(wb2.active["I2"].value, "Emitida")
        self.assertEqual(wb2.active["J2"].value, "9001")
        self.assertIsNone(wb2.active["L2"].value)
        self.assertFalse((out2 / "2026-12").exists())

    def test_interface_desktop_smoke(self):
        root = tk.Tk()
        root.withdraw()
        try:
            app = AssistenteApp(root, estado_dir=self.root / "ui_estado", monitorar_cdp=False)
            self.assertEqual(len(app.tabs.tabs()), 3)
            self.assertEqual(app.vars_perfil["emitente_cnpj"].get(), "30890541000101")
            self.assertTrue(app.var_baixar.get())
            app.var_baixar.set(False)
            app._ao_alterar_baixar()
            self.assertFalse(app.gerenciador.config["baixar_notas"])

            aprendido = PerfilAprendido(nome_sugerido="Raio-X", tributacao="04.02.05 - Raio-X", aliquota="8,00")
            alvo = app.aplicar_aprendizado(aprendido, nome_destino="Raio-X")
            self.assertEqual(alvo, "Raio-X")
            self.assertEqual(app.vars_perfil["aliquota"].get(), "8,00")
            self.assertTrue(app.salvar_perfil_atual())
            self.assertTrue(app.gerenciador.perfil_aprovado("Raio-X"))
        finally:
            root.destroy()

    def test_listagem_e_selecao_livre_de_modelos(self):
        client = MagicMock()
        client.models.list.return_value = [
            SimpleNamespace(name="models/text-embedding-004", supported_actions=["embedContent"]),
            SimpleNamespace(name="models/imagen-3.0-generate-002", supported_actions=["predict"]),
            SimpleNamespace(name="models/gemini-2.5-flash", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-3.1-pro-preview", supported_actions=["generateContent"]),
            SimpleNamespace(name="models/gemini-4-experimental", supported_actions=["generateContent"]),
        ]
        with patch("rpa.aprendizado_perfil.genai.Client", return_value=client):
            modelos = listar_modelos_gemini("fake-key")
        client.close.assert_called_once()
        self.assertEqual(
            modelos,
            ["gemini-4-experimental", "gemini-3.1-pro-preview", "gemini-2.5-flash"],
        )

        root = tk.Tk()
        root.withdraw()
        try:
            app = AssistenteApp(root, estado_dir=self.root / "ui_modelos", monitorar_cdp=False)
            self.assertEqual(str(app.cb_modelo.cget("state")), "normal")
            valores_iniciais = list(app.cb_modelo.cget("values"))
            self.assertTrue(any(v.startswith("gemini-3") for v in valores_iniciais))

            app.var_modelo.set("gemini-custom-qualquer-versao")
            atualizados = app.gerenciador.registrar_modelos(["gemini-custom-qualquer-versao"], selecionado="gemini-custom-qualquer-versao")
            self.assertIn("gemini-custom-qualquer-versao", atualizados)
            self.assertEqual(app.gerenciador.config["gemini_model"], "gemini-custom-qualquer-versao")
        finally:
            root.destroy()

    def test_modo_primeiro_e_segundo_plano(self):
        with sync_playwright() as pw:
            browser = pw.chromium.launch(
                headless=False,
                args=[
                    "--disable-background-timer-throttling",
                    "--disable-backgrounding-occluded-windows",
                    "--disable-renderer-backgrounding",
                ],
            )
            try:
                page = browser.new_page()
                page.set_content("<button>OK</button>")
                cdp = page.context.new_cdp_session(page)
                try:
                    aplicar_modo_janela(page, segundo_plano=True)
                    bounds_min = cdp.send("Browser.getWindowForTarget")
                    estado_min = cdp.send("Browser.getWindowBounds", {"windowId": bounds_min["windowId"]})["bounds"]["windowState"]
                    self.assertEqual(estado_min, "minimized")

                    aplicar_modo_janela(page, segundo_plano=False)
                    estado_norm = cdp.send("Browser.getWindowBounds", {"windowId": bounds_min["windowId"]})["bounds"]["windowState"]
                    self.assertEqual(estado_norm, "normal")
                finally:
                    cdp.detach()
            finally:
                browser.close()

        root = tk.Tk()
        root.withdraw()
        try:
            app = AssistenteApp(root, estado_dir=self.root / "ui_plano", monitorar_cdp=False)
            self.assertFalse(app.var_segundo_plano.get())
            app.var_segundo_plano.set(True)
            app._ao_alterar_plano()
            salvo = json.loads((self.root / "ui_plano" / "config.json").read_text("utf-8"))
            self.assertTrue(salvo["segundo_plano"])
        finally:
            root.destroy()

    def test_dom_real_emissor_nacional_chosen_radios_ibs_cbs(self):
        """Reproduz o DOM real do portal (IBS/CBS travando data, rádios ocultos, Chosen, Select2, acentos)."""
        perfil = normalizar_perfil(json.loads((BASE / "perfil_nacional.json").read_text("utf-8")))
        nota = Nota(2, "REAL-1", "30890541000101", "12345678900", "JOAO DA SILVA", "us abdomen total", "80.00", "07/12/2026", "", "")

        def chosen_html(sel_id, label, opcoes, visivel=True, selecionado="", disabled=False):
            disp = "" if visivel else "style='display:none'"
            opts = "".join(
                f"<option {'selected' if o == selecionado else ''}>{o}</option>" for o in [""] + opcoes
            )
            lis = "".join(
                f"<li class='active-result' onclick=\"var s=document.getElementById('{sel_id}');s.value=this.textContent;var c=this.closest('.chosen-container');c.querySelector('.chosen-single span').textContent=this.textContent;c.querySelector('.chosen-drop').style.display='none';s.dispatchEvent(new Event('change'))\">{o}</li>"
                for o in opcoes
            )
            txt_sel = selecionado or "Selecione..."
            dis_attr = "disabled" if disabled else ""
            dis_cls = "chosen-disabled" if disabled else ""
            return (
                f"<div class='form-group' id='grp_{sel_id}' {disp}>"
                f"<label>{label}*</label>"
                f"<select id='{sel_id}' class='form-control form-chosen' style='display:none' {dis_attr}>{opts}</select>"
                f"<div class='chosen-container {dis_cls}'>"
                f"<a class='chosen-single' onclick=\"if(!this.parentElement.classList.contains('chosen-disabled')){{var d=this.nextElementSibling;d.style.display=d.style.display==='block'?'none':'block'}}\"><span>{txt_sel}</span></a>"
                f"<div class='chosen-drop' style='display:none'><div class='chosen-search'><input type='text' readonly></div><ul class='chosen-results'>{lis}</ul></div>"
                f"</div></div>"
            )

        def s2_html(sel_id, label, opcao_retornada, disabled=False):
            dis_attr = "disabled" if disabled else ""
            dis_cls = "select2-container--disabled" if disabled else ""
            # Reproduz .select2-hidden-accessible real (1x1 px, sem display:none, 0 options antes da busca AJAX!).
            return (
                f"<div class='form-group'>"
                f"<label><span>{label}<span class='asterisco'>*</span></span></label>"
                f"<select id='{sel_id}' data-select2-id='{sel_id}' class='select2-hidden-accessible' {dis_attr} "
                f"style='width:1px;height:1px;position:absolute;overflow:hidden'></select>"
                f"<span class='select2 select2-container {dis_cls}'>"
                f"<span class='select2-selection' style='display:inline-block;min-width:160px;min-height:28px' onclick=\"if(!this.parentElement.classList.contains('select2-container--disabled')){{var d=document.getElementById('s2drop');d.dataset.target='{sel_id}';d.dataset.opt={html.escape(json.dumps(opcao_retornada))};d.style.display='block';document.getElementById('s2res').innerHTML='';}}\">"
                f"<span class='select2-selection__rendered'></span></span></span>"
                f"</div>"
            )

        pessoas_html = (
            "<div class='form-group'><label>Preencher as informações IBS/CBS?*</label>"
            "<label><input type='radio' name='PreencherInfoIBSCBS' style='display:none' value='1'>Sim</label>"
            "<label onclick=\"this.querySelector('input').checked=true;document.getElementById('DataCompetencia').disabled=false\">"
            "<input type='radio' name='PreencherInfoIBSCBS' style='display:none' value='0'>Não</label></div>"
            "<div class='form-group'><label>Data de Competência*</label>"
            "<input id='DataCompetencia' disabled onchange=\"document.getElementById('msgIbs').style.display='block';setTimeout(()=>{document.getElementById('Prestador_Inscricao').value='30.890.541/0001-01';document.getElementById('grp_Regime').style.display='block';document.getElementById('Tomador_Inscricao').disabled=false;}, 450)\"></div>"
            "<div id='msgIbs' class='alert alert-info' style='display:none'>O Sistema Nacional da NFS-e permite preencher as informações de IBS/CBS na emissão de NFS-e cuja data de competência seja igual ou posterior à 01/01/2026.</div>"
            "<div class='form-group'><label>Você irá emitir esta NFS-e como?*</label>"
            "<label><input type='radio' name='TipoEmitente' style='display:none' disabled checked>Prestador/Fornecedor</label></div>"
            "<div class='form-group'><label>CNPJ</label><input id='Prestador_Inscricao' readonly value=''></div>"
            + chosen_html("Regime", "Regime de Apuração dos Tributos no Simples Nacional", [perfil["regime"]], visivel=False)
            + "<section><h3>TOMADOR/ADQUIRENTE DO SERVIÇO</h3>"
            "<label><input type='radio' name='Tomador_LocalDomicilio' style='display:none' disabled checked>Brasil</label>"
            "<div class='form-group'><label>CPF/CNPJ*</label><div class='input-group'>"
            "<input id='Tomador_Inscricao' disabled>"
            "<button type='button' id='btn_Tomador_Inscricao_pesquisar' onclick=\"document.getElementById('Tomador_Nome').value='JOÃO DA SILVA'\"></button>"
            "</div></div>"
            "<div class='form-group'><label>Nome/Razão Social*</label><input id='Tomador_Nome' readonly value=''></div>"
            "<div class='form-group'><label>E-mail</label><input id='Tomador_Email'></div></section>"
            # Seções ocultas duplicadas exatamente como no portal real (Destinatário / Intermediário).
            "<section style='display:none'><label>CPF/CNPJ*</label><input><label>Nome/Razão Social*</label><input><label>E-mail</label><input></section>"
            "<button id='btnAvancar' onclick=\"location.href='Servico'\">Avançar</button>"
        )

        servico_html = (
            s2_html("Mun", "Município", "Paço do Lumiar/MA", disabled=False)
            + s2_html("Trib", "Código de Tributação Nacional", perfil["tributacao"], disabled=True)
            + "<div class='form-group'><label>O serviço/fornecimento prestado é um caso de: imunidade, exportação de serviço ou não incidência do ISSQN?*</label>"
            "<label onclick=\"var i=this.querySelector('input');if(!i.disabled){i.checked=true;document.getElementById('DescServ').removeAttribute('readonly');document.getElementById('Nbs').disabled=false;document.querySelector('#grp_Nbs .chosen-container').classList.remove('chosen-disabled');}\"><input id='radImun0' type='radio' name='Imun' disabled style='display:none'>Não</label>"
            "<label><input id='radImun1' type='radio' name='Imun' disabled style='display:none'>Sim</label></div>"
            + chosen_html("Nbs", "Item da NBS correspondente ao serviço/fornecimento prestado", [perfil["nbs"]], disabled=True)
            + "<div class='form-group'><label>Descrição do Serviço/Fornecimento*</label><textarea id='DescServ' readonly></textarea></div>"
            "<div id='s2drop' class='select2-container--open select2-dropdown' style='display:none'>"
            "<input class='select2-search__field' oninput=\"var d=document.getElementById('s2drop');if(this.value.length>=3){document.getElementById('s2res').innerHTML='<div class=select2-results__option onclick=selS2()>'+d.dataset.opt+'</div>'}\">"
            "<div id='s2res'></div></div>"
            "<script>function selS2(){var d=document.getElementById('s2drop');var s=document.getElementById(d.dataset.target);s.innerHTML='<option selected>'+d.dataset.opt+'</option>';s.nextElementSibling.querySelector('.select2-selection__rendered').textContent=d.dataset.opt;d.style.display='none';"
            "if(d.dataset.target==='Mun'){var t=document.getElementById('Trib');t.disabled=false;t.nextElementSibling.classList.remove('select2-container--disabled');}"
            "if(d.dataset.target==='Trib'){document.getElementById('radImun0').disabled=false;document.getElementById('radImun1').disabled=false;}"
            "}</script>"
            "<button onclick=\"location.href='Tributacao'\">Avançar</button>"
        )

        tributacao_html = (
            "<div class='form-group'><label>Valor da operação/serviço prestado*</label><input id='ValServ'></div>"
            "<div class='form-group'><label>Há retenção do ISSQN pelo Tomador ou pelo Intermediário?*</label>"
            "<label onclick=\"this.querySelector('input').checked=true\"><input type='radio' name='RetISS' style='display:none'>Não</label></div>"
            + chosen_html("Pis", "Situação Tributária do PIS/COFINS", [perfil["pis"]])
            + chosen_html("RetPis", "Tipo de retenção do PIS/COFINS/CSLL", [perfil["retencao"]], selecionado=perfil["retencao"], disabled=True)
            + "<section><h3>VALOR APROXIMADO DOS TRIBUTOS</h3>"
            "<label onclick=\"this.querySelector('input').checked=true\"><input type='radio' name='ValTrib' style='display:none'>Informar alíquota do Simples Nacional</label></section>"
            "<div class='form-group'><label>Alíquota no Simples Nacional*</label><input value='10,40'></div>"
            "<button onclick=\"location.href='EmitirNFSe'\">Avançar</button>"
        )

        previa_html = (
            "<section><h3>Tomador/Adquirente do Serviço</h3>"
            "<div class='row'><label>Nome/Razão Social:</label><div>JOÃO DA SILVA</div></div>"
            "<div class='row'><label>CPF:</label><div>123.456.789-00</div></div></section>"
            f"<div class='row'><label>Descrição do Serviço/Fornecimento:</label><div>{nota.descricao}</div></div>"
            "<div class='row'><label>Local de Fornecimento/Prestação do Serviço:</label><div>Paço do Lumiar/MA</div></div>"
            f"<div class='row'><label>Item da NBS correspondente ao serviço/fornecimento prestado:</label><div>{perfil['nbs']}</div></div>"
            "<div class='row'><label>Tributação do ISSQN sobre o serviço prestado:</label><div>Operação Tributável</div></div>"
            "<div class='row'><label>Regime Especial de Tributação:</label><div>Nenhum</div></div>"
            "<div class='row'><label>Valor da operação/serviço prestado:</label><div>R$ 80,00</div></div>"
            "<div class='row'><label>Há retenção do ISSQN pelo Tomador ou pelo Intermediário:</label><div>Não</div></div>"
            "<button onclick=\"location.href='/EmissorNacional/NFSe/Index'\">Emitir NFS-e</button>"
        )

        recibo_html = f"<p>A NFS-e foi gerada com sucesso</p><p>{'2' * 50}</p>"

        site = {
            "/EmissorNacional/DPS/Pessoas": pessoas_html,
            "/EmissorNacional/DPS/Servico": servico_html,
            "/EmissorNacional/DPS/Tributacao": tributacao_html,
            "/EmissorNacional/DPS/EmitirNFSe": previa_html,
            "/EmissorNacional/NFSe/Index": recibo_html,
        }
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                from urllib.parse import urlsplit as _us
                page.route(
                    "**/*",
                    lambda req: req.fulfill(body=site[_us(req.request.url).path], content_type="text/html; charset=utf-8")
                    if _us(req.request.url).path in site
                    else req.abort(),
                )
                page.goto("https://www.nfse.gov.br/EmissorNacional/DPS/Pessoas")
                adapter = Nacional(page, lambda _m: None, perfil)
                adapter.preencher(nota)
                self.assertEqual(adapter.etapa, "EmitirNFSe")
                adapter.emitir()
                self.assertEqual(adapter.chave_recibo(), "2" * 50)
            finally:
                browser.close()

    def test_busca_interativa_pausada_com_debounce_e_acento(self):
        """Garante digitação pausada ('Paço'), evento keyup em acentos, espera de 'Buscando...' e hover antes do clique."""
        perfil = normalizar_perfil(json.loads((BASE / "perfil_nacional.json").read_text("utf-8")))
        pagina_servico = """
        <div class='form-group'>
          <label>Município*</label>
          <select id='Mun' class='form-control form-chosen' style='display:none'><option></option></select>
          <div class='chosen-container'>
            <a class='chosen-single' onclick="document.getElementById('drop').style.display='block'"><span>Selecione...</span></a>
            <div id='drop' class='chosen-drop' style='display:none'>
              <div class='chosen-search'><input id='q' type='text'></div>
              <ul id='res' class='chosen-results'><li class='no-results'>Digite pelo menos 3 caracteres</li></ul>
            </div>
          </div>
        </div>
        <script>
          let lastTs = 0, burst = false, timer = null, hovered = false;
          const q = document.getElementById('q');
          const res = document.getElementById('res');
          q.addEventListener('keyup', (e) => {
            const now = performance.now();
            if (lastTs && (now - lastTs) < 80) burst = true;
            lastTs = now;
            window.ultimoTermo = q.value;
            if (timer) clearTimeout(timer);
            if (q.value.length >= 3 && !burst) {
              res.innerHTML = "<li class='searching'>Buscando...</li>";
              timer = setTimeout(() => {
                if (q.value.toLowerCase() === 'paço') {
                  res.innerHTML = "<li id='opt1' class='active-result'><em>Paço</em> do Lumiar/MA</li>";
                  const li = document.getElementById('opt1');
                  li.addEventListener('mouseover', () => { hovered = true; });
                  li.addEventListener('click', () => {
                    if (!hovered) return;
                    const s = document.getElementById('Mun');
                    s.innerHTML = "<option selected>Paço do Lumiar/MA</option>";
                    document.querySelector('.chosen-single span').textContent = 'Paço do Lumiar/MA';
                    document.getElementById('drop').style.display = 'none';
                  });
                } else {
                  res.innerHTML = "<li class='no-results'>Sem resultados</li>";
                }
              }, 350);
            }
          });
        </script>
        """
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=True)
            try:
                page = browser.new_page()
                page.route(
                    "**/*",
                    lambda req: req.fulfill(body=pagina_servico, content_type="text/html; charset=utf-8")
                    if req.request.url.endswith("/Servico")
                    else req.abort(),
                )
                page.goto("https://www.nfse.gov.br/EmissorNacional/DPS/Servico")
                adapter = Nacional(page, lambda _m: None, perfil)
                adapter.tela("Servico")
                adapter.escolher("Município", perfil["municipio"], perfil["municipio"].split("/")[0])
                self.assertEqual(page.evaluate("window.ultimoTermo"), "Paço")
                self.assertEqual(page.locator(".chosen-single span").inner_text(), "Paço do Lumiar/MA")
            finally:
                browser.close()


if __name__ == "__main__":
    unittest.main()
