import numpy as np
import pytest
import xarray as xr

from eta_clima_tools import clima, servicos


def diaria(cal, ano0, anos, valor, nome="pr", units="mm/dia"):
    t = xr.date_range(f"{ano0}-01-01", f"{ano0 + anos}-01-01", freq="D", calendar=cal,
                      use_cftime=True, inclusive="left")
    v = np.full((t.size, 2, 3), valor, "f4")
    return xr.DataArray(v, dims=("time", "lat", "lon"),
                        coords={"time": t, "lat": [-20.0, -19.0], "lon": [-45.0, -44.0, -43.0]},
                        name=nome, attrs={"units": units, "long_name": "Precipitation"})


def gcm_falso(cal, ref, fut):
    def recortar(v, ini, fim):
        a0, a1 = int(ini), int(fim)
        return diaria(cal, a0, a1 - a0 + 1, fut if a0 > 2005 else ref, nome=v)
    return recortar


def test_conjunto_calendarios_diferentes(tmp_path):
    # chuva diária: 2 mm na referência; no futuro 3, 2.5 e 1.5 mm conforme o GCM
    gcms = {"Eta-HadGEM2-ES": ("360_day", 3.0), "Eta-BESM": ("standard", 2.5), "Eta-MIROC5": ("standard", 1.5)}
    membros = {g: servicos.campo_simulacao("pr", "SAM-20", g, "rcp85", "2071-2072", "mensal", None,
                                     "1981-1982", "percentual", recortar=gcm_falso(cal, 2.0, f))
               for g, (cal, f) in gcms.items()}
    ds = clima.conjunto(membros, anomalia=True)
    med = ds["pr_media"].values
    assert ds["pr_media"].sizes["time"] == 12
    np.testing.assert_allclose(med[0], (50 + 25 - 25) / 3, rtol=1e-5)  # janeiro
    np.testing.assert_allclose(ds["pr_concordancia"].values[0], 200 / 3, rtol=1e-5)
    np.testing.assert_allclose(ds["pr_max"].values[0], 50, rtol=1e-5)
    assert ds.attrs["n_membros"] == 3 and ds["pr_concordancia"].attrs["units"] == "%"
    p = clima.gravar(ds, str(tmp_path / "c.nc"))
    lido = clima.abrir_ds(p)
    assert {"pr_media", "pr_desvio", "pr_min", "pr_max", "pr_concordancia"} <= set(lido.data_vars)
    lido.close()


def test_conjunto_de_indice():
    membros = {g: servicos.campo_simulacao("Rx1day", "SAM-20", g, "rcp85", "2071-2072",
                                     recortar=gcm_falso(cal, 2.0, f))
               for g, (cal, f) in {"A": ("360_day", 10.0), "B": ("standard", 20.0)}.items()}
    ds = clima.conjunto(membros)
    assert float(ds["Rx1day_media"][0, 0, 0]) == 15.0
    assert "Rx1day_concordancia" not in ds


def test_conjunto_erros():
    a = clima.climatologia(diaria("standard", 2071, 1, 1.0), "mensal")
    b = clima.climatologia(diaria("standard", 2071, 1, 1.0), "anual")
    with pytest.raises(clima.ClimaError, match="pelo menos 2"):
        clima.conjunto({"A": a})
    with pytest.raises(clima.ClimaError, match="diferentes"):
        clima.conjunto({"A": a, "B": b})
    c = a.assign_coords(lat=[-10.0, -9.0])
    with pytest.raises(clima.ClimaError, match="grade"):
        clima.conjunto({"A": a, "C": c})


def test_produto_registra_os_membros(tmp_path, monkeypatch):
    """O arquivo do conjunto diz quais simulações e modelos forçantes entraram."""
    import netCDF4

    from eta_clima_tools import catalogo, recorte

    def item(g, cen, a0, a1):
        return catalogo.Item(f"{g}_{cen}_{a0}", "SAM-20", g, cen, a0, a1, (),
                             {"pr": catalogo.Ativo("pr", f"/x/pr_{g}_{cen}.nc", 1)})
    itens = [item(g, c, a0, a1) for g in ("BESM", "CanESM2", "MIROC5")
             for c, a0, a1 in (("historical", 1961, 2005), ("rcp45", 2006, 2099))]
    fut = {"BESM": 2.5, "CanESM2": 3.0, "MIROC5": 1.5}

    def recortar_falso(v, dominio, g, cenario, ini, fim, saida, **kw):
        import os
        os.makedirs(saida, exist_ok=True)
        a0, a1 = int(ini), int(fim)
        da = diaria("standard", a0, a1 - a0 + 1, fut[g] if a0 > 2005 else 2.0, nome=v)
        p = os.path.join(saida, f"{v}_{a0}.nc")
        clima.gravar(da, p)
        return [p]
    monkeypatch.setattr(recorte, "recortar", recortar_falso)
    out = servicos.produto_conjunto("pr", "SAM-20", "rcp45", "2041-2042", ["Eta-BESM", "MIROC5"],
                                    freq="anual", referencia="1981-1982", saida=str(tmp_path),
                                    itens=itens, quiet=True)
    assert "conjunto-Eta-BESM-MIROC5_rcp45" in out[0]
    with netCDF4.Dataset(out[0]) as nc:
        assert nc.membros == "Eta-BESM, Eta-MIROC5"
        assert nc.modelos_forcantes == "BESM, MIROC5" and nc.n_membros == 2
        assert "BESM, MIROC5" in nc.source and nc.periodo_referencia == "1981-1982"
        assert nc["pr_media"].membros == "Eta-BESM, Eta-MIROC5"
