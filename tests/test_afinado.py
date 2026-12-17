"""Ideas de OpenUltron adaptadas a LAY: oído, empujón, guardia de bucles, secretos, bitácora."""

import json

from lay_core import afinado
from lay_core import cerebro as cb
from lay_core import proveedores as pv


def test_corrige_lo_oido(tmp_path, monkeypatch):
    monkeypatch.setattr(afinado, "ARCHIVO_OIDO", tmp_path / "oido.json")
    assert afinado.corregir_oido("pon música en espotifai") == "pon música en Spotify"
    assert afinado.corregir_oido("busca en yutub tutoriales") == "busca en YouTube tutoriales"
    assert afinado.corregir_oido("abre el revid") == "abre el Revit"
    assert afinado.corregir_oido("abre la carpeta de obra") == "abre la carpeta de obra"  # no toca lo normal


def test_ensenar_oido(tmp_path, monkeypatch):
    monkeypatch.setattr(afinado, "ARCHIVO_OIDO", tmp_path / "oido.json")
    m = afinado.ENSENAR_OIDO.match("cuando oigas los portal, quise decir Los Portales")
    assert m and m["oye"] == "los portal" and m["quiso"] == "Los Portales"
    afinado.ensenar_oido(m["oye"], m["quiso"])
    assert afinado.corregir_oido("abre el correo de los portal") == "abre el correo de Los Portales"


def test_solo_anuncia():
    assert afinado.solo_anuncia("Voy a abrir Spotify.")
    assert afinado.solo_anuncia("Déjame buscar eso en YouTube")
    assert not afinado.solo_anuncia("¿Voy a abrir Spotify o YouTube?")  # pregunta a Robert
    assert not afinado.solo_anuncia("Listo, Spotify está sonando.")


def test_guardia_bucle():
    g = afinado.GuardiaBucle()
    assert g.revisar("clic", {"x": 1}) is None
    assert g.revisar("clic", {"x": 1}) is None
    assert "3 veces" in g.revisar("clic", {"x": 1})
    g = afinado.GuardiaBucle()
    for n in ("a", "b", "a"):
        assert g.revisar(n, {}) is None
    assert "yendo y viniendo" in g.revisar("b", {})


def test_redactar():
    t = afinado.redactar("Tu código de verificación es 482913. clave: Hola1234! tarjeta 4111 1111 1111 1111 token ghp_" + "a" * 30)
    assert "482913" not in t and "Hola1234" not in t and "4111 1111 1111 1111" not in t and "ghp_" not in t
    assert "****1111" in t
    assert afinado.redactar("Obra 12 de 1500 m2, pedido 123456789012") == "Obra 12 de 1500 m2, pedido 123456789012"


def test_bitacora(tmp_path):
    f = tmp_path / "acciones.jsonl"
    afinado.registrar_accion("app_abrir", {"nombre": "Spotify"}, '{"ok": true}', f)
    afinado.registrar_accion("correo_leer", {"password": "x"}, '{"error": "clave: secreta99"}', f)
    a = afinado.acciones_recientes(10, f)
    assert [x["herramienta"] for x in a] == ["correo_leer", "app_abrir"]
    assert a[0]["ok"] is False and "secreta99" not in a[0]["resultado"]


def test_llamada_formato_function_xml():
    t = "<tool_call>\n<function=app_abrir>\n<parameter=nombre>\nSpotify\n</parameter>\n<parameter=confirmar>false</parameter>\n</function>"
    assert pv.LLAMADA_EN_TEXTO.match(t)
    ll = pv.llamadas_en_texto(t)
    assert [(c.nombre, c.args) for c in ll] == [("app_abrir", {"nombre": "Spotify", "confirmar": False})]


class Prov:
    nombre = "ollama"

    def __init__(self, guion):
        self.guion, self.vistos = list(guion), []

    def turno(self, sistema, historial, tools, nivel, max_tokens, al_texto=None):
        self.vistos.append((list(historial), list(tools)))
        txt, llamadas = self.guion.pop(0)
        return pv.Turno(txt, llamadas)


def _cerebro(monkeypatch, tmp_path):
    monkeypatch.setattr(afinado, "ARCHIVO_ACCIONES", tmp_path / "acc.jsonl")
    c = cb.Cerebro.__new__(cb.Cerebro)
    c.historial, c.confirmacion_pendiente, c.llamada_pendiente = [{"rol": "usuario", "texto": "abre spotify"}], False, None
    c.ultimo_usuario, c._aprendio, c._via = "abre spotify", True, None
    c._web_previa = ""
    herr = [{"name": "app_abrir", "description": "", "input_schema": {}}]
    monkeypatch.setattr(c, "_herramientas_para", lambda texto, nombre: herr, raising=False)
    hechas = []
    monkeypatch.setattr(c, "_ejecutar", lambda n, a: hechas.append((n, a)) or '{"ok": true}', raising=False)
    return c, hechas


def test_empujon_cuando_solo_anuncia(monkeypatch, tmp_path):
    c, hechas = _cerebro(monkeypatch, tmp_path)
    p = Prov([("Voy a abrir Spotify.", []), ("", [pv.Llamada("1", "app_abrir", {"nombre": "Spotify"})]), ("Listo.", [])])
    perfil = cb.router.Perfil("normal", 500, 6)
    r = c._bucle(p, perfil, "abre spotify", None)
    assert r == "Listo." and hechas == [("app_abrir", {"nombre": "Spotify"})]
    assert any(m.get("texto") == afinado.EMPUJON for m in c.historial)


def test_guardia_corta_y_respuesta_final(monkeypatch, tmp_path):
    c, hechas = _cerebro(monkeypatch, tmp_path)
    llam = [pv.Llamada("1", "app_abrir", {"nombre": "X"})]
    p = Prov([("", llam)] * 3 + [("No encontré X; ¿está instalada?", [])])
    perfil = cb.router.Perfil("normal", 500, 3)
    monkeypatch.setattr(cb.router, "escalar", lambda perfil: False)
    r = c._bucle(p, perfil, "abre x", None)
    assert len(hechas) == 2  # la 3.ª idéntica se bloqueó
    bloqueada = [m for m in c.historial if m.get("rol") == "herramienta"][-1]["contenido"]
    assert "Cambia de estrategia" in json.loads(bloqueada)["error"]
    assert r == "No encontré X; ¿está instalada?" and p.vistos[-1][1] == []  # última vuelta sin herramientas
