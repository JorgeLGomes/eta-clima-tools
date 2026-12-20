import json
import os

import pytest

from eta_clima_tools import catalogo
from eta_clima_tools.catalogo import CatalogoError

DADOS = os.path.join(os.path.dirname(__file__), "dados", "stac_itens.json")


@pytest.fixture(scope="module")
def itens():
    with open(DADOS, encoding="utf-8") as fh:
        return [catalogo.item_de_feature(f) for f in json.load(fh)["features"]]


@pytest.mark.parametrize("iid, esperado", [
    ("SAM_20_INPE_BESM_rcp45_r1i1p1_INPE_Eta_v1_day_2071-2099", ("SAM-20", "BESM", "rcp45", 2071, 2099)),
    ("SAM_20_CCCma_CanESM2_historical_r1i1p1_INPE_Eta_v1_day_1961-2005",
     ("SAM-20", "CanESM2", "historical", 1961, 2005)),
    ("SAM_20_MIROC_MIROC5_rcp85_r1i1p1_INPE_Eta_v1_day_2041-2070", ("SAM-20", "MIROC5", "rcp85", 2041, 2070)),
    ("SAM_20_MOHC_HadGEM2_ES_RCP8.5_r1i1p1_INPE_Eta_v1_day_2006-2040",
     ("SAM-20", "HadGEM2-ES", "rcp85", 2006, 2040)),
    ("SEB_05_INPE_Eta_HadGEM2_ES_Historical_r1i1p1_INPE_Eta_v1_day_1961-2005",
     ("SEB-05", "HadGEM2-ES", "historical", 1961, 2005)),
])
def test_parse_id(iid, esperado):
    assert catalogo.parse_id(iid) == esperado


def test_parse_id_invalido():
    with pytest.raises(CatalogoError):
        catalogo.parse_id("qualquer_coisa")


def test_catalogo_real(itens):
    combos = catalogo.combinacoes(itens)
    assert len(itens) == 35
    assert ("SAM-20", "BESM", "rcp45") in combos
    assert [i.inicio for i in combos[("SEB-05", "HadGEM2-ES", "rcp85")]] == [2006, 2041, 2071]
    a = itens[0].ativos["pr"]
    assert a.tamanho > 10**9 and len(a.sha256) == 64


def test_variavel_pelo_nome_do_arquivo(itens):
    # a chave do STAC e o nome do arquivo devem coincidir aqui; o nome do arquivo manda
    assert all(v == a.nome.split("_")[0] for i in itens for v, a in i.ativos.items())


def test_filtro_tolerante(itens):
    assert catalogo.filtrar(itens, "sam_20", "hadgem2_es", "RCP4.5")
    assert catalogo.filtrar(itens, "SAM-20", "canesm2", "rcp8.5")


def test_arquivos_junta_historico_e_rcp(itens):
    arqs = catalogo.arquivos(itens, "pr", "SAM-20", "BESM", "rcp45", 1991, 2050)
    nomes = [a.nome for a in arqs]
    assert len(arqs) == 3
    assert "historical" in nomes[0] and "rcp45" in nomes[1] and "2041" in nomes[2]


def test_arquivos_erros(itens):
    with pytest.raises(CatalogoError, match="não estão no catálogo"):
        catalogo.arquivos(itens, "pr", "SAM-20", "BESM", "historical", 2000, 2010)
    with pytest.raises(CatalogoError, match="variável"):
        catalogo.arquivos(itens, "xyz", "SAM-20", "BESM", "rcp45", 2071, 2072)
    with pytest.raises(CatalogoError, match="nenhuma simulação"):
        catalogo.arquivos(itens, "pr", "SAM-20", "GFDL", "rcp45", 2071, 2072)


def test_nome_da_simulacao(itens):
    assert catalogo.simulacao("BESM") == catalogo.simulacao("Eta-BESM") == "Eta-BESM"
    assert catalogo.forcante("eta-HadGEM2-ES") == "HadGEM2-ES"
    assert catalogo.filtrar(itens, "SAM-20", "Eta-MIROC5", "rcp85")[0].simulacao == "Eta-MIROC5"


def test_exemplos_do_help_sao_validos(itens):
    """Os exemplos do --help passam no argparse e usam simulações e períodos do catálogo real."""
    import shlex
    from eta_clima_tools import cli
    ap = cli.parser()
    for cmd, lista in cli.EXEMPLOS.items():
        for _, linha in lista:
            argv = shlex.split(linha.replace("\\\n", " "))
            assert argv[0] == "eta-clima" and argv[1] == cmd
            a = ap.parse_args(argv[1:])
            if getattr(a, "gcm", None) and getattr(a, "cenario", None):
                anos = None
                for campo in ("periodo",):
                    if getattr(a, campo, None) and "-" in a.periodo:
                        anos = tuple(int(x) for x in a.periodo.split("-"))
                if getattr(a, "inicio", None):
                    anos = (int(a.inicio[:4]), int(a.fim[:4]))
                var = getattr(a, "var", None) or ("pr" if cmd == "indices" else None)
                if var and anos:
                    assert catalogo.arquivos(itens, var, a.dominio, a.gcm, a.cenario, *anos), linha
