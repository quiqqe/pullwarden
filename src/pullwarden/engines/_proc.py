"""Запуск агента: своя сессия процессов (Ctrl+C в терминале не убивает модель на середине), общий таймаут,
сырой поток событий в файл, разбор построчного JSON."""
import json
import os
import subprocess
import threading
from typing import Callable

_live: set[subprocess.Popen] = set()  # идущие агенты: общий таймаут прогона гасит их вместе с детьми (MCP, npx)
_live_lock = threading.Lock()


def kill_tree(proc: subprocess.Popen) -> None:
    """Агент запущен в своей сессии: на Unix его группа — он и все его дети; на Windows — дерево через taskkill."""
    if proc.poll() is not None:
        return
    try:
        if os.name == "nt":
            subprocess.run(["taskkill", "/F", "/T", "/PID", str(proc.pid)], capture_output=True)
        else:
            os.killpg(proc.pid, 9)
    except (OSError, ProcessLookupError):
        proc.kill()


def kill_all() -> int:
    with _live_lock:
        procs = list(_live)
    for p in procs:
        kill_tree(p)
    return len(procs)


def stream(cmd: list[str], cwd: str, env: dict, stdin: str | None, raw_path: str, timeout: int,
           on_event: Callable[[dict], None]) -> int:
    flags = {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP} if os.name == "nt" else {"start_new_session": True}
    proc = subprocess.Popen(cmd, cwd=cwd, env=env, stdin=subprocess.PIPE if stdin is not None else subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True, encoding="utf-8", errors="replace", **flags)
    with _live_lock:
        _live.add(proc)
    timer = threading.Timer(timeout, kill_tree, args=(proc,))
    timer.daemon = True
    timer.start()
    try:
        if stdin is not None:
            proc.stdin.write(stdin)
            proc.stdin.close()
        with open(raw_path or os.devnull, "w", encoding="utf-8") as raw:
            for line in proc.stdout:
                raw.write(line)
                try:
                    ev = json.loads(line)
                except ValueError:
                    continue
                if isinstance(ev, dict):
                    on_event(ev)
        return proc.wait(timeout=60)
    finally:
        timer.cancel()
        if proc.poll() is None:  # упали посреди потока (ошибка в событии): агент не должен остаться висеть
            kill_tree(proc)
            proc.wait()
        proc.stdout.close()
        with _live_lock:
            _live.discard(proc)
