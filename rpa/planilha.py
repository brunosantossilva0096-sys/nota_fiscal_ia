"""Lote local. Valida todas as linhas antes do primeiro acesso ao navegador."""
import csv
import hashlib
import io
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import date, datetime
from pathlib import Path

from openpyxl import load_workbook

from .customers import parse_amount

REGISTRO = ("Status_NF", "Numero_NF", "Data_Emissao", "XML_NF", "PDF_NF")


def documento(s):
    v = re.sub(r"[./\s-]", "", str(s)).upper()
    if not re.fullmatch(r"(?:[0-9]{11}|[A-Z0-9]{12}[0-9]{2})", v):
        raise ValueError("CPF/CNPJ inválido. Use uma célula de texto, preservando zeros.")
    return v


def competencia(v):
    if isinstance(v, (datetime, date)):
        return v.strftime("%d/%m/%Y")
    for fmt in ("%d/%m/%Y", "%Y-%m-%d"):
        try:
            return datetime.strptime(str(v), fmt).strftime("%d/%m/%Y")
        except ValueError:
            continue
    raise ValueError("Competencia deve ser uma data no formato DD/MM/AAAA.")


@dataclass(frozen=True)
class Nota:
    linha: int
    id: str
    emitente: str
    doc: str
    nome: str
    descricao: str
    valor: str
    data: str
    email: str
    status: str

    @property
    def chave(self):
        # A mesma operação não ganha outra identidade se o operador corrigir o valor.
        return hashlib.sha256(f"{self.emitente}|{self.id}".encode()).hexdigest()


class Planilha:
    def __init__(self, path, emitente_padrao: str = ""):
        self.path = Path(path).resolve()
        padrao_limpo = ""
        if str(emitente_padrao).strip():
            padrao_limpo = documento(emitente_padrao)
            if len(padrao_limpo) != 14:
                raise ValueError("CNPJ padrão do emitente precisa ter 14 caracteres.")
        raw = self.path.read_bytes()
        self.digest = hashlib.sha256(raw).digest()
        self.book = None
        if self.path.suffix.lower() == ".xlsx":
            self.book = load_workbook(io.BytesIO(raw))
            self.ws = self.book.worksheets[0]
            rows = list(self.ws.values)
        elif self.path.suffix.lower() == ".csv":
            try:
                content = raw.decode("utf-8-sig")
                self.encoding = "utf-8-sig" if raw.startswith(b"\xef\xbb\xbf") else "utf-8"
            except UnicodeDecodeError:
                self.encoding = "cp1252"
                content = raw.decode(self.encoding)
            self.dialect = csv.Sniffer().sniff(content.splitlines()[0], delimiters=";,\t")
            rows = list(csv.reader(io.StringIO(content, newline=""), self.dialect))
        else:
            raise ValueError("Selecione um arquivo CSV ou XLSX.")
        if not rows or len(rows) < 2:
            raise ValueError("A planilha está vazia.")
        self.cols = [str(v or "").strip() for v in rows[0]]
        if len(set(self.cols)) != len(self.cols):
            raise ValueError("Há títulos de colunas repetidos.")
        required = {"Razao_Social", "Descricao", "Valor", "Competencia", "ID_Nota"}
        if not padrao_limpo:
            required.add("Emitente_CNPJ")
        if required - set(self.cols):
            raise ValueError("Colunas ausentes: " + ", ".join(sorted(required - set(self.cols))))
        documentos = set(self.cols) & {"CPF_CNPJ", "CNPJ", "CPF"}
        if len(documentos) != 1:
            raise ValueError("Use uma coluna de documento: CPF_CNPJ, CPF ou CNPJ.")
        self.rows = [list(row) for row in rows]
        self.notas = []
        keys = set()
        for linha, row in enumerate(rows[1:], 2):
            if all(v in ("", None) for v in row):
                continue
            try:
                d = {k: v if v is not None else "" for k, v in zip(self.cols, row)}
                if any(not str(d.get(k, "")).strip() for k in required):
                    raise ValueError("Falta um valor obrigatório.")
                if any(isinstance(v, str) and v.startswith("=") for k, v in d.items() if k in required | documentos | {"Emitente_CNPJ"}):
                    raise ValueError("Use valores calculados, sem fórmulas nos dados de emissão.")
                emitente_celula = str(d.get("Emitente_CNPJ", "")).strip()
                if emitente_celula:
                    prestador = documento(emitente_celula)
                elif padrao_limpo:
                    prestador = padrao_limpo
                else:
                    raise ValueError("Falta um valor obrigatório.")
                if len(prestador) != 14:
                    raise ValueError("Emitente_CNPJ precisa ter 14 caracteres.")
                nota = Nota(linha, str(d["ID_Nota"]).strip(), prestador,
                            documento(d[next(iter(documentos))]), str(d["Razao_Social"]).strip(),
                            str(d["Descricao"]).strip(), str(parse_amount(d["Valor"])),
                            competencia(d["Competencia"]), str(d.get("Email", "")).strip(),
                            str(d.get("Status_NF", "")).strip())
                if nota.chave in keys:
                    raise ValueError("ID_Nota repetido para o mesmo emitente.")
                if nota.status not in {"", "Emitida"}:
                    raise ValueError("Status_NF exige conferência antes de continuar.")
                keys.add(nota.chave)
                self.notas.append(nota)
            except (KeyError, ValueError) as exc:
                raise ValueError(f"Linha {linha}: {exc}") from exc
        if not self.notas:
            raise ValueError("Nenhuma nota na planilha.")

    def inalterada(self):
        if hashlib.sha256(self.path.read_bytes()).digest() != self.digest:
            raise ValueError("A planilha mudou durante o lote. Reabra a versão atual.")

    def registrar(self, nota, numero, dia, xml, pdf):
        """Salva na mesma linha do original. Substituição atômica, após guardar cópia."""
        self.inalterada()
        if not hasattr(self, "backup"):
            fd, backup = tempfile.mkstemp(prefix=self.path.stem + ".antes-", suffix=self.path.suffix, dir=self.path.parent)
            with os.fdopen(fd, "wb") as stream:
                stream.write(self.path.read_bytes())
            self.backup = backup
        for key, value in zip(REGISTRO, ("Emitida", numero, dia, str(xml), str(pdf))):
            if key not in self.cols:
                self.cols.append(key)
            col = self.cols.index(key)
            if self.book:
                self.ws.cell(1, col + 1, key)
                self.ws.cell(nota.linha, col + 1).value = value
            else:
                row = self.rows[nota.linha - 1]
                row.extend([""] * max(0, col + 1 - len(row)))
                row[col] = value
        fd, temp = tempfile.mkstemp(dir=self.path.parent, suffix=self.path.suffix)
        os.close(fd)
        try:
            if self.book:
                self.book.save(temp)
            else:
                self.rows[0] = self.cols
                with open(temp, "w", newline="", encoding=self.encoding) as stream:
                    csv.writer(stream, self.dialect).writerows(self.rows)
            self.inalterada()
            os.replace(temp, self.path)
            self.digest = hashlib.sha256(self.path.read_bytes()).digest()
        finally:
            Path(temp).unlink(missing_ok=True)
