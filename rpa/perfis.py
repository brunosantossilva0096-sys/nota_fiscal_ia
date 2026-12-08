"""Gestão de perfis fiscais, estado persistente, navegador CDP e modelo XLSX."""
from __future__ import annotations

import copy
import hashlib
import json
import os
import socket
import subprocess
from pathlib import Path

from openpyxl import Workbook
from openpyxl.styles import Alignment, Font, PatternFill

from .planilha import documento

CNPJ_PADRAO = "30890541000101"
PERFIL_PADRAO_NOME = "Diagnóstico por Imagem (Padrão)"

MODELOS_PADRAO_GEMINI = (
    "gemini-3.1-pro-preview",
    "gemini-3-flash-preview",
    "gemini-3.1-flash-lite-preview",
    "gemini-2.5-pro",
    "gemini-2.5-flash",
    "gemini-2.5-flash-lite",
)

OPCOES_REGIME = (
    "Regime de apuração dos tributos federais e municipal pelo Simples Nacional",
    "Regime de apuração dos tributos federais pelo Simples Nacional e o ISSQN conforme respectiva legislação municipal do tributo",
    "Regime de apuração dos tributos federais e municipal pelo SN com apuração conforme respectivas legislações federal e municipal de cada tributo",
)

OPCOES_PIS = (
    "00 - Nenhum",
    "01 - Operação Tributável com Alíquota Básica",
    "02 - Operação Tributável com Alíquota Diferenciada",
    "03 - Operação Tributável com Alíquota por Unidade de Medida de Produto",
    "04 - Operação Tributável Monofásica - Revenda a Alíquota Zero",
    "06 - Operação Tributável a Alíquota Zero",
    "07 - Operação Isenta da Contribuição",
    "08 - Operação sem Incidência da Contribuição",
    "09 - Operação com Suspensão da Contribuição",
)

OPCOES_RETENCAO_PIS = (
    "0 - PIS/COFINS/CSLL Não Retidos",
    "1 - PIS/COFINS/CSLL Retidos",
    "2 - PIS/COFINS Retidos e CSLL Não Retida",
    "3 - PIS/COFINS Não Retidos e CSLL Retida",
)

OPCOES_MODO_TRIBUTOS = (
    "Informar alíquota do Simples Nacional",
    "Preencher os valores monetários em cada NFS-e emitida",
    "Configurar os valores percentuais correspondentes",
)

ETAPAS_EXTRAS = ("Pessoas", "Servico", "Tributacao")
ACOES_EXTRAS = ("fill", "select", "radio", "check")

DEFAULTS_PERFIL = {
    "emitente_cnpj": CNPJ_PADRAO,
    "preencher_ibs_cbs": "Não",
    "municipio": "Paço do Lumiar/MA",
    "regime": OPCOES_REGIME[0],
    "tributacao": "04.02.05 - Ultra-sonografia, ressonância magnética, radiologia, tomografia e congêneres.",
    "imunidade_issqn": "Não",
    "nbs": "123019400 - Serviços de diagnóstico por imagem",
    "retencao_issqn": "Não",
    "pis": OPCOES_PIS[0],
    "retencao": OPCOES_RETENCAO_PIS[0],
    "modo_tributos": OPCOES_MODO_TRIBUTOS[0],
    "aliquota": "10,40",
    "tributacao_issqn_previa": "Operação Tributável",
    "regime_especial_previa": "Nenhum",
    "campos_extras": [],
    "assinatura": None,
    "seletores": {},
}


def formatar_cnpj(cnpj: str) -> str:
    """Formata um CNPJ limpo de 14 caracteres para exibição."""
    limpo = documento(cnpj)
    if len(limpo) != 14:
        raise ValueError("CNPJ deve ter 14 caracteres.")
    return f"{limpo[:2]}.{limpo[2:5]}.{limpo[5:8]}/{limpo[8:12]}-{limpo[12:]}"


def _salvar_json_atomico(path: Path, payload: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
    os.replace(tmp, path)


def normalizar_perfil(dados: dict) -> dict:
    """Preenche campos ausentes com padrões seguros e valida os parâmetros fiscais."""
    if not isinstance(dados, dict):
        raise ValueError("Perfil inválido: esperado um objeto JSON.")
    perfil = copy.deepcopy(DEFAULTS_PERFIL)
    for chave, valor in dados.items():
        if chave in perfil and valor is not None:
            perfil[chave] = copy.deepcopy(valor)

    emitente_raw = str(perfil.get("emitente_cnpj", "")).strip()
    if emitente_raw:
        limpo = documento(emitente_raw)
        if len(limpo) != 14:
            raise ValueError("CNPJ do emitente deve ter 14 caracteres.")
        perfil["emitente_cnpj"] = limpo
    else:
        perfil["emitente_cnpj"] = CNPJ_PADRAO

    for obrigatorio, nome in (
        ("municipio", "Município"),
        ("regime", "Regime no Simples Nacional"),
        ("tributacao", "Código de Tributação Nacional"),
        ("nbs", "Item da NBS"),
        ("pis", "Situação Tributária do PIS/COFINS"),
        ("retencao", "Tipo de retenção do PIS/COFINS/CSLL"),
    ):
        texto = str(perfil.get(obrigatorio, "")).strip()
        if not texto:
            raise ValueError(f"O campo obrigatório '{nome}' não pode ficar vazio.")
        perfil[obrigatorio] = texto

    for campo_sn in ("preencher_ibs_cbs", "imunidade_issqn", "retencao_issqn"):
        val = str(perfil.get(campo_sn, "Não")).strip()
        if val not in {"Não", "Sim"}:
            raise ValueError(f"O campo '{campo_sn}' deve ser 'Não' ou 'Sim'.")
        perfil[campo_sn] = val

    modo = str(perfil.get("modo_tributos", OPCOES_MODO_TRIBUTOS[0])).strip() or OPCOES_MODO_TRIBUTOS[0]
    perfil["modo_tributos"] = modo
    aliquota = str(perfil.get("aliquota", "")).strip()
    if modo == OPCOES_MODO_TRIBUTOS[0] and not aliquota:
        raise ValueError("Informe a alíquota no Simples Nacional.")
    perfil["aliquota"] = aliquota

    perfil["tributacao_issqn_previa"] = str(perfil.get("tributacao_issqn_previa", "Operação Tributável")).strip() or "Operação Tributável"
    perfil["regime_especial_previa"] = str(perfil.get("regime_especial_previa", "Nenhum")).strip() or "Nenhum"

    extras_norm = []
    for idx, item in enumerate(perfil.get("campos_extras") or [], start=1):
        if not isinstance(item, dict):
            raise ValueError(f"Campo extra #{idx} inválido.")
        etapa = str(item.get("etapa", "")).strip()
        rotulo = str(item.get("rotulo", "")).strip()
        acao = str(item.get("acao", "")).strip()
        valor = str(item.get("valor", "")).strip()
        busca = str(item.get("busca", "")).strip()
        if etapa not in ETAPAS_EXTRAS:
            raise ValueError(f"Campo extra #{idx}: etapa deve ser Pessoas, Servico ou Tributacao.")
        if acao not in ACOES_EXTRAS:
            raise ValueError(f"Campo extra #{idx}: ação inválida '{acao}'.")
        if not rotulo:
            raise ValueError(f"Campo extra #{idx}: informe o rótulo do campo.")
        if acao != "check" and not valor:
            raise ValueError(f"Campo extra #{idx}: informe o valor a preencher.")
        extras_norm.append({"etapa": etapa, "rotulo": rotulo, "acao": acao, "valor": valor, "busca": busca})
    perfil["campos_extras"] = extras_norm

    assinatura = perfil.get("assinatura")
    if assinatura:
        if not isinstance(assinatura, dict) or not str(assinatura.get("tela", "")).strip() or not str(assinatura.get("botao", "")).strip():
            raise ValueError("Configuração de assinatura deve informar 'tela' e 'botao'.")
        perfil["assinatura"] = {"tela": str(assinatura["tela"]).strip(), "botao": str(assinatura["botao"]).strip()}
    else:
        perfil["assinatura"] = None

    seletores = perfil.get("seletores") or {}
    if not isinstance(seletores, dict):
        raise ValueError("Seletores CSS devem ser um objeto JSON chave/valor.")
    perfil["seletores"] = {str(k).strip(): str(v).strip() for k, v in seletores.items() if str(k).strip() and str(v).strip()}
    return perfil


def stamp_perfil(perfil: dict) -> str:
    """Retorna o hash determinístico de aprovação do perfil normalizado."""
    canonico = normalizar_perfil(perfil)
    return hashlib.sha256(json.dumps(canonico, sort_keys=True, ensure_ascii=False).encode("utf-8")).hexdigest()


class GerenciadorEstado:
    """Persiste perfis nomeados, aprovações e preferências em %LOCALAPPDATA%\\AssistenteNFSe."""

    def __init__(self, app_dir: Path, estado_dir: Path | None = None):
        self.app_dir = Path(app_dir)
        self.perfil_arquivo_raiz = self.app_dir / "perfil_nacional.json"
        base_local = Path(os.getenv("LOCALAPPDATA", str(self.app_dir))) / "AssistenteNFSe"
        self.estado_dir = Path(estado_dir) if estado_dir else base_local
        self.estado_dir.mkdir(parents=True, exist_ok=True)
        self.config_file = self.estado_dir / "config.json"
        self.perfis_file = self.estado_dir / "perfis.json"

        self.config = self._ler_json(self.config_file, {})
        self.perfis = self._carregar_perfis()
        if not self.config.get("perfil_ativo") or self.config["perfil_ativo"] not in self.perfis:
            self.config["perfil_ativo"] = next(iter(self.perfis))
        self.config.setdefault("destino", str(self.app_dir / "notas_emitidas"))
        self.config.setdefault("baixar_notas", True)
        self.config.setdefault("segundo_plano", False)
        self.config.setdefault("aprovacoes", {})
        self.config.setdefault("lembrar_chave", False)
        self.config.setdefault("gemini_api_key", "")
        self.config.setdefault("gemini_model", MODELOS_PADRAO_GEMINI[1])
        salvos_modelos = [str(m).strip() for m in (self.config.get("modelos_disponiveis") or []) if str(m).strip()]
        combinados = list(dict.fromkeys([*salvos_modelos, *MODELOS_PADRAO_GEMINI, str(self.config["gemini_model"]).strip()]))
        self.config["modelos_disponiveis"] = [m for m in combinados if m]

    def registrar_modelos(self, modelos: list[str], selecionado: str | None = None) -> list[str]:
        """Mescla novos modelos descobertos ou digitados sem duplicatas e salva em config.json."""
        atuais = [str(m).strip() for m in (self.config.get("modelos_disponiveis") or []) if str(m).strip()]
        novos = [str(m).strip() for m in modelos if str(m).strip()]
        combinados = list(dict.fromkeys([*novos, *atuais, *MODELOS_PADRAO_GEMINI]))
        self.config["modelos_disponiveis"] = combinados
        if selecionado and str(selecionado).strip():
            self.config["gemini_model"] = str(selecionado).strip()
        self.salvar_config()
        return list(combinados)

    @staticmethod
    def _ler_json(path: Path, padrao: dict) -> dict:
        if not path.is_file():
            return copy.deepcopy(padrao)
        try:
            data = json.loads(path.read_text("utf-8"))
            return data if isinstance(data, dict) else copy.deepcopy(padrao)
        except Exception:
            return copy.deepcopy(padrao)

    def _carregar_perfis(self) -> dict[str, dict]:
        raiz = normalizar_perfil(self._ler_json(self.perfil_arquivo_raiz, DEFAULTS_PERFIL))
        salvos = self._ler_json(self.perfis_file, {})
        resultado: dict[str, dict] = {}
        for nome, dados in salvos.items():
            try:
                resultado[str(nome)] = normalizar_perfil(dados)
            except ValueError:
                continue
        if PERFIL_PADRAO_NOME not in resultado:
            resultado[PERFIL_PADRAO_NOME] = raiz
        elif not salvos:
            resultado[PERFIL_PADRAO_NOME] = raiz
        return resultado

    def salvar_config(self) -> None:
        copia = copy.deepcopy(self.config)
        if not copia.get("lembrar_chave"):
            copia["gemini_api_key"] = ""
        _salvar_json_atomico(self.config_file, copia)

    def salvar_perfis(self) -> None:
        _salvar_json_atomico(self.perfis_file, self.perfis)
        if PERFIL_PADRAO_NOME in self.perfis:
            _salvar_json_atomico(self.perfil_arquivo_raiz, self.perfis[PERFIL_PADRAO_NOME])

    def nomes_perfis(self) -> list[str]:
        return list(self.perfis.keys())

    def perfil_ativo_nome(self) -> str:
        return self.config["perfil_ativo"]

    def perfil_ativo(self) -> dict:
        return copy.deepcopy(self.perfis[self.config["perfil_ativo"]])

    def definir_perfil_ativo(self, nome: str) -> None:
        if nome not in self.perfis:
            raise ValueError(f"Perfil '{nome}' não encontrado.")
        self.config["perfil_ativo"] = nome
        self.salvar_config()

    def salvar_e_aprovar_perfil(self, nome: str, dados: dict) -> dict:
        nome = nome.strip()
        if not nome:
            raise ValueError("Informe um nome para o perfil.")
        normalizado = normalizar_perfil(dados)
        self.perfis[nome] = normalizado
        self.config["perfil_ativo"] = nome
        aprovacoes = dict(self.config.get("aprovacoes") or {})
        aprovacoes[nome] = stamp_perfil(normalizado)
        self.config["aprovacoes"] = aprovacoes
        self.salvar_perfis()
        self.salvar_config()
        return copy.deepcopy(normalizado)

    def excluir_perfil(self, nome: str) -> None:
        if nome == PERFIL_PADRAO_NOME:
            raise ValueError("O perfil padrão não pode ser excluído.")
        if nome not in self.perfis:
            return
        del self.perfis[nome]
        aprovacoes = dict(self.config.get("aprovacoes") or {})
        aprovacoes.pop(nome, None)
        self.config["aprovacoes"] = aprovacoes
        if self.config.get("perfil_ativo") == nome:
            self.config["perfil_ativo"] = PERFIL_PADRAO_NOME
        self.salvar_perfis()
        self.salvar_config()

    def restaurar_padrao(self) -> dict:
        padrao = copy.deepcopy(DEFAULTS_PERFIL)
        self.perfis[PERFIL_PADRAO_NOME] = padrao
        self.config["perfil_ativo"] = PERFIL_PADRAO_NOME
        aprovacoes = dict(self.config.get("aprovacoes") or {})
        aprovacoes.pop(PERFIL_PADRAO_NOME, None)
        self.config["aprovacoes"] = aprovacoes
        self.salvar_perfis()
        self.salvar_config()
        return copy.deepcopy(padrao)

    def perfil_aprovado(self, nome: str | None = None) -> bool:
        alvo = nome or self.perfil_ativo_nome()
        perfil = self.perfis.get(alvo)
        if not perfil:
            return False
        aprovacoes = self.config.get("aprovacoes") or {}
        return aprovacoes.get(alvo) == stamp_perfil(perfil)


def sessao_cdp_ativa(host: str = "127.0.0.1", port: int = 9222, timeout: float = 0.4) -> bool:
    """Verifica rapidamente se há uma sessão Chromium com depuração remota ativa."""
    try:
        with socket.create_connection((host, port), timeout=timeout):
            return True
    except OSError:
        return False


def encontrar_navegador() -> Path | None:
    """Localiza Edge ou Chrome instalado no Windows."""
    candidatos = [
        Path(os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "Microsoft" / "Edge" / "Application" / "msedge.exe",
        Path(os.getenv("ProgramFiles", r"C:\Program Files")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.getenv("ProgramFiles(x86)", r"C:\Program Files (x86)")) / "Google" / "Chrome" / "Application" / "chrome.exe",
        Path(os.getenv("LOCALAPPDATA", "")) / "Google" / "Chrome" / "Application" / "chrome.exe",
    ]
    for item in candidatos:
        if item.is_file():
            return item
    return None


def abrir_navegador_sessao(estado_dir: Path) -> Path:
    """Abre Edge ou Chrome preparado para CDP na página inicial do Emissor Nacional."""
    exe = encontrar_navegador()
    if not exe:
        raise ValueError("Microsoft Edge ou Google Chrome não encontrado neste computador.")
    user_data = Path(estado_dir) / "Navegador"
    user_data.mkdir(parents=True, exist_ok=True)
    subprocess.Popen(
        [
            str(exe),
            "--remote-debugging-address=127.0.0.1",
            "--remote-debugging-port=9222",
            "--disable-background-timer-throttling",
            "--disable-backgrounding-occluded-windows",
            "--disable-renderer-backgrounding",
            f"--user-data-dir={user_data}",
            "https://www.nfse.gov.br/EmissorNacional",
        ],
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    return exe


def gerar_modelo_xlsx(destino: Path, emitente_cnpj: str = CNPJ_PADRAO) -> Path:
    """Gera uma planilha XLSX limpa e pré-formatada como Texto para CNPJ/CPF."""
    destino = Path(destino)
    destino.parent.mkdir(parents=True, exist_ok=True)
    cnpj_limpo = documento(emitente_cnpj or CNPJ_PADRAO)
    wb = Workbook()
    ws = wb.active
    ws.title = "Notas"
    ws.freeze_panes = "A2"

    colunas = ["ID_Nota", "Emitente_CNPJ", "CPF_CNPJ", "Razao_Social", "Email", "Descricao", "Valor", "Competencia"]
    larguras = [16, 18, 18, 34, 28, 42, 14, 15]
    ws.append(colunas)

    header_fill = PatternFill("solid", fgColor="146664")
    header_font = Font(name="Segoe UI", size=10, bold=True, color="FFFFFF")
    for idx, largura in enumerate(larguras, start=1):
        cell = ws.cell(1, idx)
        cell.fill = header_fill
        cell.font = header_font
        cell.alignment = Alignment(horizontal="center", vertical="center")
        letra = cell.column_letter
        ws.column_dimensions[letra].width = largura

    # Pré-formata colunas de identificação/documentos como Texto (@) para preservar zeros à esquerda.
    for row_idx in range(2, 202):
        for col_idx in (1, 2, 3, 8):
            ws.cell(row_idx, col_idx).number_format = "@"

    instrucoes = wb.create_sheet("Instrucoes")
    instrucoes.column_dimensions["A"].width = 30
    instrucoes.column_dimensions["B"].width = 80
    linhas_info = [
        ("Campo", "Como preencher"),
        ("ID_Nota", "Identificador único da cobrança/atendimento (ex.: ATD-2026-001). Não repita."),
        ("Emitente_CNPJ", f"Opcional quando usar o padrão do perfil ({formatar_cnpj(cnpj_limpo)}). Se preencher, use somente números ou CNPJ formatado."),
        ("CPF_CNPJ", "CPF (11 dígitos) ou CNPJ (14 dígitos) do cliente. A coluna já está formatada como Texto."),
        ("Razao_Social", "Nome completo ou razão social idêntica ao cadastro do Emissor Nacional."),
        ("Email", "Opcional."),
        ("Descricao", "Descrição do serviço que sairá na NFS-e."),
        ("Valor", "Valor da nota, ex.: 190,00."),
        ("Competencia", "Data no formato DD/MM/AAAA."),
    ]
    for r in linhas_info:
        instrucoes.append(list(r))
    instrucoes["A1"].font = Font(bold=True)
    instrucoes["B1"].font = Font(bold=True)

    wb.save(destino)
    return destino


def criar_atalho_desktop(app_dir: Path) -> Path:
    """Cria um atalho sem terminal na Área de Trabalho do Windows."""
    app_dir = Path(app_dir).resolve()
    vbs = app_dir / "Assistente NFS-e.vbs"
    pythonw = app_dir / ".venv" / "Scripts" / "pythonw.exe"
    target = pythonw if pythonw.is_file() else (app_dir / "iniciar.bat")
    args = f'"{app_dir / "assistente.py"}"' if pythonw.is_file() else ""
    icon = r"%SystemRoot%\System32\imageres.dll,15"

    ps = (
        "$sh = New-Object -ComObject WScript.Shell; "
        "$desk = [Environment]::GetFolderPath('Desktop'); "
        "$lnk = Join-Path $desk 'Assistente de NFS-e.lnk'; "
        "$sc = $sh.CreateShortcut($lnk); "
        f"$sc.TargetPath = '{str(target)}'; "
        f"$sc.Arguments = '{args}'; "
        f"$sc.WorkingDirectory = '{str(app_dir)}'; "
        f"$sc.IconLocation = '{icon}'; "
        "$sc.WindowStyle = 7; "
        "$sc.Save(); "
        "Write-Output $lnk"
    )
    if vbs.is_file() and not pythonw.is_file():
        ps = ps.replace(f"$sc.TargetPath = '{str(target)}';", f"$sc.TargetPath = '{str(vbs)}';")

    res = subprocess.run(
        ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-Command", ps],
        capture_output=True,
        text=True,
        timeout=20,
        creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0),
    )
    if res.returncode != 0:
        raise RuntimeError(res.stderr.strip() or "Não foi possível criar o atalho na Área de Trabalho.")
    return Path(res.stdout.strip())
