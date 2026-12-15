"""La IA propia de LAY: Conversa (charla que aprende), modos propio/híbrido y LAY-LM (entrenar e importar)."""

import json
import types

import pytest

from lay_core import config, entrenamiento, proveedores
from lay_core.nucleo import conversa


@pytest.fixture(autouse=True)
def aislar(tmp_path, monkeypatch):
    monkeypatch.setattr(conversa, "ARCHIVO", tmp_path / "conversa.jsonl")
    conversa._cache["mtime"] = None
    monkeypatch.setattr(entrenamiento, "carpeta_salida", lambda: tmp_path / "LAY_entrenamiento")


def test_conversa_responde_lo_que_sabe_y_calla_lo_que_no():
    r, s, f = conversa.responder("oye quién eres")
    assert r and "LAY" in r and f == "semilla"
    assert conversa.responder("explícame la ruta crítica del cronograma")[0] is None


def test_ensenar_por_voz_y_que_mande():
    assert conversa.detectar_ensenanza("cuando te pregunte cómo va la obra, responde a toda máquina") == (
        "cómo va la obra",
        "a toda máquina",
    )
    assert conversa.ensenar("cómo va la obra", "A toda máquina, {usuario}.")["ok"]
    assert conversa.responder("lay cómo va la obra")[0].startswith("A toda máquina")
    # lo que la IA diga después no pisa lo enseñado
    assert not conversa.aprender("cómo va la obra", "No sé de qué obra hablas.", "ia")


def test_aprende_de_la_ia_pero_no_datos_que_caducan():
    assert conversa.aprender("qué es el bim", "El BIM es trabajar con modelos 3D que llevan información.", "ia")
    assert conversa.responder("que es bim")[0]
    assert not conversa.aprender("cómo está el dólar hoy", "Está a 3,52 soles.", "ia")
    assert not conversa.aprender("abre spotify", "No pude abrir Spotify.", "ia")


def test_olvidar():
    conversa.ensenar("me quieres", "Claro que sí.")
    conversa.olvidar("me quieres")
    r, _, f = conversa.responder("me quieres")
    assert f != "ensenado"


def test_modos_propio_e_hibrido(monkeypatch):
    assert proveedores.orden_de_respaldo({"modo": "propio"}) == ["nucleo"]
    assert proveedores.orden_de_respaldo({"modo": "propio", "modelo_propio": "lay-propio"}) == ["propio", "nucleo"]
    h = proveedores.orden_de_respaldo({"proveedor": "ollama", "modelo_propio": "lay-propio"})
    assert h[0] == "propio" and "ollama" in h and h[-1] == "nucleo"
    # lo difícil: primero el modelo grande, el propio de respaldo
    assert proveedores.orden_de_respaldo({"proveedor": "ollama", "modelo_propio": "lay-propio"}, "profundo")[:2] == [
        "ollama",
        "propio",
    ]
    p = proveedores.crear("propio", {"modelo_propio": "lay-propio"})
    assert proveedores.modelo_para(p.nombre, "rapido", p.config_ia) == "lay-propio"


def test_cerebro_charla_sin_cargar_ningun_modelo(monkeypatch):
    from lay_core import cerebro as cb

    monkeypatch.setattr(cb.bus, "publicar", lambda *a, **k: {})
    c = cb.Cerebro.__new__(cb.Cerebro)
    c.historial, c.confirmacion_pendiente, c.ultimo_usuario, c.temas_previos, c._cache = [], False, "", set(), {}
    c.llamada_pendiente, c._fijo, c._aprendio = None, None, False
    c.tools, c.mcp = [], types.SimpleNamespace()

    def no_debe_llamarse(*a, **k):
        raise AssertionError("no debía usar un modelo")

    monkeypatch.setattr(cb.proveedores, "crear", no_debe_llamarse)
    assert "LAY" in c._responder("quién eres")
    assert c._responder("cuando te pregunte quién manda, responde tú mandas").startswith("Aprendido")
    assert c._responder("quién manda") == "tú mandas"


def test_exportar_dataset_y_cuaderno(tmp_path):
    conversa.ensenar("cómo va la obra", "A toda máquina.")
    r = entrenamiento.exportar(por_intencion=4)
    assert r["ok"] and r["ordenes"] > 50 and r["conversacion"] >= 3
    filas = [json.loads(x) for x in (tmp_path / "LAY_entrenamiento" / "lay_dataset.jsonl").read_text().splitlines()]
    orden = next(f for f in filas if "tools" in f)
    assert orden["messages"][0]["role"] == "system"
    llamada = orden["messages"][-1]["content"]
    assert llamada.startswith("<tool_call>") and json.loads(llamada.split("\n")[1])["name"] in {
        t["function"]["name"] for t in orden["tools"]
    }
    nb = json.loads((tmp_path / "LAY_entrenamiento" / "LAY_LM_Colab.ipynb").read_text())
    codigo = "".join("".join(c["source"]) for c in nb["cells"])
    assert "save_pretrained_gguf" in codigo and "train_on_responses_only" in codigo and "Qwen2.5-0.5B" in codigo
    assert (tmp_path / "LAY_entrenamiento" / "lay_dataset.zip").exists()


def test_importar_gguf_crea_el_modelo_en_ollama(tmp_path, monkeypatch):
    from lay_core import ia_local

    gguf = tmp_path / "lay-propio.gguf"
    gguf.write_bytes(b"GGUF" + b"\0" * 100)
    corridas = []

    def run(cmd, **k):
        corridas.append(cmd)
        return types.SimpleNamespace(returncode=0, stdout="", stderr="")

    monkeypatch.setattr(ia_local, "ollama_exe", lambda: "ollama")
    monkeypatch.setattr(ia_local, "iniciar", lambda: True)
    monkeypatch.setattr(entrenamiento.subprocess, "run", run)
    monkeypatch.setattr(entrenamiento, "DATA_DIR", tmp_path / "data")
    guardado = {}
    monkeypatch.setattr(config, "guardar", lambda c: guardado.update(c))
    r = entrenamiento.importar(str(gguf))
    assert r["ok"] and r["modelo"] == "lay-propio"
    assert ["ollama", "create", "lay-propio", "-f"] == corridas[-1][:4]
    assert guardado == {"ia": {"modelo_propio": "lay-propio"}}
    assert "error" in entrenamiento.importar(str(tmp_path / "no.txt"))


def test_modelfile_propio_tiene_plantilla_de_herramientas():
    mf = entrenamiento.modelfile_propio("/x/lay.gguf", entrenamiento.PLANTILLA_QWEN)
    assert mf.startswith("FROM /x/lay.gguf") and "<tool_call>" in mf and "num_ctx" in mf


def test_modo_solo_mi_ia_charla_con_conversa(monkeypatch):
    """Sin ningún modelo instalado, 'quién eres' lo responde Conversa, no una búsqueda en internet."""
    from lay_core import cerebro as cb

    monkeypatch.setattr(cb.bus, "publicar", lambda *a, **k: {})
    monkeypatch.setitem(cb.CONFIG.ia, "modo", "propio")
    c = cb.Cerebro.__new__(cb.Cerebro)
    c.historial, c.confirmacion_pendiente, c.ultimo_usuario, c.temas_previos, c._cache = [], False, "", set(), {}
    c.llamada_pendiente, c._fijo, c._aprendio = None, None, False
    c.tools, c.mcp = [], types.SimpleNamespace()
    assert "LAY" in c._responder("quién eres")


def test_nucleo_entiende_lo_nuevo():
    from lay_core import nucleo

    casos = {
        "qué sabes de tu ia": "mi_ia_estado",
        "prepara mis datos de entrenamiento": "mi_ia_exportar_entrenamiento",
        "controla discord por dentro": "app_control_profundo",
        "cuánta ram usas": "lay_consumo",
    }
    for frase, herramienta in casos.items():
        assert nucleo.plan(nucleo.entender(frase))[0][0][0] == herramienta
