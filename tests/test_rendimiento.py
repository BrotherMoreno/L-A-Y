"""LAY en una laptop de 8 GB: modo ligero automático, medidor de consumo y entrenamiento sin derrochar RAM."""

import tracemalloc

from lay_core import config, ia_local, sistema


def test_modo_ligero_automatico_y_forzado(monkeypatch):
    monkeypatch.setattr(config, "ram_total_gb", lambda: 7.8)
    monkeypatch.setitem(config.CONFIG.rendimiento, "ligero", None)
    assert config.modo_ligero()
    monkeypatch.setattr(config, "ram_total_gb", lambda: 16)
    assert not config.modo_ligero()
    monkeypatch.setitem(config.CONFIG.rendimiento, "ligero", True)
    assert config.modo_ligero()


def test_8gb_usa_modelo_liviano_a_diario():
    r = ia_local.recomendar({"ram_gb": 8, "vram_gb": 0})
    assert r["modelos"]["rapido"] == "qwen2.5:1.5b" and r["modelos"]["normal"] == "qwen2.5:1.5b"


def test_medidor_de_consumo():
    c = sistema.consumo_lay()
    assert c["total_mb"] > 0 and c["ram_pc_gb"] > 0 and isinstance(c["procesos"], dict)


def test_reentrenar_no_arma_matrices_gigantes():
    from lay_core.nucleo import datos, modelo

    ej = datos.generar(n_por_intencion=60)
    tracemalloc.start()
    m = modelo.entrenar(ej, epocas=3)
    _, pico = tracemalloc.get_traced_memory()
    tracemalloc.stop()
    assert pico < 80e6, f"pico {pico / 1e6:.0f} MB"  # antes: ~330 MB con 10 mil frases
    assert len(m.etiquetas) == len(datos.P)
