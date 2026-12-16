import subprocess

from lay_core import windows


def _sin_cache(monkeypatch):
    monkeypatch.setattr(windows, "_apps", {"t": 0.0, "lista": []})


def test_get_startapps_lento_usa_menu_inicio(tmp_path, monkeypatch):
    _sin_cache(monkeypatch)
    progs = tmp_path / "Microsoft/Windows/Start Menu/Programs"
    (progs / "Spotify").mkdir(parents=True)
    (progs / "Spotify" / "Spotify.lnk").write_text("x")
    (progs / "Uninstall Spotify.lnk").write_text("x")
    monkeypatch.setenv("ProgramData", str(tmp_path))
    monkeypatch.setenv("APPDATA", str(tmp_path / "nada"))

    def lento(*a, **k):
        raise subprocess.TimeoutExpired("powershell", 45)

    monkeypatch.setattr(windows, "_ps", lento)
    apps = windows.apps_instaladas()
    assert [a["nombre"] for a in apps] == ["Spotify"]
    assert apps[0]["ruta"].endswith("Spotify.lnk")
    assert windows.buscar_app("spotify")["nombre"] == "Spotify"


def test_get_startapps_normal(monkeypatch):
    _sin_cache(monkeypatch)
    monkeypatch.setattr(
        windows, "_ps", lambda *a, **k: '[{"Name":"Excel","AppID":"MSEdge!x"},{"Name":"Uninstall X","AppID":"u"}]'
    )
    assert windows.apps_instaladas() == [{"nombre": "Excel", "id": "MSEdge!x"}]
