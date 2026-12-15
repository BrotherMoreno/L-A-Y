"""Monitoreo del PC (lo que ya hace LAY hoy, pero expuesto como herramienta)."""

from __future__ import annotations

import psutil


def estado() -> dict:
    vm = psutil.virtual_memory()
    disco = psutil.disk_usage("C:\\" if psutil.WINDOWS else "/")
    bat = psutil.sensors_battery() if hasattr(psutil, "sensors_battery") else None
    return {
        "cpu_pct": psutil.cpu_percent(interval=0.4),
        "ram_pct": vm.percent,
        "ram_libre_gb": round(vm.available / 1e9, 1),
        "disco_pct": disco.percent,
        "disco_libre_gb": round(disco.free / 1e9, 1),
        "bateria_pct": bat.percent if bat else None,
        "cargando": bat.power_plugged if bat else None,
    }


def procesos_top(n: int = 8, por: str = "memoria") -> list[dict]:
    procs = []
    for p in psutil.process_iter(["pid", "name", "memory_info", "cpu_percent"]):
        try:
            procs.append(
                {
                    "pid": p.info["pid"],
                    "nombre": p.info["name"],
                    "ram_mb": round(p.info["memory_info"].rss / 1e6),
                    "cpu": p.info["cpu_percent"],
                }
            )
        except (psutil.NoSuchProcess, psutil.AccessDenied, TypeError):
            continue
    clave = "ram_mb" if por == "memoria" else "cpu"
    return sorted(procs, key=lambda x: x[clave] or 0, reverse=True)[:n]


def bloquear_pantalla() -> dict:
    """Bloquea Windows (como Win+L). Útil desde el celular si dejaste la PC sola."""
    import platform
    import subprocess

    if platform.system() != "Windows":
        return {"error": "Solo disponible en Windows"}
    subprocess.run(["rundll32.exe", "user32.dll,LockWorkStation"], check=False)
    return {"ok": True}


PROCESOS_LAY = ("lay.exe", "lay-cli.exe", "ollama.exe", "ollama app.exe", "ollama_llama_server.exe", "ollama")


def consumo_lay() -> dict:
    """Cuánta RAM usa LAY ahora: sus procesos, la ventana del HUD (WebView2) y la IA local (Ollama)."""
    import os

    import psutil

    mio = psutil.Process(os.getpid())
    raiz = mio
    try:  # sube hasta LAY.exe para contar toda la familia
        while raiz.parent() and raiz.parent().name().lower() in ("lay.exe", "lay-cli.exe", "python.exe", "python3"):
            raiz = raiz.parent()
    except (psutil.Error, AttributeError):
        pass
    familia = {raiz.pid: raiz}
    try:
        for h in raiz.children(recursive=True):
            familia[h.pid] = h
    except psutil.Error:
        pass
    for pr in psutil.process_iter(["name"]):
        if (pr.info["name"] or "").lower() in PROCESOS_LAY:
            familia.setdefault(pr.pid, pr)
    grupos: dict[str, float] = {}
    for pr in familia.values():
        try:
            nombre = pr.name().lower()
            mb = pr.memory_info().rss / 2**20
            cmd = " ".join(pr.cmdline()[1:4]).lower()
        except psutil.Error:
            continue
        if "ollama" in nombre:
            g = "IA local (Ollama)"
        elif "msedgewebview2" in nombre:
            g = "Ventana del HUD (WebView2)"
        elif "--rol" in cmd:
            g = "LAY " + cmd.split("--rol", 1)[1].split()[0]
        else:
            g = "LAY (app)"
        grupos[g] = grupos.get(g, 0) + mb
    total = sum(grupos.values())
    vm = psutil.virtual_memory()
    return {
        "procesos": {k: round(v) for k, v in sorted(grupos.items(), key=lambda x: -x[1])},
        "total_mb": round(total),
        "ram_pc_gb": round(vm.total / 2**30, 1),
        "ram_libre_gb": round(vm.available / 2**30, 1),
        "consejo": (
            "La IA local es lo que más pesa: en modo híbrido solo se carga para conversar y se suelta a los 3 min."
            if grupos.get("IA local (Ollama)", 0) > 900
            else None
        ),
    }
