"""Aplicativo principal para Windows. A seleção da planilha inicia o lote autorizado."""
import hashlib
import json
import os
import queue
import threading
import tkinter as tk
from datetime import datetime
from pathlib import Path
from tkinter import filedialog, messagebox, ttk
from tkinter.scrolledtext import ScrolledText

from rpa.lote import executar

APP = Path(__file__).resolve().parent
PERFIL = APP / "perfil_nacional.json"


def main():
    root = tk.Tk()
    root.title("Assistente de NFS-e")
    root.geometry("860x660")
    root.minsize(660, 500)
    root.configure(bg="#eff4f5")
    style = ttk.Style()
    style.theme_use("clam")
    style.configure("TFrame", background="#eff4f5")
    style.configure("TLabel", background="#eff4f5", foreground="#183742", font=("Segoe UI", 10))
    style.configure("Title.TLabel", font=("Segoe UI Semibold", 21))
    style.configure("Run.TButton", background="#146664", foreground="white", padding=10)
    pane = ttk.Frame(root, padding=22)
    pane.pack(fill="both", expand=True)
    estado = Path(os.getenv("LOCALAPPDATA", str(APP))) / "AssistenteNFSe"
    estado.mkdir(parents=True, exist_ok=True)
    conf_file = estado / "config.json"
    conf = json.loads(conf_file.read_text("utf-8")) if conf_file.exists() else {}
    destino = tk.StringVar(value=conf.get("destino", str(APP / "notas_emitidas")))
    events = queue.Queue()
    cancel = threading.Event()
    running = False

    def stamp():
        return hashlib.sha256(PERFIL.read_bytes() + (APP / "MAPEAMENTO.md").read_bytes()).hexdigest()

    revisao_exibida = stamp()
    def save():
        conf["destino"] = destino.get()
        tmp = conf_file.with_suffix(".tmp")
        tmp.write_text(json.dumps(conf, indent=2, ensure_ascii=False), encoding="utf-8")
        os.replace(tmp, conf_file)

    ttk.Label(pane, text="Assistente de NFS-e", style="Title.TLabel").pack(anchor="w")
    ttk.Label(pane, text="Emissor Nacional   /   Emissão completa").pack(anchor="w", pady=(0, 16))
    tabs = ttk.Notebook(pane)
    tabs.pack(fill="both", expand=True)
    lote, mapa = ttk.Frame(tabs, padding=16), ttk.Frame(tabs, padding=16)
    tabs.add(lote, text="Lote de notas")
    tabs.add(mapa, text="Mapeamento e configuração")
    map_text = ScrolledText(mapa, wrap="word", font=("Segoe UI", 10), height=12)
    map_text.pack(fill="both", expand=True)
    map_text.insert("1.0", (APP / "MAPEAMENTO.md").read_text("utf-8") + "\n\nPerfil atual\n" + PERFIL.read_text("utf-8"))
    map_text.configure(state="disabled")
    ttk.Label(mapa, text="Pasta para os documentos mensais").pack(anchor="w", pady=(12, 2))
    row = ttk.Frame(mapa)
    row.pack(fill="x")
    ttk.Label(row, textvariable=destino, wraplength=550).pack(side="left", fill="x", expand=True)

    def pasta():
        new = filedialog.askdirectory(title="Pasta de destino dos meses")
        if new:
            destino.set(new)
            save()

    def aprovar():
        if revisao_exibida != stamp():
            messagebox.showinfo("Perfil alterado", "Reabra o aplicativo para ler e aprovar a versão atual.")
            return
        conf["perfil"] = revisao_exibida
        save()
        tabs.select(lote)
        estado_ui.set("Pronto para receber a planilha.")
        iniciar.configure(state="normal")

    choose = ttk.Button(row, text="Escolher pasta", command=pasta)
    choose.pack(side="right")
    aprova = ttk.Button(mapa, text="Aprovar este mapeamento para os lotes", command=aprovar)
    aprova.pack(anchor="w", pady=(12, 0))
    aprovado = conf.get("perfil") == stamp()
    estado_ui = tk.StringVar(value="Pronto para receber a planilha." if aprovado else "Confira o mapeamento inicial.")
    ttk.Label(lote, textvariable=estado_ui, font=("Segoe UI Semibold", 13)).pack(anchor="w")
    ttk.Label(lote, text="Selecionar o arquivo inicia a emissão das linhas pendentes na sessão autenticada.", wraplength=660).pack(anchor="w", pady=(4, 12))

    def selecionar():
        nonlocal running
        if running or conf.get("perfil") != stamp():
            messagebox.showinfo("Mapeamento", "Reabra o aplicativo e confira o perfil atualizado.")
            return
        arquivo = filedialog.askopenfilename(title="Selecionar planilha para EMITIR", filetypes=[("Planilhas", "*.xlsx *.csv")])
        if not arquivo:
            return
        perfil = json.loads(PERFIL.read_text("utf-8"))
        root_dir = Path(destino.get()).resolve()
        cancel.clear()
        running = True
        for btn in (iniciar, choose, aprova):
            btn.configure(state="disabled")
        parar.configure(state="normal")
        estado_ui.set("Processando " + Path(arquivo).name)
        def check():
            if cancel.is_set():
                raise ValueError("Parada solicitada. Consulte os registros antes de reiniciar.")
        def run():
            try:
                executar(arquivo, perfil, root_dir, estado, lambda msg: events.put(("log", msg)), check)
                events.put(("fim", "Lote concluído."))
            except Exception as exc:
                detail = str(exc) if isinstance(exc, (ValueError, PermissionError)) else (
                    f"{type(exc).__name__}: verifique o campo da última tela, o acesso aos arquivos e a sessão.")
                events.put(("erro", detail))
        threading.Thread(target=run, daemon=False).start()

    bar = ttk.Frame(lote)
    bar.pack(fill="x", pady=(0, 10))
    iniciar = ttk.Button(bar, text="Selecionar planilha e emitir", style="Run.TButton", command=selecionar)
    iniciar.pack(side="left")
    parar = ttk.Button(bar, text="Interromper", command=cancel.set, state="disabled")
    parar.pack(side="left", padx=8)
    console = ScrolledText(lote, wrap="word", font=("Consolas", 10), state="disabled")
    console.pack(fill="both", expand=True)
    if not aprovado:
        iniciar.configure(state="disabled")
        tabs.select(mapa)

    def update():
        nonlocal running
        while not events.empty():
            kind, msg = events.get_nowait()
            console.configure(state="normal")
            console.insert("end", datetime.now().strftime("%H:%M:%S  ") + msg + "\n")
            console.see("end")
            console.configure(state="disabled")
            if kind in {"fim", "erro"}:
                running = False
                estado_ui.set("Execução interrompida." if kind == "erro" else msg)
                for btn in (iniciar, choose, aprova):
                    btn.configure(state="normal")
                parar.configure(state="disabled")
                if kind == "erro":
                    messagebox.showwarning("O lote parou", msg + "\n\nConfira a divergência indicada. Selecione a planilha quando estiver resolvida.")
        root.after(200, update)

    def sair():
        if running:
            cancel.set()
            estado_ui.set("Interrompendo na próxima etapa segura…")
        else:
            root.destroy()
    root.protocol("WM_DELETE_WINDOW", sair)
    update()
    root.mainloop()


if __name__ == "__main__":
    main()
