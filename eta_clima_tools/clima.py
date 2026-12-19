"""Serviços climáticos sobre recortes diários: agregações, climatologias e anomalias.

Tudo trabalha com xarray e datas cftime, então vale para o calendário padrão e para
o 360_day. As funções recebem e devolvem DataArray; `abrir` lê um recorte NetCDF
gerado por `recortar`, e `gravar` escreve o resultado com metadados CF
(cell_methods e climatology_bounds), pronto para as conversões.

Estatística padrão por variável: soma para precipitação e outros fluxos acumuláveis
(o total do mês, da estação ou do ano) e média para o resto.
"""
from __future__ import annotations

import numpy as np
import xarray as xr

from . import tempo

FREQS = {"mensal": "MS", "sazonal": "QS-DEC", "anual": "YS"}
ESTATS = ("media", "soma", "max", "min")
SOMA_PADRAO = {"pr", "prsn", "evspsbl", "mrros"}
ESTACOES = {12: "DJF", 3: "MAM", 6: "JJA", 9: "SON"}
_CELL = {"media": "mean", "soma": "sum", "max": "maximum", "min": "minimum"}


class ClimaError(Exception):
    pass


def estat_padrao(variavel: str) -> str:
    return "soma" if variavel in SOMA_PADRAO else "media"


def abrir_ds(caminho: str) -> xr.Dataset:
    """open_dataset com datas cftime em qualquer versão do xarray."""
    coder = getattr(getattr(xr, "coders", None), "CFDatetimeCoder", None)
    if coder is not None:
        return xr.open_dataset(caminho, decode_times=coder(use_cftime=True))
    return xr.open_dataset(caminho, use_cftime=True)


def abrir(caminho: str, variavel: str | None = None) -> xr.DataArray:
    ds = abrir_ds(caminho)
    if variavel is None:
        variavel = next(v for v in ds.data_vars if ds[v].ndim >= 1 and "time" in ds[v].dims)
    da = ds[variavel].load()
    ds.close()
    return da


def _calendario(da) -> str:
    return tempo.normaliza_calendario(getattr(da.time.values[0], "calendar", "standard"))


def _dias_esperados(inicio, freq: str, cal: str) -> int:
    meses = {"MS": 1, "QS-DEC": 3, "YS": 12}[freq]
    ano, mes, n = inicio.year, inicio.month, 0
    for _ in range(meses):
        n += tempo.dias_no_mes(ano, mes, cal)
        ano, mes = (ano + 1, 1) if mes == 12 else (ano, mes + 1)
    return n


def agregar(da: xr.DataArray, freq: str = "mensal", estat: str | None = None,
            completos: bool = True) -> xr.DataArray:
    """Série diária -> mensal, sazonal (DJF, MAM, JJA, SON) ou anual.

    Com completos=True (padrão), descarta os períodos sem todos os dias, como o DJF
    que começa em dezembro do ano anterior ao recorte."""
    if freq not in FREQS:
        raise ClimaError(f"frequência desconhecida: {freq} (use {', '.join(FREQS)})")
    estat = estat or estat_padrao(da.name or "")
    if estat not in ESTATS:
        raise ClimaError(f"estatística desconhecida: {estat} (use {', '.join(ESTATS)})")
    r = da.resample(time=FREQS[freq])
    out = {"media": r.mean, "soma": r.sum, "max": r.max, "min": r.min}[estat]()
    if estat == "soma":  # soma de um período só com faltas não é zero
        out = out.where(r.count() > 0)
    if completos:
        cal = _calendario(da)
        n = da.notnull().any([d for d in da.dims if d != "time"]) if da.ndim > 1 else da.notnull()
        cont = n.resample(time=FREQS[freq]).count()
        esperado = xr.DataArray([_dias_esperados(t, FREQS[freq], cal) for t in cont.time.values],
                                dims="time", coords={"time": cont.time})
        # passos diários: o recorte pode começar ou terminar no meio do período
        nt = da.time.size
        ok = cont >= esperado if nt > 1 else cont > 0
        out = out.sel(time=ok.values)
        if out.time.size == 0:
            raise ClimaError(f"nenhum período {freq} completo no recorte")
    out.attrs = dict(da.attrs)
    unid = da.attrs.get("units", "")
    if estat == "soma" and unid.lower().replace(" ", "") in ("mm/dia", "mm/day", "mmday-1", "mm/d"):
        out.attrs["units"] = "mm"
    out.attrs["cell_methods"] = f"time: {_CELL[estat]} ({freq})"
    out.name = da.name
    return out


def _soma_meses(t, n: int):
    import cftime
    m = t.month - 1 + n
    return cftime.datetime(t.year + m // 12, m % 12 + 1, 1, calendar=t.calendar)


def climatologia(da: xr.DataArray, freq: str = "mensal", estat: str | None = None,
                 inicio: str | None = None, fim: str | None = None) -> xr.DataArray:
    """Média dos totais (ou médias) mensais, sazonais ou anuais no período.

    O eixo de tempo fica com uma data por mês (12), por estação (4) ou uma só, no
    primeiro ano do período, e os limites do período vão em climatology_bounds."""
    if inicio or fim:
        da = da.isel(time=tempo.selecionar(da.indexes["time"], inicio, fim))
    ag = agregar(da, freq, estat)
    t = list(ag.indexes["time"])
    passo = {"mensal": 1, "sazonal": 3, "anual": 12}[freq]
    grupos = [0] if freq == "anual" else sorted({x.month for x in t}, key=lambda m: (m - t[0].month) % 12)
    partes, ini, fim = [], [], []
    for m in grupos:
        sel = [k for k, x in enumerate(t) if freq == "anual" or x.month == m]
        partes.append(ag.isel(time=sel).mean("time", skipna=True))
        ini.append(t[sel[0]])
        fim.append(_soma_meses(t[sel[-1]], passo))
    clim = xr.concat(partes, dim="time").assign_coords(time=ini)
    clim = clim.assign_coords(limite_fim=("time", fim))
    clim.attrs = dict(ag.attrs)
    from datetime import timedelta
    a0, a1 = t[0].year, (max(fim) - timedelta(days=1)).year
    clim.attrs["cell_methods"] = f"{ag.attrs['cell_methods']} time: mean over years"
    clim.attrs["climatologia"] = f"{a0}-{a1}"
    clim.attrs["anos"] = int(a1 - a0 + 1)
    if freq == "sazonal":
        clim = clim.assign_coords(estacao=("time", [ESTACOES[x.month] for x in clim.indexes["time"]]))
    clim.name = ag.name
    return clim


def anomalia(futuro: xr.DataArray, referencia: xr.DataArray, tipo: str = "absoluta") -> xr.DataArray:
    """Futuro menos referência (absoluta) ou variação relativa em % (percentual),
    casando mês com mês, estação com estação, ou o ano."""
    if tipo not in ("absoluta", "percentual"):
        raise ClimaError(f"tipo de anomalia desconhecido: {tipo} (use absoluta ou percentual)")
    mf = [t.month for t in futuro.indexes["time"]]
    mr = [t.month for t in referencia.indexes["time"]]
    if mf != mr:
        raise ClimaError("futuro e referência precisam ter a mesma frequência")
    ref = referencia.assign_coords(time=futuro.time)
    for d in futuro.dims:
        if d != "time" and futuro.sizes[d] != ref.sizes.get(d):
            raise ClimaError(f"grades diferentes na dimensão {d}")
        if d != "time":
            ref = ref.assign_coords({d: futuro[d]})
    if tipo == "absoluta":
        out = futuro - ref
        out.attrs["units"] = futuro.attrs.get("units", "")
    else:
        out = 100.0 * (futuro - ref) / ref.where(np.abs(ref) > 1e-6)
        out.attrs["units"] = "%"
    for k in ("cell_methods",):
        if k in futuro.attrs:
            out.attrs[k] = futuro.attrs[k]
    out.attrs["long_name"] = (f"anomalia {tipo} de {futuro.attrs.get('long_name', futuro.name)}: "
                              f"{futuro.attrs.get('climatologia')} menos {referencia.attrs.get('climatologia')}")
    out.attrs["periodo_futuro"] = futuro.attrs.get("climatologia", "")
    out.attrs["periodo_referencia"] = referencia.attrs.get("climatologia", "")
    out.name = futuro.name
    return out


def gravar(obj, caminho: str, global_attrs: dict | None = None) -> str:
    """NetCDF4 com o resultado (DataArray ou Dataset), no calendário de origem."""
    ds = obj.to_dataset(name=obj.name or "valor") if isinstance(obj, xr.DataArray) else obj.copy()
    ds.attrs.update(global_attrs or {})
    if "limite_fim" in ds.coords:
        lim = np.array([[a, b] for a, b in zip(ds.indexes["time"], ds["limite_fim"].values)], dtype=object)
        ds = ds.drop_vars("limite_fim")
        ds["climatology_bounds"] = (("time", "nv"), lim)
        ds["time"].attrs["climatology"] = "climatology_bounds"
    enc = {v: {"zlib": True, "complevel": 4} for v in ds.data_vars if v != "climatology_bounds"}
    t0 = ds.indexes["time"][0]
    enc["time"] = {"units": f"days since {t0.year:04d}-01-01", "calendar": _calendario(ds)}
    if "climatology_bounds" in ds:
        enc["climatology_bounds"] = {"units": enc["time"]["units"], "calendar": enc["time"]["calendar"]}
    ds.to_netcdf(caminho, encoding=enc)
    return caminho


def conjunto(membros: dict, anomalia: bool = False) -> xr.Dataset:
    """Estatísticas de um conjunto de simulações do modelo Eta (membros nomeados pela
    simulação, ex.: Eta-BESM, Eta-HadGEM2-ES): média, desvio padrão, mínimo e máximo e,
    para anomalias, a concordância de sinal (% dos membros com o mesmo sinal da média).

    Os membros podem ter calendários diferentes (360_day no Eta-HadGEM2-ES, herdado do
    modelo forçante): os campos são casados mês com mês (ou estação com estação), e o
    eixo de tempo do resultado é o do primeiro membro."""
    if len(membros) < 2:
        raise ClimaError("o conjunto precisa de pelo menos 2 simulações do Eta")
    nomes = list(membros)
    ref = membros[nomes[0]]
    meses = [t.month for t in ref.indexes["time"]]
    alinhados = []
    for g in nomes:
        m = membros[g]
        if [t.month for t in m.indexes["time"]] != meses:
            raise ClimaError(f"{g}: períodos (meses/estações) diferentes dos de {nomes[0]}")
        for d in ref.dims:
            if d == "time":
                continue
            if m.sizes.get(d) != ref.sizes[d] or (
                    d in ref.coords and not np.allclose(m[d].values, ref[d].values, atol=1e-4)):
                raise ClimaError(f"{g}: grade diferente da de {nomes[0]} na dimensão {d}")
        m = m.drop_vars([c for c in m.coords if c not in m.dims], errors="ignore")
        alinhados.append(m.assign_coords({d: ref[d] for d in ref.dims if d in ref.coords}))
    pilha = xr.concat(alinhados, dim=xr.DataArray(nomes, dims="membro", name="membro"))
    nome = ref.name or "valor"
    unid = ref.attrs.get("units", "")
    base_attrs = {k: v for k, v in ref.attrs.items() if k not in ("long_name", "units")}
    ln = ref.attrs.get("long_name", nome)
    ds = xr.Dataset({
        f"{nome}_media": pilha.mean("membro", skipna=False).assign_attrs(
            {**base_attrs, "long_name": f"média do conjunto Eta: {ln}", "units": unid}),
        f"{nome}_desvio": pilha.std("membro", ddof=1, skipna=False).assign_attrs(
            {"long_name": f"desvio padrão entre as simulações do conjunto Eta: {ln}", "units": unid}),
        f"{nome}_min": pilha.min("membro", skipna=False).assign_attrs(
            {"long_name": f"mínimo entre as simulações do conjunto Eta: {ln}", "units": unid}),
        f"{nome}_max": pilha.max("membro", skipna=False).assign_attrs(
            {"long_name": f"máximo entre as simulações do conjunto Eta: {ln}", "units": unid}),
    })
    if anomalia:
        sinal = np.sign(ds[f"{nome}_media"])
        conc = 100.0 * (np.sign(pilha) == sinal).sum("membro") / len(nomes)
        ds[f"{nome}_concordancia"] = conc.where(ds[f"{nome}_media"].notnull()).assign_attrs(
            {"long_name": f"concordância de sinal entre as simulações do conjunto Eta: {ln}", "units": "%"})
    if "limite_fim" in ref.coords:
        ds = ds.assign_coords(limite_fim=ref["limite_fim"])
    if "estacao" in ref.coords:
        ds = ds.assign_coords(estacao=ref["estacao"])
    ds.attrs["membros"] = ", ".join(nomes)
    ds.attrs["n_membros"] = len(nomes)
    return ds
