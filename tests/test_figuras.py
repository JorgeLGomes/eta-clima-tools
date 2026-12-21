"""Escalas do SisMOM nos PNG do Eta CMIP5."""
import pytest
from netcdf_subset_tools import paletas
from netcdf_subset_tools import subset as nst

from eta_clima_tools import figuras


@pytest.mark.parametrize("nome, unid, base, valor, esperado", [
    ("pr", "kg m-2 s-1", "besm_pr", 1 / 86400, 1.0),
    ("pr", "mm/day", "besm_pr", 5.0, 5.0),
    ("pr", "mm", "pr_acum", 120.0, 120.0),
    ("tas", "K", "eta_tas", 300.0, 26.85),
    ("tasmax", "degC", "eta_tas", 30.0, 30.0),
    ("psl", "Pa", "eta_psl", 101300.0, 1013.0),
    ("sfcWind", "m s-1", "eta_vento10m", 3.0, 3.0),
    ("huss", "kg kg-1", "besm_huss", 0.012, 12.0),
    ("pr_media", "mm", "pr_acum", 10.0, 10.0),
])
def test_escala(nome, unid, base, valor, esperado):
    e = figuras.escala(nome, unid)
    assert e.niveis == paletas.ESCALAS[base].niveis and e.cores == paletas.ESCALAS[base].cores
    assert float(e.converter(valor)) == pytest.approx(esperado)


@pytest.mark.parametrize("nome, unid, ln", [
    ("tas", "K", "anomalia absoluta de tas: 2071-2099 menos 1981-2005"),
    ("pr", "%", ""),
    ("pr_desvio", "mm", ""),
    ("CDD", "dias", ""),
    ("rsds", "W m-2", ""),
    ("tas", "unidade estranha", ""),
])
def test_sem_escala(nome, unid, ln):
    assert figuras.escala(nome, unid, ln) is None


def test_png_usa_a_escala(tmp_path, monkeypatch):
    pytest.importorskip("matplotlib")  # extra [mapas]; o CI instala
    import netCDF4
    import numpy as np
    p = tmp_path / "tas.nc"
    with netCDF4.Dataset(p, "w") as nc:
        for d, n in (("time", 1), ("lat", 5), ("lon", 6)):
            nc.createDimension(d, n)
        t = nc.createVariable("time", "f8", ("time",))
        t.units, t[:] = "days since 2071-01-01", [0]
        la = nc.createVariable("lat", "f8", ("lat",))
        la.units, la[:] = "degrees_north", np.linspace(-25, -21, 5)
        lo = nc.createVariable("lon", "f8", ("lon",))
        lo.units, lo[:] = "degrees_east", np.linspace(-48, -43, 6)
        v = nc.createVariable("tas", "f4", ("time", "lat", "lon"))
        v.units, v[:] = "K", np.full((1, 5, 6), 295.0)
    usadas = []
    original = nst._escala
    with figuras.paletas_sismom():
        interna = nst._escala
        monkeypatch.setattr(figuras, "_escala_campo",
                            lambda f: usadas.append(f.name) or figuras.escala(f.name, f.units or ""))
        out = nst.convert(str(p), ["png"], out_dir=str(tmp_path), var="tas")
        assert nst._escala is interna
    assert nst._escala is original
    assert usadas and out and out[0].endswith(".png")


def test_interpolar_liga_o_png_interpolado(monkeypatch):
    monkeypatch.setattr(nst, "PNG_INTERPOLADO", False)
    figuras.interpolar(True)
    assert nst.PNG_INTERPOLADO is True
    figuras.interpolar(False)
    assert nst.PNG_INTERPOLADO is False


def test_opcao_interpolar_nos_comandos_com_formatos():
    from eta_clima_tools.cli import parser
    a = parser().parse_args(["recorte", "-v", "pr", "-d", "SAM-20", "-g", "Eta-BESM", "-c", "rcp45",
                             "-i", "2071", "-f", "2071", "-F", "png", "--interpolar"])
    assert a.interpolar
