"""Interface local. Execute: python -m streamlit run app.py

Instalação:
python -m pip install google-genai playwright streamlit pandas openpyxl pydantic
python -m playwright install chromium
"""
from __future__ import annotations

import hashlib
import json
import os
import queue
import tempfile
from dataclasses import asdict
from decimal import Decimal
from pathlib import Path

import streamlit as st

from rpa.aprendizado_perfil import listar_modelos_gemini
from rpa.customers import Customer, read_customers
from rpa.jobs import Job
from rpa.learning import learn
from rpa.perfis import MODELOS_PADRAO_GEMINI
from rpa.runner import run_batch
from rpa.schema import Flow

BASE = Path(__file__).resolve().parent
OUTPUT = BASE / "notas_emitidas"
DEFAULT_VIDEO = r"C:\Users\bruno\Desktop\Gravando 2026-11-26 161702.mp4"

st.set_page_config(page_title="Notas por vídeo · RPA + Gemini", page_icon="🧾", layout="wide")
st.title("🧾 Emissão de notas por vídeo")
st.caption("Aprenda o roteiro com Gemini, revise os passos e acompanhe a execução no navegador.")

for name, default in {"job": None, "logs": [], "results": [], "pause_message": "", "editor": "",
                      "learned_revision": 0, "job_error": "", "run_dir": ""}.items():
    if name not in st.session_state:
        st.session_state[name] = default


def active():
    job = st.session_state.job
    return job is not None and not job.done.is_set()


def new_job(kind: str):
    st.session_state.logs = []
    st.session_state.results = []
    st.session_state.pause_message = ""
    st.session_state.job_error = ""
    st.session_state.run_dir = ""
    st.session_state.job_kind = kind
    st.session_state.job = Job()
    return st.session_state.job


@st.fragment(run_every="1s")
def monitor():
    job = st.session_state.job
    if job is None:
        return
    learned = None
    ended = False
    while True:
        try:
            event = job.events.get_nowait()
        except queue.Empty:
            break
        kind = event["kind"]
        if kind == "log":
            st.session_state.logs.append(f"{event['time']}  {event['message']}")
        elif kind == "pause":
            st.session_state.pause_message = event["message"]
        elif kind == "resumed":
            st.session_state.pause_message = ""
        elif kind == "error":
            st.session_state.job_error = event["message"]
        elif kind == "learned":
            learned = event["flow"]
        elif kind == "result":
            st.session_state.results.append({k: v for k, v in event.items() if k not in {"kind", "time"}})
        elif kind == "run_dir":
            st.session_state.run_dir = event["path"]
        elif kind == "done":
            st.session_state.pause_message = ""
            ended = True
    if learned is not None:
        st.session_state.editor = json.dumps(learned, ensure_ascii=False, indent=2)
        st.session_state.learned_revision += 1
        st.rerun()
    if ended:
        st.rerun()
    st.subheader("Acompanhamento em tempo real")
    if st.session_state.pause_message and active():
        st.info(st.session_state.pause_message)
        if st.button("Continuar após intervenção manual", key="resume"):
            job.resume.set()
            st.session_state.pause_message = ""
            st.rerun(scope="fragment")
    if active():
        if st.button("Interromper execução", key="cancel"):
            job.cancel.set()
            st.warning("Interrupção solicitada. Uma requisição ou clique já enviado pode terminar antes da parada.")
    elif job.done.is_set():
        st.caption("Tarefa encerrada.")
    if st.session_state.job_error:
        st.error(st.session_state.job_error)
    st.code("\n".join(st.session_state.logs[-150:]) or "Aguardando eventos...", language=None)
    if st.session_state.results:
        st.dataframe(st.session_state.results, width="stretch", hide_index=True)
        st.download_button("Baixar relatório JSON", json.dumps(st.session_state.results, ensure_ascii=False, indent=2),
                           "relatorio.json", "application/json")
        screenshots = [r["print"] for r in st.session_state.results if r.get("print")]
        if screenshots:
            selected = st.selectbox("Visualizar print", screenshots)
            if Path(selected).is_file():
                st.image(selected)
    if st.session_state.run_dir:
        st.caption("Arquivos salvos em: " + st.session_state.run_dir)


with st.sidebar:
    st.header("Configuração")
    api_key = st.text_input("GEMINI_API_KEY", type="password", value=os.getenv("GEMINI_API_KEY", ""), disabled=active())
    opcoes_modelo = list(dict.fromkeys([*st.session_state.get("api_models", []), *MODELOS_PADRAO_GEMINI]))
    model_sel = st.selectbox("Modelo Gemini", opcoes_modelo, disabled=active())
    modelo_custom = st.text_input("Outro modelo (opcional — digite o ID exato)", value="", disabled=active())
    model = modelo_custom.strip() or model_sel
    if st.button("Buscar modelos da conta", disabled=active() or not api_key.strip()):
        try:
            st.session_state["api_models"] = listar_modelos_gemini(api_key)
            st.rerun()
        except Exception as exc:
            st.error(str(exc))
    fps = st.select_slider("Amostragem do vídeo (quadros/s)", options=[0.5, 1.0, 2.0, 4.0], value=2.0, disabled=active())
    st.caption("A API amostra quadros; aumentar a taxa ajuda em cliques rápidos, mas aumenta o uso de tokens. A disponibilidade do modelo depende da conta Google.")
    st.caption("A chave permanece na sessão, não é salva em arquivo. O vídeo será enviado ao Google ao iniciar a análise.")

st.header("1. Upload e aprendizado pelo vídeo")
source = st.radio("Origem do vídeo", ["Upload", "Arquivo neste computador"], horizontal=True, disabled=active())
video_upload = None
local_path = ""
if source == "Upload":
    video_upload = st.file_uploader("Vídeo demonstrativo (até 500 MB)", type=["mp4", "mov", "avi"], disabled=active())
else:
    local_path = st.text_input("Caminho completo do vídeo", DEFAULT_VIDEO if Path(DEFAULT_VIDEO).exists() else "", disabled=active())

if st.button("Analisar vídeo e aprender fluxo", disabled=active(), type="primary"):
    if not api_key.strip():
        st.error("Informe a GEMINI_API_KEY na barra lateral.")
    elif source == "Upload" and video_upload is None:
        st.error("Selecione um vídeo.")
    elif source != "Upload" and not Path(local_path).is_file():
        st.error("Arquivo local não encontrado.")
    else:
        if video_upload is not None:
            # Arquivo temporário fechado antes do SDK abrir, inclusive no Windows.
            with tempfile.NamedTemporaryFile(delete=False, suffix=Path(video_upload.name).suffix) as handle:
                handle.write(video_upload.getbuffer())
                path = Path(handle.name)
            delete_local = True
        else:
            path, delete_local = Path(local_path), False
        new_job("learning").start(learn, path, api_key, model, fps, remove_local=delete_local)
        st.rerun()

with st.expander("Importar fluxo JSON já revisado"):
    imported = st.file_uploader("Fluxo JSON", type=["json"], disabled=active())
    if st.button("Carregar JSON", disabled=active() or imported is None):
        try:
            imported_flow = Flow.model_validate_json(imported.getvalue())
            st.session_state.editor = imported_flow.model_dump_json(indent=2)
            st.session_state.learned_revision += 1
            st.rerun()
        except ValueError:
            st.error("JSON inválido ou incompatível com o schema; consulte examples/fluxo_demo.json.")

flow = None
confirmed = False
if st.session_state.editor:
    st.subheader("Passo a Passo Aprendido")
    revision = st.session_state.learned_revision
    edited = st.text_area("JSON do fluxo — revise e ajuste antes de confirmar", st.session_state.editor,
                          height=350, key=f"flow_editor_{revision}", disabled=active())
    st.session_state.editor = edited
    try:
        flow = Flow.model_validate_json(edited)
        st.write("URL inicial:", flow.initial_url)
        st.write("Início de cada nota:", flow.repeat_url)
        st.dataframe([{"Passo": s.id, "Tempo": s.timestamp, "Ação": s.action,
                       "Descrição": s.description, "Campo": s.field or "",
                       "Elemento": f"{s.target.kind}: {s.target.value}" if s.target else "",
                       "Emite/confirma": s.irreversible, "Confiança": s.confidence} for s in flow.steps],
                     width="stretch", hide_index=True)
        st.json(flow.mapeamento_campos.model_dump(), expanded=False)
        for note in flow.notes:
            st.info(note)
        issues = flow.execution_issues()
        if issues:
            st.warning("Ajustes necessários antes de executar:\n\n" + "\n".join("- " + x for x in issues))
        if not flow.mapeamento_campos.email_cliente:
            st.caption("Este roteiro não utiliza o Email da planilha.")
        digest = hashlib.sha256(edited.encode()).hexdigest()[:16]
        confirmed = st.checkbox("Confirmo as URLs, os passos, os campos, as constantes fiscais e a evidência de sucesso.",
                                key=f"confirmed_{digest}", disabled=active() or bool(issues))
        st.download_button("Baixar fluxo JSON", edited, "fluxo_revisado.json", "application/json")
    except ValueError as exc:
        st.error("O JSON não é válido. Corrija a estrutura para continuar.")
        with st.expander("Detalhes de validação do JSON"):
            st.text(str(exc))

st.header("2. Clientes e execução automática")
entry_mode = st.radio("Entrada de clientes", ["Um cliente", "Planilha CSV/XLSX"], horizontal=True, disabled=active())
customers = []
if entry_mode == "Um cliente":
    a, b = st.columns(2)
    with a:
        cnpj = st.text_input("CNPJ", disabled=active())
        name = st.text_input("Razão social", disabled=active())
        email = st.text_input("Email (opcional)", disabled=active())
    with b:
        description = st.text_area("Descrição do serviço", disabled=active())
        amount = st.text_input("Valor da nota", placeholder="1234,56", disabled=active())
    if any([cnpj, name, description, amount]):
        try:
            customers = [Customer.from_row(dict(CNPJ=cnpj, Razao_Social=name, Email=email, Descricao=description, Valor=amount))]
        except ValueError as exc:
            st.warning(str(exc))
else:
    sheet = st.file_uploader("Planilha com CNPJ, Razao_Social, Email, Descricao, Valor", type=["csv", "xlsx"], disabled=active())
    st.download_button("Baixar modelo CSV", (BASE / "examples" / "clientes.csv").read_bytes(), "clientes.csv", "text/csv")
    st.caption("No Excel, formate CNPJ como Texto antes de digitar. Valores: 1234,56 ou 1234.56.")
    if sheet:
        try:
            customers = read_customers(sheet.getvalue(), sheet.name)
        except Exception as exc:
            st.error(str(exc) if type(exc) is ValueError else "Não foi possível ler a planilha. Confira o formato e as colunas.")

if customers:
    st.dataframe([asdict(c) for c in customers], hide_index=True, width="stretch")
    st.caption(f"{len(customers)} cliente(s) • total: R$ " + str(sum(Decimal(c.valor_nota) for c in customers)).replace(".", ","))

reference = st.text_input("Referência da emissão (ex.: contrato-123 / competência 2026-11)", disabled=active())
st.caption("Reutilize a mesma referência para o mesmo serviço/competência: o histórico bloqueia repetições com os mesmos dados. Para uma nova cobrança legítima, use uma nova referência.")
dry_run = st.checkbox("Modo de teste: preencher e parar antes de emitir", value=True, disabled=active())
if dry_run:
    st.caption("O teste acessa o portal e pode criar rascunhos. Confira se todos os botões de emissão estão marcados no JSON.")
with st.expander("Origens adicionais usadas pelo portal"):
    extra = st.text_area("Uma URL completa por linha (apenas se o fluxo usa outros domínios/portas)", disabled=active())
    st.caption("As origens das duas URLs do fluxo já são permitidas. Login inicial é manual.")

ready = flow is not None and not flow.execution_issues() and confirmed and customers and reference.strip()
if st.button("Iniciar Emissão Automática", type="primary", disabled=active() or not ready):
    new_job("execution").start(run_batch, flow.model_copy(deep=True), list(customers), reference.strip(), OUTPUT,
                               dry_run=dry_run, extra_origins=extra.splitlines(), headless=False, manual_login=True)
    st.rerun()

monitor()
