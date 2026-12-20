"""Os dois modos de leitura contra um servidor local com Range."""
import json
import os

import netCDF4
import numpy as np
import pytest

from eta_clima_tools import catalogo, leitura, local, recorte
from eta_clima_tools.leitura import Area
from conftest import LAT, LON, valor


@pytest.fixture
def itens(servidor):
    with open(servidor["raiz"] / "stac" / "collections" / "Teste" / "items") as fh:
        return [catalogo.item_de_feature(f) for f in json.load(fh)["features"]]


def _le(path, var="pr"):
    with netCDF4.Dataset(path) as nc:
        t = netCDF4.num2date(nc["time"][:], nc["time"].units, nc["time"].calendar)
        return nc[var][:].filled(np.nan), nc["lat"][:], nc["lon"][:], t, nc["time"].calendar


def test_meta_360_day(servidor):
    p = servidor["arquivos"][("RCP4.5", 2006, 2008)]
    url = f"{servidor['base']}/data/pr/{p.name}"
    meta = leitura.carregar_meta(url, "pr")
    assert meta.chunks == (1, 20, 24) and meta.shape[0] == 3 * 360
    assert leitura.calendario(meta) == "360_day"
    sel, _ = leitura.selecao(meta, Area.ponto(-40.0, -20.0))
    assert leitura.fracao_blocos(meta, sel) == 1.0
    assert leitura.escolhe_modo(meta, sel) == "local"
    sel, _ = leitura.selecao(meta, Area.caixa(-50, -25, -40, -15), "2007-02-30", "2007-02-30")
    assert leitura.escolhe_modo(meta, sel) == "remoto"


@pytest.mark.parametrize("modo", ["remoto", "local"])
def test_recorte_ponto_junta_historico_e_rcp(servidor, itens, tmp_path, modo):
    out = recorte.recortar("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2005-12-01", "2006-01-30",
                           Area.ponto(LON[5], LAT[7]), saida=str(tmp_path / "o"), modo=modo,
                           itens=itens, pasta_local=str(tmp_path / "copias"), quiet=True)
    v, lat, lon, t, cal = _le(out[0])
    assert cal == "360_day" and v.shape == (60, 1, 1)
    assert (t[0].year, t[0].month, t[0].day) == (2005, 12, 1)
    assert (t[-1].year, t[-1].month, t[-1].day) == (2006, 1, 30)
    # dez/2005 = últimos 30 dias do histórico (1080 dias); jan/2006 = primeiros 30 do RCP
    esperado = np.concatenate([valor(np.arange(1050, 1080), 7, 5), valor(np.arange(30), 7, 5)])
    np.testing.assert_allclose(v[:, 0, 0], esperado, rtol=1e-6)
    assert (len(local.listar(str(tmp_path / "copias"))) == 2) == (modo == "local")


def test_recorte_area_remoto_e_local_iguais(servidor, itens, tmp_path):
    kw = dict(area=Area.caixa(-50, -24, -44, -18), itens=itens, quiet=True,
              pasta_local=str(tmp_path / "copias"))
    a = recorte.recortar("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2007-02-25", "2007-03-05",
                         saida=str(tmp_path / "a.nc"), modo="remoto", **kw)[0]
    b = recorte.recortar("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2007-02-25", "2007-03-05",
                         saida=str(tmp_path / "b.nc"), modo="local", **kw)[0]
    va, la, lo, ta, _ = _le(a)
    vb, *_ = _le(b)
    assert va.shape[0] == 11  # 25..30 de fevereiro + 1..5 de março
    np.testing.assert_array_equal(va, vb)
    j0 = int(np.nonzero(LAT >= -24)[0][0])
    i0 = int(np.nonzero(LON >= -50)[0][0])
    assert va[0, 0, 0] == valor(360 + 30 + 24, j0, i0)


def test_download_retoma(servidor, tmp_path):
    p = servidor["arquivos"][("Historical", 2003, 2005)]
    url = f"{servidor['base']}/data/pr/{p.name}"
    pasta = str(tmp_path / "copias")
    parte = 2**16
    destino = local.caminho_local(url, pasta)
    os.makedirs(os.path.dirname(destino))
    total = p.stat().st_size
    original = p.read_bytes()
    # simula um download interrompido: metade das partes gravadas, o resto lixo
    n = -(-total // parte)
    feitas = list(range(0, n, 2))
    buf = bytearray(b"\xff" * total)
    for i in feitas:
        buf[i * parte:(i + 1) * parte] = original[i * parte:(i + 1) * parte]
    with open(destino + ".part", "wb") as fh:
        fh.write(buf)
    nst_info = local.nst.filesystem().info(url)
    with open(destino + ".estado.json", "w") as fh:
        json.dump({"url": url, "validador": str(nst_info["ETag"]), "tamanho": total,
                   "parte": parte, "feitas": feitas}, fh)
    import hashlib
    out = local.baixar(url, sha256=hashlib.sha256(original).hexdigest(), pasta=pasta,
                       parte=parte, quiet=True)
    assert open(out, "rb").read() == original
    assert not os.path.exists(destino + ".estado.json")


def test_download_sha_errado(servidor, tmp_path):
    p = servidor["arquivos"][("Historical", 2003, 2005)]
    url = f"{servidor['base']}/data/pr/{p.name}"
    with pytest.raises(local.DownloadError, match="SHA-256"):
        local.baixar(url, sha256="0" * 64, pasta=str(tmp_path), quiet=True)
    assert not local.tem_copia(url, str(tmp_path))


def test_catalogo_por_http(servidor):
    its = catalogo.itens(servidor["stac"], "Teste", ttl=0)
    assert [(i.cenario, i.inicio) for i in its] == [("historical", 2003), ("rcp45", 2006)]
    assert its[0].ativos["pr"].sha256


def test_produto_climatico_ponta_a_ponta(servidor, itens, tmp_path):
    from eta_clima_tools import clima, servicos
    kw = dict(area=Area.ponto(LON[5], LAT[7]), itens=itens, quiet=True,
              pasta_local=str(tmp_path / "copias"), saida=str(tmp_path / "o"))
    (clim,) = servicos.produto("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2006-2008", "anual", **kw)
    c = clima.abrir(clim)
    t = np.arange(1080)
    esperado = np.mean([valor(t[k * 360:(k + 1) * 360], 7, 5).astype("f8").sum() for k in range(3)])
    assert c.attrs["climatologia"] == "2006-2008" and c.attrs["units"] == "mm"
    assert float(c.squeeze()) == pytest.approx(esperado, rel=1e-5)
    # histórico e RCP sintéticos são iguais: anomalia zero, com a referência vinda do histórico
    out = servicos.produto("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2006-2008", "mensal",
                           referencia="2003-2005", formatos=["nc", "csv"], **kw)
    a = clima.abrir(out[0])
    assert a.sizes["time"] == 12 and float(abs(a).max()) == pytest.approx(0.0, abs=1e-3)
    assert "2006-2008 menos 2003-2005" in a.attrs["long_name"]
    assert out[1].endswith(".csv")


def test_indices_ponta_a_ponta(servidor, itens, tmp_path):
    from eta_clima_tools import clima, servicos
    out = servicos.produto_indices(["Rx1day", "R95p"], "SEB-05", "HadGEM2-ES", "rcp45", "2006-2008",
                                   base="2003-2005", area=Area.ponto(LON[5], LAT[7]), itens=itens,
                                   quiet=True, pasta_local=str(tmp_path / "c"), saida=str(tmp_path / "o"))
    rx = clima.abrir(out[0])
    assert rx.sizes["time"] == 3
    # série sintética cresce no tempo: máximo no último dia de cada ano
    np.testing.assert_allclose(rx.values.ravel(), [valor(360 * k + 359, 7, 5) for k in range(3)], rtol=1e-6)
    r95 = clima.abrir(out[1])
    assert r95.attrs["periodo_base"] == "2003-2005" and r95.sizes["time"] == 3


def _sem_disco(monkeypatch, livre=10_000):
    import collections
    uso = collections.namedtuple("uso", "total used free")
    monkeypatch.setattr(local.shutil, "disk_usage", lambda p: uso(10**12, 10**12 - livre, livre))


def test_download_sem_espaco_avisa_antes(servidor, tmp_path, monkeypatch):
    p = servidor["arquivos"][("Historical", 2003, 2005)]
    url = f"{servidor['base']}/data/pr/{p.name}"
    _sem_disco(monkeypatch)
    with pytest.raises(local.SemEspaco, match="--dados"):
        local.baixar(url, pasta=str(tmp_path / "copias"), quiet=True)
    assert not os.path.exists(local.caminho_local(url, str(tmp_path / "copias")) + ".part")


def test_download_disco_cheio_no_meio(servidor, tmp_path, monkeypatch):
    p = servidor["arquivos"][("Historical", 2003, 2005)]
    url = f"{servidor['base']}/data/pr/{p.name}"
    pasta = str(tmp_path / "copias")
    chamadas = {"n": 0}
    real = local.os.fsync

    def fsync(fd):
        chamadas["n"] += 1
        if chamadas["n"] == 2:
            raise OSError(28, "No space left on device")
        real(fd)
    monkeypatch.setattr(local.os, "fsync", fsync)
    with pytest.raises(local.SemEspaco, match="continua de onde parou"):
        local.baixar(url, pasta=pasta, parte=2**16, conexoes=2, quiet=True)
    monkeypatch.setattr(local.os, "fsync", real)
    out = local.baixar(url, pasta=pasta, parte=2**16, conexoes=2, quiet=True)
    assert open(out, "rb").read() == p.read_bytes()


def test_auto_vai_para_remoto_sem_espaco(servidor, itens, tmp_path, monkeypatch):
    _sem_disco(monkeypatch)
    msgs = []
    out = recorte.recortar("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2006-01-01", "2008-12-30",
                           Area.ponto(LON[5], LAT[7]), saida=str(tmp_path / "o"), modo="auto",
                           itens=itens, pasta_local=str(tmp_path / "copias"), quiet=True,
                           log=msgs.append)
    assert "modo remoto" in msgs[0] and "sem espaço" in msgs[0]
    assert not local.listar(str(tmp_path / "copias"))
    v, *_ = _le(out[0])
    np.testing.assert_allclose(v[:, 0, 0], valor(np.arange(1080), 7, 5), rtol=1e-6)


def test_cli_dados(monkeypatch, tmp_path, capsys):
    from eta_clima_tools import cli
    monkeypatch.setattr(local, "DADOS_DIR", local.DADOS_DIR)
    assert cli.main(["cache", "--dados", str(tmp_path / "d")]) == 0
    assert str(tmp_path / "d") in capsys.readouterr().out


def test_cli_help_formatos(capsys):
    from eta_clima_tools import cli
    for args in (["--help"], ["recorte", "--help"], ["clima", "--help"], ["indices", "--help"],
                 ["conjunto", "--help"]):
        with pytest.raises(SystemExit):
            cli.main(args)
        out = capsys.readouterr().out
        assert "pnggeo" in out and "GeoTIFF" in out, args
    with pytest.raises(SystemExit):
        cli.main(["--help"])
    assert "eta-clima <comando> --help" in capsys.readouterr().out
