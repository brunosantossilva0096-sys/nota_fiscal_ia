"""Workers não chamam Streamlit: comunicam eventos por uma fila."""
from __future__ import annotations

import queue
import threading
import time
from datetime import datetime


class Cancelled(Exception):
    pass


class Job:
    def __init__(self):
        self.events: queue.Queue = queue.Queue()
        self.cancel = threading.Event()
        self.resume = threading.Event()
        self.done = threading.Event()
        self.thread: threading.Thread | None = None

    def emit(self, kind: str, **data):
        self.events.put({"kind": kind, "time": datetime.now().astimezone().isoformat(timespec="seconds"), **data})

    def log(self, message: str):
        self.emit("log", message=message)

    def check(self):
        if self.cancel.is_set():
            raise Cancelled("Execução interrompida pelo usuário.")

    def pause(self, message: str, timeout: int = 900, pump=None):
        self.resume.clear()
        self.emit("pause", message=message)
        deadline = time.monotonic() + timeout
        while not self.resume.is_set():
            self.check()
            if time.monotonic() >= deadline:
                raise RuntimeError("Tempo de espera pela intervenção manual excedido (15 min).")
            if pump:
                pump()
            else:
                self.resume.wait(0.25)
        self.check()
        self.emit("resumed")

    def start(self, target, *args, **kwargs):
        def run():
            try:
                target(self, *args, **kwargs)
            except Cancelled:
                self.emit("error", message="Execução interrompida. Consulte o relatório antes de repetir.")
            except Exception as exc:
                # Não ecoar respostas HTTP, tokens, valores de campos ou URLs autenticadas.
                detail = str(exc) if type(exc) in {ValueError, RuntimeError} else type(exc).__name__
                self.emit("error", message=detail)
            finally:
                self.done.set()
                self.emit("done")
        self.thread = threading.Thread(target=run, daemon=True)
        self.thread.start()
        return self
