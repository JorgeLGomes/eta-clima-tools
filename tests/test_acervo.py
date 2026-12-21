"""Leitura direta do acervo em disco do INPE (sem baixar e sem rede)."""
import os
import shutil

import netCDF4
import numpy as np
import pytest

from eta_clima_tools import acervo, catalogo, cli, local, recorte
from eta_clima_tools.acervo import AcervoError
from eta_clima_tools.leitura import Area
from conftest import LAT, LON, cria_nc, valor


@pytest.fixture
def pasta(servidor, tmp_path, monkeypatch):
    """Acervo como o /dados/grpeta/Public/daily/CMIP5: uma pasta por variável."""
    raiz = tmp_path / "CMIP5"
    for p in servidor["arquivos"].values():
        d = raiz / "pr"
        d.mkdir(parents=True, exist_ok=True)
        shutil.copy(p, d / p.name)
    (raiz / "SSTs").mkdir()
    (raiz / "SSTs" / "tos_Omon_CanESM2_historical_r1i1p1_185001-200512.nc").write_bytes(b"x")
    monkeypatch.setenv("ETA_CLIMA_ACERVO", str(raiz))
    # nada pode vir da rede nem ser baixado
    monkeypatch.setattr(catalogo, "features", lambda *a, **k: pytest.fail("consultou o STAC"))
    monkeypatch.setattr(local, "baixar", lambda *a, **k: pytest.fail("tentou baixar"))
    return raiz


@pytest.mark.parametrize("nome, esperado", [
    ("pr_SAM-20_CCCma-CanESM2_rcp45_r1i1p1_INPE-Eta_v1_day_2071010100-2099123100.nc",
     ("pr", "SAM-20", "CanESM2", "rcp45", 2071, 2099)),
    ("tasmax_SEB-05_INPE-Eta-HadGEM2-ES_RCP8.5_r1i1p1_INPE-Eta_v1_day_2006010100-2040123000.nc",
     ("tasmax", "SEB-05", "HadGEM2-ES", "rcp85", 2006, 2040)),
    ("tas_SAM-20_MIROC-MIROC5_historical_r1i1p1_INPE-Eta_v1_day_1961010100-2005123100.nc",
     ("tas", "SAM-20", "MIROC5", "historical", 1961, 2005)),
    ("SST_1x1_HadGEM2-ES_rcp85_203801_208501_nova_filled.nc", None),
])
def test_parse_nome(nome, esperado):
    assert acervo.parse_nome(nome) == esperado


def test_raiz(tmp_path, monkeypatch):
    monkeypatch.setenv("ETA_CLIMA_ACERVO", "nenhum")
    assert acervo.raiz() is None
    monkeypatch.setenv("ETA_CLIMA_ACERVO", str(tmp_path))
    assert acervo.raiz() == str(tmp_path)
    acervo.usar("nenhum")  # --acervo nenhum vence a variável de ambiente
    assert acervo.raiz() is None
    acervo.usar(str(tmp_path / "nao_existe"))
    with pytest.raises(AcervoError):
        acervo.raiz()


def test_caminhos_padrao(tmp_path, monkeypatch):
    monkeypatch.delenv("ETA_CLIMA_ACERVO")
    monkeypatch.setattr(acervo, "PADRAO", (str(tmp_path / "pesq"), str(tmp_path)))
    assert acervo.raiz() == str(tmp_path)


def test_catalogo_do_disco(pasta):
    its = catalogo.itens()
    assert [(i.dominio, i.gcm, i.cenario, i.inicio, i.fim) for i in its] == [
        ("SEB-05", "HadGEM2-ES", "historical", 2003, 2005), ("SEB-05", "HadGEM2-ES", "rcp45", 2006, 2008)]
    a = its[0].ativos["pr"]
    assert a.href.startswith(str(pasta)) and a.tamanho > 0
    idx = acervo.indice()
    assert [p.split("/")[-1] for p in idx["ignorados"]] == ["tos_Omon_CanESM2_historical_r1i1p1_185001-200512.nc"]


def test_recorte_do_disco_igual_ao_remoto(pasta, servidor, tmp_path):
    area = Area.ponto(LON[5], LAT[7])
    out = recorte.recortar("pr", "SEB-05", "Eta-HadGEM2-ES", "rcp45", "2005-12-01", "2006-01-30",
                           area, saida=str(tmp_path / "o"), quiet=True,
                           pasta_local=str(tmp_path / "copias"))
    with netCDF4.Dataset(out[0]) as nc:
        v = nc["pr"][:, 0, 0]
        assert nc["time"].calendar == "360_day"
        assert str(pasta) in nc.source_url
    esperado = np.concatenate([valor(np.arange(1050, 1080), 7, 5), valor(np.arange(30), 7, 5)])
    np.testing.assert_allclose(v, esperado, rtol=1e-6)
    assert local.listar(str(tmp_path / "copias")) == []  # nenhuma cópia


def test_plano_disco_ignora_modo(pasta):
    plano = recorte.planejar("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2007-01-01", "2007-01-05",
                             Area.caixa(-50, -24, -44, -18), modo="remoto")
    assert [m for *_, m in plano] == ["disco"]


def test_indice_em_cache(pasta):
    assert len(acervo.indice()["arquivos"]) == 2
    nome = "pr_SEB-05_INPE-Eta-HadGEM2-ES_RCP4.5_r1i1p1_INPE-Eta_v1_day_2009010100-2010123100.nc"
    cria_nc(str(pasta / nome), "pr", "360_day", 2009, 2010)
    assert len(acervo.indice()["arquivos"]) == 2          # lista em cache
    assert len(acervo.indice(refazer=True)["arquivos"]) == 3


def test_sem_arquivos_no_padrao(tmp_path, monkeypatch):
    monkeypatch.setenv("ETA_CLIMA_ACERVO", str(tmp_path))
    with pytest.raises(AcervoError, match="nenhum NetCDF"):
        catalogo.itens()


def test_cli(pasta, capsys, tmp_path):
    assert cli.main(["acervo"]) == 0
    out = capsys.readouterr().out
    assert str(pasta) in out and "Eta-HadGEM2-ES" in out and "1 .nc fora do padrão" in out
    assert cli.main(["baixar", "-v", "pr", "-d", "SEB-05", "-g", "HadGEM2-ES", "-c", "rcp45",
                     "-i", "2007", "-f", "2007"]) == 0
    assert "nada a baixar" in capsys.readouterr().out
    assert cli.main(["info", "-v", "pr", "-d", "SEB-05", "-g", "HadGEM2-ES", "-c", "rcp45",
                     "-p", "2007"]) == 0
    assert "lido direto do disco" in capsys.readouterr().out
    assert cli.main(["acervo", "--acervo", "nenhum"]) == 1


def test_nomes_reais_do_acervo(tmp_path, monkeypatch):
    """Os 1253 nomes de /dados/grpeta/Public/daily/CMIP5 (listagem de 2026-12-21)."""
    nomes = open(os.path.join(os.path.dirname(__file__), "dados", "acervo_nomes.txt")).read().split()
    assert len(nomes) == 1253 and all(acervo.parse_nome(n) for n in nomes)
    for n in nomes:
        d = tmp_path / n.split("_", 1)[0]
        d.mkdir(exist_ok=True)
        (d / n).touch()
    monkeypatch.setenv("ETA_CLIMA_ACERVO", str(tmp_path))
    combos = catalogo.combinacoes(catalogo.itens())
    assert len(combos) == 15
    assert {g for _, g, _ in combos} == {"BESM", "CanESM2", "HadGEM2-ES", "MIROC5"}
    arqs = catalogo.arquivos(catalogo.itens(), "pr", "SAM-20", "Eta-BESM", "rcp45", 1991, 2050)
    assert [a.nome[-24:-3] for a in arqs] == ["1961010100-2005123100", "2006010100-2040123100",
                                             "2041010100-2070123100"]
    assert all(a.href.startswith(str(tmp_path / "pr")) for a in arqs)


def test_acervo_desliga_trava_do_hdf5(pasta, monkeypatch):
    monkeypatch.delenv("HDF5_USE_FILE_LOCKING", raising=False)
    assert acervo.raiz() == str(pasta)
    assert os.environ["HDF5_USE_FILE_LOCKING"] == "FALSE"
    monkeypatch.setenv("HDF5_USE_FILE_LOCKING", "TRUE")  # quem definiu mantém
    acervo.raiz()
    assert os.environ["HDF5_USE_FILE_LOCKING"] == "TRUE"


def test_recorte_mostra_cada_etapa(pasta, tmp_path):
    msgs = []
    recorte.recortar("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2007-01-01", "2007-01-05",
                     Area.caixa(-50, -24, -44, -18), saida=str(tmp_path / "o"), quiet=True,
                     log=msgs.append)
    assert "lendo os metadados" in msgs[0] and "lido do acervo" in msgs[1]


def test_ctrl_c_diz_onde_parou(monkeypatch, capsys):
    def trava(a):
        raise KeyboardInterrupt
    monkeypatch.setattr(cli, "cmd_acervo", trava)
    assert cli.main(["acervo"]) == 130
    assert "parou em cli.py" in capsys.readouterr().err


def test_responde(tmp_path):
    ok = tmp_path / "ok.nc"
    ok.write_bytes(b"\x89HDF")
    assert acervo.responde(str(ok), 5)
    parado = tmp_path / "parado.nc"
    os.mkfifo(parado)  # abrir um FIFO sem escritor fica parado, como o NFS lento
    assert not acervo.responde(str(parado), 0.2)
    assert not acervo.responde(str(parado), 5)  # já marcado: não espera de novo
    assert acervo.responde(str(parado), 0)      # 0 = espera sempre (não testa)
    acervo._LENTOS.discard(str(parado))
    with open(parado, "wb"):  # solta a thread que ficou esperando o FIFO
        pass


def test_disco_parado_le_do_servidor(pasta, servidor, tmp_path, monkeypatch):
    """Se o disco não responde, o arquivo vem do data.inpe.br (aqui, o servidor de teste)."""
    alvo = next((pasta / "pr").glob("*2006010100-2008123100.nc"))
    alvo.unlink()
    os.mkfifo(alvo)
    monkeypatch.setattr(acervo, "ESPERA", 0.2)
    monkeypatch.setattr(acervo, "URL_DADOS", f"{servidor['base']}/data")
    msgs = []
    try:
        out = recorte.recortar("pr", "SEB-05", "HadGEM2-ES", "rcp45", "2005-12-01", "2006-01-30",
                               Area.ponto(LON[5], LAT[7]), saida=str(tmp_path / "o"), modo="remoto",
                               quiet=True, log=msgs.append)
    finally:
        acervo._LENTOS.clear()
        with open(alvo, "wb"):  # solta a thread que ficou esperando o FIFO
            pass
    assert any("não respondeu" in m for m in msgs) and any("lido do acervo" in m for m in msgs)
    with netCDF4.Dataset(out[0]) as nc:
        v = nc["pr"][:, 0, 0]
        assert "http://127.0.0.1" in nc.source_url and str(pasta) in nc.source_url
    esperado = np.concatenate([valor(np.arange(1050, 1080), 7, 5), valor(np.arange(30), 7, 5)])
    np.testing.assert_allclose(v, esperado, rtol=1e-6)
