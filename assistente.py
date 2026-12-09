"""Aplicativo principal para Windows (sem janela de terminal)."""
from __future__ import annotations

import copy
import json
import os
import queue
import sys
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, simpledialog, ttk
from tkinter.scrolledtext import ScrolledText

from rpa.aprendizado_perfil import (
    PerfilAprendido,
    aprender_por_imagens,
    aprender_por_video,
    listar_modelos_gemini,
    mesclar_perfil,
)
from rpa.lote import executar
from rpa.perfis import (
    ACOES_EXTRAS,
    ETAPAS_EXTRAS,
    MODELOS_PADRAO_GEMINI,
    OPCOES_MODO_TRIBUTOS,
    OPCOES_PIS,
    OPCOES_REGIME,
    OPCOES_RETENCAO_PIS,
    PERFIL_PADRAO_NOME,
    GerenciadorEstado,
    abrir_navegador_sessao,
    criar_atalho_desktop,
    formatar_cnpj,
    gerar_modelo_xlsx,
    normalizar_perfil,
    sessao_cdp_ativa,
)
from rpa.planilha import Planilha
from simular_teste import executar_simulacao

APP = Path(__file__).resolve().parent
_LOG_STREAM = None


def configurar_ambiente_janela(ocultar_console: bool = False) -> None:
    """Garante stdout/stderr válidos em pythonw.exe e oculta janela de console no Windows."""
    global _LOG_STREAM
    estado_dir = Path(os.getenv("LOCALAPPDATA", str(APP))) / "AssistenteNFSe"
    estado_dir.mkdir(parents=True, exist_ok=True)
    if sys.stdout is None or sys.stderr is None:
        _LOG_STREAM = open(estado_dir / "assistente.log", "a", encoding="utf-8", buffering=1)
        if sys.stdout is None:
            sys.stdout = _LOG_STREAM
        if sys.stderr is None:
            sys.stderr = _LOG_STREAM
    if ocultar_console and os.name == "nt" and not os.getenv("ASSISTENTE_CONSOLE"):
        try:
            import ctypes

            hwnd = ctypes.windll.kernel32.GetConsoleWindow()
            if hwnd:
                ctypes.windll.user32.ShowWindow(hwnd, 0)
        except Exception:
            pass


class AssistenteApp:
    """Interface desktop completa para emissão, edição de perfis, simulação e aprendizado."""

    def __init__(self, root: tk.Tk, estado_dir: Path | None = None, monitorar_cdp: bool = True):
        self.root = root
        self.monitorar_cdp = monitorar_cdp
        self.gerenciador = GerenciadorEstado(APP, estado_dir=estado_dir)
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.running = False
        self.analyzing = False
        self.cdp_ok = False
        self.ultimo_aprendizado: PerfilAprendido | None = None
        self.campos_extras_editor: list[dict] = []
        self.imagens_lista: list[Path] = []
        self.tree_itens: dict[int, str] = {}

        self._configurar_estilo()
        self._construir_cabecalho()
        self._construir_abas()
        self.carregar_perfil_no_editor(self.gerenciador.perfil_ativo_nome())
        self._atualizar_badges_status()

        self.root.protocol("WM_DELETE_WINDOW", self._sair)
        self._poll_events()
        if self.monitorar_cdp:
            self._checar_cdp_async()

    def _configurar_estilo(self) -> None:
        self.root.title("Assistente de NFS-e · Emissor Nacional")
        self.root.geometry("1080x760")
        self.root.minsize(880, 620)
        self.root.configure(bg="#f3f6f8")

        style = ttk.Style()
        style.theme_use("clam")
        style.configure(".", font=("Segoe UI", 10), foreground="#183742")
        style.configure("TFrame", background="#f3f6f8")
        style.configure("Card.TFrame", background="#ffffff", relief="solid", borderwidth=1)
        style.configure("Card.TLabel", background="#ffffff", foreground="#183742")
        style.configure("CardTitle.TLabel", background="#ffffff", foreground="#0f4e4d", font=("Segoe UI Semibold", 11))
        style.configure("Muted.TLabel", background="#f3f6f8", foreground="#4d6872", font=("Segoe UI", 9))
        style.configure("CardMuted.TLabel", background="#ffffff", foreground="#4d6872", font=("Segoe UI", 9))
        style.configure("Header.TFrame", background="#ffffff")
        style.configure("Title.TLabel", background="#ffffff", foreground="#0f4e4d", font=("Segoe UI Semibold", 18))
        style.configure("Primary.TButton", background="#146664", foreground="#ffffff", font=("Segoe UI Semibold", 10), padding=(12, 7))
        style.map("Primary.TButton", background=[("active", "#0f4e4d"), ("disabled", "#9eb7b6")])
        style.configure("Secondary.TButton", padding=(10, 6))
        style.configure("TNotebook", background="#f3f6f8", tabmargins=[2, 4, 2, 0])
        style.configure("TNotebook.Tab", padding=(14, 7), font=("Segoe UI Semibold", 10))
        style.configure("Treeview", rowheight=24, font=("Segoe UI", 9))
        style.configure("Treeview.Heading", font=("Segoe UI Semibold", 9))

    def _construir_cabecalho(self) -> None:
        header = ttk.Frame(self.root, style="Header.TFrame", padding=(18, 12))
        header.pack(fill="x")

        left = ttk.Frame(header, style="Header.TFrame")
        left.pack(side="left", fill="x", expand=True)
        ttk.Label(left, text="Assistente de NFS-e", style="Title.TLabel").pack(anchor="w")
        ttk.Label(
            left,
            text="Emissor Nacional · Lotes em planilha, múltiplos serviços e simulação offline",
            style="CardMuted.TLabel",
        ).pack(anchor="w")

        right = ttk.Frame(header, style="Header.TFrame")
        right.pack(side="right")

        row_top = ttk.Frame(right, style="Header.TFrame")
        row_top.pack(anchor="e")
        ttk.Label(row_top, text="Perfil ativo:", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.var_perfil_ativo = tk.StringVar(value=self.gerenciador.perfil_ativo_nome())
        self.cb_perfil_ativo = ttk.Combobox(
            row_top,
            textvariable=self.var_perfil_ativo,
            values=self.gerenciador.nomes_perfis(),
            state="readonly",
            width=30,
        )
        self.cb_perfil_ativo.pack(side="left")
        self.cb_perfil_ativo.bind("<<ComboboxSelected>>", self._ao_trocar_perfil_cabecalho)
        ttk.Button(row_top, text="Criar Atalho", style="Secondary.TButton", command=self._criar_atalho).pack(side="left", padx=(8, 0))

        row_status = ttk.Frame(right, style="Header.TFrame")
        row_status.pack(anchor="e", pady=(6, 0))
        self.lbl_cnpj = tk.Label(row_status, bg="#e6f2f1", fg="#0f4e4d", font=("Segoe UI Semibold", 9), padx=8, pady=2)
        self.lbl_cnpj.pack(side="left", padx=(0, 6))
        self.lbl_aprovacao = tk.Label(row_status, font=("Segoe UI Semibold", 9), padx=8, pady=2)
        self.lbl_aprovacao.pack(side="left", padx=(0, 6))
        self.lbl_cdp = tk.Label(row_status, text="○ Navegador desconectado", bg="#fef3c7", fg="#92400e", font=("Segoe UI Semibold", 9), padx=8, pady=2)
        self.lbl_cdp.pack(side="left")

        ttk.Separator(self.root, orient="horizontal").pack(fill="x")

    def _construir_abas(self) -> None:
        self.tabs = ttk.Notebook(self.root, padding=(12, 10, 12, 12))
        self.tabs.pack(fill="both", expand=True)

        self.tab_emissao = ttk.Frame(self.tabs, padding=10)
        self.tab_perfis = ttk.Frame(self.tabs, padding=10)
        self.tab_aprender = ttk.Frame(self.tabs, padding=10)

        self.tabs.add(self.tab_emissao, text="Emissão de Notas")
        self.tabs.add(self.tab_perfis, text="Campos da Nota e Perfis")
        self.tabs.add(self.tab_aprender, text="Aprender Serviço (Imagens / Vídeo)")

        self._construir_aba_emissao()
        self._construir_aba_perfis()
        self._construir_aba_aprender()

    def _construir_aba_emissao(self) -> None:
        top_card = ttk.Frame(self.tab_emissao, style="Card.TFrame", padding=12)
        top_card.pack(fill="x", pady=(0, 10))

        self.var_status_emissao = tk.StringVar(value="Pronto para iniciar.")
        ttk.Label(top_card, textvariable=self.var_status_emissao, style="CardTitle.TLabel").pack(anchor="w")

        btn_bar = ttk.Frame(top_card, style="Header.TFrame")
        btn_bar.pack(fill="x", pady=(10, 8))

        self.btn_navegador = ttk.Button(
            btn_bar, text="1. Abrir Navegador do Portal", style="Secondary.TButton", command=self._abrir_navegador
        )
        self.btn_navegador.pack(side="left", padx=(0, 6))

        self.btn_emitir = ttk.Button(
            btn_bar, text="2. Selecionar Planilha e Emitir", style="Primary.TButton", command=self._emitir_real
        )
        self.btn_emitir.pack(side="left", padx=(0, 6))

        self.btn_simular = ttk.Button(
            btn_bar, text="Simular Teste Offline", style="Secondary.TButton", command=self._simular_offline
        )
        self.btn_simular.pack(side="left", padx=(0, 6))

        self.btn_modelo = ttk.Button(
            btn_bar, text="Planilha Modelo (.xlsx)", style="Secondary.TButton", command=self._salvar_modelo
        )
        self.btn_modelo.pack(side="left", padx=(0, 6))

        self.btn_abrir_pasta = ttk.Button(
            btn_bar, text="Abrir Pasta Destino", style="Secondary.TButton", command=self._abrir_pasta_destino
        )
        self.btn_abrir_pasta.pack(side="left", padx=(0, 6))

        self.btn_parar = ttk.Button(
            btn_bar, text="Interromper", style="Secondary.TButton", command=self._solicitar_parada, state="disabled"
        )
        self.btn_parar.pack(side="right")

        opt_row = ttk.Frame(top_card, style="Header.TFrame")
        opt_row.pack(fill="x", pady=(4, 2))
        self.var_baixar = tk.BooleanVar(value=bool(self.gerenciador.config.get("baixar_notas", True)))
        self.chk_baixar = tk.Checkbutton(
            opt_row,
            text="Baixar arquivos da nota (XML e DANFSe PDF) e organizar por mês",
            variable=self.var_baixar,
            command=self._ao_alterar_baixar,
            bg="#ffffff",
            fg="#183742",
            activebackground="#ffffff",
            font=("Segoe UI Semibold", 10),
        )
        self.chk_baixar.pack(side="left")

        self.var_info_download = tk.StringVar()
        ttk.Label(top_card, textvariable=self.var_info_download, style="CardMuted.TLabel").pack(anchor="w", padx=(22, 0))
        self._atualizar_texto_download()

        plano_row = ttk.Frame(top_card, style="Header.TFrame")
        plano_row.pack(fill="x", pady=(6, 2))
        ttk.Label(plano_row, text="Execução do navegador:", style="Card.TLabel").pack(side="left", padx=(0, 8))
        self.var_segundo_plano = tk.BooleanVar(value=bool(self.gerenciador.config.get("segundo_plano", False)))
        self.rb_primeiro_plano = tk.Radiobutton(
            plano_row,
            text="1º Plano (visível na tela)",
            variable=self.var_segundo_plano,
            value=False,
            command=self._ao_alterar_plano,
            bg="#ffffff",
            fg="#183742",
            activebackground="#ffffff",
            font=("Segoe UI Semibold", 9),
        )
        self.rb_primeiro_plano.pack(side="left", padx=(0, 12))
        self.rb_segundo_plano = tk.Radiobutton(
            plano_row,
            text="2º Plano (minimizado / invisível — usar o PC livremente)",
            variable=self.var_segundo_plano,
            value=True,
            command=self._ao_alterar_plano,
            bg="#ffffff",
            fg="#183742",
            activebackground="#ffffff",
            font=("Segoe UI Semibold", 9),
        )
        self.rb_segundo_plano.pack(side="left")

        self.var_info_plano = tk.StringVar()
        ttk.Label(top_card, textvariable=self.var_info_plano, style="CardMuted.TLabel").pack(anchor="w", padx=(22, 0))
        self._atualizar_texto_plano()

        dest_row = ttk.Frame(top_card, style="Header.TFrame")
        dest_row.pack(fill="x", pady=(8, 0))
        ttk.Label(dest_row, text="Pasta de destino:", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.var_destino = tk.StringVar(value=self.gerenciador.config["destino"])
        ttk.Label(dest_row, textvariable=self.var_destino, style="CardMuted.TLabel").pack(side="left", fill="x", expand=True)
        self.btn_pasta = ttk.Button(dest_row, text="Alterar Pasta…", style="Secondary.TButton", command=self._escolher_pasta)
        self.btn_pasta.pack(side="right")

        mid_card = ttk.Frame(self.tab_emissao, style="Card.TFrame", padding=10)
        mid_card.pack(fill="both", expand=True, pady=(0, 10))
        hdr = ttk.Frame(mid_card, style="Header.TFrame")
        hdr.pack(fill="x", pady=(0, 6))
        ttk.Label(hdr, text="Notas do lote selecionado", style="CardTitle.TLabel").pack(side="left")
        self.var_progresso_txt = tk.StringVar(value="")
        ttk.Label(hdr, textvariable=self.var_progresso_txt, style="CardMuted.TLabel").pack(side="right")

        self.progress = ttk.Progressbar(mid_card, mode="determinate")
        self.progress.pack(fill="x", pady=(0, 8))

        cols = ("linha", "id", "nome", "doc", "valor", "comp", "status")
        tree_wrap = ttk.Frame(mid_card, style="Header.TFrame")
        tree_wrap.pack(fill="both", expand=True)
        self.tree_lote = ttk.Treeview(tree_wrap, columns=cols, show="headings", height=7)
        for col, title, width in (
            ("linha", "Linha", 55),
            ("id", "ID_Nota", 110),
            ("nome", "Cliente / Razão Social", 260),
            ("doc", "CPF / CNPJ", 125),
            ("valor", "Valor", 90),
            ("comp", "Competência", 95),
            ("status", "Situação", 210),
        ):
            self.tree_lote.heading(col, text=title)
            self.tree_lote.column(col, width=width, anchor="w" if col in {"id", "nome", "status"} else "center")
        sb_tree = ttk.Scrollbar(tree_wrap, orient="vertical", command=self.tree_lote.yview)
        self.tree_lote.configure(yscrollcommand=sb_tree.set)
        self.tree_lote.pack(side="left", fill="both", expand=True)
        sb_tree.pack(side="right", fill="y")

        log_card = ttk.Frame(self.tab_emissao, style="Card.TFrame", padding=10)
        log_card.pack(fill="both", expand=True)
        ttk.Label(log_card, text="Registro de execução", style="CardTitle.TLabel").pack(anchor="w", pady=(0, 4))
        self.console = ScrolledText(log_card, wrap="word", font=("Consolas", 9), height=8, state="disabled")
        self.console.pack(fill="both", expand=True)

    def _construir_aba_perfis(self) -> None:
        top = ttk.Frame(self.tab_perfis, style="Card.TFrame", padding=10)
        top.pack(fill="x", pady=(0, 8))

        ttk.Label(top, text="Perfil em edição:", style="Card.TLabel").pack(side="left", padx=(0, 6))
        self.var_perfil_editor = tk.StringVar(value=self.gerenciador.perfil_ativo_nome())
        self.cb_perfil_editor = ttk.Combobox(
            top, textvariable=self.var_perfil_editor, values=self.gerenciador.nomes_perfis(), state="readonly", width=28
        )
        self.cb_perfil_editor.pack(side="left", padx=(0, 8))
        self.cb_perfil_editor.bind("<<ComboboxSelected>>", self._ao_trocar_perfil_editor)

        ttk.Button(top, text="Novo Perfil", style="Secondary.TButton", command=self._novo_perfil).pack(side="left", padx=2)
        ttk.Button(top, text="Salvar e Aprovar", style="Primary.TButton", command=self.salvar_perfil_atual).pack(side="left", padx=2)
        ttk.Button(top, text="Excluir", style="Secondary.TButton", command=self._excluir_perfil).pack(side="left", padx=2)
        ttk.Button(top, text="Importar JSON", style="Secondary.TButton", command=self._importar_perfil_json).pack(side="left", padx=2)
        ttk.Button(top, text="Exportar JSON", style="Secondary.TButton", command=self._exportar_perfil_json).pack(side="left", padx=2)
        ttk.Button(top, text="Restaurar Padrão", style="Secondary.TButton", command=self._restaurar_padrao).pack(side="right")

        scroll_wrap = ttk.Frame(self.tab_perfis)
        scroll_wrap.pack(fill="both", expand=True)
        canvas = tk.Canvas(scroll_wrap, bg="#f3f6f8", highlightthickness=0)
        vbar = ttk.Scrollbar(scroll_wrap, orient="vertical", command=canvas.yview)
        self.form_perfis = ttk.Frame(canvas, padding=(2, 2, 10, 10))
        self.form_perfis.bind("<Configure>", lambda _e: canvas.configure(scrollregion=canvas.bbox("all")))
        win_id = canvas.create_window((0, 0), window=self.form_perfis, anchor="nw")
        canvas.bind("<Configure>", lambda e: canvas.itemconfigure(win_id, width=e.width))
        canvas.configure(yscrollcommand=vbar.set)
        canvas.pack(side="left", fill="both", expand=True)
        vbar.pack(side="right", fill="y")

        def _on_wheel(event):
            if str(self.tabs.select()) == str(self.tab_perfis):
                canvas.yview_scroll(int(-1 * (event.delta / 120)), "units")

        canvas.bind_all("<MouseWheel>", _on_wheel)

        self.vars_perfil = {
            "emitente_cnpj": tk.StringVar(),
            "preencher_ibs_cbs": tk.StringVar(),
            "regime": tk.StringVar(),
            "municipio": tk.StringVar(),
            "tributacao": tk.StringVar(),
            "imunidade_issqn": tk.StringVar(),
            "nbs": tk.StringVar(),
            "retencao_issqn": tk.StringVar(),
            "pis": tk.StringVar(),
            "retencao": tk.StringVar(),
            "modo_tributos": tk.StringVar(),
            "aliquota": tk.StringVar(),
            "tributacao_issqn_previa": tk.StringVar(),
            "regime_especial_previa": tk.StringVar(),
            "assinatura_tela": tk.StringVar(),
            "assinatura_botao": tk.StringVar(),
        }

        def add_card(titulo: str, campos: list[tuple[str, str, tuple[str, ...] | None]]) -> None:
            card = ttk.Frame(self.form_perfis, style="Card.TFrame", padding=12)
            card.pack(fill="x", pady=(0, 10))
            ttk.Label(card, text=titulo, style="CardTitle.TLabel").grid(row=0, column=0, columnspan=2, sticky="w", pady=(0, 8))
            card.columnconfigure(1, weight=1)
            for idx, (chave, rotulo, opcoes) in enumerate(campos, start=1):
                ttk.Label(card, text=rotulo + ":", style="Card.TLabel").grid(row=idx, column=0, sticky="w", padx=(0, 12), pady=4)
                if opcoes is not None:
                    w = ttk.Combobox(card, textvariable=self.vars_perfil[chave], values=list(opcoes))
                else:
                    w = ttk.Entry(card, textvariable=self.vars_perfil[chave])
                w.grid(row=idx, column=1, sticky="ew", pady=4)

        add_card(
            "1. Pessoas e Emitente",
            [
                ("emitente_cnpj", "CNPJ do Emitente (padrão do perfil)", None),
                ("preencher_ibs_cbs", "Preencher informações IBS/CBS", ("Não", "Sim")),
                ("regime", "Regime de Apuração no Simples Nacional", OPCOES_REGIME),
            ],
        )
        add_card(
            "2. Dados do Serviço",
            [
                ("municipio", "Município de Prestação", None),
                ("tributacao", "Código de Tributação Nacional", None),
                ("imunidade_issqn", "Imunidade / Exportação / Não incidência", ("Não", "Sim")),
                ("nbs", "Item da NBS", None),
            ],
        )
        add_card(
            "3. Valores, Tributos e Prévia",
            [
                ("retencao_issqn", "Retenção de ISSQN pelo Tomador", ("Não", "Sim")),
                ("pis", "Situação Tributária do PIS/COFINS", OPCOES_PIS),
                ("retencao", "Tipo de Retenção PIS/COFINS/CSLL", OPCOES_RETENCAO_PIS),
                ("modo_tributos", "Valor Aproximado dos Tributos", OPCOES_MODO_TRIBUTOS),
                ("aliquota", "Alíquota no Simples Nacional (%)", None),
                ("tributacao_issqn_previa", "Tributação ISSQN esperada na Prévia", ("Operação Tributável", "Imunidade", "Isenção", "Exportação de Serviço", "Não Incidência")),
                ("regime_especial_previa", "Regime Especial esperado na Prévia", ("Nenhum", "Ato Cooperado", "Estimativa", "Microempresa Municipal", "Notário ou Registrador", "Profissional Autônomo", "Sociedade de Profissionais")),
            ],
        )

        # Card 4: Campos Extras
        extras_card = ttk.Frame(self.form_perfis, style="Card.TFrame", padding=12)
        extras_card.pack(fill="x", pady=(0, 10))
        ttk.Label(
            extras_card,
            text="4. Campos Extras na Nota (para outros tipos de serviço ou telas adicionais)",
            style="CardTitle.TLabel",
        ).pack(anchor="w", pady=(0, 6))

        self.tree_extras = ttk.Treeview(
            extras_card, columns=("etapa", "rotulo", "acao", "valor", "busca"), show="headings", height=4
        )
        for c, t, w in (
            ("etapa", "Etapa", 90),
            ("rotulo", "Rótulo na Tela", 260),
            ("acao", "Ação", 70),
            ("valor", "Valor", 220),
            ("busca", "Busca (Select2)", 130),
        ):
            self.tree_extras.heading(c, text=t)
            self.tree_extras.column(c, width=w, anchor="w")
        self.tree_extras.pack(fill="x", pady=(0, 8))

        ex_row = ttk.Frame(extras_card, style="Header.TFrame")
        ex_row.pack(fill="x")
        self.var_ex_etapa = tk.StringVar(value=ETAPAS_EXTRAS[1])
        self.var_ex_rotulo = tk.StringVar()
        self.var_ex_acao = tk.StringVar(value=ACOES_EXTRAS[0])
        self.var_ex_valor = tk.StringVar()
        self.var_ex_busca = tk.StringVar()

        ttk.Combobox(ex_row, textvariable=self.var_ex_etapa, values=list(ETAPAS_EXTRAS), state="readonly", width=10).pack(side="left", padx=(0, 4))
        ttk.Entry(ex_row, textvariable=self.var_ex_rotulo, width=28).pack(side="left", padx=(0, 4))
        ttk.Combobox(ex_row, textvariable=self.var_ex_acao, values=list(ACOES_EXTRAS), state="readonly", width=8).pack(side="left", padx=(0, 4))
        ttk.Entry(ex_row, textvariable=self.var_ex_valor, width=24).pack(side="left", padx=(0, 4))
        ttk.Entry(ex_row, textvariable=self.var_ex_busca, width=14).pack(side="left", padx=(0, 4))
        ttk.Button(ex_row, text="+ Adicionar", style="Secondary.TButton", command=self._adicionar_campo_extra).pack(side="left", padx=2)
        ttk.Button(ex_row, text="Remover", style="Secondary.TButton", command=self._remover_campo_extra).pack(side="left", padx=2)
        ttk.Label(
            extras_card,
            text="Ordem dos campos acima: Etapa | Rótulo exato na tela | Ação (fill/select/radio/check) | Valor | Texto de pesquisa opcional",
            style="CardMuted.TLabel",
        ).pack(anchor="w", pady=(4, 0))

        # Card 5: Avançado
        adv_card = ttk.Frame(self.form_perfis, style="Card.TFrame", padding=12)
        adv_card.pack(fill="x", pady=(0, 10))
        ttk.Label(adv_card, text="5. Configurações Avançadas (Assinatura HTML e Seletores CSS)", style="CardTitle.TLabel").grid(
            row=0, column=0, columnspan=2, sticky="w", pady=(0, 8)
        )
        adv_card.columnconfigure(1, weight=1)
        ttk.Label(adv_card, text="Tela extra após emitir (opcional):", style="Card.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 12), pady=3)
        ttk.Entry(adv_card, textvariable=self.vars_perfil["assinatura_tela"]).grid(row=1, column=1, sticky="ew", pady=3)
        ttk.Label(adv_card, text="Botão da tela extra (opcional):", style="Card.TLabel").grid(row=2, column=0, sticky="w", padx=(0, 12), pady=3)
        ttk.Entry(adv_card, textvariable=self.vars_perfil["assinatura_botao"]).grid(row=2, column=1, sticky="ew", pady=3)
        ttk.Label(adv_card, text="Seletores CSS (JSON):", style="Card.TLabel").grid(row=3, column=0, sticky="nw", padx=(0, 12), pady=3)
        self.txt_seletores = tk.Text(adv_card, height=3, font=("Consolas", 9))
        self.txt_seletores.grid(row=3, column=1, sticky="ew", pady=3)

        ttk.Button(
            self.form_perfis, text="Salvar e Aprovar este Perfil", style="Primary.TButton", command=self.salvar_perfil_atual
        ).pack(anchor="e", pady=(4, 8))

    def _construir_aba_aprender(self) -> None:
        key_card = ttk.Frame(self.tab_aprender, style="Card.TFrame", padding=12)
        key_card.pack(fill="x", pady=(0, 10))
        ttk.Label(key_card, text="Configuração da IA Multimodal (Gemini)", style="CardTitle.TLabel").grid(
            row=0, column=0, columnspan=6, sticky="w", pady=(0, 6)
        )
        key_card.columnconfigure(1, weight=1)

        ttk.Label(key_card, text="GEMINI_API_KEY:", style="Card.TLabel").grid(row=1, column=0, sticky="w", padx=(0, 8))
        inicial_key = self.gerenciador.config.get("gemini_api_key") or os.getenv("GEMINI_API_KEY", "")
        self.var_api_key = tk.StringVar(value=inicial_key)
        self.ent_api_key = ttk.Entry(key_card, textvariable=self.var_api_key, show="*")
        self.ent_api_key.grid(row=1, column=1, sticky="ew", padx=(0, 6))
        self.var_mostrar_key = tk.BooleanVar(value=False)
        ttk.Button(key_card, text="Mostrar", style="Secondary.TButton", command=self._alternar_visibilidade_chave).grid(row=1, column=2, padx=(0, 10))

        ttk.Label(key_card, text="Modelo:", style="Card.TLabel").grid(row=1, column=3, sticky="w", padx=(0, 6))
        self.var_modelo = tk.StringVar(value=self.gerenciador.config.get("gemini_model", MODELOS_PADRAO_GEMINI[1]))
        self.cb_modelo = ttk.Combobox(
            key_card,
            textvariable=self.var_modelo,
            values=self.gerenciador.config.get("modelos_disponiveis", list(MODELOS_PADRAO_GEMINI)),
            state="normal",
            width=26,
        )
        self.cb_modelo.grid(row=1, column=4, padx=(0, 6))
        self.btn_listar_modelos = ttk.Button(
            key_card, text="Buscar Modelos ↻", style="Secondary.TButton", command=self._buscar_modelos_api
        )
        self.btn_listar_modelos.grid(row=1, column=5)

        self.var_lembrar_key = tk.BooleanVar(value=bool(self.gerenciador.config.get("lembrar_chave", False)))
        tk.Checkbutton(
            key_card,
            text="Lembrar chave neste computador",
            variable=self.var_lembrar_key,
            bg="#ffffff",
            fg="#183742",
            activebackground="#ffffff",
        ).grid(row=2, column=1, sticky="w", pady=(4, 0))
        ttk.Label(
            key_card,
            text="Escolha na lista, digite qualquer ID de modelo ou clique em 'Buscar Modelos ↻'.",
            style="CardMuted.TLabel",
        ).grid(row=2, column=3, columnspan=3, sticky="w", pady=(4, 0))

        src_card = ttk.Frame(self.tab_aprender, style="Card.TFrame", padding=12)
        src_card.pack(fill="x", pady=(0, 10))
        self.var_modo_aprendizado = tk.StringVar(value="imagens")
        mode_row = ttk.Frame(src_card, style="Header.TFrame")
        mode_row.pack(fill="x", pady=(0, 8))
        ttk.Label(mode_row, text="Como ensinar o novo serviço:", style="CardTitle.TLabel").pack(side="left", padx=(0, 12))
        for val, txt in (("imagens", "Imagens passo a passo (prints das telas)"), ("video", "Vídeo gravado (.mp4, .mov, .avi)")):
            tk.Radiobutton(
                mode_row,
                text=txt,
                value=val,
                variable=self.var_modo_aprendizado,
                command=self._alternar_modo_aprendizado,
                bg="#ffffff",
                fg="#183742",
                activebackground="#ffffff",
                font=("Segoe UI Semibold", 10),
            ).pack(side="left", padx=(0, 14))

        self.container_fonte = ttk.Frame(src_card, style="Header.TFrame")
        self.container_fonte.pack(fill="x")

        # Painel de imagens
        self.frame_imagens = ttk.Frame(self.container_fonte, style="Header.TFrame")
        self.frame_imagens.pack(fill="x")
        self.lst_imagens = tk.Listbox(self.frame_imagens, height=5, font=("Segoe UI", 9))
        self.lst_imagens.pack(side="left", fill="x", expand=True, padx=(0, 8))
        img_btns = ttk.Frame(self.frame_imagens, style="Header.TFrame")
        img_btns.pack(side="right", fill="y")
        ttk.Button(img_btns, text="Adicionar Imagens…", style="Secondary.TButton", command=self._adicionar_imagens).pack(fill="x", pady=1)
        ttk.Button(img_btns, text="Subir ▲", style="Secondary.TButton", command=lambda: self._mover_imagem(-1)).pack(fill="x", pady=1)
        ttk.Button(img_btns, text="Descer ▼", style="Secondary.TButton", command=lambda: self._mover_imagem(1)).pack(fill="x", pady=1)
        ttk.Button(img_btns, text="Remover", style="Secondary.TButton", command=self._remover_imagem).pack(fill="x", pady=1)
        ttk.Button(img_btns, text="Limpar", style="Secondary.TButton", command=self._limpar_imagens).pack(fill="x", pady=1)

        # Painel de vídeo
        self.frame_video = ttk.Frame(self.container_fonte, style="Header.TFrame")
        self.var_video_path = tk.StringVar()
        self.var_fps = tk.StringVar(value="2.0")
        ttk.Label(self.frame_video, text="Arquivo de vídeo:", style="Card.TLabel").pack(side="left", padx=(0, 6))
        ttk.Entry(self.frame_video, textvariable=self.var_video_path).pack(side="left", fill="x", expand=True, padx=(0, 6))
        ttk.Button(self.frame_video, text="Selecionar Vídeo…", style="Secondary.TButton", command=self._escolher_video).pack(side="left", padx=(0, 8))
        ttk.Label(self.frame_video, text="FPS:", style="Card.TLabel").pack(side="left", padx=(0, 4))
        ttk.Combobox(self.frame_video, textvariable=self.var_fps, values=["1.0", "2.0", "4.0"], state="readonly", width=5).pack(side="left")

        action_row = ttk.Frame(src_card, style="Header.TFrame")
        action_row.pack(fill="x", pady=(10, 0))
        self.var_preservar_ausentes = tk.BooleanVar(value=True)
        tk.Checkbutton(
            action_row,
            text="Manter valores atuais dos campos que não aparecerem nas imagens/vídeo",
            variable=self.var_preservar_ausentes,
            bg="#ffffff",
            fg="#183742",
            activebackground="#ffffff",
        ).pack(side="left")

        self.btn_analisar = ttk.Button(
            action_row, text="Analisar Demonstração e Extrair Campos", style="Primary.TButton", command=self._iniciar_aprendizado
        )
        self.btn_analisar.pack(side="right")

        res_card = ttk.Frame(self.tab_aprender, style="Card.TFrame", padding=12)
        res_card.pack(fill="both", expand=True)
        res_hdr = ttk.Frame(res_card, style="Header.TFrame")
        res_hdr.pack(fill="x", pady=(0, 6))
        ttk.Label(res_hdr, text="Resultado da análise", style="CardTitle.TLabel").pack(side="left")
        self.btn_aplicar_aprendizado = ttk.Button(
            res_hdr,
            text="Carregar Campos na Aba 'Campos da Nota'",
            style="Primary.TButton",
            command=self._carregar_aprendizado_no_editor,
            state="disabled",
        )
        self.btn_aplicar_aprendizado.pack(side="right")

        self.prog_aprender = ttk.Progressbar(res_card, mode="indeterminate")
        self.prog_aprender.pack(fill="x", pady=(0, 6))

        self.txt_aprendizado = ScrolledText(res_card, wrap="word", font=("Consolas", 9), state="disabled")
        self.txt_aprendizado.pack(fill="both", expand=True)

    # ---- Helpers de UI ----
    def _gravar_log_arquivo(self, texto: str) -> None:
        try:
            log_file = self.gerenciador.estado_dir / "execucao.log"
            with open(log_file, "a", encoding="utf-8") as stream:
                stream.write(datetime.now().strftime("%Y-%m-%d %H:%M:%S  ") + texto + "\n")
        except Exception:
            pass

    def _log(self, msg: str) -> None:
        self._gravar_log_arquivo(msg)
        self.console.configure(state="normal")
        self.console.insert("end", datetime.now().strftime("%H:%M:%S  ") + msg + "\n")
        self.console.see("end")
        self.console.configure(state="disabled")

    def _escrever_aprendizado(self, texto: str) -> None:
        self.txt_aprendizado.configure(state="normal")
        self.txt_aprendizado.delete("1.0", "end")
        self.txt_aprendizado.insert("1.0", texto)
        self.txt_aprendizado.configure(state="disabled")

    def _atualizar_texto_download(self) -> None:
        if self.var_baixar.get():
            self.var_info_download.set("Modo completo: baixa XML e DANFSe PDF, confere assinatura e organiza por mês.")
        else:
            self.var_info_download.set("Modo somente emissão: emite a nota e grava número/data na planilha, sem baixar XML/PDF.")

    def _atualizar_texto_plano(self) -> None:
        if self.var_segundo_plano.get():
            self.var_info_plano.set("2º plano: o navegador trabalha minimizado (ou oculto na simulação), sem ocupar a tela.")
        else:
            self.var_info_plano.set("1º plano: o navegador fica visível na tela para acompanhar o preenchimento ao vivo.")

    def _atualizar_badges_status(self) -> None:
        nome = self.gerenciador.perfil_ativo_nome()
        perfil = self.gerenciador.perfil_ativo()
        try:
            cnpj_fmt = formatar_cnpj(perfil["emitente_cnpj"])
        except Exception:
            cnpj_fmt = perfil.get("emitente_cnpj", "")
        self.lbl_cnpj.configure(text=f"Emitente: {cnpj_fmt}")

        if self.gerenciador.perfil_aprovado(nome):
            self.lbl_aprovacao.configure(text="✓ Perfil aprovado", bg="#dcfce7", fg="#166534")
        else:
            self.lbl_aprovacao.configure(text="! Aprovar perfil", bg="#fee2e2", fg="#991b1b")

        nomes = self.gerenciador.nomes_perfis()
        self.cb_perfil_ativo.configure(values=nomes)
        self.cb_perfil_editor.configure(values=nomes)
        self.var_perfil_ativo.set(nome)

    def _checar_cdp_async(self) -> None:
        def worker():
            ok = sessao_cdp_ativa()
            try:
                self.root.after(0, lambda: self._aplicar_status_cdp(ok))
            except Exception:
                pass

        threading.Thread(target=worker, daemon=True).start()

    def _aplicar_status_cdp(self, ok: bool) -> None:
        self.cdp_ok = ok
        if ok:
            self.lbl_cdp.configure(text="● Navegador conectado (CDP 9222)", bg="#dcfce7", fg="#166534")
        else:
            self.lbl_cdp.configure(text="○ Navegador desconectado", bg="#fef3c7", fg="#92400e")
        if self.monitorar_cdp:
            self.root.after(2500, self._checar_cdp_async)

    def _travar_execucao(self, em_execucao: bool) -> None:
        self.running = em_execucao
        estado = "disabled" if em_execucao else "normal"
        for b in (self.btn_emitir, self.btn_simular, self.btn_modelo, self.btn_pasta, self.btn_navegador):
            b.configure(state=estado)
        self.chk_baixar.configure(state=estado)
        self.rb_primeiro_plano.configure(state=estado)
        self.rb_segundo_plano.configure(state=estado)
        self.cb_perfil_ativo.configure(state="disabled" if em_execucao else "readonly")
        self.btn_parar.configure(state="normal" if em_execucao else "disabled")

    def _preencher_tabela_lote(self, notas: list) -> None:
        for item in self.tree_lote.get_children():
            self.tree_lote.delete(item)
        self.tree_itens.clear()
        for n in notas:
            status = "Já emitida" if n.status == "Emitida" else "Pendente"
            iid = self.tree_lote.insert("", "end", values=(n.linha, n.id, n.nome, n.doc, n.valor, n.data, status))
            self.tree_itens[n.linha] = iid
        self.progress.configure(maximum=max(1, len(notas)), value=0)
        self.var_progresso_txt.set(f"0 / {len(notas)} nota(s)")

    # ---- Ações da Aba Emissão ----
    def _ao_trocar_perfil_cabecalho(self, _event=None) -> None:
        nome = self.var_perfil_ativo.get()
        self.gerenciador.definir_perfil_ativo(nome)
        self.carregar_perfil_no_editor(nome)
        self._atualizar_badges_status()

    def _ao_alterar_baixar(self) -> None:
        self.gerenciador.config["baixar_notas"] = bool(self.var_baixar.get())
        self.gerenciador.salvar_config()
        self._atualizar_texto_download()

    def _ao_alterar_plano(self) -> None:
        self.gerenciador.config["segundo_plano"] = bool(self.var_segundo_plano.get())
        self.gerenciador.salvar_config()
        self._atualizar_texto_plano()

    def _escolher_pasta(self) -> None:
        nova = filedialog.askdirectory(title="Escolha a pasta para salvar as notas")
        if nova:
            self.var_destino.set(nova)
            self.gerenciador.config["destino"] = nova
            self.gerenciador.salvar_config()

    def _abrir_pasta_destino(self) -> None:
        pasta = Path(self.var_destino.get()).resolve()
        pasta.mkdir(parents=True, exist_ok=True)
        os.startfile(str(pasta))

    def _abrir_navegador(self) -> None:
        try:
            abrir_navegador_sessao(self.gerenciador.estado_dir)
            self._log("Navegador aberto para autenticação no Emissor Nacional. Faça login e deixe apenas 1 aba do portal aberta.")
        except Exception as exc:
            messagebox.showerror("Navegador", str(exc))

    def _salvar_modelo(self) -> None:
        perfil = self.gerenciador.perfil_ativo()
        destino = filedialog.asksaveasfilename(
            title="Salvar planilha modelo",
            defaultextension=".xlsx",
            initialfile="lote_modelo.xlsx",
            filetypes=[("Planilha Excel", "*.xlsx")],
        )
        if not destino:
            return
        try:
            gerar_modelo_xlsx(Path(destino), emitente_cnpj=perfil["emitente_cnpj"])
            self._log(f"Planilha modelo salva em: {destino}")
            messagebox.showinfo("Planilha Modelo", f"Planilha salva com sucesso:\n{destino}")
        except Exception as exc:
            messagebox.showerror("Erro ao salvar modelo", str(exc))

    def _criar_atalho(self) -> None:
        try:
            caminho = criar_atalho_desktop(APP)
            messagebox.showinfo("Atalho criado", f"Atalho criado na Área de Trabalho:\n{caminho}")
        except Exception as exc:
            messagebox.showerror("Erro ao criar atalho", str(exc))

    def _solicitar_parada(self) -> None:
        self.cancel.set()
        self.var_status_emissao.set("Interrompendo na próxima etapa segura…")

    def _validar_antes_de_executar(self) -> dict | None:
        if self.running:
            return None
        nome = self.gerenciador.perfil_ativo_nome()
        if not self.gerenciador.perfil_aprovado(nome):
            messagebox.showinfo(
                "Perfil pendente de aprovação",
                f"Confira os campos do perfil '{nome}' na aba 'Campos da Nota e Perfis' e clique em 'Salvar e Aprovar' antes de emitir.",
            )
            self.tabs.select(self.tab_perfis)
            return None
        return self.gerenciador.perfil_ativo()

    def _emitir_real(self) -> None:
        perfil = self._validar_antes_de_executar()
        if not perfil:
            return
        arquivo = filedialog.askopenfilename(
            title="Selecionar planilha para EMITIR no portal", filetypes=[("Planilhas", "*.xlsx *.csv")]
        )
        if not arquivo:
            return
        try:
            planilha = Planilha(arquivo, emitente_padrao=perfil["emitente_cnpj"])
        except Exception as exc:
            messagebox.showerror("Erro na planilha", str(exc))
            return
        self._preencher_tabela_lote(planilha.notas)
        self._iniciar_worker_lote(
            modo="real",
            arquivo=arquivo,
            perfil=perfil,
            baixar_notas=bool(self.var_baixar.get()),
        )

    def _simular_offline(self) -> None:
        perfil = self._validar_antes_de_executar()
        if not perfil:
            return
        resp = messagebox.askyesnocancel(
            "Simulação Offline (Sem Validade Fiscal)",
            "Deseja selecionar uma planilha própria para simular?\n\n"
            "• Sim: escolher seu arquivo CSV/XLSX (será copiado; o original não é alterado).\n"
            "• Não: rodar demonstração automática com 2 notas fictícias.\n"
            "• Cancelar: voltar.",
        )
        if resp is None:
            return
        arquivo = None
        if resp is True:
            arquivo = filedialog.askopenfilename(
                title="Selecionar planilha para SIMULAÇÃO OFFLINE", filetypes=[("Planilhas", "*.xlsx *.csv")]
            )
            if not arquivo:
                return
            try:
                planilha = Planilha(arquivo, emitente_padrao=perfil["emitente_cnpj"])
                self._preencher_tabela_lote(planilha.notas)
            except Exception as exc:
                messagebox.showerror("Erro na planilha", str(exc))
                return
        else:
            for item in self.tree_lote.get_children():
                self.tree_lote.delete(item)
            self.tree_itens.clear()
            self.progress.configure(maximum=2, value=0)
            self.var_progresso_txt.set("Simulação automática (2 notas)")

        self._iniciar_worker_lote(
            modo="simulacao",
            arquivo=arquivo,
            perfil=perfil,
            baixar_notas=bool(self.var_baixar.get()),
        )

    def _iniciar_worker_lote(self, modo: str, arquivo: str | None, perfil: dict, baixar_notas: bool) -> None:
        root_dir = Path(self.var_destino.get()).resolve()
        segundo_plano = bool(self.var_segundo_plano.get())
        self.cancel.clear()
        self._travar_execucao(True)
        self.var_status_emissao.set("Executando simulação offline…" if modo == "simulacao" else f"Processando {Path(arquivo).name}…")

        def check():
            if self.cancel.is_set():
                raise ValueError("Parada solicitada. Consulte os registros antes de reiniciar.")

        def cb_linha(nota, situacao, detalhe=""):
            self.events.put(("linha", (nota, situacao, detalhe)))

        def run():
            try:
                if modo == "simulacao":
                    sheet_out, dest_out = executar_simulacao(
                        planilha_origem=Path(arquivo) if arquivo else None,
                        perfil=perfil,
                        headless=segundo_plano,
                        slow_mo=0 if segundo_plano else 280,
                        baixar_notas=baixar_notas,
                        log=lambda msg: self.events.put(("log", msg)),
                        check=check,
                        callback_linha=cb_linha,
                    )
                    self.events.put(("fim", f"Simulação concluída sem validade fiscal. Saída em: {dest_out} | Planilha: {sheet_out.name}"))
                else:
                    executar(
                        arquivo,
                        perfil,
                        root_dir,
                        self.gerenciador.estado_dir,
                        lambda msg: self.events.put(("log", msg)),
                        check,
                        baixar_notas=baixar_notas,
                        callback_linha=cb_linha,
                        segundo_plano=segundo_plano,
                    )
                    self.events.put(("fim", "Lote concluído."))
            except Exception as exc:
                import traceback

                self._gravar_log_arquivo("ERRO: " + repr(exc) + "\n" + traceback.format_exc())
                detail = str(exc) if isinstance(exc, (ValueError, PermissionError)) else (
                    f"{type(exc).__name__}: verifique a última tela aberta, acesso aos arquivos e sessão do navegador."
                )
                self.events.put(("erro", detail))

        threading.Thread(target=run, daemon=False).start()

    # ---- Ações da Aba Perfis ----
    def carregar_perfil_no_editor(self, nome: str) -> None:
        dados = self.gerenciador.perfis[nome]
        self.var_perfil_editor.set(nome)
        for chave in (
            "emitente_cnpj",
            "preencher_ibs_cbs",
            "regime",
            "municipio",
            "tributacao",
            "imunidade_issqn",
            "nbs",
            "retencao_issqn",
            "pis",
            "retencao",
            "modo_tributos",
            "aliquota",
            "tributacao_issqn_previa",
            "regime_especial_previa",
        ):
            self.vars_perfil[chave].set(str(dados.get(chave, "")))
        ass = dados.get("assinatura") or {}
        self.vars_perfil["assinatura_tela"].set(str(ass.get("tela", "")))
        self.vars_perfil["assinatura_botao"].set(str(ass.get("botao", "")))

        self.campos_extras_editor = copy.deepcopy(dados.get("campos_extras") or [])
        self._recarregar_tree_extras()

        self.txt_seletores.delete("1.0", "end")
        self.txt_seletores.insert("1.0", json.dumps(dados.get("seletores") or {}, indent=2, ensure_ascii=False))

    def _recarregar_tree_extras(self) -> None:
        for item in self.tree_extras.get_children():
            self.tree_extras.delete(item)
        for idx, item in enumerate(self.campos_extras_editor):
            self.tree_extras.insert(
                "",
                "end",
                iid=str(idx),
                values=(item["etapa"], item["rotulo"], item["acao"], item["valor"], item.get("busca", "")),
            )

    def _adicionar_campo_extra(self) -> None:
        etapa = self.var_ex_etapa.get().strip()
        rotulo = self.var_ex_rotulo.get().strip()
        acao = self.var_ex_acao.get().strip()
        valor = self.var_ex_valor.get().strip()
        busca = self.var_ex_busca.get().strip()
        if not rotulo:
            messagebox.showwarning("Campo extra", "Informe o rótulo exato do campo na tela.")
            return
        if acao != "check" and not valor:
            messagebox.showwarning("Campo extra", "Informe o valor a preencher ou selecionar.")
            return
        self.campos_extras_editor.append(
            {"etapa": etapa, "rotulo": rotulo, "acao": acao, "valor": valor, "busca": busca}
        )
        self._recarregar_tree_extras()
        self.var_ex_rotulo.set("")
        self.var_ex_valor.set("")
        self.var_ex_busca.set("")

    def _remover_campo_extra(self) -> None:
        sel = self.tree_extras.selection()
        if not sel:
            return
        indices = sorted((int(i) for i in sel), reverse=True)
        for i in indices:
            if 0 <= i < len(self.campos_extras_editor):
                self.campos_extras_editor.pop(i)
        self._recarregar_tree_extras()

    def coletar_perfil_do_editor(self) -> dict:
        seletores_txt = self.txt_seletores.get("1.0", "end").strip() or "{}"
        try:
            seletores = json.loads(seletores_txt)
        except json.JSONDecodeError as exc:
            raise ValueError(f"JSON de seletores inválido: {exc.msg}") from exc
        tela = self.vars_perfil["assinatura_tela"].get().strip()
        botao = self.vars_perfil["assinatura_botao"].get().strip()
        if (tela and not botao) or (botao and not tela):
            raise ValueError("Para etapa extra de assinatura, preencha tanto a Tela quanto o Botão.")
        assinatura = {"tela": tela, "botao": botao} if tela and botao else None

        bruto = {
            "emitente_cnpj": self.vars_perfil["emitente_cnpj"].get(),
            "preencher_ibs_cbs": self.vars_perfil["preencher_ibs_cbs"].get(),
            "regime": self.vars_perfil["regime"].get(),
            "municipio": self.vars_perfil["municipio"].get(),
            "tributacao": self.vars_perfil["tributacao"].get(),
            "imunidade_issqn": self.vars_perfil["imunidade_issqn"].get(),
            "nbs": self.vars_perfil["nbs"].get(),
            "retencao_issqn": self.vars_perfil["retencao_issqn"].get(),
            "pis": self.vars_perfil["pis"].get(),
            "retencao": self.vars_perfil["retencao"].get(),
            "modo_tributos": self.vars_perfil["modo_tributos"].get(),
            "aliquota": self.vars_perfil["aliquota"].get(),
            "tributacao_issqn_previa": self.vars_perfil["tributacao_issqn_previa"].get(),
            "regime_especial_previa": self.vars_perfil["regime_especial_previa"].get(),
            "campos_extras": copy.deepcopy(self.campos_extras_editor),
            "assinatura": assinatura,
            "seletores": seletores,
        }
        return normalizar_perfil(bruto)

    def _ao_trocar_perfil_editor(self, _event=None) -> None:
        self.carregar_perfil_no_editor(self.var_perfil_editor.get())

    def salvar_perfil_atual(self) -> bool:
        nome = self.var_perfil_editor.get().strip()
        try:
            dados = self.coletar_perfil_do_editor()
            self.gerenciador.salvar_e_aprovar_perfil(nome, dados)
            self.carregar_perfil_no_editor(nome)
            self._atualizar_badges_status()
            self._log(f"Perfil '{nome}' salvo e aprovado (CNPJ {formatar_cnpj(dados['emitente_cnpj'])}).")
            return True
        except Exception as exc:
            messagebox.showerror("Erro ao salvar perfil", str(exc))
            return False

    def _novo_perfil(self) -> None:
        nome = simpledialog.askstring("Novo Perfil de Serviço", "Nome do novo perfil (ex.: Consultas Médicas):")
        if not nome or not nome.strip():
            return
        nome = nome.strip()
        if nome in self.gerenciador.perfis:
            messagebox.showwarning("Novo Perfil", "Já existe um perfil com esse nome.")
            return
        try:
            base = self.coletar_perfil_do_editor()
        except Exception:
            base = self.gerenciador.perfil_ativo()
        self.gerenciador.perfis[nome] = base
        self.gerenciador.salvar_perfis()
        self.gerenciador.definir_perfil_ativo(nome)
        self.carregar_perfil_no_editor(nome)
        self._atualizar_badges_status()

    def _excluir_perfil(self) -> None:
        nome = self.var_perfil_editor.get().strip()
        if nome == PERFIL_PADRAO_NOME:
            messagebox.showinfo("Perfil Padrão", "O perfil padrão não pode ser excluído; use 'Restaurar Padrão' se precisar.")
            return
        if not messagebox.askyesno("Excluir Perfil", f"Excluir o perfil '{nome}'?"):
            return
        self.gerenciador.excluir_perfil(nome)
        self.carregar_perfil_no_editor(self.gerenciador.perfil_ativo_nome())
        self._atualizar_badges_status()

    def _importar_perfil_json(self) -> None:
        arq = filedialog.askopenfilename(title="Importar perfil JSON", filetypes=[("Arquivos JSON", "*.json")])
        if not arq:
            return
        try:
            dados = normalizar_perfil(json.loads(Path(arq).read_text("utf-8")))
            nome = simpledialog.askstring(
                "Nome do Perfil Importado",
                "Salvar perfil importado com qual nome?",
                initialvalue=Path(arq).stem,
            )
            if not nome or not nome.strip():
                return
            self.gerenciador.salvar_e_aprovar_perfil(nome.strip(), dados)
            self.carregar_perfil_no_editor(nome.strip())
            self._atualizar_badges_status()
        except Exception as exc:
            messagebox.showerror("Importar Perfil", str(exc))

    def _exportar_perfil_json(self) -> None:
        try:
            dados = self.coletar_perfil_do_editor()
        except Exception as exc:
            messagebox.showerror("Exportar Perfil", str(exc))
            return
        arq = filedialog.asksaveasfilename(
            title="Exportar perfil JSON",
            defaultextension=".json",
            initialfile="perfil_exportado.json",
            filetypes=[("Arquivos JSON", "*.json")],
        )
        if arq:
            Path(arq).write_text(json.dumps(dados, indent=2, ensure_ascii=False), encoding="utf-8")
            self._log(f"Perfil exportado para: {arq}")

    def _restaurar_padrao(self) -> None:
        if not messagebox.askyesno("Restaurar Padrão", "Restaurar o perfil padrão de fábrica (CNPJ 30.890.541/0001-01)?"):
            return
        self.gerenciador.restaurar_padrao()
        self.carregar_perfil_no_editor(PERFIL_PADRAO_NOME)
        self._atualizar_badges_status()

    # ---- Ações da Aba Aprendizado ----
    def _alternar_visibilidade_chave(self) -> None:
        atual = self.var_mostrar_key.get()
        self.var_mostrar_key.set(not atual)
        self.ent_api_key.configure(show="" if not atual else "*")

    def _alternar_modo_aprendizado(self) -> None:
        if self.var_modo_aprendizado.get() == "imagens":
            self.frame_video.pack_forget()
            self.frame_imagens.pack(fill="x")
        else:
            self.frame_imagens.pack_forget()
            self.frame_video.pack(fill="x")

    def _adicionar_imagens(self) -> None:
        arqs = filedialog.askopenfilenames(
            title="Selecionar imagens passo a passo (em ordem)",
            filetypes=[("Imagens", "*.png *.jpg *.jpeg *.webp *.bmp")],
        )
        if not arqs:
            return
        for a in arqs:
            p = Path(a)
            self.imagens_lista.append(p)
            self.lst_imagens.insert("end", f"{len(self.imagens_lista)}. {p.name}")

    def _mover_imagem(self, delta: int) -> None:
        sel = self.lst_imagens.curselection()
        if not sel:
            return
        idx = sel[0]
        novo = idx + delta
        if not (0 <= novo < len(self.imagens_lista)):
            return
        self.imagens_lista[idx], self.imagens_lista[novo] = self.imagens_lista[novo], self.imagens_lista[idx]
        self._recarregar_lista_imagens(selecionar=novo)

    def _remover_imagem(self) -> None:
        sel = self.lst_imagens.curselection()
        if not sel:
            return
        self.imagens_lista.pop(sel[0])
        self._recarregar_lista_imagens()

    def _limpar_imagens(self) -> None:
        self.imagens_lista.clear()
        self._recarregar_lista_imagens()

    def _recarregar_lista_imagens(self, selecionar: int | None = None) -> None:
        self.lst_imagens.delete(0, "end")
        for i, p in enumerate(self.imagens_lista, start=1):
            self.lst_imagens.insert("end", f"{i}. {p.name}")
        if selecionar is not None and 0 <= selecionar < len(self.imagens_lista):
            self.lst_imagens.selection_set(selecionar)

    def _escolher_video(self) -> None:
        arq = filedialog.askopenfilename(
            title="Selecionar vídeo demonstrativo",
            filetypes=[("Vídeos", "*.mp4 *.mov *.avi *.webm *.mkv")],
        )
        if arq:
            self.var_video_path.set(arq)

    def _buscar_modelos_api(self) -> None:
        api_key = self.var_api_key.get().strip()
        if not api_key:
            messagebox.showwarning("Chave Gemini", "Informe a chave GEMINI_API_KEY para consultar os modelos disponíveis.")
            return
        self.btn_listar_modelos.configure(state="disabled")
        self.prog_aprender.start(12)
        self._escrever_aprendizado("Consultando modelos disponíveis na sua conta Gemini…\n")

        def run():
            try:
                modelos = listar_modelos_gemini(api_key)
                self.events.put(("models_ok", modelos))
            except Exception as exc:
                msg = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else f"{type(exc).__name__}: {exc}"
                self.events.put(("models_err", msg))

        threading.Thread(target=run, daemon=True).start()

    def _iniciar_aprendizado(self) -> None:
        if self.analyzing:
            return
        api_key = self.var_api_key.get().strip()
        if not api_key:
            messagebox.showwarning("Chave Gemini", "Informe a chave GEMINI_API_KEY antes de iniciar a análise.")
            return
        modelo = self.var_modelo.get().strip()
        if not modelo:
            messagebox.showwarning("Modelo Gemini", "Informe ou selecione um modelo antes de iniciar a análise.")
            return
        modo = self.var_modo_aprendizado.get()
        if modo == "imagens" and not self.imagens_lista:
            messagebox.showwarning("Imagens", "Adicione pelo menos 1 imagem das telas de emissão.")
            return
        if modo == "video" and not Path(self.var_video_path.get().strip()).is_file():
            messagebox.showwarning("Vídeo", "Selecione um arquivo de vídeo válido.")
            return

        self.gerenciador.config["lembrar_chave"] = bool(self.var_lembrar_key.get())
        self.gerenciador.config["gemini_api_key"] = api_key if self.var_lembrar_key.get() else ""
        atualizados = self.gerenciador.registrar_modelos([modelo], selecionado=modelo)
        self.cb_modelo.configure(values=atualizados)

        self.analyzing = True
        self.ultimo_aprendizado = None
        self.btn_analisar.configure(state="disabled")
        self.btn_aplicar_aprendizado.configure(state="disabled")
        self.prog_aprender.start(12)
        self._escrever_aprendizado(f"Iniciando análise multimodal com '{modelo}'…\n")

        imagens = list(self.imagens_lista)
        video_path = Path(self.var_video_path.get().strip())
        fps = float(self.var_fps.get())

        def run():
            try:
                log_fn = lambda m: self.events.put(("learn_log", m))
                if modo == "imagens":
                    resultado = aprender_por_imagens(imagens, api_key, model=modelo, log=log_fn)
                else:
                    resultado = aprender_por_video(video_path, api_key, model=modelo, fps=fps, log=log_fn)
                self.events.put(("learn_ok", resultado))
            except Exception as exc:
                msg = str(exc) if isinstance(exc, (ValueError, RuntimeError)) else f"{type(exc).__name__}: {exc}"
                self.events.put(("learn_err", msg))

        threading.Thread(target=run, daemon=True).start()

    def aplicar_aprendizado(self, aprendido: PerfilAprendido, nome_destino: str | None = None) -> str:
        """Mescla o resultado aprendido no editor de perfis e seleciona a aba de revisão."""
        base = self.gerenciador.perfil_ativo()
        mesclado = mesclar_perfil(
            base,
            aprendido,
            preservar_ausentes=bool(self.var_preservar_ausentes.get()),
        )
        alvo = (nome_destino or aprendido.nome_sugerido or self.var_perfil_editor.get()).strip()
        self.gerenciador.perfis[alvo] = mesclado
        self.gerenciador.salvar_perfis()
        self.gerenciador.definir_perfil_ativo(alvo)
        self.carregar_perfil_no_editor(alvo)
        self._atualizar_badges_status()
        self.tabs.select(self.tab_perfis)
        return alvo

    def _carregar_aprendizado_no_editor(self) -> None:
        if not self.ultimo_aprendizado:
            return
        nome_sug = self.ultimo_aprendizado.nome_sugerido.strip() or "Novo Serviço Aprendido"
        nome = simpledialog.askstring(
            "Aplicar Campos Aprendidos",
            "Nome do perfil para editar e revisar:",
            initialvalue=nome_sug,
        )
        if not nome or not nome.strip():
            return
        alvo = self.aplicar_aprendizado(self.ultimo_aprendizado, nome_destino=nome.strip())
        messagebox.showinfo(
            "Campos carregados",
            f"Os parâmetros extraídos foram carregados no perfil '{alvo}'.\n"
            "Revise os campos e clique em 'Salvar e Aprovar' antes de emitir.",
        )

    # ---- Loop de Eventos ----
    def _poll_events(self) -> None:
        while not self.events.empty():
            kind, payload = self.events.get_nowait()
            if kind == "log":
                self._log(payload)
            elif kind == "linha":
                nota, situacao, _det = payload
                iid = self.tree_itens.get(nota.linha)
                if iid and self.tree_lote.exists(iid):
                    self.tree_lote.set(iid, "status", situacao)
                if situacao.startswith("Emitida") or situacao == "Já emitida":
                    self.progress.step(1)
                    feito = int(self.progress["value"])
                    total = int(self.progress["maximum"])
                    self.var_progresso_txt.set(f"{feito} / {total} nota(s)")
            elif kind in {"fim", "erro"}:
                self._travar_execucao(False)
                self.var_status_emissao.set("Execução interrompida." if kind == "erro" else payload)
                self._log(payload)
                if kind == "erro":
                    messagebox.showwarning(
                        "O lote parou",
                        payload + "\n\nConfira o detalhe acima (e a aba do portal) antes de tentar novamente.",
                    )
                else:
                    messagebox.showinfo("Concluído", payload)
            elif kind == "learn_log":
                self.txt_aprendizado.configure(state="normal")
                self.txt_aprendizado.insert("end", payload + "\n")
                self.txt_aprendizado.see("end")
                self.txt_aprendizado.configure(state="disabled")
            elif kind == "learn_ok":
                self.analyzing = False
                self.prog_aprender.stop()
                self.btn_analisar.configure(state="normal")
                self.ultimo_aprendizado = payload
                self.btn_aplicar_aprendizado.configure(state="normal")
                resumo = [
                    f"Serviço sugerido: {payload.nome_sugerido or '(não informado)'}",
                    f"Emitente CNPJ: {payload.emitente_cnpj or '(mantido do perfil atual)'}",
                    f"Município: {payload.municipio or '(não visto)'}",
                    f"Código Tributação: {payload.tributacao or '(não visto)'}",
                    f"NBS: {payload.nbs or '(não visto)'}",
                    f"Alíquota SN: {payload.aliquota or '(não vista)'}",
                    f"Campos extras detectados: {len(payload.campos_extras)}",
                    "",
                    "Passos observados:",
                    *[f"  - {p}" for p in (payload.resumo_passos or ["(nenhum)"])],
                ]
                if payload.incertezas:
                    resumo.extend(["", "Atenção / Incertezas:", *[f"  ! {u}" for u in payload.incertezas]])
                self._escrever_aprendizado("\n".join(resumo))
            elif kind == "learn_err":
                self.analyzing = False
                self.prog_aprender.stop()
                self.btn_analisar.configure(state="normal")
                self._escrever_aprendizado("Falha na análise:\n" + payload)
                messagebox.showerror("Erro na análise", payload)
            elif kind == "models_ok":
                if not self.analyzing:
                    self.prog_aprender.stop()
                self.btn_listar_modelos.configure(state="normal")
                atual = self.var_modelo.get().strip()
                combinados = self.gerenciador.registrar_modelos(payload, selecionado=atual or payload[0])
                self.cb_modelo.configure(values=combinados)
                if not atual:
                    self.var_modelo.set(payload[0])
                self._escrever_aprendizado(
                    f"{len(payload)} modelo(s) disponíveis carregados da sua chave API:\n"
                    + "\n".join(f"  - {m}" for m in payload)
                )
            elif kind == "models_err":
                if not self.analyzing:
                    self.prog_aprender.stop()
                self.btn_listar_modelos.configure(state="normal")
                self._escrever_aprendizado("Falha ao listar modelos:\n" + payload)
                messagebox.showerror("Erro ao listar modelos", payload)
        self.root.after(150, self._poll_events)

    def _sair(self) -> None:
        if self.running:
            self.cancel.set()
            self.var_status_emissao.set("Interrompendo na próxima etapa segura…")
        else:
            self.root.destroy()


def main():
    configurar_ambiente_janela(ocultar_console=True)
    root = tk.Tk()
    AssistenteApp(root)
    root.mainloop()


if __name__ == "__main__":
    main()
