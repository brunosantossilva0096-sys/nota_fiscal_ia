"""Confere os dados do XML oficial e publica os dois downloads sem sobrescrever."""
import os
import re
import subprocess
import xml.etree.ElementTree as ET
from datetime import datetime
from decimal import Decimal
from pathlib import Path

from .planilha import documento

NS = {"n": "http://www.sped.fazenda.gov.br/nfse"}


def conferir(xml, pdf, nota, acesso=None):
    if not pdf.read_bytes().startswith(b"%PDF-"):
        raise ValueError("O download DANFSe não contém um PDF.")
    if xml.stat().st_size > 16_000_000:
        raise ValueError("XML excede o tamanho esperado.")
    cmd = ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass", "-File",
           str(Path(__file__).with_name("conferir_assinatura.ps1")), "-Arquivo", str(xml)]
    ver = subprocess.run(cmd, capture_output=True, timeout=30, creationflags=getattr(subprocess, "CREATE_NO_WINDOW", 0))
    if ver.returncode:
        raise ValueError("Assinatura do XML não pôde ser verificada. Confira o XML e a disponibilidade do Windows PowerShell.")
    inf = ET.parse(xml).find("n:infNFSe", NS)
    if inf is None:
        raise ValueError("XML fora do layout da NFS-e nacional.")
    if acesso and inf.attrib.get("Id") != "NFS" + acesso:
        raise ValueError("A chave do XML diverge da chave do recibo.")
    def campo(path):
        el = inf.find("/".join("n:" + p for p in path.split("/")), NS)
        return el.text.strip() if el is not None and el.text else ""
    prefix = "DPS/infDPS/"
    tomador = campo(prefix + "toma/CPF") or campo(prefix + "toma/CNPJ")
    if (documento(tomador) != nota.doc or documento(campo("emit/CNPJ")) != nota.emitente or
        Decimal(campo(prefix + "valores/vServPrest/vServ")) != Decimal(nota.valor) or
        campo(prefix + "dCompet") != datetime.strptime(nota.data, "%d/%m/%Y").date().isoformat() or
        campo(prefix + "serv/cServ/xDescServ").split() != nota.descricao.split()):
        raise ValueError("Dados do XML divergem do emitente, cliente, competência, serviço ou valor da linha.")
    numero = campo("nNFSe")
    if not re.fullmatch(r"[0-9]{1,20}", numero):
        raise ValueError("Número da NFS-e ausente ou inválido.")
    dia = datetime.fromisoformat(campo("dhProc")).date().isoformat()
    return numero, dia


def arquivar(xml, pdf, nota, destino, acesso=None):
    numero, dia = conferir(xml, pdf, nota, acesso)
    mes = destino / dia[:7]
    mes.mkdir(parents=True, exist_ok=True)
    nome = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", nota.nome)[:90].strip(" .")
    base = f"{dia} - {nome} - NF {numero}"
    saidas = []
    for entrada in (xml, pdf):
        saida = mes / (base + entrada.suffix)
        # Staging e destino estão no mesmo volume. Link atômico, sem overwrite.
        try:
            os.link(entrada, saida)
        except FileExistsError:
            if saida.read_bytes() != entrada.read_bytes():
                raise ValueError("Já existe um arquivo diferente com esse nome. Confira a pasta do mês.")
        saidas.append(saida)
    return numero, dia, *saidas
