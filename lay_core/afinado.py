"""Afinado de respuestas: ideas tomadas de OpenUltron (codeWithNitish01/OpenUltron, Apache 2.0),
adaptadas a LAY y al español de Robert.

- corregir_oido(): arregla palabras que el reconocimiento de voz oye mal ("espotifai" -> Spotify).
  Robert puede enseñar las suyas: "cuando oigas X quise decir Y" (se guardan en ~/.lay/oido.json).
- solo_anuncia(): la IA dice "voy a abrir Spotify" y no hace nada -> el cerebro le pide hacerlo.
- GuardiaBucle: corta a la IA si repite la misma herramienta con lo mismo o va y viene A-B-A-B.
- redactar(): tapa claves, códigos OTP y tarjetas antes de mandar resultados a una IA en la nube.
- registrar_accion(): bitácora de lo que LAY hizo en el PC (~/.lay/acciones.jsonl), ya redactada.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import time
from collections import deque
from pathlib import Path

from lay_core.config import DATA_DIR

# ---------------- lo que el reconocimiento de voz oye mal ----------------
ARCHIVO_OIDO = DATA_DIR / "oido.json"
OIDO_BASE: list[tuple[str, str]] = [
    (r"\b(?:es)?p?oti(?:f|ph)a[iy]\b|\bspoti\s?fai\b|\bespotify\b", "Spotify"),
    (r"\byu+\s?tu+b[e]?\b|\byoutub\b|\byu\s?tub\b", "YouTube"),
    (r"\bwats?\s?ap+\b|\bguasap\b|\bwhats\s?app\b", "WhatsApp"),
    (r"\bgu?gle\b|\bgugel\b", "Google"),
    (r"\bdiscor\b|\bdiscort\b", "Discord"),
    (r"\bre\s?vit\b|\brevid\b", "Revit"),
    (r"\bauto\s?ca[dt]\b", "AutoCAD"),
    (r"\bexcell?\b|\beksel\b", "Excel"),
    (r"\bpaguer\s?point\b|\bpower\s?poin\b", "PowerPoint"),
    (r"\bblac?k?\s?bo(?:ar|r)d\b", "Blackboard"),
    (r"\bchat\s?ge\s?pe\s?te\b|\bchat\s?gpt\b", "ChatGPT"),
    (r"\bno\s?ción\b|\bnotion\b", "Notion"),
    (r"\bfigma\b|\bfi[gk]ma\b", "Figma"),
]


def _oido_propio() -> list[tuple[str, str]]:
    try:
        datos = json.loads(ARCHIVO_OIDO.read_text(encoding="utf-8"))
        return [(r"\b" + re.escape(d["oye"]) + r"\b", d["quiso"]) for d in datos if d.get("oye") and d.get("quiso")]
    except (OSError, ValueError, TypeError):
        return []


def corregir_oido(texto: str) -> str:
    """Primero las correcciones que Robert enseñó, después las de fábrica."""
    for patron, bueno in _oido_propio() + OIDO_BASE:
        try:
            texto = re.sub(patron, bueno, texto, flags=re.I)
        except re.error:
            continue
    return texto


ENSENAR_OIDO = re.compile(
    r"^\s*(?:cuando|si)\s+(?:oigas|escuches|entiendas)\s+[\"'«]?(?P<oye>[^\"'»]{2,40}?)[\"'»]?\s*,?\s+"
    r"(?:quise|quiero)\s+decir\s+[\"'«]?(?P<quiso>[^\"'»]{2,40}?)[\"'»]?\s*[.!]?\s*$",
    re.I,
)


def ensenar_oido(oye: str, quiso: str) -> dict:
    oye, quiso = oye.strip().lower(), quiso.strip()
    try:
        datos = json.loads(ARCHIVO_OIDO.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        datos = []
    datos = [d for d in datos if d.get("oye") != oye] + [{"oye": oye, "quiso": quiso}]
    ARCHIVO_OIDO.parent.mkdir(parents=True, exist_ok=True)
    ARCHIVO_OIDO.write_text(json.dumps(datos, ensure_ascii=False, indent=1), encoding="utf-8")
    return {"ok": True, "oye": oye, "quiso": quiso}


# ---------------- la IA anuncia pero no hace ----------------
ANUNCIA = re.compile(
    r"\b(voy a|vamos a|d[eé]jame|perm[ií]teme|ahora mismo (?:lo |la )?\w+|enseguida|en un momento|"
    r"lo hago|lo abro|la abro|lo busco|procedo a|a continuaci[oó]n (?:voy|abrir[eé]|buscar[eé]))\b",
    re.I,
)
PREGUNTA = re.compile(r"\?\s*$|¿")


def solo_anuncia(texto: str) -> bool:
    """'Voy a abrir Spotify.' sin llamar herramientas. Una pregunta a Robert NO cuenta."""
    t = (texto or "").strip()
    return bool(t) and len(t) < 300 and bool(ANUNCIA.search(t)) and not PREGUNTA.search(t)


EMPUJON = "Hazlo ahora con tus herramientas (no lo anuncies) y luego dime el resultado en una frase."


# ---------------- guardia de bucles ----------------
class GuardiaBucle:
    """Una por turno. Bloquea la 3.ª llamada idéntica y el vaivén A-B-A-B."""

    def __init__(self, max_iguales: int = 3, ventana: int = 6) -> None:
        self.max_iguales, self.cuenta, self.ultimas = max_iguales, {}, deque(maxlen=ventana)

    @staticmethod
    def _huella(nombre: str, args: dict) -> str:
        crudo = nombre + json.dumps(args, sort_keys=True, ensure_ascii=False, default=str)
        return hashlib.sha256(crudo.encode()).hexdigest()[:16]

    def revisar(self, nombre: str, args: dict) -> str | None:
        """None si puede seguir; si no, el motivo para devolvérselo a la IA."""
        h = self._huella(nombre, args)
        self.cuenta[h] = self.cuenta.get(h, 0) + 1
        self.ultimas.append(h)
        if self.cuenta[h] >= self.max_iguales:
            return f"Ya llamaste {nombre} {self.cuenta[h]} veces con lo mismo y no funcionó."
        u = list(self.ultimas)
        if len(u) >= 4 and u[-1] == u[-3] and u[-2] == u[-4] and u[-1] != u[-2]:
            return "Estás yendo y viniendo entre las mismas dos acciones."
        return None


def bloqueo(motivo: str) -> str:
    return json.dumps(
        {"error": f"{motivo} Cambia de estrategia o explícale a Robert qué falla y qué necesitas."},
        ensure_ascii=False,
    )


# ---------------- secretos fuera de la nube ----------------
_SECRETOS = [
    re.compile(r"\bsk-(?:ant-|proj-)?[A-Za-z0-9_-]{20,}"),
    re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{35}\b"),
    re.compile(r"\bxox[abpr]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bgsk_[A-Za-z0-9]{20,}"),
    re.compile(r"\b\d{8,10}:AA[A-Za-z0-9_-]{30,}"),  # token de bot de Telegram
    re.compile(r"\beyJ[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}\.[A-Za-z0-9_-]{10,}"),  # JWT
]
_ETIQUETADO = re.compile(
    r"(?P<k>\b(?:contrase[ñn]a|clave|password|passwd|pwd|token|api[_ -]?key|secret[oa]?)\b\s*[:=]\s*)(?P<v>\S{4,})",
    re.I,
)
_OTP = re.compile(
    r"(?P<k>\b(?:c[oó]digo|code|otp|pin|verificaci[oó]n|verification)\b[^\d\n]{0,25})(?P<v>\b\d{4,8}\b)", re.I
)
_TARJETA = re.compile(r"\b(?:\d[ -]?){12,18}\d\b")


def _luhn(digitos: str) -> bool:
    total, par = 0, False
    for c in reversed(digitos):
        d = int(c)
        if par:
            d = d * 2 - 9 if d > 4 else d * 2
        total, par = total + d, not par
    return total % 10 == 0


def _secretos_entorno() -> list[str]:
    return [
        v
        for k, v in os.environ.items()
        if len(v) >= 12 and re.search(r"KEY|TOKEN|SECRET|PASSWORD|PASS\b", k, re.I) and " " not in v
    ]


def redactar(texto: str) -> str:
    """Tapa secretos en un resultado de herramienta. Robert ve el original en su PC; la nube, no."""
    if not texto:
        return texto
    for v in _secretos_entorno():
        texto = texto.replace(v, "[secreto oculto]")
    for p in _SECRETOS:
        texto = p.sub("[secreto oculto]", texto)
    texto = _ETIQUETADO.sub(lambda m: m["k"] + "[oculto]", texto)
    texto = _OTP.sub(lambda m: m["k"] + "[código oculto]", texto)

    def tarjeta(m: re.Match[str]) -> str:
        d = re.sub(r"\D", "", m.group())
        return f"[tarjeta ****{d[-4:]}]" if 13 <= len(d) <= 19 and _luhn(d) else m.group()

    return _TARJETA.sub(tarjeta, texto)


PROVEEDORES_LOCALES = {"nucleo", "falso", "ollama", "propio", "lay"}


# ---------------- bitácora de acciones ----------------
ARCHIVO_ACCIONES = DATA_DIR / "acciones.jsonl"
MAX_ACCIONES = 2000


def registrar_accion(nombre: str, args: dict, resultado: str, archivo: Path | None = None) -> None:
    archivo = archivo or ARCHIVO_ACCIONES
    try:
        ok = '"error"' not in resultado[:400]
        fila = {
            "t": time.strftime("%Y-%m-%d %H:%M:%S"),
            "herramienta": nombre,
            "args": json.loads(redactar(json.dumps(args, ensure_ascii=False, default=str))),
            "ok": ok,
            "resultado": redactar(resultado[:300]),
        }
        archivo.parent.mkdir(parents=True, exist_ok=True)
        with archivo.open("a", encoding="utf-8") as f:
            f.write(json.dumps(fila, ensure_ascii=False) + "\n")
        if archivo.stat().st_size > 1_500_000:  # se queda con las últimas MAX_ACCIONES
            filas = archivo.read_text(encoding="utf-8").splitlines()[-MAX_ACCIONES:]
            archivo.write_text("\n".join(filas) + "\n", encoding="utf-8")
    except Exception:  # noqa: BLE001 - la bitácora nunca rompe una acción
        pass


def acciones_recientes(limite: int = 50, archivo: Path | None = None) -> list[dict]:
    archivo = archivo or ARCHIVO_ACCIONES
    try:
        filas = archivo.read_text(encoding="utf-8").splitlines()[-limite:]
    except OSError:
        return []
    salida = []
    for f in reversed(filas):
        try:
            salida.append(json.loads(f))
        except ValueError:
            continue
    return salida
