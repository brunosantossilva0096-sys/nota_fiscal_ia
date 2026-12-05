"""Contrato de dados: o vídeo produz dados revisáveis, nunca código executável."""
from __future__ import annotations

from typing import Literal
from urllib.parse import urlsplit

from pydantic import BaseModel, ConfigDict, Field, model_validator

CustomerField = Literal[
    "cnpj_cliente", "nome_cliente", "email_cliente", "descricao_servico", "valor_nota"
]


class StrictModel(BaseModel):
    model_config = ConfigDict(extra="forbid")


class Target(StrictModel):
    kind: Literal["label", "role", "text", "placeholder", "css"] = "label"
    value: str = ""
    role: str = ""
    iframe_css: str = ""
    # Coordenadas são evidência para revisão, não cliques cegos na tela.
    visual_position: str = ""


class Step(StrictModel):
    id: int = Field(ge=1)
    action: Literal["click", "fill", "select", "wait", "check", "assert_value", "manual"]
    description: str
    timestamp: str = ""
    target: Target | None = None
    field: CustomerField | None = None
    literal: str | None = None
    value_format: Literal["raw", "brl", "decimal", "cnpj_mask"] = "raw"
    # Marcar TODOS os cliques que submetem/confirmam uma emissão.
    irreversible: bool = False
    wait_ms: int = Field(default=500, ge=0, le=10000)
    confidence: float = Field(default=0.5, ge=0, le=1)

    @model_validator(mode="after")
    def coherent(self):
        if self.field and self.literal is not None:
            raise ValueError("Um passo não pode ter field e literal simultaneamente.")
        if self.irreversible and self.action != "click":
            raise ValueError("Somente click pode ser uma submissão irreversível.")
        if self.field and self.action not in {"fill", "select", "assert_value"}:
            raise ValueError("field requer fill, select ou assert_value.")
        return self


class FieldMap(StrictModel):
    cnpj_cliente: list[int] = Field(default_factory=list)
    nome_cliente: list[int] = Field(default_factory=list)
    email_cliente: list[int] = Field(default_factory=list)
    descricao_servico: list[int] = Field(default_factory=list)
    valor_nota: list[int] = Field(default_factory=list)
    botao_emitir: list[int] = Field(default_factory=list)


class Flow(StrictModel):
    title: str = "Emissão de nota fiscal"
    initial_url: str = ""
    # Página que inicia UMA nota nova; acessada novamente a cada cliente.
    repeat_url: str = ""
    viewport_width: int = Field(default=1440, ge=800, le=3840)
    viewport_height: int = Field(default=900, ge=600, le=2160)
    steps: list[Step] = Field(default_factory=list, max_length=150)
    mapeamento_campos: FieldMap = Field(default_factory=FieldMap)
    success_target: Target | None = None
    uncertainties: list[str] = Field(default_factory=list)
    notes: list[str] = Field(default_factory=list)

    def execution_issues(self) -> list[str]:
        """Um fluxo incompleto pode ser exibido/editado, mas não executado."""
        problems = list(self.uncertainties)
        for name in ("initial_url", "repeat_url"):
            try:
                origin(getattr(self, name))
            except ValueError:
                problems.append(f"{name}: informe uma URL HTTP(S) completa, sem credenciais.")
        ids = [s.id for s in self.steps]
        if not ids or len(ids) != len(set(ids)):
            problems.append("O fluxo precisa de passos com IDs únicos.")
        first_commit = next((i for i, s in enumerate(self.steps) if s.irreversible), None)
        if first_commit is None:
            problems.append("Identifique o botão de emissão com irreversible=true.")
        for name, mapped in self.mapeamento_campos.model_dump().items():
            actual = [s.id for s in self.steps if
                      (s.irreversible if name == "botao_emitir" else s.field == name)]
            if mapped != actual:
                problems.append(f"Mapeamento de {name} difere dos IDs dos passos.")
            if name != "email_cliente" and not actual:
                problems.append(f"Falta mapear {name}.")
        for index, step in enumerate(self.steps):
            if step.action not in {"wait", "manual"} and not valid_target(step.target):
                problems.append(f"Passo {step.id}: falta um localizador válido.")
            if step.target is not None and not valid_target(step.target):
                problems.append(f"Passo {step.id}: localizador incompleto.")
            if step.action in {"fill", "select", "assert_value"}:
                if step.field is None and step.literal is None:
                    problems.append(f"Passo {step.id}: informe field ou literal.")
            if first_commit is not None and index >= first_commit:
                if step.field or step.action in {"fill", "select", "check"}:
                    problems.append(f"Passo {step.id}: preencha/verifique dados antes de emitir.")
                if step.action == "click" and not step.irreversible:
                    problems.append(f"Passo {step.id}: clique após emissão deve ser uma confirmação marcada.")
            if step.confidence < 0.7:
                problems.append(f"Passo {step.id}: confiança baixa; revise e ajuste confidence.")
        if not valid_target(self.success_target):
            problems.append("Defina success_target com evidência visível de emissão concluída.")
        return list(dict.fromkeys(problems))


def valid_target(target: Target | None) -> bool:
    return bool(target and target.value.strip() and
                (target.kind != "role" or target.role.strip()))


def origin(url: str) -> str:
    try:
        p = urlsplit(url)
        if p.scheme not in {"http", "https"} or not p.hostname or p.username or p.password:
            raise ValueError("URL inválida")
        port = p.port
        return f"{p.scheme}://{p.hostname.lower()}:{port or (443 if p.scheme == 'https' else 80)}"
    except (TypeError, ValueError) as exc:
        raise ValueError("URL HTTP(S) inválida") from exc
