"""Produtos climáticos de ponta a ponta: recorte diário -> climatologia -> anomalia."""
from __future__ import annotations

import os
import shutil
import sys
import tempfile

from netcdf_subset_tools import subset as nst

from . import __version__, clima, recorte
from .leitura import Area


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
    a anomalia em relação a ela. A referência usa o mesmo GCM; anos antes de 2006 vêm
    do histórico. Devolve os arquivos gerados."""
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
        base = f"{variavel}_{dominio}_{gcm}_{cenario}_{freq}"
        resultado, nome = clim_f, f"{base}_clim{a0}-{a1}"
        if referencia:
            r0, r1 = _periodo(referencia)
            log(f"recorte diário da referência {r0}-{r1}")
            nc_r = recorte.recortar(variavel, dominio, gcm, cenario, r0, r1, saida=diario, **kw)[0]
            clim_r = clima.climatologia(clima.abrir(nc_r, variavel), freq, estat)
            resultado = clima.anomalia(clim_f, clim_r, anomalia)
            nome = f"{base}_anom-{anomalia}_{a0}-{a1}_vs_{r0}-{r1}"
        g = {"title": f"{resultado.attrs.get('long_name', variavel)}",
             "source": f"Eta {dominio} forçado por {gcm}, cenário {cenario} (data.inpe.br)",
             "history": f"gerado por eta-clima-tools {__version__}"}
        nc = clima.gravar(resultado, os.path.join(saida, nome + ".nc"), g)
        out = [nc]
        outros = [f for f in formatos if f != "nc"]
        if outros:
            out += nst.convert(nc, outros, out_dir=saida, var=variavel)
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
                arq = f"{nome}_{dominio}_{gcm}_{cenario}_media{a0}-{a1}"
            else:
                arq = f"{nome}_{dominio}_{gcm}_{cenario}_{a0}-{a1}"
            g = {"title": r.attrs["long_name"],
                 "source": f"Eta {dominio} forçado por {gcm}, cenário {cenario} (data.inpe.br)",
                 "history": f"gerado por eta-clima-tools {__version__}"}
            nc = clima.gravar(r, os.path.join(saida, arq + ".nc"), g)
            out.append(nc)
            outros = [f for f in formatos if f != "nc"]
            if outros:
                out += nst.convert(nc, outros, out_dir=saida, var=nome)
                if "nc" not in formatos:
                    os.remove(nc)
                    out.remove(nc)
        return out
    finally:
        shutil.rmtree(diario, ignore_errors=True)
