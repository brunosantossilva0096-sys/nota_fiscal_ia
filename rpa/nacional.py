"""Adaptador da Emissão Completa observada na gravação. Só age no DOM esperado."""
import re
from decimal import Decimal
from pathlib import Path
from urllib.parse import urlsplit

from playwright.sync_api import expect

from .planilha import documento

BASE = "https://www.nfse.gov.br/EmissorNacional/DPS/"
HOSTS = {"nfse.gov.br", "www.nfse.gov.br"}
SUCCESS = "A NFS-e foi gerada com sucesso"


def oficial(url):
    p = urlsplit(url)
    return p.scheme == "https" and p.hostname in HOSTS and p.port in (443, None) and not p.username and not p.password


def rotulo(text):
    return re.compile(r"^\s*" + re.escape(text).replace("/", r"\/") + r"\s*[:*.]?\s*$", re.I)


def unico(loc, nome):
    if not loc.count():
        try:
            loc.first.wait_for(state="attached", timeout=10_000)
        except Exception as exc:
            raise ValueError(f"Não encontrei {nome} na tela esperada em 10 segundos.") from exc
    if loc.count() != 1:
        raise ValueError(f"Elemento ausente ou ambíguo: {nome}. Compare o portal com o mapeamento.")
    return loc


class Nacional:
    def __init__(self, page, log, perfil, check=lambda: None):
        self.p, self.log, self.perfil, self.check = page, log, perfil, check
        self.inicio = "https://" + urlsplit(page.url).netloc + "/EmissorNacional/DPS/Pessoas"
        self.etapa = ""
        self.dialogo = False
        def dialogo(dialog):
            self.dialogo = True
            dialog.dismiss()
        self._dialog = dialogo
        self.p.on("dialog", self._dialog)
        self.p.set_default_timeout(10_000)

    def fechar(self):
        self.p.remove_listener("dialog", self._dialog)

    def tela(self, fim):
        self.etapa = fim
        padrao = re.compile(r"^https://(?:www\.)?nfse\.gov\.br/emissornacional/dps/" + re.escape(fim) + r"/?(?:\?.*)?$", re.I)
        expect(self.p).to_have_url(padrao, timeout=10_000)
        self.guarda()
        self.log("Tela: " + fim)

    def guarda(self):
        self.check()
        path = urlsplit(self.p.url).path.rstrip("/").lower()
        if not oficial(self.p.url) or path != "/emissornacional/dps/" + self.etapa.lower():
            raise ValueError("Tela ou sessão mudou. Confira o portal antes de prosseguir.")
        if self.dialogo or self.p.locator("[role=alertdialog]:visible, .modal.show:visible, .modal.in:visible").count():
            raise ValueError("O portal exibiu um aviso. Confira a mensagem na janela autenticada.")

    def el(self, label, scope=None):
        self.guarda()
        self.log("Conferindo campo: " + label)
        scope = scope if scope is not None else self.p
        override = self.perfil.get("seletores", {}).get(self.etapa + "/" + label)
        if override:
            return unico(scope.locator(override), label)
        loc = scope.get_by_label(rotulo(label))
        if loc.count() == 1:
            return loc
        # Alguns formulários associam visualmente o label ao grupo, sem atributo for.
        lab = unico(scope.locator("label").filter(has_text=rotulo(label)), label)
        return unico(lab.locator("..").locator("input:not([type=hidden]), textarea, select").filter(
            visible=True), label)

    def grupo(self, titulo, anchor):
        lab = unico(self.p.get_by_text(rotulo(titulo)), titulo)
        # Menor seção que contém o campo procurado. Nunca usa a página inteira.
        for _ in range(5):
            lab = lab.locator("..")
            if lab.evaluate("e => ['BODY','HTML','FORM','MAIN'].includes(e.tagName)"):
                break
            if lab.get_by_text(rotulo(anchor)).count() == 1:
                return lab
        raise ValueError(f"Não identifiquei a seção {titulo}.")

    def opcao(self, titulo, valor, apenas_conferir=False):
        self.guarda()
        self.log(titulo + " → " + valor)
        bloco = self.grupo(titulo, valor)
        radio = unico(bloco.get_by_role("radio", name=rotulo(valor)), titulo + " / " + valor)
        if not apenas_conferir:
            radio.check()
        expect(radio).to_be_checked()

    def escolher(self, label, texto, busca=None):
        loc = self.el(label)
        if loc.evaluate("el => el.tagName") == "SELECT" and loc.is_visible():
            opts = loc.locator("option").all_text_contents()
            if texto not in [x.strip() for x in opts]:
                raise ValueError("Opção divergente em " + label)
            loc.select_option(label=texto)
        else:
            # Select2: aciona apenas o widget que pertence a este campo.
            widget = loc if loc.is_visible() else unico(loc.locator("..").locator(".select2-selection:visible"), label)
            widget.click()
            search = self.p.locator(".select2-container--open input.select2-search__field:visible")
            if busca:
                unico(search, "pesquisa de " + label).fill(busca)
            option = self.p.locator(".select2-results__option:visible").filter(has_text=rotulo(texto))
            option.click()
        if loc.evaluate("el => el.tagName") == "SELECT":
            expect(loc.locator("option:checked")).to_have_text(rotulo(texto))

    def botao(self, texto):
        self.guarda()
        self.log("Acionando: " + texto)
        btn = self.p.get_by_role("button", name=rotulo(texto))
        if btn.count():
            return unico(btn, texto)
        link = self.p.locator("a.btn:visible").filter(has_text=rotulo(texto))
        return unico(link if link.count() else self.p.get_by_role("link", name=rotulo(texto)), texto)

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
                    campo.check()
                else:
                    campo.uncheck()

    def preencher(self, n):
        self.p.goto(self.inicio, wait_until="domcontentloaded", timeout=30000)
        self.tela("Pessoas")
        data = self.el("Data de Competência")
        data.fill(n.data)
        data.press("Tab")
        expect(data).to_have_value(n.data)
        self.opcao("Você irá emitir esta NFS-e como?", "Prestador/Fornecedor", apenas_conferir=True)
        emitente = self.el("CNPJ")
        expect(emitente).not_to_have_value("")
        if documento(emitente.input_value()) != n.emitente:
            raise ValueError("A sessão está em outro emitente.")
        self.escolher("Regime de Apuração dos Tributos no Simples Nacional", self.perfil["regime"])
        tom = self.grupo("Tomador/Adquirente do Serviço", "CPF/CNPJ")
        expect(unico(tom.get_by_role("radio", name=rotulo("Brasil")), "Tomador no Brasil")).to_be_checked()
        doc = self.el("CPF/CNPJ", tom)
        doc.fill(n.doc)
        if documento(doc.input_value()) != n.doc:
            raise ValueError("CPF/CNPJ preenchido diverge da linha.")
        busca = self.perfil.get("seletores", {}).get("Pessoas/Buscar tomador")
        grupo = doc.locator("xpath=ancestor::*[contains(concat(' ',normalize-space(@class),' '),' input-group ')][1]")
        lupa = tom.locator(busca) if busca else grupo.locator("button,a").filter(
            has=self.p.locator(".fa-search,.glyphicon-search,.bi-search,[class*=magnifying-glass]"))
        unico(lupa, "lupa de CPF/CNPJ").click()
        expect(self.el("Nome/Razão Social", tom)).to_have_value(rotulo(n.nome))
        if n.email:
            self.el("E-mail", tom).fill(n.email)
        self.aplicar_extras("Pessoas")
        self.botao("Avançar").click()
        self.tela("Servico")
        self.escolher("Município", self.perfil["municipio"], self.perfil["municipio"].split("/")[0])
        self.escolher("Código de Tributação Nacional", self.perfil["tributacao"], self.perfil["tributacao"].split(" ")[0].replace(".", ""))
        imunidade = self.perfil.get("imunidade_issqn", "Não")
        self.opcao("O serviço/fornecimento prestado é um caso de: imunidade, exportação de serviço ou não incidência do ISSQN?", imunidade)
        self.escolher("Item da NBS correspondente ao serviço/fornecimento prestado", self.perfil["nbs"], self.perfil["nbs"].split(" ")[0])
        self.el("Descrição do Serviço/Fornecimento").fill(n.descricao)
        self.aplicar_extras("Servico")
        self.botao("Avançar").click()
        self.tela("Tributacao")
        self.el("Valor da operação/serviço prestado").fill(n.valor.replace(".", ","))
        retencao_issqn = self.perfil.get("retencao_issqn", "Não")
        self.opcao("Há retenção do ISSQN pelo Tomador ou pelo Intermediário?", retencao_issqn)
        self.escolher("Situação Tributária do PIS/COFINS", self.perfil["pis"])
        self.escolher("Tipo de retenção do PIS/COFINS/CSLL", self.perfil["retencao"])
        modo_tributos = self.perfil.get("modo_tributos", "Informar alíquota do Simples Nacional")
        radio = unico(self.p.get_by_role("radio", name=rotulo(modo_tributos)), "Valor aproximado dos tributos")
        radio.check()
        if modo_tributos == "Informar alíquota do Simples Nacional":
            aliquota = self.el("Alíquota no Simples Nacional")
            if aliquota.is_editable():
                aliquota.fill(self.perfil["aliquota"])
            expect(aliquota).to_have_value(self.perfil["aliquota"])
        self.aplicar_extras("Tributacao")
        self.botao("Avançar").click()
        self.tela("EmitirNFSe")
        self.revisar(n)

    def revisar(self, n):
        # Confere os pares rótulo/valor da PRÉVIA, não apenas se o valor ocorre na página.
        def par(scope, label, valor):
            loc = unico(scope.get_by_text(rotulo(label)), label)
            parent = loc
            for _ in range(3):
                parent = parent.locator("..")
                # Aceita um par simples em células vizinhas, sem procurar o valor
                # em outra linha da prévia (p.ex., no total líquido).
                content = " ".join(parent.inner_text().split()).casefold()
                pair = re.fullmatch(re.escape(label.casefold()) + r"\s*:?\s*" +
                                    re.escape(" ".join(valor.split()).casefold()), content)
                if pair and parent.get_by_text(rotulo(valor)).filter(visible=True).count() == 1:
                    return
            raise ValueError("Prévia divergente no campo " + label + ".")
        toma = self.grupo("Tomador/Adquirente do Serviço", "Nome/Razão Social")
        par(toma, "Nome/Razão Social", n.nome)
        if len(n.doc) == 11:
            mask = f"{n.doc[:3]}.{n.doc[3:6]}.{n.doc[6:9]}-{n.doc[9:]}"
            par(toma, "CPF", mask)
        else:
            mask = f"{n.doc[:2]}.{n.doc[2:5]}.{n.doc[5:8]}/{n.doc[8:12]}-{n.doc[12:]}"
            par(toma, "CNPJ", mask)
        par(self.p, "Descrição do Serviço/Fornecimento", n.descricao)
        par(self.p, "Local de Fornecimento/Prestação do Serviço", self.perfil["municipio"])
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
        expect(self.p.get_by_text(rotulo(SUCCESS))).to_be_visible()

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
            with self.p.expect_download(timeout=20000) as response:
                btn.click()
            temp = target.with_suffix(".part")
            response.value.save_as(str(temp))
            temp.replace(target)
