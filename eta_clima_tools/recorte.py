"""Recorte de alto nível: do catálogo STAC ao NetCDF (e outros formatos)."""
from __future__ import annotations

import os
import sys

from netcdf_subset_tools import subset as nst

from . import acervo, catalogo, figuras, leitura, local, tempo
from .leitura import Area, Parte


def _anos(inicio: str, fim: str) -> tuple[int, int]:
    try:
        return int(str(inicio)[:4]), int(str(fim)[:4])
    except ValueError:
        raise tempo.TempoError(f"período inválido: {inicio} a {fim}") from None


def planejar(variavel: str, dominio: str, gcm: str, cenario: str, inicio: str, fim: str,
             area: Area | None = None, modo: str = "auto", itens=None,
             pasta_local: str | None = None, log=None) -> list[tuple]:
    """Lista de (ativo, meta, seleção, novas longitudes, modo) para cada arquivo do período."""
    itens = itens if itens is not None else catalogo.itens()
    ativos = catalogo.arquivos(itens, variavel, dominio, gcm, cenario, *_anos(inicio, fim))
    plano = []
    for a in ativos:
        if acervo.em_disco(a.href):
            if acervo.responde(a.href):
                if log:
                    log(f"{a.nome}: lendo os metadados no acervo em disco")
            else:
                if log:
                    log(f"{a.nome}: o disco ({os.path.dirname(a.href)}) não respondeu em "
                        f"{acervo.ESPERA:g} s; lendo do data.inpe.br "
                        f"(ETA_CLIMA_ACERVO_ESPERA=0 espera o disco)")
                a = acervo.no_servidor(a)
        meta = leitura.carregar_meta(a.href, variavel)
        sel, new_lon = leitura.selecao(meta, area, inicio, fim)
        if meta.axes.get("T") in meta.dims and len(sel[meta.dims.index(meta.axes["T"])]) == 0:
            continue
        if acervo.em_disco(a.href):
            plano.append((a, meta, sel, new_lon, "disco"))  # acervo em disco: lê direto, nada a baixar
            continue
        m = leitura.escolhe_modo(meta, sel, modo, local.tem_copia(a.href, pasta_local))
        if m == "local" and modo == "auto" and not local.cabe(a.href, a.tamanho, pasta_local):
            m = "remoto"  # sem espaço para a cópia: lê só os blocos
        plano.append((a, meta, sel, new_lon, m))
    if not plano:
        raise leitura.LeituraError(f"nenhum tempo entre {inicio} e {fim}")
    return plano


def nome_saida(variavel, dominio, gcm, cenario, plano, area: Area | None) -> str:
    meta0, metaN = plano[0][1], plano[-1][1]
    t0 = meta0.times[plano[0][2][meta0.dims.index(meta0.axes["T"])][0]]
    t1 = metaN.times[plano[-1][2][metaN.dims.index(metaN.axes["T"])][-1]]
    lugar = ""
    if area and area.lon_min is not None and area.lon_min == area.lon_max and area.lat_min == area.lat_max:
        lugar = f"_p{area.lon_min:g}_{area.lat_min:g}"
    return (f"{variavel}_{dominio}_{catalogo.simulacao(gcm)}_{cenario}_{tempo.rotulo(t0)[:8]}-{tempo.rotulo(t1)[:8]}"
            f"{lugar}.nc")


def recortar(variavel: str, dominio: str, gcm: str, cenario: str, inicio: str, fim: str,
             area: Area | None = None, saida: str = ".", modo: str = "auto",
             formatos=("nc",), conexoes: int | None = None, quiet: bool = False,
             itens=None, pasta_local: str | None = None, log=None) -> list[str]:
    """Recorta a variável no período e na área pedidos. Devolve os arquivos gerados.

    modo: "remoto" (só os blocos necessários), "local" (baixa o arquivo inteiro e lê
    da cópia) ou "auto" (local quando a leitura tocaria mais de LIMITE_LOCAL dos
    blocos do arquivo, ou quando a cópia já existe; remoto se não houver espaço para
    a cópia). Com o acervo em disco do INPE (acervo.py), os arquivos são lidos direto
    do disco e o modo não se aplica."""
    log = log or (lambda msg: None if quiet else print(msg, file=sys.stderr))
    plano = planejar(variavel, dominio, gcm, cenario, inicio, fim, area, modo, itens, pasta_local, log)
    partes = []
    for a, meta, sel, new_lon, m in plano:
        if m == "disco":
            log(f"{a.nome}: lido do acervo em disco ({os.path.dirname(a.href)})")
            partes.append(Parte(meta, sel, new_lon, a.href))
        elif m == "local":
            log(f"{a.nome}: modo local ({leitura.fracao_blocos(meta, sel):.0%} dos blocos)")
            caminho = local.baixar(a.href, tamanho=a.tamanho, sha256=a.sha256, pasta=pasta_local,
                                   conexoes=conexoes, quiet=quiet)
            partes.append(Parte(meta, sel, new_lon, caminho))
        else:
            mb = leitura.bytes_estimados(meta, sel, a.tamanho) / 1e6
            motivo = ""
            if modo == "auto" and leitura.fracao_blocos(meta, sel) > leitura.LIMITE_LOCAL:
                motivo = (f"; sem espaço para a cópia local em {pasta_local or local.DADOS_DIR}, "
                          f"{local.espaco_livre(pasta_local) / 1e9:,.1f} GB livres")
            log(f"{a.nome}: modo remoto (~{mb:,.0f} MB{motivo})")
            partes.append(Parte(meta, sel, new_lon, None))

    if saida.endswith(".nc"):
        out_nc, out_dir = saida, os.path.dirname(os.path.abspath(saida))
    else:
        out_dir = saida
        out_nc = os.path.join(out_dir, nome_saida(variavel, dominio, gcm, cenario, plano, area))
    leitura.gravar(partes, out_nc, quiet=quiet, concurrency=conexoes)
    gerados = [out_nc]
    outros = [f for f in formatos if f != "nc"]
    if outros:
        gerados += figuras.converter(out_nc, outros, out_dir=out_dir, var=variavel)
        if "nc" not in formatos:
            os.remove(out_nc)
            gerados.remove(out_nc)
    return gerados
