"""Leitura direta do acervo do grupo Eta em disco (uso interno no INPE).

Nas máquinas do INPE os arquivos publicados no data.inpe.br já estão num disco
compartilhado: /pesq/dados/grpeta/Public/daily/CMIP5 no cluster e /dados/grpeta/Public/daily/CMIP5 nas
outras servidoras. Quando essa pasta existe (ou quando ETA_CLIMA_ACERVO ou --acervo
apontam outra), o catálogo é montado a partir dos NetCDF do próprio disco e os
arquivos são lidos dali: nada é baixado, não é preciso espaço para cópias e a
internet não é usada.

A descoberta é pelo nome dos arquivos, no padrão do data.inpe.br:

    pr_SAM-20_CCCma-CanESM2_rcp45_r1i1p1_INPE-Eta_v1_day_2071010100-2099123100.nc
    <var>_<domínio>_<instituição-GCM>_<cenário>_<membro>_INPE-Eta_v1_day_<início>-<fim>.nc

em qualquer subpasta. Os nomes que não seguem o padrão são listados por
`eta-clima acervo`. A lista de arquivos fica em cache por ETA_CLIMA_ACERVO_TTL
segundos (padrão 3600); `eta-clima acervo --reindexar` refaz na hora.

ETA_CLIMA_ACERVO=nenhum (ou --acervo nenhum) desliga o acervo e volta ao data.inpe.br.
"""
from __future__ import annotations

import os
import re

from netcdf_subset_tools import subset as nst

from .catalogo import _INSTITUICOES, Ativo, Item, normaliza_cenario

PADRAO = ("/pesq/dados/grpeta/Public/daily/CMIP5", "/dados/grpeta/Public/daily/CMIP5")
DESLIGADO = ("", "0", "nao", "não", "nenhum", "off", "none")
TTL = float(os.environ.get("ETA_CLIMA_ACERVO_TTL", "3600"))

_NOME = re.compile(
    r"^(?P<var>[A-Za-z0-9]+)_(?P<dom>[A-Za-z]+-\d+)_(?P<gcm>[^_]+)_(?P<cen>historical|rcp4\.?5|rcp8\.?5)_"
    r"(?P<membro>r\d+i\d+p\d+)_(?P<rcm>[^_]+)_(?P<versao>[^_]+)_(?P<freq>[^_]+)_"
    r"(?P<ini>\d{4})\d*-(?P<fim>\d{4})\d*\.nc$", re.I)

# definido por --acervo; None = usa a variável de ambiente ou os caminhos padrão
_ESCOLHIDO: str | None = None


class AcervoError(Exception):
    pass


def usar(caminho: str | None):
    """Escolhe o acervo (caminho, ou 'nenhum' para desligar). None volta ao padrão."""
    global _ESCOLHIDO
    _ESCOLHIDO = caminho


def _sem_trava_hdf5():
    """Desliga a trava de arquivo do HDF5 (só leitura). Em discos NFS, como os do grpeta,
    a trava (flock) pode ficar parada indefinidamente ao abrir o arquivo. O HDF5 lê a
    variável a cada abertura; quem já definiu HDF5_USE_FILE_LOCKING mantém o seu valor."""
    os.environ.setdefault("HDF5_USE_FILE_LOCKING", "FALSE")


def raiz() -> str | None:
    """Pasta do acervo em uso, ou None (lê do data.inpe.br)."""
    pasta = _raiz()
    if pasta:
        _sem_trava_hdf5()
    return pasta


def _raiz() -> str | None:
    escolha = _ESCOLHIDO if _ESCOLHIDO is not None else os.environ.get("ETA_CLIMA_ACERVO")
    if escolha is not None:
        if escolha.strip().lower() in DESLIGADO:
            return None
        caminho = os.path.abspath(os.path.expanduser(escolha))
        if not os.path.isdir(caminho):
            raise AcervoError(f"a pasta do acervo não existe: {caminho} "
                              f"(use --acervo nenhum para ler do data.inpe.br)")
        return caminho
    return next((p for p in PADRAO if os.path.isdir(p)), None)


def parse_nome(nome: str):
    """(variável, domínio, GCM, cenário, ano inicial, ano final), ou None fora do padrão."""
    m = _NOME.match(nome)
    if not m:
        return None
    g = m["gcm"].split("-")
    while len(g) > 1 and g[0] in _INSTITUICOES:
        g = g[1:]
    return (m["var"], m["dom"].upper(), "-".join(g), normaliza_cenario(m["cen"]),
            int(m["ini"]), int(m["fim"]))


def varrer(pasta: str) -> dict:
    """{'arquivos': [(caminho, tamanho)], 'ignorados': [caminho]} dos .nc da pasta."""
    arquivos, ignorados = [], []
    for d, subdirs, fs in os.walk(pasta, followlinks=True):
        subdirs.sort()
        for f in sorted(fs):
            if not f.endswith(".nc"):
                continue
            p = os.path.join(d, f)
            if parse_nome(f) is None:
                ignorados.append(p)
                continue
            try:
                arquivos.append((p, os.path.getsize(p)))
            except OSError:
                ignorados.append(p)
    return {"arquivos": arquivos, "ignorados": ignorados}


def indice(pasta: str | None = None, ttl: float | None = None, refazer: bool = False) -> dict:
    """Lista dos NetCDF do acervo, em cache por ttl segundos."""
    pasta = pasta or raiz()
    if pasta is None:
        raise AcervoError("nenhum acervo em disco (use --acervo DIR ou ETA_CLIMA_ACERVO)")
    if not refazer:
        hit = nst.cache_get("acervo", pasta, TTL if ttl is None else ttl)
        if hit is not None:
            return hit
    out = varrer(pasta)
    out["raiz"] = pasta
    nst.cache_put("acervo", pasta, out)
    return out


def itens(pasta: str | None = None, ttl: float | None = None) -> list[Item]:
    """Itens do catálogo montados a partir dos arquivos do disco (href = caminho local)."""
    idx = indice(pasta, ttl)
    grupos: dict[tuple, Item] = {}
    for p, tamanho in idx["arquivos"]:
        var, dom, gcm, cen, ini, fim = parse_nome(os.path.basename(p))
        chave = (dom, gcm, cen, ini, fim)
        it = grupos.get(chave)
        if it is None:
            iid = f"{dom.replace('-', '_')}_{gcm}_{cen}_{ini}-{fim}"
            it = grupos[chave] = Item(iid, dom, gcm, cen, ini, fim, ())
        if var in it.ativos:  # o mesmo arquivo em duas pastas: fica o primeiro
            continue
        it.ativos[var] = Ativo(var, p, tamanho, None)
    if not grupos:
        raise AcervoError(f"nenhum NetCDF no padrão do data.inpe.br em {idx['raiz']} "
                          f"({len(idx['ignorados'])} .nc fora do padrão; veja eta-clima acervo)")
    return sorted(grupos.values(), key=lambda i: (i.dominio, i.gcm, i.cenario, i.inicio))


def em_disco(href: str) -> bool:
    return not href.startswith(("http://", "https://"))
