import numpy as np
import pytest
import xarray as xr

from eta_clima_tools import indices
from eta_clima_tools.indices import IndiceError


def diaria(valores_por_ano, cal="360_day", ano0=2071, nome="pr", units="mm/dia"):
    """valores_por_ano: lista de arrays 1D (um por ano) -> DataArray (time, lat, lon) 1x2."""
    v = np.concatenate(valores_por_ano).astype("f4")
    t = xr.date_range(f"{ano0}-01-01", periods=v.size, freq="D", calendar=cal, use_cftime=True)
    dados = np.stack([v, v * 0 + 5.0], axis=-1)[:, None, :]  # 2º ponto: constante 5
    return xr.DataArray(dados, dims=("time", "lat", "lon"),
                        coords={"time": t, "lat": [-20.0], "lon": [-45.0, -44.0]},
                        name=nome, attrs={"units": units})


def ano_chuva():
    v = np.zeros(360)
    v[10:17] = 2.0      # 7 dias chuvosos seguidos
    v[100] = 50.0       # maior chuva em 1 dia
    v[200:205] = [10, 10, 10, 10, 30]
    return v


def test_indices_de_chuva_360_day():
    da = diaria([ano_chuva(), ano_chuva()])
    v = lambda nome: indices.calcular(nome, da).values[:, 0, 0]  # noqa: E731
    np.testing.assert_array_equal(v("CWD"), [7, 7])
    # maior seca: do dia 205 ao fim do ano (155 dias)
    np.testing.assert_array_equal(v("CDD"), [155, 155])
    np.testing.assert_array_equal(v("Rx1day"), [50, 50])
    np.testing.assert_array_equal(v("Rx5day"), [70, 70])
    np.testing.assert_array_equal(v("R20mm"), [2, 2])
    np.testing.assert_allclose(v("PRCPTOT"), [14 + 50 + 70] * 2)
    # ponto constante 5 mm: nunca seco, sempre chuvoso
    c = indices.calcular("CDD", da).values[:, 0, 1]
    np.testing.assert_array_equal(c, [0, 0])
    assert indices.calcular("CWD", da).values[0, 0, 1] == 360


def test_r95p_usa_base():
    base = diaria([np.arange(360) % 100 + 1.0])  # chuvoso todo dia, de 1 a 100 mm
    fut = diaria([np.full(360, 99.5)])
    r = indices.calcular("R95p", fut, base)
    p95 = np.percentile(np.arange(360) % 100 + 1.0, 95)
    assert p95 < 99.5
    assert float(r.values[0, 0, 0]) == pytest.approx(360 * 99.5)
    assert r.attrs["periodo_base"] == "2071-2071"
    with pytest.raises(IndiceError):
        indices.calcular("R95p", fut)


def test_txx_tnn_e_unidades():
    v = np.full(360, 20.0)
    v[50] = 35.0
    da = diaria([v], nome="tasmax", units="grau Celsius")
    assert float(indices.calcular("TXx", da).values[0, 0, 0]) == 35.0
    k = diaria([v + 273.15], nome="tasmax", units="K")
    assert float(indices.calcular("TXx", k).values[0, 0, 0]) == pytest.approx(35.0)
    assert float(indices.calcular("TNn", da).values[0, 0, 0]) == 20.0


def test_tx90p_e_tn10p():
    rng = np.random.default_rng(0)
    base = diaria([rng.normal(25, 2, 360) for _ in range(10)], nome="tasmax", units="grau Celsius")
    quente = diaria([np.full(360, 40.0)], nome="tasmax", units="grau Celsius", ano0=2081)
    tipico = diaria([rng.normal(25, 2, 360)], nome="tasmax", units="grau Celsius", ano0=2081)
    assert float(indices.calcular("TX90p", quente, base).values[0, 0, 0]) == 100.0
    assert 3 < float(indices.calcular("TX90p", tipico, base).values[0, 0, 0]) < 20
    frio = diaria([np.full(360, 5.0)], nome="tasmin", units="grau Celsius", ano0=2081)
    basen = base.copy()
    basen.name = "tasmin"
    assert float(indices.calcular("TN10p", frio, basen).values[0, 0, 0]) == 100.0


def test_calendario_padrao_e_ano_incompleto():
    v = np.zeros(365 + 100)
    v[[10, 400]] = 30.0
    da = diaria([v], cal="standard", ano0=2071)
    r = indices.calcular("R20mm", da)
    assert r.sizes["time"] == 1 and r.values[0, 0, 0] == 1  # 2072 incompleto: descartado


def test_nome_e_variavel():
    assert indices.variavel_de("tx90p") == "tasmax"
    with pytest.raises(IndiceError):
        indices.variavel_de("SU25")
