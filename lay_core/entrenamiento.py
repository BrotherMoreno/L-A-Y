"""LAY-LM: el modelo de lenguaje PROPIO de Robert. Se entrena con SUS datos y corre en SU PC.

Por qué así: entrenar desde cero un modelo que converse bien exige miles de GPU; una laptop de
8 GB sin tarjeta gráfica tampoco puede ajustar uno grande. Lo que sí funciona (y deja pesos que
son de Robert) es AJUSTE FINO de un modelo pequeño abierto:

  1. exportar()   LAY arma el dataset con lo que ya sabe de Robert:
                    · órdenes del Núcleo -> qué herramienta llamar y con qué datos (formato
                      <tool_call> nativo de Qwen 2.5, el mismo que LAY ya entiende),
                    · frases que el Núcleo aprendió y correcciones del chat,
                    · respuestas de LAY Conversa (enseñadas, personalidad y charla aprendida),
                    · el historial del modo chat.
                  y genera un cuaderno de Google Colab listo (GPU gratis).
  2. Colab        ajusta Qwen 2.5 0,5B (o 1,5B) con LoRA (Unsloth) en ~10-20 min y devuelve
                  un .gguf de ~400 MB (0,5B) que es TUYO.
  3. importar()   LAY lo registra en Ollama como "lay-propio" y lo usa en modo propio o híbrido.

Cada vez que LAY aprende más, se vuelve a exportar y entrenar: el modelo mejora contigo.
"""

from __future__ import annotations

import json
import os
import random
import re
import shutil
import subprocess
import tempfile
import time
import zipfile
from pathlib import Path

from lay_core.config import CONFIG, DATA_DIR

NOMBRE_MODELO = "lay-propio"
BASES = {"0.5b": "unsloth/Qwen2.5-0.5B-Instruct", "1.5b": "unsloth/Qwen2.5-1.5B-Instruct"}


def carpeta_salida() -> Path:
    docs = Path.home() / "Documents"
    return (docs if docs.exists() else DATA_DIR) / "LAY_entrenamiento"


def sistema() -> str:
    from lay_core import modelo_lay

    try:
        from lay_core import personalidades

        extra = personalidades.instrucciones()
    except Exception:  # noqa: BLE001
        extra = ""
    return modelo_lay.sistema_base() + extra


# ---------------- herramientas (las mismas del MCP) ----------------
def esquemas() -> dict[str, dict]:
    import asyncio

    from lay_mcp.server import mcp

    tools = asyncio.run(mcp.list_tools())
    return {
        t.name: {
            "type": "function",
            "function": {"name": t.name, "description": (t.description or "")[:300], "parameters": t.inputSchema},
        }
        for t in tools
    }


def _llamada(nombre: str, args: dict) -> str:
    return "<tool_call>\n" + json.dumps({"name": nombre, "arguments": args}, ensure_ascii=False) + "\n</tool_call>"


def _herramientas_de_muestra(usadas: list[str], todas: dict[str, dict], rng: random.Random, n: int = 6) -> list[dict]:
    """Las herramientas usadas + algunas distractoras: el modelo aprende a ELEGIR, no a repetir."""
    otras = [k for k in todas if k not in usadas]
    elegidas = list(dict.fromkeys(usadas)) + rng.sample(otras, min(n, len(otras)))
    rng.shuffle(elegidas)
    return [todas[k] for k in elegidas if k in todas]


# ---------------- fuentes del dataset ----------------
def muestras_ordenes(todas: dict[str, dict], por_intencion: int, rng: random.Random) -> list[dict]:
    from lay_core import nucleo
    from lay_core.nucleo import aprendizaje, datos

    frases = [(t, i) for t, i in datos.generar(n_por_intencion=por_intencion, semilla=rng.randint(1, 10**6))]
    frases += [(e["texto"], e["intencion"]) for e in aprendizaje.ejemplos()]  # lo que Robert le enseñó
    salida = []
    for texto, _ in frases:
        c = nucleo.entender(texto)
        if c.intencion in ("charla", "confirmar", "negar", "atajo", "ensenar_atajo"):
            continue
        llamadas, directa = nucleo.plan(c, getattr(CONFIG, "usuario", "Robert"))
        if not llamadas:
            if directa:
                salida.append(
                    {"messages": [{"role": "user", "content": texto}, {"role": "assistant", "content": directa}]}
                )
            continue
        nombre, args = llamadas[0]
        if nombre not in todas:
            continue
        salida.append(
            {
                "messages": [
                    {"role": "user", "content": texto},
                    {"role": "assistant", "content": _llamada(nombre, args)},
                ],
                "tools": _herramientas_de_muestra([n for n, _ in llamadas], todas, rng),
            }
        )
    return salida


def muestras_charla() -> list[dict]:
    from lay_core.nucleo import conversa

    salida = []
    for p in conversa.listar()["pares"]:
        r = conversa._rellenar(p["respuesta"])
        veces = 3 if p["fuente"] == "ensenado" else 1  # lo enseñado pesa más
        for _ in range(veces):
            salida.append(
                {"messages": [{"role": "user", "content": p["entrada"]}, {"role": "assistant", "content": r}]}
            )
    return salida


def muestras_chat() -> list[dict]:
    """Del modo chat: lo que Robert dijo y LAY respondió bien (sin errores ni correcciones)."""
    ruta = DATA_DIR / "chat.jsonl"
    if not ruta.exists():
        return []
    msgs = []
    for linea in ruta.read_text(encoding="utf-8").splitlines()[-3000:]:
        try:
            msgs.append(json.loads(linea))
        except ValueError:
            continue
    salida = []
    for a, b in zip(msgs, msgs[1:]):
        if a.get("rol") == "usuario" and b.get("rol") == "lay" and not b.get("corregido"):
            r = str(b.get("texto", "")).strip()
            if r and not re.search(r"no pude|error|no est[aá] disponible|configuraci[oó]n", r, re.I):
                salida.append(
                    {"messages": [{"role": "user", "content": a["texto"]}, {"role": "assistant", "content": r}]}
                )
    return salida


# ---------------- exportar ----------------
def exportar(base: str = "0.5b", por_intencion: int = 40, semilla: int = 7) -> dict:
    """Arma la carpeta LAY_entrenamiento con el dataset, el cuaderno de Colab y un zip para subir."""
    rng = random.Random(semilla)
    todas = esquemas()
    filas = muestras_ordenes(todas, por_intencion, rng) + muestras_charla() + muestras_chat()
    rng.shuffle(filas)
    sis = sistema()
    for f in filas:
        f["messages"].insert(0, {"role": "system", "content": sis})
    out = carpeta_salida()
    out.mkdir(parents=True, exist_ok=True)
    (out / "lay_dataset.jsonl").write_text(
        "\n".join(json.dumps(f, ensure_ascii=False) for f in filas) + "\n", encoding="utf-8"
    )
    (out / "LAY_LM_Colab.ipynb").write_text(
        json.dumps(cuaderno(BASES.get(base, BASES["0.5b"])), ensure_ascii=False, indent=1), encoding="utf-8"
    )
    (out / "LEEME.txt").write_text(LEEME, encoding="utf-8")
    zip_ = out / "lay_dataset.zip"
    with zipfile.ZipFile(zip_, "w", zipfile.ZIP_DEFLATED) as z:
        z.write(out / "lay_dataset.jsonl", "lay_dataset.jsonl")
    cuenta = {
        "ordenes": sum(1 for f in filas if "tools" in f),
        "conversacion": sum(1 for f in filas if "tools" not in f),
    }
    return {"ok": True, "carpeta": str(out), "ejemplos": len(filas), **cuenta, "base": BASES.get(base, BASES["0.5b"])}


LEEME = """LAY-LM: entrena tu propio modelo (gratis, ~20 minutos)

1. Entra a https://colab.research.google.com con tu cuenta de Google.
2. Archivo -> Subir cuaderno -> elige LAY_LM_Colab.ipynb (está en esta carpeta).
3. Entorno de ejecución -> Cambiar tipo de entorno -> GPU T4 -> Guardar.
4. Entorno de ejecución -> Ejecutar todo. Cuando lo pida, sube lay_dataset.zip (de esta carpeta).
5. Al terminar se descarga lay-propio.gguf (unos 400 MB con 0,5B).
6. En LAY: Configuración -> Mi IA -> Importar mi modelo -> elige ese .gguf.

Cuanto más uses LAY (y lo corrijas en el chat), mejores datos tendrás: repite este proceso
cada cierto tiempo y tu modelo irá mejorando.
"""


def _celda(tipo: str, fuente: str) -> dict:
    c = {"cell_type": tipo, "metadata": {}, "source": fuente.strip("\n").splitlines(keepends=True)}
    if tipo == "code":
        c.update(execution_count=None, outputs=[])
    return c


def cuaderno(base: str) -> dict:
    """Cuaderno de Colab: Unsloth + LoRA sobre Qwen 2.5 y exportación a GGUF para Ollama."""
    celdas = [
        _celda(
            "markdown",
            f"""
# LAY-LM: tu propio modelo de IA
Ajuste fino de **{base}** con tus datos de LAY (órdenes, frases aprendidas, respuestas y chats).
Usa la GPU gratis de Colab (*Entorno de ejecución → Cambiar tipo → GPU T4*) y luego *Ejecutar todo*.
Al final se descarga **lay-propio.gguf**: impórtalo en LAY (*Configuración → Mi IA*).
""",
        ),
        _celda(
            "code",
            """
%%capture
!pip install unsloth
""",
        ),
        _celda(
            "code",
            """
# 1) Sube lay_dataset.zip (está en tu carpeta Documentos/LAY_entrenamiento)
from google.colab import files
import zipfile, json
subido = files.upload()
nombre = next(iter(subido))
zipfile.ZipFile(nombre).extractall('.')
filas = [json.loads(l) for l in open('lay_dataset.jsonl', encoding='utf-8') if l.strip()]
print(len(filas), 'ejemplos')
""",
        ),
        _celda(
            "code",
            f"""
# 2) Modelo base + LoRA (solo se entrena un 1-2 % de los pesos: rápido y con poca memoria)
import unsloth
from unsloth import FastLanguageModel
MAX = 2048
model, tokenizer = FastLanguageModel.from_pretrained(model_name='{base}', max_seq_length=MAX, load_in_4bit=True)
model = FastLanguageModel.get_peft_model(
    model, r=16, lora_alpha=16, lora_dropout=0, bias='none',
    target_modules=['q_proj','k_proj','v_proj','o_proj','gate_proj','up_proj','down_proj'],
    use_gradient_checkpointing='unsloth', random_state=3407)
""",
        ),
        _celda(
            "code",
            """
# 3) Formato de chat de Qwen 2.5 (con herramientas, igual que en LAY)
from datasets import Dataset
def a_texto(f):
    return tokenizer.apply_chat_template(f['messages'], tools=f.get('tools') or None, tokenize=False)
datos = Dataset.from_list([{'text': a_texto(f)} for f in filas])
print(datos[0]['text'][:1500])
""",
        ),
        _celda(
            "code",
            """
# 4) Entrenar (~10-20 min en T4). Solo aprende de las respuestas de LAY, no de tus frases.
from trl import SFTTrainer, SFTConfig
from unsloth.chat_templates import train_on_responses_only
args = SFTConfig(dataset_text_field='text', max_seq_length=MAX, per_device_train_batch_size=4,
                 gradient_accumulation_steps=4, warmup_steps=10, num_train_epochs=2, learning_rate=2e-4,
                 logging_steps=10, optim='adamw_8bit', weight_decay=0.01, lr_scheduler_type='linear',
                 seed=3407, output_dir='salida', report_to='none')
try:
    trainer = SFTTrainer(model=model, tokenizer=tokenizer, train_dataset=datos, args=args)
except TypeError:  # versiones nuevas de TRL
    trainer = SFTTrainer(model=model, processing_class=tokenizer, train_dataset=datos, args=args)
trainer = train_on_responses_only(trainer, instruction_part='<|im_start|>user\\n',
                                  response_part='<|im_start|>assistant\\n')
trainer.train()
""",
        ),
        _celda(
            "code",
            """
# 5) Pruébalo antes de bajarlo
FastLanguageModel.for_inference(model)
for p in ['pon nadie sabe de bad bunny', 'cómo estás', 'abre la carpeta de descargas']:
    msgs = [filas[0]['messages'][0], {'role': 'user', 'content': p}]
    x = tokenizer.apply_chat_template(msgs, add_generation_prompt=True, return_tensors='pt').to('cuda')
    y = model.generate(input_ids=x, max_new_tokens=120, temperature=0.3, do_sample=True)
    print('>>', p, '\\n', tokenizer.decode(y[0][x.shape[1]:], skip_special_tokens=True), '\\n')
""",
        ),
        _celda(
            "code",
            """
# 6) Exportar a GGUF (formato de Ollama) y descargar
import glob, shutil
model.save_pretrained_gguf('lay_gguf', tokenizer, quantization_method='q4_k_m')
gguf = sorted(glob.glob('lay_gguf/*.gguf') + glob.glob('*.gguf'), key=lambda p: ('Q4' not in p.upper(), p))[0]
shutil.copy(gguf, 'lay-propio.gguf')
files.download('lay-propio.gguf')
""",
        ),
    ]
    return {
        "cells": celdas,
        "metadata": {
            "accelerator": "GPU",
            "colab": {"provenance": [], "gpuType": "T4"},
            "kernelspec": {"name": "python3", "display_name": "Python 3"},
        },
        "nbformat": 4,
        "nbformat_minor": 0,
    }


# ---------------- importar el .gguf en Ollama ----------------
PLANTILLA_QWEN = """{{- if .Messages }}
{{- if or .System .Tools }}<|im_start|>system
{{- if .System }}
{{ .System }}
{{- end }}
{{- if .Tools }}

# Tools

You may call one or more functions to assist with the user query.

You are provided with function signatures within <tools></tools> XML tags:
<tools>
{{- range .Tools }}
{"type": "function", "function": {{ .Function }}}
{{- end }}
</tools>

For each function call, return a json object with function name and arguments within <tool_call></tool_call> XML tags:
<tool_call>
{"name": <function-name>, "arguments": <args-json-object>}
</tool_call>
{{- end }}<|im_end|>
{{ end }}
{{- range $i, $_ := .Messages }}
{{- $last := eq (len (slice $.Messages $i)) 1 -}}
{{- if eq .Role "user" }}<|im_start|>user
{{ .Content }}<|im_end|>
{{ else if eq .Role "assistant" }}<|im_start|>assistant
{{ if .Content }}{{ .Content }}
{{- else if .ToolCalls }}<tool_call>
{{ range .ToolCalls }}{"name": "{{ .Function.Name }}", "arguments": {{ .Function.Arguments }}}
{{ end }}</tool_call>
{{- end }}{{ if not $last }}<|im_end|>
{{ end }}
{{- else if eq .Role "tool" }}<|im_start|>user
<tool_response>
{{ .Content }}
</tool_response><|im_end|>
{{ end }}
{{- if and (ne .Role "assistant") $last }}<|im_start|>assistant
{{ end }}
{{- end }}
{{- else }}
{{- if .System }}<|im_start|>system
{{ .System }}<|im_end|>
{{ end }}{{ if .Prompt }}<|im_start|>user
{{ .Prompt }}<|im_end|>
{{ end }}<|im_start|>assistant
{{ end }}{{ .Response }}{{ if .Response }}<|im_end|>{{ end }}"""


def _plantilla(ollama: str) -> str:
    """La plantilla de chat exacta de Qwen 2.5 si Ollama la tiene; si no, la incluida."""
    for base in ("qwen2.5:0.5b", "qwen2.5:1.5b", "qwen2.5:3b"):
        try:
            r = subprocess.run([ollama, "show", base, "--template"], capture_output=True, text=True, timeout=15)
            if r.returncode == 0 and "<|im_start|>" in r.stdout:
                return r.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            continue
    return PLANTILLA_QWEN


def modelfile_propio(ruta_gguf: str, plantilla: str) -> str:
    from lay_core import modelo_lay

    return (
        "\n".join(
            [
                f"FROM {ruta_gguf}",
                f'TEMPLATE """{plantilla}"""',
                f'SYSTEM """{modelo_lay.sistema_base()}"""',
                f"PARAMETER num_ctx {modelo_lay.contexto()}",
                "PARAMETER temperature 0.3",
                "PARAMETER top_p 0.9",
                "PARAMETER repeat_penalty 1.08",
                'PARAMETER stop "<|im_end|>"',
                'PARAMETER stop "<|im_start|>"',
            ]
        )
        + "\n"
    )


def importar(ruta: str) -> dict:
    """Registra tu .gguf en Ollama como 'lay-propio' (se copia a ~/.lay/modelos para no depender de Descargas)."""
    from lay_core import ia_local

    origen = Path(os.path.expanduser(ruta.strip().strip('"')))
    if not origen.is_file() or origen.suffix.lower() != ".gguf":
        return {"error": "Elige el archivo .gguf que bajaste de Colab (lay-propio.gguf)."}
    ollama = ia_local.ollama_exe()
    if not ollama:
        return {"error": "Primero instala la IA local (Configuración -> Inteligencia)."}
    ia_local.iniciar()
    destino_dir = DATA_DIR / "modelos"
    destino_dir.mkdir(parents=True, exist_ok=True)
    destino = destino_dir / f"{NOMBRE_MODELO}-{time.strftime('%Y%m%d-%H%M')}.gguf"
    shutil.copy2(origen, destino)
    with tempfile.TemporaryDirectory() as d:
        mf = Path(d) / "Modelfile"
        mf.write_text(modelfile_propio(str(destino), _plantilla(ollama)), encoding="utf-8")
        r = subprocess.run(
            [ollama, "create", NOMBRE_MODELO, "-f", str(mf)], capture_output=True, text=True, timeout=600
        )
    if r.returncode != 0:
        return {"error": f"Ollama no pudo crear el modelo: {(r.stderr or r.stdout).strip()[:300]}"}
    for viejo in destino_dir.glob(f"{NOMBRE_MODELO}-*.gguf"):  # Ollama ya lo copió a su almacén
        if viejo != destino:
            viejo.unlink(missing_ok=True)
    from lay_core import config

    config.guardar({"ia": {"modelo_propio": NOMBRE_MODELO}})
    return {"ok": True, "modelo": NOMBRE_MODELO, "tamano_mb": round(destino.stat().st_size / 2**20)}


def estado() -> dict:
    from lay_core import ia_local

    out = carpeta_salida()
    try:
        instalados = [str(m) for m in ia_local.modelos_instalados()]
    except Exception:  # noqa: BLE001
        instalados = []
    return {
        "modelo_propio": CONFIG.ia.get("modelo_propio"),
        "instalado": any(n.split(":")[0] == NOMBRE_MODELO for n in instalados),
        "dataset": str(out / "lay_dataset.jsonl") if (out / "lay_dataset.jsonl").exists() else None,
        "carpeta": str(out),
    }
