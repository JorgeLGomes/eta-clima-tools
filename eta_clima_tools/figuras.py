"""Cores e níveis dos PNG: as mesmas escalas das figuras operacionais do SisMOM.

O netcdf-subset-tools (sismom-subset) traz as escalas das figuras do SisMOM em
`netcdf_subset_tools.paletas`, mas só as reconhece pelos atributos dos arquivos do
SisMOM (source_id, table_id). Os arquivos do Eta CMIP5 do data.inpe.br não têm esses
atributos, então aqui a escala é escolhida pela variável e pela unidade, e a conversão
de unidade (K para °C, Pa para hPa, kg/kg para g/kg, kg m-2 s-1 para mm/dia) é ajustada
à unidade do arquivo.

| variável                | escala do SisMOM                 |
|-------------------------|----------------------------------|
| pr, prc (diária)        | Precipitação (mm/dia)            |
| pr, prc (total, mm)     | Precipitação acumulada (mm)      |
| tas, tasmax, tasmin, ts | Temperatura a 2 m (°C)           |
| psl                     | Pressão ao nível do mar (hPa)    |
| sfcWind                 | Vento a 10 m (m/s)               |
| huss                    | Umidade específica a 2 m (g/kg)  |

Anomalias, desvios e concordância ficam com a escala automática: as escalas do SisMOM
são de valores absolutos. O mesmo vale para as outras variáveis.
"""
from __future__ import annotations

import contextlib
import dataclasses

from netcdf_subset_tools import paletas
from netcdf_subset_tools import subset as nst

_TEMPERATURA = {"tas", "tasmax", "tasmin", "ts"}
_CHUVA = {"pr", "prc"}


def _unidade(u: str) -> str:
    return " ".join(str(u or "").strip().lower().replace("**", "").split())


def escala(nome: str, unidade: str, long_name: str = "") -> paletas.Escala | None:
    """Escala do SisMOM para a variável (nome sem sufixo, como no NetCDF), ou None."""
    if long_name.lower().startswith(("anomalia", "desvio", "concordância")):
        return None
    base = nome.lower()
    if base.endswith("_media"):  # média do conjunto Eta
        base = base[: -len("_media")]
    elif "_" in base:
        return None  # _desvio, _min, _max, _concordancia e índices
    u = _unidade(unidade)
    E = paletas.ESCALAS
    if base in _CHUVA:
        if u in ("mm/dia", "mm/day", "mm day-1", "mm d-1", "kg m-2 day-1", "mm/d"):
            return dataclasses.replace(E["besm_pr"], fator=1.0)
        if u in ("kg m-2 s-1", "kg/m2/s", "mm/s", "mm s-1"):
            return dataclasses.replace(E["besm_pr"], fator=86400.0)
        if u in ("mm", "kg m-2"):
            return E["pr_acum"]
        return None
    if base in _TEMPERATURA:
        if u in ("k", "kelvin"):
            return dataclasses.replace(E["eta_tas"], fator=1.0, soma=-273.15)
        if u in ("c", "°c", "degc", "degrees_c", "celsius", "degree_celsius"):
            return dataclasses.replace(E["eta_tas"], fator=1.0, soma=0.0)
        return None
    if base == "psl":
        if u == "pa":
            return dataclasses.replace(E["eta_psl"], fator=0.01)
        if u in ("hpa", "mb", "mbar"):
            return dataclasses.replace(E["eta_psl"], fator=1.0)
        return None
    if base == "sfcwind" and u in ("m/s", "m s-1", "m.s-1"):
        return E["eta_vento10m"]
    if base == "huss":
        if u in ("kg/kg", "kg kg-1", "1", ""):
            return dataclasses.replace(E["besm_huss"], fator=1000.0)
        if u in ("g/kg", "g kg-1"):
            return dataclasses.replace(E["besm_huss"], fator=1.0)
    return None


def _escala_campo(f):
    da = f.ds[f.name] if f.name in f.ds else None
    ln = str(da.attrs.get("long_name", "")) if da is not None else ""
    return escala(f.name, f.units or "", ln)


@contextlib.contextmanager
def paletas_sismom():
    """Durante o bloco, os PNG do netcdf-subset-tools usam as escalas do SisMOM escolhidas
    aqui (as variáveis sem escala continuam com a automática). Respeita o --paleta auto
    do netcdf-subset-tools (PALETAS_OPERACIONAIS)."""
    original = nst._escala

    def _escala(f):
        if not getattr(nst, "PALETAS_OPERACIONAIS", True):
            return None
        return _escala_campo(f) or original(f)

    nst._escala = _escala
    try:
        yield
    finally:
        nst._escala = original


def interpolar(sim: bool = True):
    """PNG interpolado (contornos preenchidos) em vez de uma caixa por ponto de grade
    (PNG_INTERPOLADO do netcdf-subset-tools, desde a v1.21)."""
    if not hasattr(nst, "PNG_INTERPOLADO"):
        raise RuntimeError("--interpolar precisa do netcdf-subset-tools 1.21 ou mais novo "
                           "(pip install --upgrade eta-clima-tools)")
    nst.PNG_INTERPOLADO = bool(sim)


def converter(nc: str, formatos, **kw) -> list[str]:
    """nst.convert com as escalas do SisMOM nos PNG."""
    with paletas_sismom():
        return nst.convert(nc, formatos, **kw)
