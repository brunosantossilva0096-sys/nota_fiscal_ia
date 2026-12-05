"""Executor Playwright: somente ações declarativas revisadas, sem eval/exec."""
from __future__ import annotations

import json
import os
import time
import uuid
from datetime import datetime
from pathlib import Path

from playwright.sync_api import expect, sync_playwright

from .journal import Journal
from .schema import Flow, Target, origin

TIMEOUT_MS = 10_000


def locate(page, target: Target):
    scope = page.frame_locator(target.iframe_css) if target.iframe_css else page
    if target.kind == "role":
        return scope.get_by_role(target.role, name=target.value, exact=True)
    if target.kind == "label":
        return scope.get_by_label(target.value, exact=True)
    if target.kind == "placeholder":
        return scope.get_by_placeholder(target.value, exact=True)
    if target.kind == "text":
        return scope.get_by_text(target.value, exact=True)
    return scope.locator(target.value)


def perform(page, step, customer, job):
    """Não há retry do clique: o auto-wait do Playwright aguarda antes de agir."""
    if step.action == "manual":
        job.pause(step.description, pump=lambda: page.wait_for_timeout(250))
        return
    if step.action == "wait":
        if step.target:
            locate(page, step.target).wait_for(state="visible", timeout=TIMEOUT_MS)
        else:
            end = time.monotonic() + step.wait_ms / 1000
            while time.monotonic() < end:
                job.check()
                page.wait_for_timeout(min(100, max(1, int((end - time.monotonic()) * 1000))))
        return
    target = locate(page, step.target)
    # Estrito: nunca escolher .first() para disfarçar localizadores ambíguos.
    target.wait_for(state="visible", timeout=TIMEOUT_MS)
    value = customer.value(step.field, step.value_format) if step.field else step.literal
    if step.action == "click":
        target.click(timeout=TIMEOUT_MS)
    elif step.action == "fill":
        target.fill(value, timeout=TIMEOUT_MS)
    elif step.action == "select":
        target.select_option(label=value, timeout=TIMEOUT_MS)
    elif step.action == "check":
        target.check(timeout=TIMEOUT_MS)
    elif step.action == "assert_value":
        expect(target).to_have_value(value, timeout=TIMEOUT_MS)


def run_batch(job, flow: Flow, customers, reference: str, root: Path,
              dry_run: bool = True, extra_origins: list[str] | None = None,
              headless: bool = False, manual_login: bool = True):
    """headless/manual_login existem para testes; a interface sempre abre navegador visível."""
    issues = flow.execution_issues()
    if issues:
        raise ValueError("Fluxo ainda não está pronto: " + "; ".join(issues))
    if not reference.strip() or not customers:
        raise ValueError("Informe a referência da emissão e ao menos um cliente.")
    allowed = {origin(flow.initial_url), origin(flow.repeat_url)}
    allowed.update(origin(url.strip()) for url in (extra_origins or []) if url.strip())
    keys = [c.invoice_key(reference, origin(flow.repeat_url)) for c in customers]
    if len(keys) != len(set(keys)):
        raise ValueError("Há clientes/notas idênticos no lote. Remova as linhas duplicadas.")
    root.mkdir(parents=True, exist_ok=True)
    lock_path = root / ".execution.lock"
    try:
        lock = os.open(lock_path, os.O_CREAT | os.O_EXCL | os.O_WRONLY)
    except FileExistsError as exc:
        raise RuntimeError("Já existe uma execução. Se houve queda, encerre o processo antigo e consulte o README antes de remover .execution.lock.") from exc
    journal = None
    results = []
    try:
        with os.fdopen(lock, "w") as handle:
            handle.write(str(os.getpid()))
        run_id = datetime.now().strftime("%Y%m%d_%H%M%S") + "_" + uuid.uuid4().hex[:8]
        run_dir = root / run_id
        run_dir.mkdir()
        (run_dir / "fluxo_revisado.json").write_text(flow.model_dump_json(indent=2), encoding="utf-8")
        journal = Journal(root / "historico.sqlite3")
        job.emit("run_dir", path=str(run_dir))
        with sync_playwright() as pw:
            browser = pw.chromium.launch(headless=headless)
            try:
                context = browser.new_context(viewport={"width": flow.viewport_width, "height": flow.viewport_height},
                                              accept_downloads=False)
                page = context.new_page()
                page.set_default_timeout(TIMEOUT_MS)
                page.set_default_navigation_timeout(30_000)
                page.goto(flow.initial_url, wait_until="domcontentloaded")
                if manual_login:
                    job.pause("Faça login no navegador aberto (incluindo MFA/certificado/CAPTCHA). Depois clique em Continuar na interface.",
                              pump=lambda: page.wait_for_timeout(250))
                if len(context.pages) != 1:
                    raise RuntimeError("Feche as abas extras do login e reinicie; o executor usa uma aba.")
                if origin(page.url) not in allowed:
                    raise RuntimeError("Após o login, volte ao portal aprovado antes de continuar.")
                blocked = []
                dialogs = []

                def route_navigation(route):
                    req = route.request
                    if req.is_navigation_request():
                        try:
                            permitted = origin(req.url) in allowed
                        except ValueError:
                            permitted = False
                        if not permitted:
                            blocked.append(True)
                            route.abort()
                            return
                    route.continue_()

                def dismiss_dialog(dialog):
                    dialogs.append(True)
                    dialog.dismiss()

                # Login manual pode usar outro provedor. Só depois ativamos a restrição.
                context.route("**/*", route_navigation)
                page.on("dialog", dismiss_dialog)

                def check_page():
                    if blocked:
                        raise RuntimeError("Navegação fora das origens aprovadas bloqueada. Revise o fluxo.")
                    if dialogs:
                        raise RuntimeError("Portal abriu diálogo nativo não suportado. A emissão precisa de conferência.")
                    if len(context.pages) != 1:
                        raise RuntimeError("O portal abriu outra aba. Adapte o roteiro para esse portal.")
                    if origin(page.url) not in allowed:
                        raise RuntimeError("Página fora das origens aprovadas.")

                for index, (customer, key) in enumerate(zip(customers, keys), start=1):
                    job.check()
                    job.emit("progress", current=index, total=len(customers))
                    if not dry_run:
                        previous = journal.claim(key, reference)
                        if previous:
                            result = {"cliente": index, "status": "bloqueado_duplicidade", "anterior": previous, "chave": key}
                            results.append(result)
                            job.emit("result", **result)
                            job.log(f"Cliente {index}: registro anterior '{previous}'; nenhuma ação executada.")
                            continue
                    submitted = False
                    confirmed = False
                    screenshot = ""
                    try:
                        page.goto(flow.repeat_url, wait_until="domcontentloaded")
                        check_page()
                        success = locate(page, flow.success_target)
                        for step in flow.steps:
                            job.check()
                            check_page()
                            if step.irreversible and not submitted:
                                # Uma mensagem velha jamais pode ser usada como evidência.
                                if success.count() and success.is_visible():
                                    raise RuntimeError("A evidência de sucesso já estava visível antes de emitir. Revise success_target.")
                                if dry_run:
                                    job.log("Teste: preenchimento concluído; parando antes do primeiro clique de emissão.")
                                    break
                                # Persistir ANTES do clique: timeout/crash posterior fica bloqueado.
                                journal.update(key, "submitting")
                                submitted = True
                            job.log(f"Cliente {index} — executando passo {step.id}: {step.description}")
                            perform(page, step, customer, job)
                            job.log(f"Ação executada: {step.description}")
                        check_page()
                        if dry_run:
                            status = "simulado_sem_emitir"
                        else:
                            expect(success).to_be_visible(timeout=TIMEOUT_MS)
                            check_page()
                            confirmed = True
                            status = "emitida"
                            journal.update(key, "success")
                            job.log("Nota emitida com sucesso! Evidência de conclusão encontrada no portal.")
                        path = run_dir / f"{index:04d}_{key[:12]}_{status}.png"
                        try:
                            page.screenshot(path=str(path), full_page=True, timeout=TIMEOUT_MS)
                            screenshot = str(path)
                        except Exception:
                            job.log("Não foi possível salvar o print. O status da emissão foi preservado; não reemita por esse motivo.")
                        if confirmed:
                            journal.update(key, "success", screenshot)
                        result = {"cliente": index, "status": status, "chave": key, "print": screenshot}
                        results.append(result)
                        job.emit("result", **result)
                    except Exception as exc:
                        status = "emitida" if confirmed else ("resultado_incerto" if submitted else "falha_antes_emissao")
                        if not dry_run:
                            journal.update(key, "success" if confirmed else ("unknown" if submitted else "failed_before_submit"))
                        try:
                            path = run_dir / f"{index:04d}_{key[:12]}_{status}.png"
                            page.screenshot(path=str(path), full_page=True, timeout=TIMEOUT_MS)
                            screenshot = str(path)
                        except Exception:
                            pass
                        result = {"cliente": index, "status": status, "chave": key, "print": screenshot,
                                  "erro": str(exc) if type(exc) in {RuntimeError, ValueError} else type(exc).__name__}
                        results.append(result)
                        job.emit("result", **result)
                        job.log(f"Lote interrompido no cliente {index}: {status}. Confira o portal antes de repetir.")
                        break
                    finally:
                        (run_dir / "relatorio.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                # Também salvar relatórios de lotes inteiramente bloqueados por duplicidade.
                (run_dir / "relatorio.json").write_text(json.dumps(results, ensure_ascii=False, indent=2), encoding="utf-8")
                job.log("Processamento do lote encerrado. Consulte os resultados por cliente.")
            finally:
                browser.close()
    finally:
        if journal:
            journal.close()
        lock_path.unlink(missing_ok=True)
