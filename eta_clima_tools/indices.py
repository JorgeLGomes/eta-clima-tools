"""Índices de extremos climáticos do ETCCDI, anuais, a partir de séries diárias.

Chuva (pr, em mm/dia): CDD, CWD, Rx1day, Rx5day, R95p, R20mm, PRCPTOT.
Temperatura (°C): TXx (tasmax), TNn (tasmin), TX90p (tasmax), TN10p (tasmin).

Definições do ETCCDI (http://etccdi.pacificclimate.org/list_27_indices.shtml), com
dia chuvoso quando pr >= 1 mm. Escolhas desta implementação:

- Períodos secos e chuvosos (CDD, CWD) são contados dentro de cada ano: uma
  sequência que atravessa 31 de dezembro conta em cada ano só a sua parte.
- Rx5day usa a soma de 5 dias que termina no ano.
- Os percentis (R95p, TX90p, TN10p) vêm do período base, por padrão 1961-1990.
  TX90p e TN10p usam percentis por dia do calendário com janela de 5 dias. Os anos
  dentro do período base não passam pelo bootstrap do ETCCDI, então nesses anos
  TX90p e TN10p ficam levemente enviesados (perto de 10%).
- Anos incompletos são descartados.
- Vale para qualquer calendário (inclusive 360_day): o dia do calendário vai de 1
  ao tamanho do ano do arquivo.
"""
from __future__ import annotations

import numpy as np
import xarray as xr

from . import tempo

DIA_CHUVOSO = 1.0  # mm

INDICES = {
    # nome: (variável, descrição, unidade, precisa de período base)
    "CDD": ("pr", "maior sequência de dias secos (pr < 1 mm)", "dias", False),
    "CWD": ("pr", "maior sequência de dias chuvosos (pr >= 1 mm)", "dias", False),
    "Rx1day": ("pr", "máxima precipitação em 1 dia", "mm", False),
    "Rx5day": ("pr", "máxima precipitação em 5 dias consecutivos", "mm", False),
    "R95p": ("pr", "precipitação total nos dias acima do percentil 95 dos dias chuvosos do período base",
             "mm", True),
    "R20mm": ("pr", "número de dias com pr >= 20 mm", "dias", False),
    "PRCPTOT": ("pr", "precipitação total nos dias chuvosos", "mm", False),
    "TXx": ("tasmax", "máxima da temperatura máxima diária", "°C", False),
    "TNn": ("tasmin", "mínima da temperatura mínima diária", "°C", False),
    "TX90p": ("tasmax", "porcentagem de dias com temperatura máxima acima do percentil 90 "
              "do dia do calendário no período base", "%", True),
    "TN10p": ("tasmin", "porcentagem de dias com temperatura mínima abaixo do percentil 10 "
              "do dia do calendário no período base", "%", True),
}


class IndiceError(Exception):
    pass


def variavel_de(indice: str) -> str:
    return INDICES[_nome(indice)][0]


def _nome(indice: str) -> str:
    for k in INDICES:
        if k.lower() == indice.lower():
            return k
    raise IndiceError(f"índice desconhecido: {indice} (use {', '.join(INDICES)})")


# ------------------------------------------------------------- unidades ---

def em_mm_dia(pr: xr.DataArray) -> xr.DataArray:
    u = str(pr.attrs.get("units", "")).lower().replace(" ", "")
    if u in ("kgm-2s-1", "kg/m2/s", "kgm**-2s**-1", "kg/m^2/s"):
        pr = pr * 86400.0
    elif u not in ("mm/dia", "mm/day", "mmday-1", "mm/d", "mmd-1", "mm"):
        raise IndiceError(f"unidade de precipitação não reconhecida: {pr.attrs.get('units')!r}")
    return pr


def em_celsius(t: xr.DataArray) -> xr.DataArray:
    u = str(t.attrs.get("units", "")).lower().strip()
    if u in ("k", "kelvin"):
        return t - 273.15
    if u in ("grau celsius", "graus celsius", "degc", "°c", "celsius", "c", "degree_celsius"):
        return t
    raise IndiceError(f"unidade de temperatura não reconhecida: {t.attrs.get('units')!r}")


# --------------------------------------------------------------- apoio ---

def _anos_completos(da: xr.DataArray) -> xr.DataArray:
    cal = tempo.normaliza_calendario(getattr(da.indexes["time"][0], "calendar", "standard"))
    anos = np.array([t.year for t in da.indexes["time"]])
    ok = np.zeros(len(anos), bool)
    for a in np.unique(anos):
        n = sum(tempo.dias_no_mes(int(a), m, cal) for m in range(1, 13))
        sel = anos == a
        ok[sel] = sel.sum() >= n
    if not ok.any():
        raise IndiceError("nenhum ano completo na série")
    return da.isel(time=np.nonzero(ok)[0])


def _por_ano(da: xr.DataArray, fn) -> xr.DataArray:
    """Aplica fn(bloco numpy (tempo, ...)) -> (...) em cada ano; tempo = 1º dia do ano."""
    t = da.indexes["time"]
    anos = np.array([x.year for x in t])
    saidas, rotulos = [], []
    v = da.values
    for a in np.unique(anos):
        idx = np.nonzero(anos == a)[0]
        saidas.append(fn(v[idx]))
        rotulos.append(t[idx[0]])
    dims = da.dims
    coords = {d: da[d] for d in dims if d != "time" and d in da.coords}
    return xr.DataArray(np.stack(saidas), dims=dims, coords={"time": rotulos, **coords})


def _maior_sequencia(cond: np.ndarray) -> np.ndarray:
    cur = np.zeros(cond.shape[1:], np.int32)
    mx = np.zeros_like(cur)
    for k in range(cond.shape[0]):
        cur = (cur + 1) * cond[k]
        np.maximum(mx, cur, out=mx)
    return mx.astype("f4")


def _mascara_nan(bloco: np.ndarray, saida: np.ndarray) -> np.ndarray:
    """NaN onde o ponto não tem dado nenhum no ano (ex.: fora do domínio)."""
    vazio = np.all(np.isnan(bloco), axis=0)
    saida = saida.astype("f4")
    saida[vazio] = np.nan
    return saida


def _dia_do_ano(t) -> np.ndarray:
    return np.array([x.dayofyr for x in t])


def percentis_calendario(base: xr.DataArray, q: float, janela: int = 5) -> tuple[np.ndarray, int]:
    """Percentil q (0-100) por dia do calendário, com janela centrada de `janela` dias,
    sobre os anos do período base. Devolve (array (n_dias, ...), n_dias)."""
    t = base.indexes["time"]
    doy = _dia_do_ano(t)
    n = int(doy.max())
    v = base.values
    meia = janela // 2
    out = np.empty((n,) + v.shape[1:], "f4")
    for d in range(1, n + 1):
        viz = [((d - 1 + k) % n) + 1 for k in range(-meia, meia + 1)]
        sel = np.isin(doy, viz)
        out[d - 1] = np.nanpercentile(v[sel], q, axis=0)
    return out, n


# -------------------------------------------------------------- índices ---

def calcular(indice: str, da: xr.DataArray, base: xr.DataArray | None = None) -> xr.DataArray:
    """Série anual do índice. `da` é a série diária da variável do índice; `base` é a
    série diária do período base (necessária para R95p, TX90p e TN10p)."""
    nome = _nome(indice)
    var, desc, unid, usa_base = INDICES[nome]
    if usa_base and base is None:
        raise IndiceError(f"{nome} precisa do período base")
    conv = em_mm_dia if var == "pr" else em_celsius
    x = _anos_completos(conv(da))
    b = conv(base) if base is not None else None

    if nome == "CDD":
        r = _por_ano(x, lambda v: _mascara_nan(v, _maior_sequencia(v < DIA_CHUVOSO)))
    elif nome == "CWD":
        r = _por_ano(x, lambda v: _mascara_nan(v, _maior_sequencia(v >= DIA_CHUVOSO)))
    elif nome == "Rx1day":
        r = _por_ano(x, lambda v: np.nanmax(v, axis=0))
    elif nome == "Rx5day":
        s5 = x.rolling(time=5, min_periods=5).sum()
        r = _por_ano(s5, lambda v: np.nanmax(v, axis=0))
    elif nome == "R20mm":
        r = _por_ano(x, lambda v: _mascara_nan(v, np.sum(v >= 20.0, axis=0)))
    elif nome == "PRCPTOT":
        r = _por_ano(x, lambda v: _mascara_nan(v, np.nansum(np.where(v >= DIA_CHUVOSO, v, 0.0), axis=0)))
    elif nome == "R95p":
        bv = b.values
        p95 = np.nanpercentile(np.where(bv >= DIA_CHUVOSO, bv, np.nan), 95, axis=0)
        r = _por_ano(x, lambda v: _mascara_nan(v, np.nansum(np.where(v > p95, v, 0.0), axis=0)))
    elif nome == "TXx":
        r = _por_ano(x, lambda v: np.nanmax(v, axis=0))
    elif nome == "TNn":
        r = _por_ano(x, lambda v: np.nanmin(v, axis=0))
    else:  # TX90p, TN10p
        q, acima = (90, True) if nome == "TX90p" else (10, False)
        limiar, n = percentis_calendario(b, q)
        doy = np.minimum(_dia_do_ano(x.indexes["time"]), n) - 1
        lim = limiar[doy]
        exc = (x.values > lim) if acima else (x.values < lim)
        validos = np.isfinite(x.values)
        cont = x.copy(data=exc & validos).astype("f4")
        nval = x.copy(data=validos).astype("f4")
        r = 100.0 * _por_ano(cont, lambda v: v.sum(axis=0)) / _por_ano(nval, lambda v: v.sum(axis=0)).where(
            lambda z: z > 0)
    r.name = nome
    r.attrs = {"long_name": f"{nome}: {desc}", "units": unid, "indice_etccdi": nome,
               "variavel_origem": var}
    if usa_base:
        bt = base.indexes["time"]
        r.attrs["periodo_base"] = f"{bt[0].year}-{bt[-1].year}"
    r.attrs["cell_methods"] = "time: anual"
    return r
