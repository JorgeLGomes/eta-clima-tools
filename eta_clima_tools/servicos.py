"""Produtos climáticos de ponta a ponta: recorte diário -> climatologia -> anomalia."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

from netcdf_subset_tools import subset as nst

from . import __version__, catalogo, clima, figuras, recorte
from .leitura import Area


def fonte(dominio: str, gcm: str, cenario: str) -> str:
    return (f"modelo Eta (INPE), domínio {dominio}, simulação {catalogo.simulacao(gcm)} "
            f"(condições de contorno do {catalogo.forcante(gcm)}), cenário {cenario}, data.inpe.br")


def _periodo(texto: str) -> tuple[str, str]:
    try:
        a, b = str(texto).split("-")
        int(a), int(b)
    except ValueError:
        raise clima.ClimaError(f"período inválido: {texto!r} (use AAAA-AAAA, ex.: 2071-2099)") from None
    return a, b


def produto(variavel: str, dominio: str, gcm: str, cenario: str, periodo: str,
            freq: str = "mensal", estat: str | None = None, area: Area | None = None,
            referencia: str | None = None, anomalia: str = "absoluta", saida: str = ".",
            formatos=("nc",), modo: str = "auto", conexoes: int | None = None,
            manter_diario: bool = False, quiet: bool = False, itens=None,
            pasta_local: str | None = None, log=None) -> list[str]:
    """Climatologia de `periodo` (ex.: 2071-2099) e, com `referencia` (ex.: 1981-2005),
    a anomalia em relação a ela. A referência usa a mesma simulação Eta; anos antes de
    2006 vêm do histórico. Devolve os arquivos gerados."""
    log = log or (lambda msg: None if quiet else print(msg, file=sys.stderr))
    os.makedirs(saida, exist_ok=True)
    diario = os.path.join(saida, "diario") if manter_diario else tempfile.mkdtemp(prefix="eta_clima_")
    kw = dict(area=area, modo=modo, conexoes=conexoes, quiet=quiet, itens=itens,
              pasta_local=pasta_local, log=log)
    try:
        a0, a1 = _periodo(periodo)
        log(f"recorte diário {a0}-{a1}")
        nc_f = recorte.recortar(variavel, dominio, gcm, cenario, a0, a1, saida=diario, **kw)[0]
        clim_f = clima.climatologia(clima.abrir(nc_f, variavel), freq, estat)
        base = f"{variavel}_{dominio}_{catalogo.simulacao(gcm)}_{cenario}_{freq}"
        resultado, nome = clim_f, f"{base}_clim{a0}-{a1}"
        if referencia:
            r0, r1 = _periodo(referencia)
            log(f"recorte diário da referência {r0}-{r1}")
            nc_r = recorte.recortar(variavel, dominio, gcm, cenario, r0, r1, saida=diario, **kw)[0]
            clim_r = clima.climatologia(clima.abrir(nc_r, variavel), freq, estat)
            resultado = clima.anomalia(clim_f, clim_r, anomalia)
            nome = f"{base}_anom-{anomalia}_{a0}-{a1}_vs_{r0}-{r1}"
        g = {"title": f"{resultado.attrs.get('long_name', variavel)}",
             "source": fonte(dominio, gcm, cenario),
             "history": f"gerado por eta-clima-tools {__version__}"}
        nc = clima.gravar(resultado, os.path.join(saida, nome + ".nc"), g)
        out = [nc]
        outros = [f for f in formatos if f != "nc"]
        if outros:
            out += figuras.converter(nc, outros, out_dir=saida, var=variavel)
            if "nc" not in formatos:
                os.remove(nc)
                out.remove(nc)
        return out
    finally:
        if not manter_diario:
            shutil.rmtree(diario, ignore_errors=True)


def produto_indices(lista, dominio: str, gcm: str, cenario: str, periodo: str,
                    base: str = "1961-1990", area: Area | None = None, media: bool = False,
                    saida: str = ".", formatos=("nc",), modo: str = "auto",
                    conexoes: int | None = None, quiet: bool = False, itens=None,
                    pasta_local: str | None = None, log=None) -> list[str]:
    """Séries anuais dos índices ETCCDI em `periodo` e, com media=True, a média do período.
    Os índices de percentil usam `base` (anos antes de 2006 vêm do histórico)."""
    from . import indices as ind

    log = log or (lambda msg: None if quiet else print(msg, file=sys.stderr))
    nomes = [ind._nome(n) for n in lista] if lista else list(ind.INDICES)
    os.makedirs(saida, exist_ok=True)
    diario = tempfile.mkdtemp(prefix="eta_clima_")
    kw = dict(area=area, modo=modo, conexoes=conexoes, quiet=quiet, itens=itens,
              pasta_local=pasta_local, log=log)
    a0, a1 = _periodo(periodo)
    b0, b1 = _periodo(base)
    cache: dict = {}

    def serie(var, ini, fim):
        if (var, ini, fim) not in cache:
            log(f"recorte diário de {var} {ini}-{fim}")
            nc = recorte.recortar(var, dominio, gcm, cenario, ini, fim, saida=diario, **kw)[0]
            cache[(var, ini, fim)] = clima.abrir(nc, var)
        return cache[(var, ini, fim)]

    out = []
    try:
        for nome in nomes:
            var, _, _, usa_base = ind.INDICES[nome]
            r = ind.calcular(nome, serie(var, a0, a1), serie(var, b0, b1) if usa_base else None)
            if media:
                t = r.indexes["time"]
                m = r.mean("time", skipna=True).expand_dims(time=[t[0]])
                m.attrs = {**r.attrs, "climatologia": f"{t[0].year}-{t[-1].year}",
                           "cell_methods": "time: anual time: mean over years"}
                m.name, r = nome, m
                arq = f"{nome}_{dominio}_{catalogo.simulacao(gcm)}_{cenario}_media{a0}-{a1}"
            else:
                arq = f"{nome}_{dominio}_{catalogo.simulacao(gcm)}_{cenario}_{a0}-{a1}"
            g = {"title": r.attrs["long_name"],
                 "source": fonte(dominio, gcm, cenario),
                 "history": f"gerado por eta-clima-tools {__version__}"}
            nc = clima.gravar(r, os.path.join(saida, arq + ".nc"), g)
            out.append(nc)
            outros = [f for f in formatos if f != "nc"]
            if outros:
                out += figuras.converter(nc, outros, out_dir=saida, var=nome)
                if "nc" not in formatos:
                    os.remove(nc)
                    out.remove(nc)
        return out
    finally:
        shutil.rmtree(diario, ignore_errors=True)


def _media_indice(r):
    t = r.indexes["time"]
    m = r.mean("time", skipna=True).expand_dims(time=[t[0]])
    m.attrs = {**r.attrs, "climatologia": f"{t[0].year}-{t[-1].year}",
               "cell_methods": "time: anual time: mean over years"}
    m.name = r.name
    return m


def campo_simulacao(alvo: str, dominio: str, gcm: str, cenario: str, periodo: str,
              freq: str = "mensal", estat: str | None = None, referencia: str | None = None,
              anomalia: str = "absoluta", base: str = "1961-1990", recortar=None):
    """Climatologia (ou média de um índice ETCCDI) de uma simulação Eta e, com referência, a anomalia.
    `alvo` é uma variável (pr, tas...) ou um índice (CDD, TX90p...). `recortar(var, ini, fim)`
    devolve a série diária."""
    from . import indices as ind

    a0, a1 = _periodo(periodo)
    eh_indice = any(alvo.lower() == k.lower() for k in ind.INDICES)
    if eh_indice:
        var, _, _, usa_base = ind.INDICES[ind._nome(alvo)]
        b = recortar(var, *_periodo(base)) if usa_base else None
        calc = lambda ini, fim: _media_indice(ind.calcular(alvo, recortar(var, ini, fim), b))  # noqa: E731
    else:
        calc = lambda ini, fim: clima.climatologia(recortar(alvo, ini, fim), freq, estat)  # noqa: E731
    fut = calc(a0, a1)
    if not referencia:
        return fut
    return clima.anomalia(fut, calc(*_periodo(referencia)), anomalia)


def produto_conjunto(alvo: str, dominio: str, cenario: str, periodo: str, membros=None,
                     freq: str = "mensal", estat: str | None = None, area: Area | None = None,
                     referencia: str | None = None, anomalia: str = "absoluta",
                     base: str = "1961-1990", saida: str = ".", formatos=("nc",),
                     modo: str = "auto", conexoes: int | None = None, quiet: bool = False,
                     itens=None, pasta_local: str | None = None, log=None) -> list[str]:
    """Conjunto de simulações do modelo Eta (padrão: todas as do domínio e cenário que têm
    a variável, ex.: Eta-BESM, Eta-CanESM2, Eta-HadGEM2-ES e Eta-MIROC5 no SAM-20):
    média, desvio, mínimo, máximo e, com referência, concordância de sinal da anomalia.
    `membros` aceita o nome da simulação (Eta-BESM) ou só o modelo forçante (BESM)."""
    from . import indices as ind

    log = log or (lambda msg: None if quiet else print(msg, file=sys.stderr))
    itens = itens if itens is not None else catalogo.itens()
    eh_indice = any(alvo.lower() == k.lower() for k in ind.INDICES)
    var = ind.variavel_de(alvo) if eh_indice else alvo
    if eh_indice:
        alvo = ind._nome(alvo)
    disp = sorted({i.gcm for i in catalogo.filtrar(itens, dominio, None, cenario) if var in i.ativos})
    por_nome = {d.lower(): d for d in disp}
    pedidos = [catalogo.forcante(m) for m in membros] if membros else disp
    falta = [m for m in pedidos if m.lower() not in por_nome]
    if falta:
        raise clima.ClimaError(
            f"sem {var} para {', '.join(catalogo.simulacao(m) for m in falta)} em {dominio}/{cenario}. "
            f"Simulações disponíveis: {', '.join(catalogo.simulacao(d) for d in disp)}")
    gcms = [por_nome[m.lower()] for m in pedidos]
    os.makedirs(saida, exist_ok=True)
    diario = tempfile.mkdtemp(prefix="eta_clima_")
    kw = dict(area=area, modo=modo, conexoes=conexoes, quiet=quiet, itens=itens,
              pasta_local=pasta_local, log=log)
    campos = {}
    try:
        for g in gcms:
            sim = catalogo.simulacao(g)

            def recortar(v, ini, fim, g=g, sim=sim):
                log(f"{sim}: recorte diário de {v} {ini}-{fim}")
                nc = recorte.recortar(v, dominio, g, cenario, ini, fim,
                                      saida=os.path.join(diario, sim), **kw)[0]
                return clima.abrir(nc, v)
            campos[sim] = campo_simulacao(alvo, dominio, g, cenario, periodo, freq, estat, referencia,
                                    anomalia, base, recortar)
    finally:
        shutil.rmtree(diario, ignore_errors=True)

    ds = clima.conjunto(campos, anomalia=bool(referencia))
    a0, a1 = _periodo(periodo)
    rot = "anual" if eh_indice else freq
    # os modelos forçantes vão no nome do arquivo, para saber de onde veio só pelo nome
    nome = f"{alvo}_{dominio}_conjunto-Eta-{'-'.join(gcms)}_{cenario}_{rot}_" + (
        f"anom-{anomalia}_{a0}-{a1}_vs_{referencia}" if referencia else f"clim{a0}-{a1}")
    sims = ", ".join(campos)
    g = {"title": f"conjunto de simulações do modelo Eta: {alvo} ({sims})",
         "source": (f"modelo Eta (INPE), domínio {dominio}, simulações {sims} "
                    f"(modelos forçantes {', '.join(gcms)}), cenário {cenario}, data.inpe.br"),
         "membros": sims,
         "n_membros": len(gcms),
         "modelos_forcantes": ", ".join(gcms),
         "driving_model_id": ", ".join(gcms),
         "rcm_model_id": "INPE-Eta",
         "domain": dominio,
         "experiment_id": cenario,
         "periodo": f"{a0}-{a1}",
         "history": f"gerado por eta-clima-tools {__version__}"}
    if referencia:
        g["periodo_referencia"] = referencia
    if eh_indice:
        g["periodo_base_percentis"] = base
    for v in ds.data_vars:  # também em cada variável, para aparecer junto dela (ncdump, PNG)
        ds[v].attrs["membros"] = sims
    nc = clima.gravar(ds, os.path.join(saida, nome + ".nc"), g)
    out = [nc]
    outros = [f for f in formatos if f != "nc"]
    if outros:
        for v in ds.data_vars:
            out += figuras.converter(nc, outros, out_dir=saida, var=v, base_name=f"{nome}_{v.split('_')[-1]}")
        if "nc" not in formatos:
            os.remove(nc)
            out.remove(nc)
    return out
