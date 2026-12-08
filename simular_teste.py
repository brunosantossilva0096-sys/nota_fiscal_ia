"""Simulação 100% offline do Assistente de NFS-e (sem acesso ao portal real e sem validade fiscal)."""
from __future__ import annotations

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
from rpa.perfis import CNPJ_PADRAO, normalizar_perfil
from rpa.planilha import Planilha

APP = Path(__file__).resolve().parent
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


def _select(label, value, extras=()):
    ident = label.replace(" ", "_").replace("/", "_")
    opcoes = list(dict.fromkeys([""] + [value] + list(extras)))
    opts_html = "".join(f"<option>{html.escape(o)}</option>" for o in opcoes)
    return f"<label for='{ident}'>{html.escape(label)}</label><select id='{ident}'>{opts_html}</select>"


def _radio(titulo, opcoes, checked_value=None):
    radios = "".join(
        f"<label><input type='radio' name='{html.escape(titulo)}' {'checked' if op == checked_value else ''}>{html.escape(op)}</label>"
        for op in opcoes
    )
    return f"<section><p><b>{html.escape(titulo)}</b></p>{radios}</section>"


def _extras_html(perfil, etapa):
    blocos = []
    for item in perfil.get("campos_extras") or []:
        if item.get("etapa") != etapa:
            continue
        rot = item.get("rotulo", "")
        acao = item.get("acao", "fill")
        val = item.get("valor", "")
        if acao == "fill":
            blocos.append(f"<label>{html.escape(rot)}<input type='text'></label>")
        elif acao == "select":
            blocos.append(_select(rot, val))
        elif acao == "radio":
            opcoes = list(dict.fromkeys(["Não", "Sim", val])) if val else ["Não", "Sim"]
            blocos.append(_radio(rot, opcoes))
        elif acao == "check":
            blocos.append(f"<label><input type='checkbox'>{html.escape(rot)}</label>")
    return f"<section>{''.join(blocos)}</section>" if blocos else ""


def _linha(key, value):
    return f"<div><b>{html.escape(key)}:</b> <span>{html.escape(value)}</span></div>"


def _format_doc(doc):
    if len(doc) == 11:
        return f"{doc[:3]}.{doc[3:6]}.{doc[6:9]}-{doc[9:]}"
    return f"{doc[:2]}.{doc[2:5]}.{doc[5:8]}/{doc[8:12]}-{doc[12:]}"


def _format_brl(valor):
    return "R$ " + format(Decimal(valor), ",.2f").translate(str.maketrans(",.", ".,"))


def _gerar_xml_bruto(nota, numero, chave_acesso, dh_proc):
    d_compet = datetime.strptime(nota.data, "%d/%m/%Y").date().isoformat()
    tag_doc = "CPF" if len(nota.doc) == 11 else "CNPJ"
    return (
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


def _preparar_recibos_simulados(notas, baixar_notas: bool) -> dict[str, dict]:
    """Pré-gera chaves, PDFs e XMLs assinados em uma única chamada PowerShell."""
    recibos: dict[str, dict] = {}
    dh_proc = datetime.now().astimezone().isoformat(timespec="seconds")
    pendentes = [n for n in notas if n.status != "Emitida"]
    with tempfile.TemporaryDirectory() as tmp:
        tmp_dir = Path(tmp)
        caminhos: list[tuple[str, Path]] = []
        for idx, n in enumerate(pendentes, start=1):
            numero = str(9000 + idx)
            # Layout 50 dígitos: 7 IBGE + 2 amb + 14 CNPJ + 13 nNFSe + 14 sufixo.
            chave = f"210750622{n.emitente}{int(numero):013d}26120000000000"[:50]
            xml_path = tmp_dir / f"nota_{idx}.xml"
            if baixar_notas:
                xml_path.write_text(_gerar_xml_bruto(n, numero, chave, dh_proc), encoding="utf-8")
                caminhos.append((n.chave, xml_path))
            recibos[n.chave] = {
                "numero": numero,
                "chave": chave,
                "xml": b"",
                "pdf": _pdf_teste(n, numero, chave) if baixar_notas else b"",
            }
        if baixar_notas and caminhos:
            assinar_ps = str(APP / "tests" / "assinar_fixture.ps1").replace("'", "''")
            comandos = "; ".join(
                f"& '{assinar_ps}' '{str(p).replace(chr(39), chr(39) * 2)}'" for _k, p in caminhos
            )
            subprocess.run(
                [
                    "powershell.exe",
                    "-NoProfile",
                    "-NonInteractive",
                    "-ExecutionPolicy",
                    "Bypass",
                    "-Command",
                    comandos,
                ],
                capture_output=True,
                check=True,
                timeout=60,
                creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
            )
            for chave_nota, xml_path in caminhos:
                recibos[chave_nota]["xml"] = xml_path.read_bytes()
    return recibos


def _pdf_teste(nota, numero, chave_acesso):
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


def criar_planilha_exemplo(destino: Path, emitente_cnpj: str = CNPJ_PADRAO):
    wb = Workbook()
    ws = wb.active
    ws.title = "Notas"
    ws.append(["ID_Nota", "Emitente_CNPJ", "CPF_CNPJ", "Razao_Social", "Email", "Descricao", "Valor", "Competencia"])
    ws.append([
        "SIM-001",
        emitente_cnpj,
        "12345678900",
        "PACIENTE TESTE SIMULADO",
        "teste@exemplo.local",
        "Ultrassonografia abdominal total (TESTE OFFLINE)",
        "190,00",
        "05/12/2026",
    ])
    ws.append([
        "SIM-002",
        emitente_cnpj,
        "98765432100",
        "MARIA EXEMPLO FICTICIO",
        "",
        "Endoscopia digestiva alta (TESTE OFFLINE)",
        "350,00",
        "05/12/2026",
    ])
    wb.save(destino)


def executar_simulacao(
    planilha_origem: Path | None = None,
    perfil: dict | None = None,
    headless: bool = False,
    slow_mo: int = 350,
    baixar_notas: bool = True,
    log=print,
    check=lambda: None,
    callback_linha=None,
    sim_dir: Path | None = None,
) -> tuple[Path, Path]:
    """Executa uma simulação completa offline com o perfil fornecido, sem validade fiscal."""
    if perfil is None:
        perfil = json.loads((APP / "perfil_nacional.json").read_text("utf-8"))
    perfil = normalizar_perfil(perfil)
    emitente_padrao = perfil.get("emitente_cnpj", CNPJ_PADRAO)

    destino_sim = Path(sim_dir) if sim_dir else (APP / "simulacao_teste")
    if destino_sim.exists():
        shutil.rmtree(destino_sim)
    destino_sim.mkdir(parents=True)

    if planilha_origem:
        src = Path(planilha_origem).resolve()
        sheet_path = destino_sim / ("copia_" + src.name)
        shutil.copy2(src, sheet_path)
    else:
        sheet_path = destino_sim / "lote_ficticio.xlsx"
        criar_planilha_exemplo(sheet_path, emitente_cnpj=emitente_padrao)

    planilha = Planilha(sheet_path, emitente_padrao=emitente_padrao)
    notas_por_indice = [n for n in planilha.notas if n.status != "Emitida"] or list(planilha.notas)
    recibos_prontos = _preparar_recibos_simulados(planilha.notas, baixar_notas=baixar_notas)
    estado = {"idx": -1}

    def nota_atual():
        return notas_por_indice[max(0, min(estado["idx"], len(notas_por_indice) - 1))]

    def render_page(rota):
        n = nota_atual()
        if rota == "Pessoas":
            return (
                STYLE + BANNER + "<h2>1/4 · Pessoas (Simulado)</h2>"
                + _radio("Preencher as informações IBS/CBS?", ["Sim", "Não"])
                + "<section><label>Data de Competência<input type='text'></label></section>"
                + _radio("Você irá emitir esta NFS-e como?", ["Prestador/Fornecedor"], "Prestador/Fornecedor")
                + f"<section><label>CNPJ<input type='text' disabled value='{html.escape(_format_doc(n.emitente))}'></label>"
                + _select("Regime de Apuração dos Tributos no Simples Nacional", perfil["regime"])
                + "</section>"
                + "<section><h3>Tomador/Adquirente do Serviço</h3>"
                "<label><input type='radio' checked>Brasil</label>"
                "<label for='doc'>CPF/CNPJ</label>"
                "<div class='input-group'><input id='doc' type='text'>"
                f"<button type='button' onclick=\"document.querySelector('#nm').value={html.escape(json.dumps(n.nome))}\">"
                "<i class='fa-search'></i> Buscar</button></div>"
                "<label>Nome/Razão Social<input id='nm' type='text' disabled></label>"
                "<label>E-mail<input type='text'></label></section>"
                + _extras_html(perfil, "Pessoas")
                + "<button onclick=\"location.href='Servico'\">Avançar</button>"
            )
        if rota == "Servico":
            return (
                STYLE + BANNER + "<h2>2/4 · Serviço (Simulado)</h2><section>"
                + _select("Município", perfil["municipio"])
                + _select("Código de Tributação Nacional", perfil["tributacao"])
                + "</section>"
                + _radio(
                    "O serviço/fornecimento prestado é um caso de: imunidade, exportação de serviço ou não incidência do ISSQN?",
                    ["Não", "Sim"],
                )
                + "<section>"
                + _select("Item da NBS correspondente ao serviço/fornecimento prestado", perfil["nbs"])
                + "<label>Descrição do Serviço/Fornecimento<textarea rows='3'></textarea></label></section>"
                + _extras_html(perfil, "Servico")
                + "<button onclick=\"location.href='Tributacao'\">Avançar</button>"
            )
        if rota == "Tributacao":
            return (
                STYLE + BANNER + "<h2>3/4 · Valores / Tributação (Simulado)</h2><section>"
                "<label>Valor da operação/serviço prestado<input type='text'></label></section>"
                + _radio("Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", ["Não", "Sim"])
                + "<section>"
                + _select("Situação Tributária do PIS/COFINS", perfil["pis"])
                + _select("Tipo de retenção do PIS/COFINS/CSLL", perfil["retencao"])
                + "</section>"
                + _radio(
                    "Valor aproximado dos tributos",
                    [
                        "Informar alíquota do Simples Nacional",
                        "Preencher os valores monetários em cada NFS-e emitida",
                        "Configurar os valores percentuais correspondentes",
                    ],
                )
                + "<section><label>Alíquota no Simples Nacional<input type='text'></label></section>"
                + _extras_html(perfil, "Tributacao")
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
                + _linha("Local de Fornecimento/Prestação do Serviço", perfil["municipio"])
                + _linha("Item da NBS correspondente ao serviço/fornecimento prestado", perfil["nbs"])
                + _linha("Tributação do ISSQN sobre o serviço prestado", perfil.get("tributacao_issqn_previa", "Operação Tributável"))
                + _linha("Regime Especial de Tributação", perfil.get("regime_especial_previa", "Nenhum"))
                + _linha("Valor da operação/serviço prestado", _format_brl(n.valor))
                + _linha("Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", perfil.get("retencao_issqn", "Não"))
                + "</section>"
                + "<button onclick=\"location.href='NFSe/Index'\">Emitir NFS-e</button>"
            )
        if rota == "NFSe/Index":
            rec = recibos_prontos.get(n.chave) or {
                "numero": "9001",
                "chave": f"210750622{n.emitente}{9001:013d}26120000000000"[:50],
                "xml": b"",
                "pdf": b"",
            }
            numero = rec["numero"]
            chave = rec["chave"]
            xml_b64 = base64.b64encode(rec["xml"]).decode("ascii")
            pdf_b64 = base64.b64encode(rec["pdf"]).decode("ascii")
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

    log("=== SIMULAÇÃO OFFLINE (SEM VALIDADE FISCAL) ===")
    log(f"Planilha usada: {sheet_path}")
    log(f"Emitente padrão: {emitente_padrao} | Baixar XML/PDF: {'Sim' if baixar_notas else 'Não'}")
    log("Rede bloqueada: nenhuma requisição sai para o site real.")

    with sync_playwright() as pw:
        browser = pw.chromium.launch(headless=headless, slow_mo=0 if headless else slow_mo)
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
            route.abort()

        page.route("**/*", interceptar)
        page.goto(BASE + "Pessoas")
        estado["idx"] = -1

        portal = Nacional(page, log, perfil, check)
        try:
            processar(
                planilha,
                portal,
                destino_sim / "notas_emitidas",
                destino_sim / "estado",
                log,
                check,
                baixar_notas=baixar_notas,
                callback_linha=callback_linha,
            )
        finally:
            portal.fechar()
            browser.close()

    return sheet_path, destino_sim / "notas_emitidas"


def main():
    parser = argparse.ArgumentParser(description="Roda simulação 100% offline do Assistente de NFS-e.")
    parser.add_argument("--planilha", help="Opcional: caminho de uma planilha CSV/XLSX para copiar e simular.")
    parser.add_argument("--headless", action="store_true", help="Executa sem abrir janela visível do navegador.")
    parser.add_argument("--segundo-plano", action="store_true", help="Executa a simulação em 2º plano (sem abrir janela).")
    parser.add_argument("--sem-download", action="store_true", help="Simula emissão sem baixar XML e PDF.")
    parser.add_argument("--slow-mo", type=int, default=350, help="Atraso em ms entre ações no modo visual.")
    args = parser.parse_args()

    sheet_path, out_dir = executar_simulacao(
        planilha_origem=Path(args.planilha) if args.planilha else None,
        headless=args.headless or args.segundo_plano,
        slow_mo=args.slow_mo,
        baixar_notas=not args.sem_download,
    )
    print("\n=== SIMULAÇÃO CONCLUÍDA COM SUCESSO ===")
    print(f"Arquivos gerados em: {out_dir}")
    print(f"Planilha atualizada: {sheet_path}")


if __name__ == "__main__":
    main()
