"""Leitura de planilhas sem perder zeros iniciais e valores monetários exatos."""
from __future__ import annotations

import hashlib
import io
import json
import re
from dataclasses import asdict, dataclass
from decimal import Decimal, InvalidOperation

import pandas as pd

COLUMNS = ["CNPJ", "Razao_Social", "Email", "Descricao", "Valor"]


def parse_amount(raw: str) -> Decimal:
    value = str(raw).strip().replace("R$", "").replace("\u00a0", "").replace(" ", "")
    if "," in value:
        if not re.fullmatch(r"(?:\d+|\d{1,3}(?:\.\d{3})+),\d{1,2}", value):
            raise ValueError("Valor inválido; use 1234,56 ou 1234.56.")
        value = value.replace(".", "").replace(",", ".")
    if not re.fullmatch(r"\d+(?:\.\d{1,2})?", value):
        raise ValueError("Valor inválido ou ambíguo; use 1234,56 ou 1234.56.")
    try:
        amount = Decimal(value)
    except InvalidOperation as exc:
        raise ValueError("Valor inválido.") from exc
    if amount <= 0 or amount > Decimal("999999999999.99"):
        raise ValueError("Valor deve ser positivo e menor que 1 trilhão.")
    return amount.quantize(Decimal("0.01"))


@dataclass(frozen=True)
class Customer:
    cnpj_cliente: str
    nome_cliente: str
    email_cliente: str
    descricao_servico: str
    valor_nota: str  # Decimal canônico serializado com ponto e 2 casas.

    @classmethod
    def from_row(cls, row: dict) -> "Customer":
        raw = str(row["CNPJ"]).strip().upper()
        # Apenas formato; não consulta cadastro nem valida situação fiscal.
        if not re.fullmatch(r"[A-Z0-9./\- ]+", raw):
            raise ValueError("CNPJ inválido; mantenha a coluna como Texto no Excel.")
        cnpj = re.sub(r"[./\- ]", "", raw)
        if not re.fullmatch(r"[A-Z0-9]{12}\d{2}", cnpj):
            raise ValueError("CNPJ deve ter 14 caracteres; não use notação científica.")
        name, description = str(row["Razao_Social"]).strip(), str(row["Descricao"]).strip()
        email = str(row["Email"]).strip()
        if not name or not description:
            raise ValueError("Razao_Social e Descricao são obrigatórias.")
        if email and not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", email):
            raise ValueError("Email inválido.")
        return cls(cnpj, name, email, description, str(parse_amount(row["Valor"])))

    def value(self, field: str, format_name: str = "raw") -> str:
        value = getattr(self, field)
        if field == "valor_nota":
            return value.replace(".", ",") if format_name == "brl" else value
        if field == "cnpj_cliente" and format_name == "cnpj_mask":
            return f"{value[:2]}.{value[2:5]}.{value[5:8]}/{value[8:12]}-{value[12:]}"
        return value

    def invoice_key(self, reference: str, portal: str) -> str:
        # Não depende do fluxo: mudar um seletor não deve liberar uma duplicata.
        payload = [portal, reference.strip(), asdict(self)]
        return hashlib.sha256(json.dumps(payload, sort_keys=True, ensure_ascii=False).encode()).hexdigest()


def read_customers(data: bytes, filename: str) -> list[Customer]:
    if len(data) > 20 * 1024 * 1024:
        raise ValueError("Planilha excede 20 MB.")
    if filename.lower().endswith(".xlsx"):
        frame = pd.read_excel(io.BytesIO(data), dtype=str, keep_default_na=False, engine="openpyxl")
    elif filename.lower().endswith(".csv"):
        try:
            content = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            content = data.decode("cp1252")
        frame = pd.read_csv(io.StringIO(content), sep=None, engine="python", dtype=str, keep_default_na=False)
    else:
        raise ValueError("Envie CSV ou XLSX.")
    frame.columns = [str(c).strip() for c in frame.columns]
    missing = set(COLUMNS) - set(frame.columns)
    if missing:
        raise ValueError("Colunas ausentes: " + ", ".join(sorted(missing)))
    if frame.empty or len(frame) > 1000:
        raise ValueError("A planilha deve conter de 1 a 1000 clientes.")
    customers, errors = [], []
    for index, row in enumerate(frame.to_dict("records"), start=2):
        try:
            customers.append(Customer.from_row(row))
        except ValueError as exc:
            errors.append(f"Linha {index}: {exc}")
    if errors:
        raise ValueError("\n".join(errors[:20]))
    return customers
