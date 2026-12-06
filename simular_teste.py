"""Simulação 100% offline do Assistente de NFS-e (sem acesso ao portal real e sem validade fiscal)."""
import argparse
import base64
import html
import json
import shutil
import subprocess
import tempfile
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from openpyxl import Workbook
from playwright.sync_api import sync_playwright

from rpa.lote import processar
from rpa.nacional import Nacional
from rpa.planilha import Planilha

APP = Path(__file__).resolve().parent
PERFIL = json.loads((APP / "perfil_nacional.json").read_text("utf-8"))
BASE = "https://www.nfse.gov.br/EmissorNacional/DPS/"

BANNER = (
    "<div style='background:#b45309;color:#fff;padding:10px 16px;font-family:Segoe UI,sans-serif;"
    "font-weight:700;text-align:center;margin-bottom:16px;border-radius:6px'>"
    "SIMULAÇÃO OFFLINE — SEM ACESSO AO PORTAL REAL — SEM VALIDADE FISCAL"
    "</div>"
)

STYLE = (
    "<style>"
    "body{font-family:Segoe UI,sans-serif;max-width:780px;margin:24px auto;padding:0 16px;background:#f4f7f8;color:#183742}"
    "section{background:#fff;border:1px solid #d5e0e3;border-radius:8px;padding:14px 18px;margin-bottom:14px}"
    "label{display:block;margin:8px 0 4px;font-weight:600}"
    "input[type=text],input:not([type]),select,textarea{width:100%;padding:7px 9px;border:1px solid #b5c7cc;border-radius:4px;box-sizing:border-box}"
    ".input-group{display:flex;gap:8px;align-items:center}"
    "button,a.btn{display:inline-block;margin-top:12px;margin-right:8px;padding:9px 16px;background:#146664;color:#fff;border:none;border-radius:5px;cursor:pointer;text-decoration:none;font-weight:600}"
    ".ok{background:#dcfce7;border:1px solid #16a34a;color:#14532d;padding:12px;border-radius:6px;font-weight:700;margin-bottom:12px}"
    "</style>"
)


def _select(label, value):
    ident = label.replace(" ", "_").replace("/", "_")
    return (
        f"<label for='{ident}'>{html.escape(label)}</label>"
        f"<select id='{ident}'><option></option><option>{html.escape(value)}</option></select>"
    )


def _radio(titulo, valor, checked=False):
    chk = "checked" if checked else ""
    return (
        f"<section><p><b>{html.escape(titulo)}</b></p>"
        f"<label><input type='radio' {chk}>{html.escape(valor)}</label></section>"
    )


def _linha(key, value):
    return f"<div><b>{html.escape(key)}:</b> <span>{html.escape(value)}</span></div>"


def _format_doc(doc):
    if len(doc) == 11:
        return f"{doc[:3]}.{doc[3:6]}.{doc[6:9]}-{doc[9:]}"
    return f"{doc[:2]}.{doc[2:5]}.{doc[5:8]}/{doc[8:12]}-{doc[12:]}"


def _format_brl(valor):
    return "R$ " + format(Decimal(valor), ",.2f").translate(str.maketrans(",.", ".,"))


def _assinar_xml_teste(nota, numero, chave_acesso, dh_proc):
    d_compet = datetime.strptime(nota.data, "%d/%m/%Y").date().isoformat()
    tag_doc = "CPF" if len(nota.doc) == 11 else "CNPJ"
    xml_body = (
        '<NFSe xmlns="http://www.sped.fazenda.gov.br/nfse">'
        f'<infNFSe Id="NFS{chave_acesso}">'
        f"<nNFSe>{numero}</nNFSe>"
        f"<dhProc>{dh_proc}</dhProc>"
        f"<emit><CNPJ>{nota.emitente}</CNPJ></emit>"
        "<DPS><infDPS>"
        f"<dCompet>{d_compet}</dCompet>"
        f"<toma><{tag_doc}>{nota.doc}</{tag_doc}></toma>"
        f"<serv><cServ><xDescServ>{html.escape(nota.descricao)}</xDescServ></cServ></serv>"
        f"<valores><vServPrest><vServ>{nota.valor}</vServ></vServPrest></valores>"
        "</infDPS></DPS>"
        "</infNFSe></NFSe>"
    )
    with tempfile.TemporaryDirectory() as tmp:
        xml_path = Path(tmp) / "simulado.xml"
        xml_path.write_text(xml_body, encoding="utf-8")
        subprocess.run(
            [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                str(APP / "tests" / "assinar_fixture.ps1"),
                str(xml_path),
            ],
            capture_output=True,
            check=True,
            timeout=30,
        )
        return xml_path.read_bytes()


def _pdf_teste(nota, numero, chave_acesso):
    # PDF mínimo válido apenas para simulação local.
    texto = f"DANFSe SIMULADO SEM VALIDADE FISCAL - NF {numero} - {nota.nome} - R$ {nota.valor} - {chave_acesso}"
    content = f"BT /F1 10 Tf 36 750 Td ({texto[:110]}) Tj ET".encode("latin-1", "replace")
    return (
        b"%PDF-1.4\n"
        b"1 0 obj << /Type /Catalog /Pages 2 0 R >> endobj\n"
        b"2 0 obj << /Type /Pages /Kids [3 0 R] /Count 1 >> endobj\n"
        b"3 0 obj << /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents 4 0 R /Resources << /Font << /F1 5 0 R >> >> >> endobj\n"
        + f"4 0 obj << /Length {len(content)} >> stream\n".encode()
        + content
        + b"\nendstream endobj\n"
        b"5 0 obj << /Type /Font /Subtype /Type1 /BaseFont /Helvetica >> endobj\n"
        b"xref\n0 6\n0000000000 65535 f \n"
        b"trailer << /Root 1 0 R /Size 6 >>\nstartxref\n0\n%%EOF\n"
    )


def criar_planilha_exemplo(destino: Path):
    wb = Workbook()
    ws = wb.active
    ws.title = "Notas"
    ws.append(["ID_Nota", "Emitente_CNPJ", "CPF_CNPJ", "Razao_Social", "Email", "Descricao", "Valor", "Competencia"])
    ws.append([
        "SIM-001",
        "38890541000101",
        "12345678900",
        "PACIENTE TESTE SIMULADO",
        "teste@exemplo.local",
        "Ultrassonografia abdominal total (TESTE OFFLINE)",
        "190,00",
        "05/12/2026",
    ])
    ws.append([
        "SIM-002",
        "38890541000101",
        "98765432100",
        "MARIA EXEMPLO FICTICIO",
        "",
        "Endoscopia digestiva alta (TESTE OFFLINE)",
        "350,00",
        "05/12/2026",
    ])
    wb.save(destino)


def main():
    parser = argparse.ArgumentParser(description="Roda simulação 100% offline do Assistente de NFS-e.")
    parser.add_argument("--planilha", help="Opcional: caminho de uma planilha CSV/XLSX para copiar e simular.")
    parser.add_argument("--headless", action="store_true", help="Executa sem abrir janela visível do navegador.")
    parser.add_argument("--slow-mo", type=int, default=350, help="Atraso em ms entre ações no modo visual.")
    args = parser.parse_args()

    sim_dir = APP / "simulacao_teste"
    if sim_dir.exists():
        shutil.rmtree(sim_dir)
    sim_dir.mkdir(parents=True)

    if args.planilha:
        src = Path(args.planilha).resolve()
        sheet_path = sim_dir / ("copia_" + src.name)
        shutil.copy2(src, sheet_path)
    else:
        sheet_path = sim_dir / "lote_ficticio.xlsx"
        criar_planilha_exemplo(sheet_path)

    planilha = Planilha(sheet_path)
    notas_por_indice = list(planilha.notas)
    estado = {"idx": -1, "numero": 9000, "xml": b"", "pdf": b"", "chave": ""}

    def nota_atual():
        return notas_por_indice[max(0, min(estado["idx"], len(notas_por_indice) - 1))]

    def render_page(rota):
        n = nota_atual()
        if rota == "Pessoas":
            return (
                STYLE + BANNER + "<h2>1/4 · Pessoas (Simulado)</h2>"
                "<section><label>Data de Competência<input type='text'></label></section>"
                + _radio("Você irá emitir esta NFS-e como?", "Prestador/Fornecedor", True)
                + f"<section><label>CNPJ<input type='text' disabled value='{html.escape(_format_doc(n.emitente))}'></label>"
                + _select("Regime de Apuração dos Tributos no Simples Nacional", PERFIL["regime"])
                + "</section>"
                + "<section><h3>Tomador/Adquirente do Serviço</h3>"
                "<label><input type='radio' checked>Brasil</label>"
                "<label for='doc'>CPF/CNPJ</label>"
                "<div class='input-group'><input id='doc' type='text'>"
                f"<button type='button' onclick=\"document.querySelector('#nm').value={html.escape(json.dumps(n.nome))}\">"
                "<i class='fa-search'></i> Buscar</button></div>"
                "<label>Nome/Razão Social<input id='nm' type='text' disabled></label>"
                "<label>E-mail<input type='text'></label></section>"
                "<button onclick=\"location.href='Servico'\">Avançar</button>"
            )
        if rota == "Servico":
            return (
                STYLE + BANNER + "<h2>2/4 · Serviço (Simulado)</h2><section>"
                + _select("Município", PERFIL["municipio"])
                + _select("Código de Tributação Nacional", PERFIL["tributacao"])
                + "</section>"
                + _radio("O serviço/fornecimento prestado é um caso de: imunidade, exportação de serviço ou não incidência do ISSQN?", "Não")
                + "<section>"
                + _select("Item da NBS correspondente ao serviço/fornecimento prestado", PERFIL["nbs"])
                + "<label>Descrição do Serviço/Fornecimento<textarea rows='3'></textarea></label></section>"
                + "<button onclick=\"location.href='Tributacao'\">Avançar</button>"
            )
        if rota == "Tributacao":
            return (
                STYLE + BANNER + "<h2>3/4 · Valores / Tributação (Simulado)</h2><section>"
                "<label>Valor da operação/serviço prestado<input type='text'></label></section>"
                + _radio("Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", "Não")
                + "<section>"
                + _select("Situação Tributária do PIS/COFINS", PERFIL["pis"])
                + _select("Tipo de retenção do PIS/COFINS/CSLL", PERFIL["retencao"])
                + "</section>"
                + _radio("Valor aproximado dos tributos", "Informar alíquota do Simples Nacional")
                + "<section><label>Alíquota no Simples Nacional<input type='text'></label></section>"
                + "<button onclick=\"location.href='EmitirNFSe'\">Avançar</button>"
            )
        if rota == "EmitirNFSe":
            doc_label = "CPF" if len(n.doc) == 11 else "CNPJ"
            return (
                STYLE + BANNER + "<h2>4/4 · Prévia da NFS-e (Simulado)</h2>"
                "<section><h3>Tomador/Adquirente do Serviço</h3>"
                + _linha("Nome/Razão Social", n.nome)
                + _linha(doc_label, _format_doc(n.doc))
                + "</section><section>"
                + _linha("Descrição do Serviço/Fornecimento", n.descricao)
                + _linha("Local de Fornecimento/Prestação do Serviço", PERFIL["municipio"])
                + _linha("Item da NBS correspondente ao serviço/fornecimento prestado", PERFIL["nbs"])
                + _linha("Tributação do ISSQN sobre o serviço prestado", "Operação Tributável")
                + _linha("Regime Especial de Tributação", "Nenhum")
                + _linha("Valor da operação/serviço prestado", _format_brl(n.valor))
                + _linha("Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", "Não")
                + "</section>"
                + "<button onclick=\"location.href='NFSe/Index'\">Emitir NFS-e</button>"
            )
        if rota == "NFSe/Index":
            estado["numero"] += 1
            numero = str(estado["numero"])
            chave = f"210750622388905410001015600000000000{numero:>04s}2612050000"[:50].ljust(50, "0")
            dh_proc = datetime.now().astimezone().isoformat(timespec="seconds")
            estado["chave"] = chave
            estado["xml"] = _assinar_xml_teste(n, numero, chave, dh_proc)
            estado["pdf"] = _pdf_teste(n, numero, chave)
            xml_b64 = base64.b64encode(estado["xml"]).decode("ascii")
            pdf_b64 = base64.b64encode(estado["pdf"]).decode("ascii")
            return (
                STYLE + BANNER
                + "<div class='ok'>A NFS-e foi gerada com sucesso</div>"
                + f"<section><p><b>Chave de acesso:</b></p><p>{chave}</p>"
                + f"<p><b>Número simulado:</b> {numero} &nbsp;|&nbsp; <b>Tomador:</b> {html.escape(n.nome)}</p>"
                + f"<a class='btn' download='nota.xml' href='data:text/xml;base64,{xml_b64}'>Baixar XML</a>"
                + f"<a class='btn' download='nota.pdf' href='data:application/pdf;base64,{pdf_b64}'>Baixar DANFSe</a>"
                + "</section>"
            )
        return None

    print("=== SIMULAÇÃO OFFLINE (SEM VALIDADE FISCAL) ===")
    print(f"Planilha usada: {sheet_path}")
    print(f"Pasta de saída: {sim_dir / 'notas_emitidas'}")
    print("Rede bloqueada: nenhuma requisição sai para o site real.\n")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=args.headless, slow_mo=0 if args.headless else args.slow_mo)
        context = browser.new_context(accept_downloads=True)
        page = context.new_page()

        def interceptar(route):
            url = route.request.url
            if url.startswith(BASE):
                rota = urlsplit(url).path[len("/EmissorNacional/DPS/"):].strip("/")
                if rota == "Pessoas":
                    estado["idx"] += 1
                body = render_page(rota)
                if body is not None:
                    route.fulfill(status=200, content_type="text/html; charset=utf-8", body=body)
                    return
            # Qualquer outra URL externa é abortada imediatamente.
            route.abort()

        page.route("**/*", interceptar)
        page.goto(BASE + "Pessoas")
        estado["idx"] = -1  # Reinicia antes da primeira nota real do lote.

        portal = Nacional(page, lambda msg: print("  ", msg), PERFIL)
        try:
            processar(
                planilha,
                portal,
                sim_dir / "notas_emitidas",
                sim_dir / "estado",
                lambda msg: print("->", msg),
                lambda: None,
            )
        finally:
            portal.fechar()
            browser.close()

    print("\n=== SIMULAÇÃO CONCLUÍDA COM SUCESSO ===")
    print(f"Arquivos gerados em: {sim_dir / 'notas_emitidas'}")
    print(f"Planilha atualizada: {sheet_path}")


if __name__ == "__main__":
    main()
