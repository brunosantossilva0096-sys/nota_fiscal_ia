"""Emissão serial com reservas duráveis. Sucesso fiscal e arquivo salvo são estados distintos."""
import hashlib
import json
import os
import re
import sqlite3
from contextlib import contextmanager
from dataclasses import asdict
from datetime import datetime
from pathlib import Path

from playwright.sync_api import sync_playwright

from .arquivos import arquivar
from .nacional import Nacional, oficial
from .planilha import Planilha, documento


def extrair_numero_chave(acesso: str) -> str:
    """Extrai o número da NFS-e a partir da chave de acesso de 50 dígitos do Emissor Nacional."""
    texto = str(acesso or "").strip()
    if re.fullmatch(r"\d{50}", texto):
        return texto[23:36].lstrip("0") or "0"
    return texto or "S/N"


@contextmanager
def trava(path):
    # Um segundo processo não pode dirigir a mesma aba durante um lote.
    import msvcrt
    with open(path, "a+b") as file:
        file.seek(0)
        try:
            msvcrt.locking(file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError as exc:
            raise ValueError("Outra execução já está usando o navegador.") from exc
        try:
            yield
        finally:
            file.seek(0)
            msvcrt.locking(file.fileno(), msvcrt.LK_UNLCK, 1)


def processar(planilha, portal, destino, estado, log, check, baixar_notas: bool = True, callback_linha=None):
    destino, estado = Path(destino), Path(estado)
    destino.mkdir(parents=True, exist_ok=True)
    estado.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(estado / "notas.sqlite3")
    try:
        db.execute("CREATE TABLE IF NOT EXISTS notas (chave TEXT PRIMARY KEY, dados TEXT, fase TEXT)")
        db.execute("CREATE TABLE IF NOT EXISTS recibos (chave TEXT PRIMARY KEY, acesso TEXT NOT NULL)")
        def salvar(n, dados, fase):
            with db:
                db.execute("INSERT INTO notas VALUES(?,?,?) ON CONFLICT(chave) DO UPDATE SET fase=excluded.fase",
                           (n.chave, dados, fase))
        def avisar(n, situacao, detalhe=""):
            if callback_linha:
                callback_linha(n, situacao, detalhe)
        for n in planilha.notas:
            check()
            if n.status == "Emitida":
                log(f"Linha {n.linha} já registrada na planilha.")
                avisar(n, "Já emitida")
                continue
            planilha.inalterada()
            dados = asdict(n)
            for field in ("linha", "status"):
                dados.pop(field)
            digest = hashlib.sha256(json.dumps(dados, sort_keys=True, ensure_ascii=False).encode()).hexdigest()
            row = db.execute("SELECT dados,fase FROM notas WHERE chave=?", (n.chave,)).fetchone()
            if row and row[0] != digest:
                avisar(n, "Divergência")
                raise ValueError(f"Linha {n.linha}: os dados desse ID mudaram. Confira o histórico antes de continuar.")
            stage = destino / ".pendentes" / n.chave
            stage.mkdir(parents=True, exist_ok=True)
            fase = row[1] if row else "nova"
            log(f"Linha {n.linha} · {n.nome} · R$ {n.valor}")
            avisar(n, "Processando")
            if fase == "enviando":
                avisar(n, "Envio incerto")
                raise ValueError(f"Linha {n.linha}: envio anterior sem confirmação. Verifique as notas emitidas no portal. O robô não repetirá o clique.")
            if fase == "nova":
                portal.preencher(n)
                check()
                planilha.inalterada()
                salvar(n, digest, "enviando")
                portal.emitir()
                salvar(n, digest, "emitida")
                acesso = portal.chave_recibo()
                with db:
                    db.execute("INSERT INTO recibos VALUES(?,?)", (n.chave, acesso))
                try:
                    portal.p.screenshot(path=str(stage / "comprovante.png"), timeout=10000)
                except Exception:
                    log("O print falhou. Prosseguindo com os documentos oficiais.")
                if baixar_notas:
                    portal.baixar(stage)
            recibo = db.execute("SELECT acesso FROM recibos WHERE chave=?", (n.chave,)).fetchone()
            if baixar_notas:
                if fase == "emitida" and recibo and not all((stage / f).is_file() for f in ("nota.xml", "nota.pdf")):
                    log("Retomando somente os downloads da nota já emitida.")
                    if portal.chave_recibo() == recibo[0]:
                        portal.baixar(stage)
                if not all((stage / name).is_file() for name in ("nota.pdf", "nota.xml")):
                    avisar(n, "Download pendente")
                    raise ValueError(f"Linha {n.linha}: nota já emitida. Complete nota.xml e nota.pdf a partir da mesma nota em {stage}, depois reabra a planilha. Não haverá reemissão.")
                numero, dia, xml, pdf = arquivar(stage / "nota.xml", stage / "nota.pdf", n, destino,
                                                recibo[0] if recibo else None)
                salvar(n, digest, "arquivada")
                planilha.registrar(n, numero, dia, xml, pdf)
                salvar(n, digest, "registrada")
                avisar(n, f"Emitida (NF {numero})")
                log(f"NF {numero} registrada na linha {n.linha} · {xml.parent}")
            else:
                acesso_val = recibo[0] if recibo else ""
                numero = extrair_numero_chave(acesso_val)
                dia = datetime.now().date().isoformat()
                planilha.registrar(n, numero, dia, "", "")
                salvar(n, digest, "registrada")
                avisar(n, f"Emitida sem download (NF {numero})")
                log(f"NF {numero} emitida e registrada na linha {n.linha} (sem download de XML/PDF, conforme opção).")
    finally:
        db.close()


def aplicar_modo_janela(page, segundo_plano: bool, log=lambda _m: None) -> None:
    """Alterna a janela do navegador entre minimizada (2º plano) ou visível (1º plano) via CDP."""
    cdp = None
    try:
        cdp = page.context.new_cdp_session(page)
        wid = cdp.send("Browser.getWindowForTarget")["windowId"]
        if segundo_plano:
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "minimized"}})
            log("Modo 2º plano ativo: navegador minimizado (seu mouse, teclado e tela ficam livres).")
        else:
            cdp.send("Browser.setWindowBounds", {"windowId": wid, "bounds": {"windowState": "normal"}})
            page.bring_to_front()
            log("Modo 1º plano ativo: navegador visível na tela para acompanhamento.")
    except Exception:
        if not segundo_plano:
            try:
                page.bring_to_front()
            except Exception:
                pass
    finally:
        if cdp is not None:
            try:
                cdp.detach()
            except Exception:
                pass


def executar(arquivo, perfil, destino, estado, log, check, baixar_notas: bool = True, callback_linha=None, segundo_plano: bool = False):
    emitente_padrao = str(perfil.get("emitente_cnpj", "")).strip()
    planilha = Planilha(arquivo, emitente_padrao=emitente_padrao)
    pendentes = [n for n in planilha.notas if n.status != "Emitida"]
    if not pendentes:
        log("Todas as notas já constam como emitidas.")
        return
    if emitente_padrao:
        esperado = documento(emitente_padrao)
        for n in pendentes:
            if n.emitente != esperado:
                raise ValueError(f"Linha {n.linha}: Emitente_CNPJ ({n.emitente}) diverge do CNPJ configurado no perfil ({esperado}).")
    estado.mkdir(parents=True, exist_ok=True)
    with trava(estado / "sessao.lock"), sync_playwright() as pw:
        try:
            browser = pw.chromium.connect_over_cdp("http://127.0.0.1:9222", timeout=6000)
        except Exception as exc:
            raise ValueError("Sessão indisponível. Use 'Abrir Navegador do Portal' e entre no portal nesse navegador.") from exc
        tabs = [p for c in browser.contexts for p in c.pages
                if oficial(p.url) and "/emissornacional" in p.url.lower()]
        if len(tabs) != 1:
            raise ValueError("Deixe uma única aba do Emissor Nacional no navegador preparado.")
        aplicar_modo_janela(tabs[0], segundo_plano=segundo_plano, log=log)
        portal = Nacional(tabs[0], log, perfil, check)
        try:
            processar(planilha, portal, destino, estado, log, check, baixar_notas=baixar_notas, callback_linha=callback_linha)
        except (ValueError, PermissionError):
            raise
        except Exception as exc:
            etapa = getattr(portal, "ultima_acao", "") or getattr(portal, "etapa", "portal")
            raise ValueError(
                f"Falha no portal durante '{etapa}' ({type(exc).__name__}). Confira a aba do Emissor Nacional."
            ) from exc
        finally:
            portal.fechar()
        # Sair do cliente desconecta Playwright. A janela autenticada continua aberta.
