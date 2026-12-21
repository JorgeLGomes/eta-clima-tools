"""Descoberta dos arquivos pelo catálogo STAC do data.inpe.br.

A coleção EtaCCDay_CMIP5-1 tem um item por simulação do modelo Eta: domínio, modelo
forçante (o GCM que dá as condições de contorno), cenário e período (ex.: SAM-20 × BESM × rcp45 × 2071-2099). Cada item traz um ativo (arquivo
NetCDF) por variável. Não há listagem de diretório no servidor: a descoberta é só
pelo STAC. A lista de itens fica em cache local por um dia.
"""
from __future__ import annotations

import json
import os
import re
from dataclasses import dataclass, field

from netcdf_subset_tools import subset as nst

STAC_URL = os.environ.get("ETA_STAC_URL", "https://data.inpe.br/bdc/stac/v1").rstrip("/")
COLECAO = os.environ.get("ETA_STAC_COLECAO", "EtaCCDay_CMIP5-1")
TTL_CATALOGO = 86400  # s

# instituições que aparecem antes do nome do GCM no id do item
_INSTITUICOES = {"CCCma", "INPE", "MIROC", "MOHC", "Eta"}
_CENARIO = re.compile(r"^(historical|rcp4\.?5|rcp8\.?5)$", re.I)
_PERIODO = re.compile(r"^(\d{4})-(\d{4})$")


class CatalogoError(Exception):
    pass


@dataclass(frozen=True)
class Ativo:
    variavel: str
    href: str
    tamanho: int | None = None
    sha256: str | None = None  # do checksum:multihash (sha2-256), quando houver

    @property
    def nome(self) -> str:
        return self.href.rsplit("/", 1)[-1]


@dataclass
class Item:
    id: str
    dominio: str      # SAM-20, SEB-05
    gcm: str          # modelo forçante: BESM, CanESM2, MIROC5, HadGEM2-ES
    cenario: str      # historical, rcp45, rcp85
    inicio: int       # ano
    fim: int          # ano
    bbox: tuple
    ativos: dict = field(default_factory=dict)  # variável -> Ativo

    @property
    def simulacao(self) -> str:
        return simulacao(self.gcm)

    @property
    def chave(self) -> tuple:
        return (self.dominio, self.gcm, self.cenario)


def normaliza_cenario(c: str) -> str:
    c = c.lower().replace(".", "")
    if c in ("hist", "historico", "histórico"):
        c = "historical"
    if c not in ("historical", "rcp45", "rcp85"):
        raise CatalogoError(f"cenário desconhecido: {c!r} (use historical, rcp45 ou rcp85)")
    return c


def normaliza_dominio(d: str) -> str:
    return d.upper().replace("_", "-")


def simulacao(gcm: str) -> str:
    """Nome da simulação do Eta com esse modelo forçante: Eta-BESM, Eta-HadGEM2-ES..."""
    return f"Eta-{forcante(gcm)}"


def forcante(nome: str) -> str:
    """Modelo forçante a partir de 'BESM' ou 'Eta-BESM'."""
    return re.sub(r"^eta[-_]", "", str(nome), flags=re.I)


def _norm_gcm(g: str) -> str:
    return forcante(g).lower().replace("_", "-")


def parse_id(item_id: str) -> tuple[str, str, str, int, int]:
    """(domínio, GCM, cenário, ano inicial, ano final) a partir do id do item.

    Ex.: SAM_20_INPE_BESM_rcp45_r1i1p1_INPE_Eta_v1_day_2071-2099
         SEB_05_INPE_Eta_HadGEM2_ES_RCP4.5_r1i1p1_INPE_Eta_v1_day_2071-2099
    """
    tok = item_id.split("_")
    try:
        ic = next(i for i, t in enumerate(tok) if _CENARIO.match(t))
        m = _PERIODO.match(tok[-1])
        if ic < 3 or not m:
            raise StopIteration
    except StopIteration:
        raise CatalogoError(f"id de item fora do padrão esperado: {item_id}") from None
    dominio = f"{tok[0]}-{tok[1]}".upper()
    g = tok[2:ic]
    while len(g) > 1 and g[0] in _INSTITUICOES:
        g = g[1:]
    return dominio, "-".join(g), normaliza_cenario(tok[ic]), int(m.group(1)), int(m.group(2))


def _sha256(multihash: str | None) -> str | None:
    # multihash: 0x12 (sha2-256) + 0x20 (32 bytes) + resumo
    if multihash and multihash.startswith("1220") and len(multihash) == 68:
        return multihash[4:]
    return None


def item_de_feature(f: dict) -> Item:
    dominio, gcm, cenario, ini, fim = parse_id(f["id"])
    ativos = {}
    for k, a in f.get("assets", {}).items():
        if "data" not in a.get("roles", ["data"]) or not a.get("href", "").endswith(".nc"):
            continue
        # o nome do arquivo manda (há divergências entre a chave do STAC e o arquivo)
        var = a["href"].rsplit("/", 1)[-1].split("_", 1)[0] or k
        ativos[var] = Ativo(var, a["href"], a.get("bdc:size") or a.get("file:size"),
                            _sha256(a.get("checksum:multihash") or a.get("file:checksum")))
    return Item(f["id"], dominio, gcm, cenario, ini, fim, tuple(f.get("bbox") or ()), ativos)


def _get_json(url: str) -> dict:
    return json.loads(nst.retry(nst.filesystem().cat, url, what="catálogo"))


def features(stac_url: str = STAC_URL, colecao: str = COLECAO, limite: int = 100) -> list[dict]:
    """Todos os itens da coleção, seguindo a paginação (link rel=next)."""
    url = f"{stac_url}/collections/{colecao}/items?limit={limite}"
    out, vistos = [], set()
    while url and url not in vistos:
        vistos.add(url)
        page = _get_json(url)
        out += page.get("features", [])
        url = next((ln["href"] for ln in page.get("links", []) if ln.get("rel") == "next"), None)
    return out


def itens(stac_url: str = STAC_URL, colecao: str = COLECAO, ttl: float = TTL_CATALOGO) -> list[Item]:
    """Itens do catálogo. Com o acervo em disco do INPE disponível (ver acervo.py), vêm dos
    arquivos do disco; senão, do STAC do data.inpe.br."""
    from . import acervo
    pasta = acervo.raiz()
    if pasta:
        return acervo.itens(pasta)
    chave = f"{stac_url}|{colecao}"
    hit = nst.cache_get("stac", chave, ttl)
    if hit is None:
        hit = {"features": features(stac_url, colecao)}
        nst.cache_put("stac", chave, hit)
    return sorted((item_de_feature(f) for f in hit["features"]),
                  key=lambda i: (i.dominio, i.gcm, i.cenario, i.inicio))


def filtrar(lista: list[Item], dominio=None, gcm=None, cenario=None) -> list[Item]:
    out = lista
    if dominio:
        out = [i for i in out if i.dominio == normaliza_dominio(dominio)]
    if gcm:
        out = [i for i in out if _norm_gcm(i.gcm) == _norm_gcm(gcm)]
    if cenario:
        out = [i for i in out if i.cenario == normaliza_cenario(cenario)]
    return out


def combinacoes(lista: list[Item]) -> dict[tuple, list[Item]]:
    """(domínio, GCM, cenário) -> itens em ordem de período."""
    out: dict[tuple, list[Item]] = {}
    for i in lista:
        out.setdefault(i.chave, []).append(i)
    for v in out.values():
        v.sort(key=lambda i: i.inicio)
    return out


def arquivos(lista: list[Item], variavel: str, dominio: str, gcm: str, cenario: str,
             ano_ini: int, ano_fim: int) -> list[Ativo]:
    """Arquivos da variável que cobrem os anos pedidos, em ordem de tempo.

    Num cenário RCP, anos anteriores a 2006 vêm do histórico da mesma simulação Eta, então um
    período como 1981-2040 junta o histórico com o RCP sem o usuário precisar pedir."""
    if ano_ini > ano_fim:
        raise CatalogoError(f"período invertido: {ano_ini} a {ano_fim}")
    cen = normaliza_cenario(cenario)
    cands = filtrar(lista, dominio, gcm, cen)
    if cen != "historical":
        cands += filtrar(lista, dominio, gcm, "historical")
    if not cands:
        disp = sorted({f"{i.dominio}/{i.simulacao}/{i.cenario}" for i in lista})
        raise CatalogoError(f"nenhuma simulação {dominio}/{simulacao(gcm)}/{cen}. "
                            f"Disponíveis: {', '.join(disp)}")
    cands = sorted((i for i in cands if i.fim >= ano_ini and i.inicio <= ano_fim),
                   key=lambda i: i.inicio)
    out, ano = [], ano_ini
    for i in cands:
        if i.fim < ano:
            continue
        if i.inicio > ano:
            break
        if variavel not in i.ativos:
            raise CatalogoError(f"variável {variavel} não existe em {i.id}. "
                                f"Disponíveis: {', '.join(sorted(i.ativos))}")
        out.append(i.ativos[variavel])
        ano = i.fim + 1
        if ano > ano_fim:
            return out
    cobertos = ", ".join(f"{i.inicio}-{i.fim}" for i in cands) or "nenhum"
    raise CatalogoError(f"os anos {ano}-{ano_fim} não estão no catálogo para "
                        f"{dominio}/{simulacao(gcm)}/{cen} (períodos disponíveis: {cobertos})")
