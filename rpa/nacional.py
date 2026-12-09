"""Adaptador da Emissão Completa do Emissor Nacional (nfse.gov.br). Só age no DOM esperado."""
import re
import time
import unicodedata
from decimal import Decimal
from urllib.parse import urlsplit

from playwright.sync_api import expect

from .customers import parse_amount
from .planilha import documento

BASE = "https://www.nfse.gov.br/EmissorNacional/DPS/"
HOSTS = {"nfse.gov.br", "www.nfse.gov.br"}
SUCCESS = "A NFS-e foi gerada com sucesso"


def oficial(url):
    p = urlsplit(url)
    return p.scheme == "https" and p.hostname in HOSTS and p.port in (443, None) and not p.username and not p.password


def rotulo(text):
    base = str(text or "").strip().rstrip(":*.?")
    return re.compile(r"^\s*" + re.escape(base).replace("/", r"\/") + r"(?:\s*[:*.?])*\s*$", re.I)


def normalizar_texto(text):
    sem_acento = "".join(
        c for c in unicodedata.normalize("NFKD", str(text or "")) if not unicodedata.combining(c)
    )
    return " ".join(sem_acento.split()).casefold().rstrip(":*.?")


def unico(loc, nome):
    if not loc.count():
        try:
            loc.first.wait_for(state="attached", timeout=10_000)
        except Exception as exc:
            raise ValueError(f"Não encontrei '{nome}' na tela esperada em 10 segundos.") from exc
    if loc.count() != 1:
        raise ValueError(f"Elemento ausente ou ambíguo: '{nome}' (encontrados: {loc.count()}). Confira a tela no portal.")
    return loc


class Nacional:
    def __init__(self, page, log, perfil, check=lambda: None):
        self.p, self.log, self.perfil, self.check = page, log, perfil, check
        self.inicio = "https://" + urlsplit(page.url).netloc + "/EmissorNacional/DPS/Pessoas"
        self.etapa = ""
        self.ultima_acao = "Inicialização"
        self.dialogo = False
        self.ultima_msg_dialogo = ""

        def dialogo(dialog):
            self.dialogo = True
            self.ultima_msg_dialogo = (dialog.message or "").strip()
            dialog.dismiss()

        self._dialog = dialogo
        self.p.on("dialog", self._dialog)
        self.p.set_default_timeout(10_000)

    def fechar(self):
        self.p.remove_listener("dialog", self._dialog)

    def _rotas_validas(self, etapa):
        alvo = etapa.strip("/").lower()
        rotas = {"/emissornacional/dps/" + alvo}
        if alvo.startswith("nfse"):
            rotas.add("/emissornacional/" + alvo)
        return rotas

    def tela(self, fim):
        self.etapa = fim
        self.ultima_acao = "Tela " + fim
        prefixo = r"/emissornacional/(?:dps/)?" if fim.lower().startswith("nfse") else r"/emissornacional/dps/"
        padrao = re.compile(r"^https://(?:www\.)?nfse\.gov\.br" + prefixo + re.escape(fim) + r"/?(?:\?.*)?$", re.I)
        expect(self.p).to_have_url(padrao, timeout=15_000)
        self.guarda()
        self.log("Tela: " + fim)

    def guarda(self):
        self.check()
        path = urlsplit(self.p.url).path.rstrip("/").lower()
        if not oficial(self.p.url) or path not in self._rotas_validas(self.etapa):
            raise ValueError(f"Tela ou sessão mudou (esperado: {self.etapa}, atual: {path}). Confira o portal antes de prosseguir.")
        if self.dialogo:
            extra = f": {self.ultima_msg_dialogo}" if self.ultima_msg_dialogo else "."
            raise ValueError("O portal exibiu um aviso" + extra)
        modais = self.p.locator("[role=alertdialog]:visible, .modal.show:visible, .modal.in:visible")
        if modais.count():
            try:
                texto = " ".join(modais.first.inner_text().split())[:400]
            except Exception:
                texto = ""
            extra = f": {texto}" if texto else "."
            raise ValueError("O portal exibiu uma mensagem" + extra)

    def aguardar_portal(self):
        """Aguarda desaparecer o overlay 'Por favor, aguarde...' comum nas chamadas AJAX do Emissor Nacional."""
        self.check()
        self.p.wait_for_timeout(150)
        for seletor in (
            ".blockUI:visible",
            ".loading:visible",
            ".loading-overlay:visible",
        ):
            loc = self.p.locator(seletor)
            if loc.count():
                try:
                    loc.first.wait_for(state="hidden", timeout=20_000)
                except Exception:
                    pass
        aguarde = self.p.get_by_text("Por favor, aguarde", exact=False).filter(visible=True)
        if aguarde.count():
            try:
                aguarde.first.wait_for(state="hidden", timeout=20_000)
            except Exception:
                pass
        self.guarda()

    def el(self, label, scope=None):
        self.guarda()
        self.ultima_acao = f"{self.etapa} / campo '{label}'"
        self.log("Conferindo campo: " + label)
        scope = scope if scope is not None else self.p
        override = self.perfil.get("seletores", {}).get(self.etapa + "/" + label)
        if override:
            return unico(scope.locator(override), label)

        loc = scope.get_by_label(rotulo(label))
        vis = loc.filter(visible=True)
        if vis.count() == 1:
            return vis
        if loc.count() == 1 and loc.evaluate("e => e.tagName") == "SELECT":
            return loc

        # Emissor Nacional usa <label> sem atributo for dentro do .form-group.
        lab_vis = scope.locator("label").filter(visible=True).filter(has_text=rotulo(label))
        lab = unico(lab_vis if lab_vis.count() else scope.locator("label").filter(has_text=rotulo(label)), label)

        parent = lab
        for _ in range(2):
            parent = parent.locator("..")
            if parent.evaluate("e => ['BODY','HTML','FORM','MAIN'].includes(e.tagName)"):
                break
            selects = parent.locator("select")
            if selects.count() == 1:
                return selects
            controles = parent.locator(
                "input:not([type=hidden]):not([type=radio]):not([type=checkbox]), textarea"
            ).filter(visible=True)
            if controles.count() == 1:
                return controles
            qualquer = parent.locator("input:not([type=hidden]), textarea, select").filter(visible=True)
            if qualquer.count() == 1:
                return qualquer
        return unico(lab.locator("..").locator("input:not([type=hidden]), textarea, select").filter(visible=True), label)

    def grupo(self, titulo, anchor):
        self.ultima_acao = f"{self.etapa} / seção '{titulo}'"
        vis_titulo = self.p.get_by_text(rotulo(titulo)).filter(visible=True)
        lab = unico(vis_titulo if vis_titulo.count() else self.p.get_by_text(rotulo(titulo)), titulo)
        # Menor seção que contém o campo procurado. Nunca usa a página inteira.
        for _ in range(6):
            lab = lab.locator("..")
            if lab.evaluate("e => ['BODY','HTML','FORM','MAIN'].includes(e.tagName)"):
                break
            if lab.get_by_text(rotulo(anchor)).filter(visible=True).count() == 1:
                return lab
        # Fallback caso o anchor ainda esteja oculto em páginas de teste simples.
        lab = unico(vis_titulo if vis_titulo.count() else self.p.get_by_text(rotulo(titulo)), titulo)
        for _ in range(6):
            lab = lab.locator("..")
            if lab.evaluate("e => ['BODY','HTML','FORM','MAIN'].includes(e.tagName)"):
                break
            if lab.get_by_text(rotulo(anchor)).count() == 1:
                return lab
        raise ValueError(f"Não identifiquei a seção '{titulo}' na tela {self.etapa}.")

    def _resolver_radio(self, bloco, titulo, valor):
        ariaradio = bloco.get_by_role("radio", name=rotulo(valor))
        if ariaradio.count() == 1:
            return ariaradio, None

        # Portal real (Bootstrap 3 / skin customizado): <input type="radio"> fica oculto e <label> fica visível.
        labels_vis = bloco.locator("label").filter(visible=True).filter(has_text=rotulo(valor))
        opt_label = unico(labels_vis if labels_vis.count() else bloco.locator("label").filter(has_text=rotulo(valor)), f"{titulo} / {valor}")

        dentro = opt_label.locator("input[type=radio]")
        if dentro.count() == 1:
            return dentro, opt_label
        anterior = opt_label.locator("xpath=preceding-sibling::input[@type='radio'][1]")
        if anterior.count() == 1:
            return anterior, opt_label
        proximo = opt_label.locator("xpath=following-sibling::input[@type='radio'][1]")
        if proximo.count() == 1:
            return proximo, opt_label
        no_pai = opt_label.locator("..").locator("input[type=radio]")
        if no_pai.count() == 1:
            return no_pai, opt_label
        raise ValueError(f"Não localizei o botão de opção '{valor}' em '{titulo}'.")

    def opcao(self, titulo, valor, apenas_conferir=False, scope=None):
        self.guarda()
        self.ultima_acao = f"{self.etapa} / opção '{titulo}' -> '{valor}'"
        self.log(titulo + " → " + valor)
        bloco = scope if scope is not None else self.grupo(titulo, valor)
        radio, opt_label = self._resolver_radio(bloco, titulo, valor)
        if not apenas_conferir and not radio.is_checked():
            expect(radio).to_be_enabled(timeout=12_000)
            if opt_label is not None and opt_label.is_visible():
                opt_label.click()
            if not radio.is_checked():
                radio.check(force=True)
                try:
                    radio.dispatch_event("change")
                except Exception:
                    pass
        expect(radio).to_be_checked(timeout=10_000)

    @staticmethod
    def _texto_compativel(candidato, esperado, aceitar_uf=False):
        cand_norm = normalizar_texto(candidato)
        esp_norm = normalizar_texto(esperado)
        if not cand_norm or not esp_norm:
            return False
        if cand_norm == esp_norm:
            return True
        if aceitar_uf and not re.search(r"(?:/|\s-\s)[a-z]{2}$", esp_norm):
            sem_uf = re.sub(r"\s*(?:/|-)\s*[a-z]{2}$", "", cand_norm).strip()
            if sem_uf == esp_norm:
                return True
        return False

    def _valor_selecionado_igual(self, loc, texto, aceitar_uf=False):
        try:
            if loc.evaluate("e => e.tagName") == "SELECT":
                atual = loc.evaluate("e => e.selectedIndex >= 0 && e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ''")
                if self._texto_compativel(atual, texto, aceitar_uf=aceitar_uf):
                    return True
        except Exception:
            pass
        try:
            box = loc.locator("..")
            for sel in (".chosen-single span", ".chosen-single", ".select2-selection__rendered"):
                el = box.locator(sel)
                if el.count() == 1:
                    bruto = (el.get_attribute("title") or el.inner_text() or "").lstrip("×x \t\r\n")
                    if self._texto_compativel(bruto, texto, aceitar_uf=aceitar_uf):
                        return True
        except Exception:
            pass
        return False

    def _esperar_opcao_texto(self, locator, texto, timeout_s=10.0, aceitar_uf=False):
        fim = time.monotonic() + timeout_s
        while time.monotonic() < fim:
            self.check()
            if not aceitar_uf:
                exata = locator.filter(has_text=rotulo(texto))
                if exata.count() == 1:
                    return exata
            try:
                qtd = locator.count()
                exatas = []
                flexiveis = []
                for idx in range(qtd):
                    txt = locator.nth(idx).inner_text()
                    if self._texto_compativel(txt, texto, aceitar_uf=False):
                        exatas.append(idx)
                    elif aceitar_uf and self._texto_compativel(txt, texto, aceitar_uf=True):
                        flexiveis.append(idx)
                if len(exatas) == 1:
                    return locator.nth(exatas[0])
                if not exatas and len(flexiveis) == 1:
                    return locator.nth(flexiveis[0])
            except Exception:
                pass
            self.p.wait_for_timeout(200)
        return None

    def _termos_busca(self, texto, busca):
        if not busca:
            return []
        candidatos = []
        limpo = " ".join(str(busca).split())
        palavras = limpo.split()
        if len(palavras) > 1 and not limpo[0].isdigit():
            # Em caixas interativas de município/nomes, digitar o prefixo curto (ex.: "Paço" ou "São Luís")
            # evita atropelar o autocomplete AJAX com a frase inteira.
            curto = palavras[0] if len(palavras[0]) >= 4 else " ".join(palavras[:2])
            candidatos.append(curto)
        candidatos.append(limpo)

        if " - " in texto:
            codigo, desc = texto.split(" - ", 1)
            cod_orig = codigo.strip()
            if len(cod_orig) >= 3:
                candidatos.append(cod_orig)
            ignorar = {"de", "da", "do", "das", "dos", "por", "para", "com", "sem", "em", "serviços", "servicos"}
            palavras_desc = [p.strip(",.;:()") for p in desc.split()]
            relevante = next((p for p in palavras_desc if len(p) >= 4 and p.casefold() not in ignorar), "")
            if relevante:
                candidatos.append(relevante[:18])
            elif len(desc.strip()) >= 3:
                candidatos.append(desc.strip()[:18])

        sem_acento = "".join(
            c for c in unicodedata.normalize("NFKD", candidatos[0]) if not unicodedata.combining(c)
        )
        if len(sem_acento) >= 3:
            candidatos.append(sem_acento)

        unicos = []
        vistos = set()
        for t in candidatos:
            t_norm = t.strip()
            if len(t_norm) >= 3 and t_norm.casefold() not in vistos:
                vistos.add(t_norm.casefold())
                unicos.append(t_norm)
        return unicos or [limpo]

    def _digitar_busca_interativa(self, search, termo, limpar=False):
        delay_ms = max(80, int(self.perfil.get("atraso_digitacao_ms", 180)))
        search.click()
        self.p.wait_for_timeout(140)
        if limpar:
            search.press("Control+A")
            self.p.wait_for_timeout(60)
            search.press("Backspace")
            self.p.wait_for_timeout(260)

        for ch in termo:
            self.check()
            search.press_sequentially(ch, delay=45)
            if ord(ch) > 127:
                # Chromium emite 'input' mas omite 'keyup' para caracteres acentuados (ex.: 'ç', 'ã', 'ó');
                # plugins ajax-chosen escutam 'keyup' para iniciar a busca.
                try:
                    search.evaluate(
                        "(el, keyChar) => el.dispatchEvent(new KeyboardEvent('keyup', {bubbles: true, key: keyChar}))",
                        ch,
                    )
                except Exception:
                    pass
            self.p.wait_for_timeout(delay_ms)

        # Aguarda a janela de debounce (300-500 ms) do autocomplete iniciar a requisição AJAX.
        self.p.wait_for_timeout(650)

    def _aguardar_fim_carregamento_opcoes(self, escopo, timeout_s=12.0):
        fim = time.monotonic() + timeout_s
        while time.monotonic() < fim:
            self.check()
            buscando = escopo.locator(".loading-results:visible, .searching:visible")
            txt_buscando = escopo.get_by_text(re.compile(r"Buscando|Carregando|Aguarde", re.I)).filter(visible=True)
            if not buscando.count() and not txt_buscando.count():
                return
            self.p.wait_for_timeout(200)

    def _clicar_opcao_dropdown(self, escolha):
        try:
            escolha.scroll_into_view_if_needed(timeout=3000)
        except Exception:
            pass
        escolha.hover()
        self.p.wait_for_timeout(120)
        escolha.click()

    def escolher(self, label, texto, busca=None):
        loc = self.el(label)
        self.ultima_acao = f"{self.etapa} / seleção '{label}' -> '{texto}'"
        aceitar_uf = "munic" in normalizar_texto(label)
        if self._valor_selecionado_igual(loc, texto, aceitar_uf=aceitar_uf):
            return

        tag = loc.evaluate("el => el.tagName")
        eh_select2 = loc.evaluate(
            "el => el.classList.contains('select2-hidden-accessible') || el.hasAttribute('data-select2-id')"
        )
        eh_chosen = loc.evaluate("el => el.classList.contains('form-chosen')")
        box = loc.locator("..")
        chosen = box.locator(".chosen-container:visible")
        s2 = box.locator(".select2-selection:visible")
        if not eh_select2 and not s2.count() and not chosen.count() and eh_chosen:
            chosen = box.locator(".chosen-container")
        if not eh_chosen and not chosen.count() and not s2.count() and eh_select2:
            s2 = box.locator(".select2-selection")

        # Nota: .select2-hidden-accessible tem 1x1 px (is_visible() == True no Playwright!),
        # portanto só tratamos como <select> nativo se NÃO for Select2 nem Chosen.
        if tag == "SELECT" and loc.is_visible() and not eh_select2 and not eh_chosen and not chosen.count() and not s2.count():
            opts = [x.strip() for x in loc.locator("option").all_text_contents()]
            correspondente = next((o for o in opts if self._texto_compativel(o, texto, aceitar_uf=aceitar_uf)), None)
            if correspondente is None:
                raise ValueError(f"Opção divergente em '{label}': esperado '{texto}'.")
            loc.select_option(label=correspondente)
        else:
            # Aguarda até 12s o widget aparecer/habilitar caso dependa de AJAX da etapa anterior
            # (ex.: Regime após Data de Competência, Tributação após Município, NBS após Imunidade).
            fim_hab = time.monotonic() + 12.0
            while time.monotonic() < fim_hab:
                self.check()
                if self._valor_selecionado_igual(loc, texto, aceitar_uf=aceitar_uf):
                    return
                if not chosen.count():
                    chosen = box.locator(".chosen-container:visible")
                if not s2.count():
                    s2 = box.locator(".select2-selection:visible")
                widget_visivel = chosen.count() == 1 or s2.count() == 1 or (tag == "INPUT" and loc.is_visible())
                desab = loc.evaluate("el => Boolean(el.disabled || el.hasAttribute('readonly'))")
                cls_desab = (
                    (chosen.count() == 1 and chosen.evaluate("el => el.classList.contains('chosen-disabled')"))
                    or (
                        s2.count() == 1
                        and s2.evaluate(
                            "el => el.getAttribute('aria-disabled') === 'true' || Boolean(el.closest('.select2-container--disabled'))"
                        )
                    )
                )
                if widget_visivel and not desab and not cls_desab:
                    break
                self.p.wait_for_timeout(200)

            termos = self._termos_busca(texto, busca)

            if chosen.count() == 1:
                # jQuery Chosen (.form-chosen / ajax-chosen) usado nas telas do Emissor Nacional.
                chosen.locator("a.chosen-single, ul.chosen-choices").first.click()
                self.p.wait_for_timeout(260)
                search = chosen.locator(".chosen-drop input[type=text]:visible")
                resultados = chosen.locator("ul.chosen-results li.active-result:visible")
                escolha = None
                if termos and search.count() == 1 and search.is_editable():
                    for idx, termo in enumerate(termos):
                        self.log(f"Pesquisando '{termo}' em {label}…")
                        self._digitar_busca_interativa(search, termo, limpar=(idx > 0))
                        self._aguardar_fim_carregamento_opcoes(chosen, timeout_s=12.0)
                        escolha = self._esperar_opcao_texto(resultados, texto, timeout_s=6.0, aceitar_uf=aceitar_uf)
                        if escolha is not None:
                            break
                else:
                    escolha = self._esperar_opcao_texto(resultados, texto, timeout_s=10.0, aceitar_uf=aceitar_uf)
                if escolha is None:
                    raise ValueError(f"Não encontrei a opção '{texto}' no campo '{label}'.")
                self._clicar_opcao_dropdown(escolha)
            else:
                # Select2 (campos com busca AJAX como Município e Código de Tributação Nacional).
                widget = unico(s2, label) if s2.count() else (loc if loc.is_visible() else unico(s2, label))
                widget.click()
                self.p.wait_for_timeout(260)
                drop = self.p.locator(".select2-dropdown:visible")
                search = self.p.locator(".select2-container--open input.select2-search__field:visible")
                resultados = self.p.locator(".select2-results__option:visible")
                escolha = None
                if termos and search.count() == 1:
                    for idx, termo in enumerate(termos):
                        self.log(f"Pesquisando '{termo}' em {label}…")
                        self._digitar_busca_interativa(search, termo, limpar=(idx > 0))
                        self._aguardar_fim_carregamento_opcoes(drop if drop.count() == 1 else self.p, timeout_s=12.0)
                        escolha = self._esperar_opcao_texto(resultados, texto, timeout_s=6.0, aceitar_uf=aceitar_uf)
                        if escolha is not None:
                            break
                elif termos and tag == "INPUT" and loc.is_visible():
                    opcoes_auto = self.p.locator(".ui-autocomplete li:visible, .tt-suggestion:visible, ul.typeahead li:visible")
                    for idx, termo in enumerate(termos):
                        self.log(f"Pesquisando '{termo}' em {label}…")
                        self._digitar_busca_interativa(loc, termo, limpar=(idx > 0))
                        self._aguardar_fim_carregamento_opcoes(self.p, timeout_s=10.0)
                        escolha = self._esperar_opcao_texto(opcoes_auto, texto, timeout_s=6.0, aceitar_uf=aceitar_uf)
                        if escolha is not None:
                            break
                else:
                    escolha = self._esperar_opcao_texto(resultados, texto, timeout_s=10.0, aceitar_uf=aceitar_uf)
                if escolha is None:
                    raise ValueError(f"Não encontrei a opção '{texto}' na pesquisa de '{label}'.")
                self._clicar_opcao_dropdown(escolha)

        self.aguardar_portal()
        if not self._valor_selecionado_igual(loc, texto, aceitar_uf=aceitar_uf):
            if tag == "SELECT" and not aceitar_uf:
                expect(loc.locator("option:checked")).to_have_text(rotulo(texto), timeout=10_000)
            elif tag == "SELECT":
                atual = loc.evaluate("e => e.selectedIndex >= 0 && e.options[e.selectedIndex] ? e.options[e.selectedIndex].text : ''")
                if not self._texto_compativel(atual, texto, aceitar_uf=True):
                    raise ValueError(f"Opção selecionada em '{label}' ('{atual}') diverge de '{texto}'.")

    def botao(self, texto):
        self.guarda()
        self.ultima_acao = f"{self.etapa} / botão '{texto}'"
        self.log("Acionando: " + texto)
        btn = self.p.get_by_role("button", name=rotulo(texto)).filter(visible=True)
        if btn.count():
            return unico(btn, texto)
        link = self.p.locator("a.btn:visible").filter(has_text=rotulo(texto))
        return unico(link if link.count() else self.p.get_by_role("link", name=rotulo(texto)).filter(visible=True), texto)

    def aplicar_extras(self, etapa):
        for item in self.perfil.get("campos_extras") or []:
            if item.get("etapa") != etapa:
                continue
            rot = item.get("rotulo", "").strip()
            acao = item.get("acao", "fill").strip()
            val = str(item.get("valor", ""))
            busca = str(item.get("busca", "")).strip() or None
            if acao == "fill":
                self.el(rot).fill(val)
            elif acao == "select":
                self.escolher(rot, val, busca)
            elif acao == "radio":
                self.opcao(rot, val)
            elif acao == "check":
                campo = self.el(rot)
                if val.strip().lower() in {"", "1", "sim", "true", "marcar", "checked"}:
                    campo.check(force=True)
                else:
                    campo.uncheck(force=True)

    def _preencher_valor_monetario(self, campo, valor_decimal_str):
        esperado = Decimal(valor_decimal_str)
        brl = valor_decimal_str.replace(".", ",")
        campo.click()
        campo.fill(brl)
        campo.press("Tab")
        try:
            atual = parse_amount(campo.input_value())
            if atual == esperado:
                return
        except ValueError:
            pass
        # Fallback para plugins maskMoney que exigem digitação tecla a tecla (centavos).
        digitos = f"{int((esperado * 100).quantize(Decimal('1')))}"
        campo.click()
        campo.fill("")
        campo.press_sequentially(digitos, delay=30)
        campo.press("Tab")
        try:
            atual = parse_amount(campo.input_value())
        except ValueError as exc:
            raise ValueError(f"O campo de valor no portal não aceitou '{brl}' (ficou '{campo.input_value()}').") from exc
        if atual != esperado:
            raise ValueError(f"Valor preenchido no portal ({atual}) diverge do valor da planilha ({esperado}).")

    def preencher(self, n):
        self.ultima_acao = "Abrindo tela Pessoas"
        self.p.goto(self.inicio, wait_until="domcontentloaded", timeout=30_000)
        self.tela("Pessoas")
        self.aguardar_portal()

        # Nova pergunta obrigatória (2026) que desbloqueia o campo Data de Competência.
        if self.p.locator("label").filter(visible=True).filter(has_text=rotulo("Preencher as informações IBS/CBS?")).count() == 1:
            self.opcao("Preencher as informações IBS/CBS?", self.perfil.get("preencher_ibs_cbs", "Não"))
            self.aguardar_portal()

        data = self.el("Data de Competência")
        expect(data).to_be_enabled(timeout=10_000)
        data.click()
        data.fill(n.data)
        try:
            data.dispatch_event("change")
        except Exception:
            pass
        data.press("Tab")
        if self.p.locator(".datepicker-dropdown:visible").count():
            data.press("Escape")
        expect(data).to_have_value(n.data, timeout=10_000)
        self.aguardar_portal()

        self.opcao("Você irá emitir esta NFS-e como?", "Prestador/Fornecedor", apenas_conferir=True)
        emitente = self.el("CNPJ")
        expect(emitente).not_to_have_value("", timeout=15_000)
        cnpj_portal = documento(emitente.input_value())
        if cnpj_portal != n.emitente:
            raise ValueError(
                f"A sessão autenticada está no CNPJ {emitente.input_value()}, mas a planilha/perfil exige {n.emitente}."
            )

        self.escolher("Regime de Apuração dos Tributos no Simples Nacional", self.perfil["regime"])
        self.aguardar_portal()

        tom = self.grupo("Tomador/Adquirente do Serviço", "CPF/CNPJ")
        self.opcao("Tomador no Brasil", "Brasil", apenas_conferir=False, scope=tom)
        doc = self.el("CPF/CNPJ", tom)
        expect(doc).to_be_enabled(timeout=10_000)
        doc.click()
        doc.fill(n.doc)
        try:
            atual_doc = documento(doc.input_value())
        except ValueError:
            atual_doc = ""
        if atual_doc != n.doc:
            doc.click()
            doc.fill("")
            doc.press_sequentially(n.doc, delay=25)
        if documento(doc.input_value()) != n.doc:
            raise ValueError(f"CPF/CNPJ preenchido no portal ('{doc.input_value()}') diverge da linha ({n.doc}).")

        busca = self.perfil.get("seletores", {}).get("Pessoas/Buscar tomador")
        if busca:
            lupa = tom.locator(busca)
        elif tom.locator("#btn_Tomador_Inscricao_pesquisar:visible").count() == 1:
            lupa = tom.locator("#btn_Tomador_Inscricao_pesquisar:visible")
        else:
            grupo_doc = doc.locator("xpath=ancestor::*[contains(concat(' ',normalize-space(@class),' '),' input-group ')][1]")
            lupa = grupo_doc.locator("button,a").filter(
                has=self.p.locator(".fa-search,.glyphicon-search,.bi-search,[class*=magnifying-glass]")
            )
        unico(lupa, "lupa de CPF/CNPJ").click()
        self.aguardar_portal()

        nome_el = self.el("Nome/Razão Social", tom)
        fim_espera = time.monotonic() + 10.0
        while time.monotonic() < fim_espera:
            self.guarda()
            if nome_el.input_value().strip():
                break
            self.p.wait_for_timeout(200)
        nome_portal = nome_el.input_value().strip()
        if not nome_portal:
            if nome_el.is_editable():
                nome_el.fill(n.nome)
            else:
                raise ValueError(f"O portal não retornou o Nome/Razão Social para o CPF/CNPJ {n.doc}.")
        elif normalizar_texto(nome_portal) != normalizar_texto(n.nome):
            raise ValueError(
                f"Nome na planilha ('{n.nome}') diverge do cadastro no portal ('{nome_portal}') para o CPF/CNPJ {n.doc}."
            )

        if n.email:
            self.el("E-mail", tom).fill(n.email)
        self.aplicar_extras("Pessoas")
        self.botao("Avançar").click()

        self.tela("Servico")
        self.aguardar_portal()
        self.escolher("Município", self.perfil["municipio"], self.perfil["municipio"].split("/")[0])
        self.escolher(
            "Código de Tributação Nacional",
            self.perfil["tributacao"],
            self.perfil["tributacao"].split(" ")[0].replace(".", ""),
        )
        imunidade = self.perfil.get("imunidade_issqn", "Não")
        self.opcao(
            "O serviço/fornecimento prestado é um caso de: imunidade, exportação de serviço ou não incidência do ISSQN?",
            imunidade,
        )
        self.aguardar_portal()
        self.escolher("Item da NBS correspondente ao serviço/fornecimento prestado", self.perfil["nbs"], self.perfil["nbs"].split(" ")[0])
        desc_el = self.el("Descrição do Serviço/Fornecimento")
        expect(desc_el).to_be_editable(timeout=12_000)
        desc_el.fill(n.descricao)
        self.aplicar_extras("Servico")
        self.botao("Avançar").click()

        self.tela("Tributacao")
        self.aguardar_portal()
        self._preencher_valor_monetario(self.el("Valor da operação/serviço prestado"), n.valor)
        retencao_issqn = self.perfil.get("retencao_issqn", "Não")
        self.opcao("Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", retencao_issqn)
        self.aguardar_portal()
        self.escolher("Situação Tributária do PIS/COFINS", self.perfil["pis"])
        self.aguardar_portal()
        self.escolher("Tipo de retenção do PIS/COFINS/CSLL", self.perfil["retencao"])
        modo_tributos = self.perfil.get("modo_tributos", "Informar alíquota do Simples Nacional")
        self.opcao("Valor aproximado dos tributos", modo_tributos)
        if modo_tributos == "Informar alíquota do Simples Nacional":
            aliquota = self.el("Alíquota no Simples Nacional")
            esperada = self.perfil["aliquota"].strip()
            if aliquota.is_editable() and aliquota.input_value().strip() != esperada:
                aliquota.fill(esperada)
                aliquota.press("Tab")
            if aliquota.input_value().strip().replace(".", ",") != esperada.replace(".", ","):
                raise ValueError(
                    f"Alíquota no Simples Nacional no portal ('{aliquota.input_value()}') diverge do perfil ('{esperada}')."
                )
        self.aplicar_extras("Tributacao")
        self.botao("Avançar").click()

        self.tela("EmitirNFSe")
        self.aguardar_portal()
        self.revisar(n)

    def revisar(self, n):
        # Confere os pares rótulo/valor da PRÉVIA, não apenas se o valor ocorre na página.
        def par(scope, label, valor, aceitar_uf=False):
            self.ultima_acao = f"Prévia / conferência de '{label}'"
            vis_loc = scope.get_by_text(rotulo(label)).filter(visible=True)
            loc = unico(vis_loc if vis_loc.count() else scope.get_by_text(rotulo(label)), label)
            lab_norm = normalizar_texto(label)
            val_norm = normalizar_texto(valor)
            parent = loc
            for _ in range(4):
                parent = parent.locator("..")
                if parent.evaluate("e => ['BODY','HTML','FORM','MAIN'].includes(e.tagName)"):
                    break
                content_norm = normalizar_texto(parent.inner_text())
                limpo = " ".join(re.sub(r"[:*?]+", " ", content_norm).split())
                if limpo.startswith(lab_norm + " "):
                    resto = limpo[len(lab_norm):].strip()
                    if self._texto_compativel(resto, val_norm, aceitar_uf=aceitar_uf):
                        return
            raise ValueError(f"Prévia divergente no campo '{label}' (esperado: '{valor}').")

        toma = self.grupo("Tomador/Adquirente do Serviço", "Nome/Razão Social")
        par(toma, "Nome/Razão Social", n.nome)
        if len(n.doc) == 11:
            mask = f"{n.doc[:3]}.{n.doc[3:6]}.{n.doc[6:9]}-{n.doc[9:]}"
            par(toma, "CPF", mask)
        else:
            mask = f"{n.doc[:2]}.{n.doc[2:5]}.{n.doc[5:8]}/{n.doc[8:12]}-{n.doc[12:]}"
            par(toma, "CNPJ", mask)
        par(self.p, "Descrição do Serviço/Fornecimento", n.descricao)
        par(self.p, "Local de Fornecimento/Prestação do Serviço", self.perfil["municipio"], aceitar_uf=True)
        par(self.p, "Item da NBS correspondente ao serviço/fornecimento prestado", self.perfil["nbs"])
        par(self.p, "Tributação do ISSQN sobre o serviço prestado", self.perfil.get("tributacao_issqn_previa", "Operação Tributável"))
        par(self.p, "Regime Especial de Tributação", self.perfil.get("regime_especial_previa", "Nenhum"))
        amount = format(Decimal(n.valor), ",.2f").translate(str.maketrans(",.", ".,"))
        par(self.p, "Valor da operação/serviço prestado", "R$ " + amount)
        par(self.p, "Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", self.perfil.get("retencao_issqn", "Não"))

    def emitir(self):
        self.botao("Emitir NFS-e").click()
        # Uma implantação com etapa adicional pode declarar seu botão e rota exatos.
        if self.perfil.get("assinatura"):
            sign = self.perfil["assinatura"]
            self.tela(sign["tela"])
            self.botao(sign["botao"]).click()
        self.tela("NFSe/Index")
        self.aguardar_portal()
        expect(self.p.get_by_text(rotulo(SUCCESS))).to_be_visible(timeout=15_000)

    def chave_recibo(self):
        self.tela("NFSe/Index")
        loc = unico(self.p.get_by_text(re.compile(r"^\s*\d{50}\s*$")), "Chave de acesso")
        return loc.inner_text().strip()

    def baixar(self, dest):
        for label, ext in (("Baixar XML", "xml"), ("Baixar DANFSe", "pdf")):
            target = dest / ("nota." + ext)
            if target.is_file():
                continue
            self.guarda()
            btn = self.botao(label)
            with self.p.expect_download(timeout=20_000) as response:
                btn.click()
            temp = target.with_suffix(".part")
            response.value.save_as(str(temp))
            temp.replace(target)
