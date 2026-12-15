"""Inspector de apps (idea de REA): tecnología, perfil, ficha para la IA y control profundo."""

import struct

import pytest

from lay_core import inspector


@pytest.fixture(autouse=True)
def carpeta(tmp_path, monkeypatch):
    monkeypatch.setattr(inspector, "CARPETA", tmp_path / "apps")


def exe_pe(ruta, dotnet: bool):
    """Un .exe mínimo con cabecera PE32+; con dotnet=True declara el directorio CLR (n.º 14)."""
    cab = bytearray(4096)
    cab[:2] = b"MZ"
    struct.pack_into("<I", cab, 0x3C, 0x80)
    cab[0x80:0x84] = b"PE\0\0"
    opt = 0x80 + 24
    struct.pack_into("<H", cab, opt, 0x20B)
    if dotnet:
        struct.pack_into("<II", cab, opt + 112 + 14 * 8, 0x2008, 0x48)
    ruta.write_bytes(bytes(cab))
    return ruta


@pytest.mark.parametrize(
    "archivos,esperado",
    [
        (["resources/app.asar"], "electron"),
        (["libcef.dll"], "cef"),
        (["Qt6Core.dll"], "qt"),
        (["WebView2Loader.dll"], "webview2"),
        ([], "win32"),
    ],
)
def test_tecnologia_por_sus_archivos(tmp_path, archivos, esperado):
    for a in archivos:
        (tmp_path / a).parent.mkdir(parents=True, exist_ok=True)
        (tmp_path / a).write_text("x")
    exe = exe_pe(tmp_path / "App.exe", dotnet=False)
    assert inspector.tecnologia(exe)["tipo"] == esperado


def test_dotnet_por_la_cabecera_del_exe(tmp_path):
    assert inspector.es_dotnet(exe_pe(tmp_path / "a.exe", dotnet=True))
    assert not inspector.es_dotnet(exe_pe(tmp_path / "b.exe", dotnet=False))
    assert inspector.tecnologia(tmp_path / "a.exe")["tipo"] == "dotnet"
    (tmp_path / "c.exe").write_bytes(b"no soy un exe")
    assert not inspector.es_dotnet(tmp_path / "c.exe")


def test_store_por_su_carpeta(tmp_path):
    exe = tmp_path / "WindowsApps" / "SpotifyAB" / "Spotify.exe"
    exe.parent.mkdir(parents=True)
    exe.write_text("x")
    assert inspector.tecnologia(exe)["tipo"] == "store"


def test_inspeccionar_guarda_perfil_y_ficha(tmp_path, monkeypatch):
    (tmp_path / "libcef.dll").write_text("x")
    exe = exe_pe(tmp_path / "Spotify.exe", dotnet=False)
    monkeypatch.setattr(
        inspector, "localizar", lambda app: {"exe": str(exe), "abierta": False, "proceso": "Spotify.exe"}
    )
    monkeypatch.setattr(inspector, "protocolos", lambda e: ["spotify:"])
    p = inspector.inspeccionar("Spotify")
    assert p["tecnologia"] == "cef" and p["control_profundo"] and p["protocolos"] == ["spotify:"]
    assert any("spotify:" in x for x in p["como_controlarla"])
    assert inspector.perfiles()["apps"][0]["app"] == "Spotify"
    assert "Chromium embebido" in inspector.resumen("spotify")
    assert inspector.apps_mencionadas("pon algo en spotify por favor") == ["spotify"]


def test_app_no_encontrada(monkeypatch):
    monkeypatch.setattr(inspector, "localizar", lambda app: {})
    assert "error" in inspector.inspeccionar("noexiste")


def test_control_profundo_pide_confirmacion_si_hay_que_cerrarla(tmp_path, monkeypatch):
    import psutil

    from lay_core import navegador

    inspector.guardar(
        {"app": "Discord", "exe": str(tmp_path / "Discord.exe"), "control_profundo": True, "tecnologia": "electron"}
    )

    class Proc:
        info = {"exe": str(tmp_path / "Discord.exe")}

    monkeypatch.setattr(psutil, "process_iter", lambda attrs=None: [Proc()])
    monkeypatch.setattr(navegador, "_puerto_abierto", lambda p: False)
    r = inspector.abrir_con_control("Discord")
    assert r["requiere_confirmacion"]  # cerrar una app abierta podría perder algo sin guardar


def test_win32_no_tiene_control_profundo():
    inspector.guardar({"app": "Bloc", "exe": "x.exe", "control_profundo": False, "tecnologia": "win32"})
    assert "error" in inspector.abrir_con_control("Bloc")


def test_ruta_de_appid(tmp_path, monkeypatch):
    exe = tmp_path / "Spotify" / "Spotify.exe"
    exe.parent.mkdir()
    exe.write_text("x")
    monkeypatch.setenv("ProgramW6432", str(tmp_path))
    assert inspector.ruta_de_appid("{6D809377-6AF0-444B-8957-A3773F02200E}" + "/Spotify/Spotify.exe") == str(exe)
    assert inspector.ruta_de_appid("Microsoft.WindowsCalculator_8wekyb3d8bbwe!App") is None


def test_nucleo_entiende_inspeccionar():
    from lay_core import nucleo

    for frase, app in [
        ("inspecciona spotify", "spotify"),
        ("aprende a usar revit", "revit"),
        ("qué tecnología usa discord", "discord"),
    ]:
        ll, _ = nucleo.plan(nucleo.entender(frase))
        assert ll == [("app_inspeccionar", {"app": app})]
