import cftime
import numpy as np
import pytest
import xarray as xr

from eta_clima_tools import clima


def serie(cal="360_day", anos=(2071, 2073), valor=1.0, nome="pr", units="mm/dia"):
    t = xr.date_range(f"{anos[0]}-01-01", f"{anos[1] + 1}-01-01", freq="D", calendar=cal,
                      use_cftime=True, inclusive="left")
    da = xr.DataArray(np.full((t.size, 2, 3), valor, "f4"), dims=("time", "lat", "lon"),
                      coords={"time": t, "lat": [-20.0, -19.0], "lon": [-45.0, -44.0, -43.0]},
                      name=nome, attrs={"units": units, "long_name": "Precipitation"})
    return da


def test_mensal_soma_360_day():
    m = clima.agregar(serie(), "mensal")
    assert m.sizes["time"] == 36 and float(m[1, 0, 0]) == 30.0  # fevereiro com 30 dias
    assert m.attrs["units"] == "mm" and "sum" in m.attrs["cell_methods"]


def test_mensal_soma_padrao_respeita_dias():
    m = clima.agregar(serie("standard", (2071, 2072)), "mensal")
    assert float(m[1, 0, 0]) == 28.0 and float(m[13, 0, 0]) == 29.0


def test_sazonal_descarta_djf_incompleto():
    s = clima.agregar(serie(), "sazonal")
    meses = [t.month for t in s.indexes["time"]]
    # o DJF de dez/2070 e o de dez/2073 ficam de fora: 3 anos x 4 estações - 1
    assert meses[0] == 3 and len(meses) == 11
    assert float(s[0, 0, 0]) == 90.0


def test_media_para_temperatura():
    a = clima.agregar(serie(valor=25.0, nome="tas", units="grau Celsius"), "anual")
    assert a.sizes["time"] == 3 and float(a[0, 0, 0]) == 25.0 and a.attrs["units"] == "grau Celsius"


def test_climatologia_mensal_e_limites(tmp_path):
    c = clima.climatologia(serie(), "mensal")
    assert c.sizes["time"] == 12 and c.attrs["climatologia"] == "2071-2073"
    assert float(c[1, 0, 0]) == 30.0
    p = clima.gravar(c, str(tmp_path / "c.nc"))
    ds = clima.abrir_ds(p)
    b = ds["climatology_bounds"].values
    assert b[0][0] == cftime.datetime(2071, 1, 1, calendar="360_day")
    assert b[0][1] == cftime.datetime(2073, 2, 1, calendar="360_day")
    ds.close()


def test_climatologia_sazonal_rotulos():
    c = clima.climatologia(serie(), "sazonal")
    assert list(c["estacao"].values) == ["MAM", "JJA", "SON", "DJF"]
    assert c.attrs["climatologia"] == "2071-2073"


def test_anomalias():
    ref = clima.climatologia(serie(anos=(1981, 1983), valor=2.0), "anual")
    fut = clima.climatologia(serie(anos=(2071, 2073), valor=3.0), "anual")
    a = clima.anomalia(fut, ref)
    p = clima.anomalia(fut, ref, "percentual")
    assert float(a[0, 0, 0]) == pytest.approx(360.0) and a.attrs["units"] == "mm"
    assert float(p[0, 0, 0]) == pytest.approx(50.0) and p.attrs["units"] == "%"


def test_anomalia_frequencias_diferentes():
    with pytest.raises(clima.ClimaError):
        clima.anomalia(clima.climatologia(serie(), "mensal"), clima.climatologia(serie(), "anual"))
