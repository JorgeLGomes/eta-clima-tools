"""API HTTP (FastAPI) do eta-clima-tools.

    pip install "eta-clima-tools[api]"
    uvicorn eta_clima_tools.api:app --host 0.0.0.0 --port 8000

Recortes, climatologias, anomalias, índices ETCCDI e o conjunto de simulações do
modelo Eta, com as mesmas funções da linha de comando. Cada resposta é um arquivo
(NetCDF ou o formato pedido); vários arquivos vão num .zip.

Configuração (variáveis de ambiente):
    ETA_API_MODO       remoto (padrão) | auto | local. Com auto/local o servidor guarda
                       cópias inteiras dos arquivos em $ETA_CLIMA_DADOS (precisa de disco).
    ETA_API_MAX_MB     limite de MB lidos do data.inpe.br por requisição no modo remoto
                       (padrão 2000).
    ETA_API_CONEXOES   conexões simultâneas com o data.inpe.br (padrão 8).
    ETA_CLIMA_ACERVO   pasta do acervo em disco do INPE; nas máquinas onde
                       /pesq/dados/grpeta/Public/daily/CMIP5 ou /dados/grpeta/Public/daily/CMIP5 existe, ela é
                       usada sem configurar nada: os arquivos são lidos do disco, sem limite
                       de MB e sem acesso ao data.inpe.br. "nenhum" desliga.
"""
from __future__ import annotations

import os
import shutil
import tempfile
import zipfile
from typing import Optional

from fastapi import FastAPI, HTTPException, Query
from fastapi.responses import FileResponse
from netcdf_subset_tools import subset as nst
from starlette.background import BackgroundTask

from . import __version__, acervo, catalogo, clima, indices, leitura, local, recorte, servicos, tempo
from .leitura import Area

MODO = os.environ.get("ETA_API_MODO", "remoto")
MAX_BYTES = int(float(os.environ.get("ETA_API_MAX_MB", "2000")) * 1e6)
CONEXOES = int(os.environ.get("ETA_API_CONEXOES", "8"))
ERROS_400 = (acervo.AcervoError, catalogo.CatalogoError, clima.ClimaError, indices.IndiceError, tempo.TempoError,
             leitura.LeituraError, nst.SubsetError, nst.ConvertError)

app = FastAPI(
    title="eta-clima-tools",
    version=__version__,
    description=(
        "Extração, conversão e serviços climáticos para as simulações do modelo Eta (INPE) "
        "publicadas no data.inpe.br: recortes, climatologias, anomalias, índices ETCCDI e "
        "conjunto de simulações. As simulações são identificadas pelo modelo forçante: "
        "Eta-BESM, Eta-CanESM2, Eta-MIROC5 e Eta-HadGEM2-ES."),
)


# ----------------------------------------------------------------- apoio ---

def _area(bbox: Optional[str], ponto: Optional[str]) -> Area | None:
    try:
        if bbox and ponto:
            raise ValueError
        if bbox:
            a = [float(x) for x in bbox.split(",")]
            if len(a) != 4:
                raise ValueError
            return Area.caixa(*a)
        if ponto:
            a = [float(x) for x in ponto.split(",")]
            if len(a) != 2:
                raise ValueError
            return Area.ponto(*a)
    except ValueError:
        raise HTTPException(400, "use bbox=lon_min,lat_min,lon_max,lat_max ou ponto=lon,lat (só um)")
    return None


def _formatos(formato: str) -> list[str]:
    fs = [f.strip().lower() for f in formato.split(",") if f.strip()]
    bad = [f for f in fs if f not in nst.FORMATS]
    if bad or not fs:
        raise HTTPException(400, f"formato inválido: {', '.join(bad) or '(vazio)'}; "
                                 f"opções: {', '.join(nst.FORMATS)}")
    return fs


def _itens():
    return catalogo.itens()


def _estimativa(pedidos, area) -> dict:
    """pedidos: (var, dominio, gcm, cenario, inicio, fim). Bytes a ler do servidor."""
    itens = _itens()
    total, arquivos, locais = 0, 0, 0
    for var, dom, gcm, cen, ini, fim in pedidos:
        for a, meta, sel, _, m in recorte.planejar(var, dom, gcm, cen, ini, fim, area, MODO, itens):
            arquivos += 1
            if m == "local":
                locais += 1
                if not local.tem_copia(a.href):
                    total += a.tamanho or 0
            elif m != "disco":  # o acervo em disco não lê nada do data.inpe.br
                total += leitura.bytes_estimados(meta, sel, a.tamanho)
    return {"arquivos": arquivos, "copias_locais": locais, "bytes_a_ler": total,
            "limite_bytes": MAX_BYTES if MODO == "remoto" else None, "modo": MODO}


def _confere(est: dict):
    if est["limite_bytes"] is not None and est["bytes_a_ler"] > est["limite_bytes"]:
        raise HTTPException(413, (
            f"o pedido exige ler {est['bytes_a_ler'] / 1e6:,.0f} MB do data.inpe.br (limite "
            f"{est['limite_bytes'] / 1e6:,.0f} MB). Cada dia do período custa um bloco do "
            "domínio inteiro, qualquer que seja a área: encurte o período, ou use a linha de "
            "comando com a cópia local (eta-clima baixar)."))


def _resposta(arquivos: list[str], pasta: str, nome_zip: str):
    if len(arquivos) == 1:
        p = arquivos[0]
        tipo = "application/x-netcdf" if p.endswith(".nc") else None
        return FileResponse(p, media_type=tipo, filename=os.path.basename(p),
                            background=BackgroundTask(shutil.rmtree, pasta, True))
    zp = os.path.join(pasta, nome_zip + ".zip")
    with zipfile.ZipFile(zp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in arquivos:
            if os.path.isdir(p):
                for d, _, fs in os.walk(p):
                    for f in fs:
                        z.write(os.path.join(d, f), os.path.relpath(os.path.join(d, f), pasta))
            else:
                z.write(p, os.path.relpath(p, pasta))
    return FileResponse(zp, media_type="application/zip", filename=os.path.basename(zp),
                        background=BackgroundTask(shutil.rmtree, pasta, True))


def _executa(fn, nome_zip: str):
    pasta = tempfile.mkdtemp(prefix="eta_api_")
    try:
        out = fn(pasta)
    except ERROS_400 as e:
        shutil.rmtree(pasta, True)
        raise HTTPException(400, str(e))
    except Exception:
        shutil.rmtree(pasta, True)
        raise
    return _resposta(out, pasta, nome_zip)


def _anos(periodo: str) -> tuple[str, str]:
    try:
        return servicos._periodo(periodo)
    except clima.ClimaError as e:
        raise HTTPException(400, str(e))


# -------------------------------------------------------------- catálogo ---

@app.get("/")
def raiz():
    return {
        "servico": "eta-clima-tools", "versao": __version__, "docs": "/docs", "modo": MODO,
        "acervo": acervo.raiz(),
        "exemplos": [
            "/simulacoes?dominio=SAM-20&cenario=rcp85",
            "/simulacoes/SEB-05/Eta-HadGEM2-ES/rcp45/variaveis",
            "/recorte/SEB-05/Eta-HadGEM2-ES/rcp45/pr?inicio=2071-02-01&fim=2071-02-30"
            "&bbox=-48,-25,-44,-21",
            "/clima/SAM-20/Eta-BESM/rcp85/pr?periodo=2071-2072&referencia=2004-2005"
            "&freq=anual&anomalia=percentual&bbox=-48,-25,-44,-21&dry_run=true",
            "/indices/SEB-05/Eta-HadGEM2-ES/rcp85/Rx1day?periodo=2071-2071&bbox=-48,-25,-44,-21",
            "/conjunto/SAM-20/rcp85/pr?periodo=2071-2071&referencia=2005-2005&freq=anual"
            "&bbox=-48,-25,-44,-21&dry_run=true",
        ],
    }


@app.get("/simulacoes")
def simulacoes(dominio: Optional[str] = None, cenario: Optional[str] = None):
    """Simulações do Eta no catálogo STAC, com os períodos de cada cenário."""
    try:
        combos = catalogo.combinacoes(catalogo.filtrar(_itens(), dominio, None, cenario))
    except catalogo.CatalogoError as e:
        raise HTTPException(400, str(e))
    return [{"dominio": d, "simulacao": catalogo.simulacao(g), "modelo_forcante": g, "cenario": c,
             "periodos": [f"{i.inicio}-{i.fim}" for i in its]}
            for (d, g, c), its in sorted(combos.items())]


@app.get("/simulacoes/{dominio}/{simulacao}/{cenario}/variaveis")
def variaveis(dominio: str, simulacao: str, cenario: str):
    try:
        its = catalogo.filtrar(_itens(), dominio, simulacao, cenario)
    except catalogo.CatalogoError as e:
        raise HTTPException(400, str(e))
    if not its:
        raise HTTPException(404, f"simulação {dominio}/{catalogo.simulacao(simulacao)}/{cenario} "
                                 "não existe no catálogo")
    return {"simulacao": catalogo.simulacao(simulacao), "dominio": its[0].dominio,
            "cenario": its[0].cenario, "variaveis": sorted(set.intersection(*(set(i.ativos) for i in its))),
            "indices_etccdi": {k: v[1] for k, v in indices.INDICES.items()}}


# --------------------------------------------------------------- produtos ---

BBOX = Query(None, description="lon_min,lat_min,lon_max,lat_max")
PONTO = Query(None, description="lon,lat (ponto de grade mais próximo)")
FORMATO = Query("nc", description=f"um ou mais, separados por vírgula: {', '.join(nst.FORMATS)}")
DRY = Query(False, description="só estima quanto será lido do data.inpe.br")


@app.get("/recorte/{dominio}/{simulacao}/{cenario}/{variavel}")
def api_recorte(dominio: str, simulacao: str, cenario: str, variavel: str,
                inicio: str = Query(..., description="AAAA, AAAA-MM ou AAAA-MM-DD"),
                fim: str = Query(..., description="AAAA, AAAA-MM ou AAAA-MM-DD (inclusive)"),
                bbox: Optional[str] = BBOX, ponto: Optional[str] = PONTO,
                formato: str = FORMATO, dry_run: bool = DRY):
    """Recorte diário por área e período. Anos antes de 2006 num cenário RCP vêm do histórico."""
    area, fmts = _area(bbox, ponto), _formatos(formato)
    try:
        est = _estimativa([(variavel, dominio, simulacao, cenario, inicio, fim)], area)
    except ERROS_400 as e:
        raise HTTPException(400, str(e))
    if dry_run:
        return est
    _confere(est)
    gcm = catalogo.forcante(simulacao)
    return _executa(lambda d: recorte.recortar(
        variavel, dominio, gcm, cenario, inicio, fim, area, saida=d, modo=MODO, formatos=fmts,
        conexoes=CONEXOES, quiet=True, itens=_itens()),
        f"{variavel}_{dominio}_{catalogo.simulacao(gcm)}_{cenario}")


@app.get("/clima/{dominio}/{simulacao}/{cenario}/{variavel}")
def api_clima(dominio: str, simulacao: str, cenario: str, variavel: str,
              periodo: str = Query(..., description="AAAA-AAAA"),
              referencia: Optional[str] = Query(None, description="AAAA-AAAA: gera a anomalia"),
              freq: str = Query("mensal", description="mensal, sazonal ou anual"),
              estat: Optional[str] = Query(None, description="media, soma, max ou min"),
              anomalia: str = Query("absoluta", description="absoluta ou percentual"),
              bbox: Optional[str] = BBOX, ponto: Optional[str] = PONTO,
              formato: str = FORMATO, dry_run: bool = DRY):
    """Climatologia de uma simulação do Eta e, com referência, a anomalia."""
    area, fmts = _area(bbox, ponto), _formatos(formato)
    pedidos = [(variavel, dominio, simulacao, cenario, *_anos(periodo))]
    if referencia:
        pedidos.append((variavel, dominio, simulacao, cenario, *_anos(referencia)))
    try:
        est = _estimativa(pedidos, area)
    except ERROS_400 as e:
        raise HTTPException(400, str(e))
    if dry_run:
        return est
    _confere(est)
    gcm = catalogo.forcante(simulacao)
    return _executa(lambda d: servicos.produto(
        variavel, dominio, gcm, cenario, periodo, freq, estat, area, referencia, anomalia,
        saida=d, formatos=fmts, modo=MODO, conexoes=CONEXOES, quiet=True, itens=_itens()),
        f"{variavel}_{dominio}_{catalogo.simulacao(gcm)}_{cenario}_{freq}")


@app.get("/indices/{dominio}/{simulacao}/{cenario}/{indice}")
def api_indices(dominio: str, simulacao: str, cenario: str, indice: str,
                periodo: str = Query(..., description="AAAA-AAAA"),
                base: str = Query("1961-1990", description="período base dos percentis"),
                media: bool = Query(False, description="média do período em vez da série anual"),
                bbox: Optional[str] = BBOX, ponto: Optional[str] = PONTO,
                formato: str = FORMATO, dry_run: bool = DRY):
    """Índice de extremos ETCCDI (CDD, CWD, Rx1day, Rx5day, R95p, R20mm, PRCPTOT, TXx, TNn,
    TX90p, TN10p) de uma simulação do Eta."""
    area, fmts = _area(bbox, ponto), _formatos(formato)
    try:
        nome = indices._nome(indice)
        var, _, _, usa_base = indices.INDICES[nome]
        pedidos = [(var, dominio, simulacao, cenario, *_anos(periodo))]
        if usa_base:
            pedidos.append((var, dominio, simulacao, cenario, *_anos(base)))
        est = _estimativa(pedidos, area)
    except ERROS_400 as e:
        raise HTTPException(400, str(e))
    if dry_run:
        return est
    _confere(est)
    gcm = catalogo.forcante(simulacao)
    return _executa(lambda d: servicos.produto_indices(
        [nome], dominio, gcm, cenario, periodo, base, area, media, saida=d, formatos=fmts,
        modo=MODO, conexoes=CONEXOES, quiet=True, itens=_itens()),
        f"{nome}_{dominio}_{catalogo.simulacao(gcm)}_{cenario}")


@app.get("/conjunto/{dominio}/{cenario}/{alvo}")
def api_conjunto(dominio: str, cenario: str, alvo: str,
                 periodo: str = Query(..., description="AAAA-AAAA"),
                 referencia: Optional[str] = Query(None, description="AAAA-AAAA: anomalia e concordância"),
                 membros: Optional[str] = Query(None, description="ex.: Eta-BESM,Eta-MIROC5 (padrão: todas)"),
                 freq: str = Query("mensal"), estat: Optional[str] = Query(None),
                 anomalia: str = Query("absoluta"),
                 base: str = Query("1961-1990", description="período base dos índices de percentil"),
                 bbox: Optional[str] = BBOX, ponto: Optional[str] = PONTO,
                 formato: str = FORMATO, dry_run: bool = DRY):
    """Conjunto de simulações do Eta para uma variável ou um índice ETCCDI: média, desvio,
    mínimo, máximo e, com referência, concordância de sinal."""
    area, fmts = _area(bbox, ponto), _formatos(formato)
    lista = [m.strip() for m in membros.split(",") if m.strip()] if membros else None
    try:
        eh_indice = any(alvo.lower() == k.lower() for k in indices.INDICES)
        var = indices.variavel_de(alvo) if eh_indice else alvo
        usa_base = eh_indice and indices.INDICES[indices._nome(alvo)][3]
        disp = sorted({i.gcm for i in catalogo.filtrar(_itens(), dominio, None, cenario) if var in i.ativos})
        gcms = [catalogo.forcante(m) for m in lista] if lista else disp
        pedidos = []
        for g in gcms:
            for per in [periodo] + ([referencia] if referencia else []) + ([base] if usa_base else []):
                pedidos.append((var, dominio, g, cenario, *_anos(per)))
        est = _estimativa(pedidos, area)
    except ERROS_400 as e:
        raise HTTPException(400, str(e))
    est["simulacoes"] = [catalogo.simulacao(g) for g in gcms]
    if dry_run:
        return est
    _confere(est)
    return _executa(lambda d: servicos.produto_conjunto(
        alvo, dominio, cenario, periodo, lista, freq, estat, area, referencia, anomalia, base,
        saida=d, formatos=fmts, modo=MODO, conexoes=CONEXOES, quiet=True, itens=_itens()),
        f"{alvo}_{dominio}_conjunto-Eta_{cenario}")
