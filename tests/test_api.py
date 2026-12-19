import io
import json
import zipfile

import netCDF4
import numpy as np
import pytest

fastapi = pytest.importorskip("fastapi")
from fastapi.testclient import TestClient  # noqa: E402

from eta_clima_tools import api, catalogo  # noqa: E402
from conftest import LAT, LON, valor  # noqa: E402


@pytest.fixture
def cliente(servidor, monkeypatch):
    with open(servidor["raiz"] / "stac" / "collections" / "Teste" / "items") as fh:
        itens = [catalogo.item_de_feature(f) for f in json.load(fh)["features"]]
    monkeypatch.setattr(api, "_itens", lambda: itens)
    return TestClient(api.app)


def test_simulacoes_e_variaveis(cliente):
    r = cliente.get("/simulacoes").json()
    assert {x["simulacao"] for x in r} == {"Eta-HadGEM2-ES"}
    assert {x["cenario"] for x in r} == {"historical", "rcp45"}
    v = cliente.get("/simulacoes/SEB-05/Eta-HadGEM2-ES/rcp45/variaveis").json()
    assert v["variaveis"] == ["pr"] and "CDD" in v["indices_etccdi"]
    assert cliente.get("/simulacoes/SEB-05/Eta-BESM/rcp45/variaveis").status_code == 404


def test_recorte_ponto_nc(cliente, tmp_path):
    q = f"inicio=2005-12-29&fim=2006-01-02&ponto={LON[5]},{LAT[7]}"
    est = cliente.get(f"/recorte/SEB-05/Eta-HadGEM2-ES/rcp45/pr?{q}&dry_run=true").json()
    assert est["arquivos"] == 2 and est["modo"] == "remoto" and est["bytes_a_ler"] > 0
    r = cliente.get(f"/recorte/SEB-05/Eta-HadGEM2-ES/rcp45/pr?{q}")
    assert r.status_code == 200 and "Eta-HadGEM2-ES" in r.headers["content-disposition"]
    p = tmp_path / "r.nc"
    p.write_bytes(r.content)
    with netCDF4.Dataset(p) as nc:
        v = nc["pr"][:, 0, 0]
    esperado = np.concatenate([valor(np.arange(1078, 1080), 7, 5), valor(np.arange(2), 7, 5)])
    np.testing.assert_allclose(v, esperado, rtol=1e-6)


def test_varios_formatos_em_zip(cliente):
    r = cliente.get("/recorte/SEB-05/HadGEM2-ES/rcp45/pr?inicio=2007-02-29&fim=2007-02-30"
                    "&bbox=-50,-24,-44,-18&formato=nc,csv")
    assert r.status_code == 200 and r.headers["content-type"] == "application/zip"
    nomes = zipfile.ZipFile(io.BytesIO(r.content)).namelist()
    assert any(n.endswith(".nc") for n in nomes) and any(n.endswith(".csv") for n in nomes)


def test_limite_de_bytes(cliente, monkeypatch):
    monkeypatch.setattr(api, "MAX_BYTES", 1000)
    r = cliente.get("/recorte/SEB-05/Eta-HadGEM2-ES/rcp45/pr?inicio=2006&fim=2008&ponto=-40,-20")
    assert r.status_code == 413 and "limite" in r.json()["detail"]


def test_clima_e_indices(cliente, tmp_path):
    r = cliente.get("/clima/SEB-05/Eta-HadGEM2-ES/rcp45/pr?periodo=2006-2008&referencia=2003-2005"
                    f"&freq=anual&ponto={LON[5]},{LAT[7]}")
    assert r.status_code == 200
    p = tmp_path / "c.nc"
    p.write_bytes(r.content)
    with netCDF4.Dataset(p) as nc:
        assert abs(float(nc["pr"][:].max())) < 1e-2  # histórico e RCP sintéticos iguais
    r = cliente.get(f"/indices/SEB-05/Eta-HadGEM2-ES/rcp45/Rx1day?periodo=2006-2008&ponto={LON[5]},{LAT[7]}")
    assert r.status_code == 200 and "Rx1day_SEB-05_Eta-HadGEM2-ES" in r.headers["content-disposition"]


@pytest.mark.parametrize("url", [
    "/recorte/SEB-05/Eta-HadGEM2-ES/rcp45/pr?inicio=2006&fim=2006&bbox=1,2,3",
    "/recorte/SEB-05/Eta-HadGEM2-ES/rcp45/pr?inicio=2006&fim=2006&formato=xyz",
    "/recorte/SEB-05/Eta-HadGEM2-ES/rcp45/pr?inicio=2006-02-31&fim=2006-03-01",
    "/indices/SEB-05/Eta-HadGEM2-ES/rcp45/SU25?periodo=2006-2008",
    "/clima/SEB-05/Eta-HadGEM2-ES/rcp45/pr?periodo=2006",
    "/conjunto/SEB-05/rcp45/pr?periodo=2006-2006&dry_run=false",
])
def test_erros_400(cliente, url):
    r = cliente.get(url)
    assert r.status_code == 400, r.text
