"""LAY Conversa: la parte de CHARLA de la IA propia de LAY. Funciona sola: sin Ollama ni internet.

Cómo piensa (recuperación por parecido, no generación):
  guarda pares  "lo que Robert dice" -> "lo que LAY responde"  y, ante una frase nueva, busca la
  más parecida con los mismos rasgos del Núcleo (palabras, pares de palabras y trozos de letras,
  así tolera errores de dictado). Si el parecido es alto, responde; si no, se calla y deja pasar
  la frase al siguiente cerebro (modelo propio LAY-LM u otra IA) o pide que le enseñen.

De dónde aprende (cada vez que conversan):
  semilla     respuestas de fábrica (quién es LAY, qué sabe hacer, saludos, ánimo…)
  personalidad los ejemplos de la personalidad activa (Jarvis, pata limeño…)
  ia          cada respuesta de charla que dio la IA grande y Robert no corrigió  (peso 1)
  enseñado    "cuando te pregunte X responde Y" / desde el chat o Configuración   (peso 3, manda)
Con 👎 o "eso no" en el chat la última respuesta aprendida se olvida.

Las respuestas admiten {usuario}, {nombre}, {hora}, {fecha} y {dia}.
Guardado en ~/.lay/nucleo/conversa.jsonl (texto plano: se puede revisar o borrar).
"""

from __future__ import annotations

import json
import re
import threading
import time
from pathlib import Path

import numpy as np

from lay_core.config import CONFIG, DATA_DIR
from lay_core.nucleo import modelo as _m

ARCHIVO = DATA_DIR / "nucleo" / "conversa.jsonl"
PESO = {"semilla": 1.0, "personalidad": 1.5, "ia": 1.0, "ensenado": 3.0}
UMBRAL = {"semilla": 0.62, "personalidad": 0.62, "ia": 0.78, "ensenado": 0.55}
_lock = threading.Lock()
_cache: dict = {"mtime": None, "pares": [], "M": None}

SEMILLA = [
    ("quién eres", "Soy {nombre}, tu asistente, {usuario}. Controlo tu PC, busco, pongo música y aprendo de ti."),
    ("cómo te llamas", "Me llamo {nombre}."),
    (
        "qué puedes hacer",
        "Abro apps, busco en internet y en tu PC, pongo música, leo tus libros, inspecciono apps para aprender a usarlas y mucho más. Dime qué necesitas.",
    ),
    (
        "qué sabes hacer",
        "Abro apps, busco, pongo música, controlo ventanas, leo tus documentos y aprendo frases nuevas contigo.",
    ),
    ("cómo estás", "Bien y con ganas de chamba, {usuario}. ¿Y tú?"),
    ("qué tal", "Todo bien por aquí, {usuario}. ¿En qué te ayudo?"),
    ("estoy bien", "Me alegra. ¿Seguimos con algo?"),
    ("estoy cansado", "Tómate cinco minutos, {usuario}. ¿Te pongo algo tranquilo mientras descansas?"),
    ("estoy aburrido", "¿Te pongo música, buscamos algo interesante o avanzamos alguna tarea pendiente?"),
    ("tengo mucho trabajo", "Vamos por partes: dime la tarea más urgente y la empezamos ahora."),
    ("te quiero", "Gracias, {usuario}. Aquí estoy para ayudarte, aunque no olvides a la gente que te rodea."),
    ("eres una ia", "Sí, soy una IA que corre en tu propia PC. Parte de mí la entrenaste tú."),
    ("quién te creó", "Me creó {usuario}, con ayuda de Claude. Y sigo aprendiendo de cada conversación."),
    ("qué hora es", "Son las {hora}."),
    ("qué día es hoy", "Hoy es {dia}, {fecha}."),
    ("cuéntame un chiste", "¿Qué le dice una viga a otra? Te veo muy tensa, ¿estás bajo mucha carga?"),
    ("dime algo motivador", "Cada día de avance cuenta, {usuario}. Lo que hoy terminas, mañana ya no te pesa."),
    ("buenas noches", "Buenas noches, {usuario}. Descansa, mañana seguimos."),
    ("buenos días", "Buenos días, {usuario}. ¿Empezamos?"),
    ("gracias", "Con gusto, {usuario}."),
    ("de nada", "😉"),
    ("adiós", "Nos vemos, {usuario}. Aquí estaré."),
    ("me entiendes", "Te entiendo cada vez mejor. Si me equivoco, corrígeme en el chat y lo aprendo."),
    (
        "cómo te enseño",
        "Dime: 'cuando te pregunte tal cosa, responde tal otra', o corrígeme en el chat. Para órdenes: 'cuando diga modo obra, abre Revit'.",
    ),
    ("aprendes", "Sí: aprendo frases, respuestas y atajos cada vez que hablamos."),
]
DIAS = ["lunes", "martes", "miércoles", "jueves", "viernes", "sábado", "domingo"]
ENSENAR_RESPUESTA = re.compile(
    r"^(?:lay[,\s]+)?(?:cuando|si|cada vez que)\s+(?:te\s+)?(?:pregunte|diga|digo|preguntan|pregunto)\s+['\"«]?(.+?)['\"»]?"
    r"\s*,?\s+(?:tu\s+|tú\s+)?(?:responde|respondes|responder|contesta|contestas|dime|me dices|di|dices)\s+(?:que\s+)?['\"«]?(.+?)['\"»]?\s*$",
    re.I,
)


def _vector(texto: str) -> np.ndarray:
    v = np.zeros(_m.DIM, dtype=np.float32)
    for k, x in _m.caracteristicas(texto).items():
        v[k] = x
    n = float(np.linalg.norm(v))
    return v / n if n else v


def _leer() -> list[dict]:
    pares = [{"entrada": e, "respuesta": r, "fuente": "semilla"} for e, r in SEMILLA]
    try:
        from lay_core import personalidades

        activa = personalidades.listar().get("activa")
        for e, r in (personalidades.todas().get(activa) or {}).get("ejemplos", []):
            pares.append({"entrada": e, "respuesta": r, "fuente": "personalidad"})
    except Exception:  # noqa: BLE001
        pass
    if ARCHIVO.exists():
        for linea in ARCHIVO.read_text(encoding="utf-8").splitlines():
            try:
                p = json.loads(linea)
            except ValueError:
                continue
            if p.get("borrado"):
                pares = [x for x in pares if _m.normalizar(x["entrada"]) != _m.normalizar(p["entrada"])]
            else:
                pares = [x for x in pares if _m.normalizar(x["entrada"]) != _m.normalizar(p["entrada"])] + [p]
    return pares


def _indice() -> tuple[list[dict], np.ndarray]:
    mtime = ARCHIVO.stat().st_mtime if ARCHIVO.exists() else 0
    clave = (mtime, _personalidad_activa())
    if _cache["mtime"] != clave or _cache["M"] is None:
        pares = _leer()
        M = np.vstack([_vector(p["entrada"]) for p in pares]) if pares else np.zeros((0, _m.DIM), np.float32)
        _cache.update(mtime=clave, pares=pares, M=M.astype(np.float16))  # float16: la mitad de RAM
    return _cache["pares"], _cache["M"]


def _personalidad_activa() -> str:
    try:
        from lay_core import personalidades

        return personalidades.listar().get("activa", "")
    except Exception:  # noqa: BLE001
        return ""


def _rellenar(respuesta: str) -> str:
    ahora = time.localtime()
    datos = {
        "usuario": getattr(CONFIG, "usuario", "Robert"),
        "nombre": getattr(CONFIG, "nombre", "LAY"),
        "hora": time.strftime("%H:%M", ahora),
        "fecha": time.strftime("%d/%m/%Y", ahora),
        "dia": DIAS[ahora.tm_wday],
    }
    try:
        return respuesta.format(**datos)
    except (KeyError, IndexError, ValueError):
        return respuesta


def responder(texto: str) -> tuple[str | None, float, str]:
    """(respuesta o None, parecido 0-1, fuente). Solo responde si está segura."""
    if not texto.strip():
        return None, 0.0, ""
    pares, M = _indice()
    if not pares:
        return None, 0.0, ""
    sims = (M.astype(np.float32) @ _vector(texto)) * np.array([min(PESO[p["fuente"]], 1.15) for p in pares])
    i = int(np.argmax(sims))
    p, s = pares[i], float(min(sims[i], 1.0))
    if s >= UMBRAL[p["fuente"]]:
        return _rellenar(p["respuesta"]), s, p["fuente"]
    return None, s, p["fuente"]


def _anotar(registro: dict) -> None:
    ARCHIVO.parent.mkdir(parents=True, exist_ok=True)
    with _lock, ARCHIVO.open("a", encoding="utf-8") as f:
        f.write(json.dumps(registro, ensure_ascii=False) + "\n")
    _cache["mtime"] = None


def aprender(entrada: str, respuesta: str, fuente: str = "ia") -> bool:
    """Guarda un par. Lo de la IA solo si es charla útil (ni errores, ni datos que cambian, ni muy larga)."""
    entrada, respuesta = entrada.strip(), respuesta.strip()
    if not entrada or not respuesta or len(entrada) > 200 or len(respuesta) > 400:
        return False
    if fuente == "ia":
        malas = (
            r"no pude|no puedo|error|no encontr|no s[eé]|configuraci[oó]n|\d{1,2}:\d{2}|hoy|ahora mismo|clima|grados"
        )
        if re.search(malas, respuesta, re.I) or re.search(r"\b(hoy|ahora|ayer|precio|d[oó]lar|clima)\b", entrada, re.I):
            return False  # datos que caducan: mejor volver a buscarlos que memorizarlos
        existente, s, f = responder(entrada)
        if existente and f == "ensenado":
            return False  # lo que Robert enseñó manda
    _anotar({"entrada": entrada, "respuesta": respuesta, "fuente": fuente, "fecha": time.strftime("%Y-%m-%d")})
    return True


def ensenar(entrada: str, respuesta: str) -> dict:
    if not aprender(entrada, respuesta, "ensenado"):
        return {
            "error": "Dime la pregunta y la respuesta, por ejemplo: cuando te pregunte cómo va la obra, responde a toda máquina."
        }
    return {"ok": True, "entrada": entrada, "respuesta": respuesta}


def detectar_ensenanza(texto: str) -> tuple[str, str] | None:
    m = ENSENAR_RESPUESTA.match(texto.strip())
    return (m.group(1).strip(), m.group(2).strip()) if m else None


def olvidar(entrada: str) -> dict:
    _anotar({"entrada": entrada, "borrado": True})
    return {"ok": True, "olvidado": entrada}


def listar(fuente: str | None = None) -> dict:
    pares, _ = _indice()
    sel = [p for p in pares if fuente is None or p["fuente"] == fuente]
    return {
        "pares": [{"entrada": p["entrada"], "respuesta": p["respuesta"], "fuente": p["fuente"]} for p in sel[-200:]]
    }


def estado() -> dict:
    pares, _ = _indice()
    cuenta: dict[str, int] = {}
    for p in pares:
        cuenta[p["fuente"]] = cuenta.get(p["fuente"], 0) + 1
    return {"respuestas": len(pares), "por_fuente": cuenta, "archivo": str(ARCHIVO)}


def existe(ruta: Path) -> bool:
    return ruta.exists()
