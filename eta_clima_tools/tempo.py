"""Tempo com calendários não padrão.

Os arquivos do Eta-HadGEM2-ES usam o calendário 360_day (12 meses de 30 dias, com
30 de fevereiro); os demais usam o calendário padrão. Tudo aqui trabalha com datas
cftime, que valem para qualquer calendário CF, em vez de pandas.Timestamp.
"""
from __future__ import annotations

import re

import cftime
import numpy as np
import xarray as xr

_DATA = re.compile(r"^(\d{4})(?:-?(\d{2})(?:-?(\d{2})(?:[T ]?(\d{2}))?)?)?$")


class TempoError(Exception):
    pass


def normaliza_calendario(cal: str | None) -> str:
    cal = (cal or "standard").lower()
    return "standard" if cal == "gregorian" else cal


def dias_no_mes(ano: int, mes: int, calendario: str) -> int:
    cal = normaliza_calendario(calendario)
    if cal == "360_day":
        return 30
    prox = cftime.datetime(ano + (mes == 12), mes % 12 + 1, 1, calendar=cal)
    return (prox - cftime.datetime(ano, mes, 1, calendar=cal)).days


def parse_data(texto: str, calendario: str = "standard", fim: bool = False) -> cftime.datetime:
    """Data no calendário do arquivo. Aceita AAAA, AAAA-MM, AAAA-MM-DD e AAAA-MM-DDTHH
    (ou sem hífens). Com fim=True, uma data incompleta vai para o último instante do
    ano, do mês ou do dia; assim --fim 2099 inclui 31/12/2099 (ou 30/12 no 360_day)."""
    m = _DATA.match(str(texto).strip())
    if not m:
        raise TempoError(f"data inválida: {texto!r} (use 2071, 2071-02, 2071-02-30 ou 2071-02-30T12)")
    ano = int(m.group(1))
    mes = int(m.group(2) or (12 if fim else 1))
    cal = normaliza_calendario(calendario)
    if not 1 <= mes <= 12:
        raise TempoError(f"mês inválido em {texto!r}")
    ndias = dias_no_mes(ano, mes, cal)
    dia = int(m.group(3) or (ndias if fim else 1))
    if not 1 <= dia <= ndias:
        raise TempoError(f"dia {dia} não existe em {mes:02d}/{ano} no calendário {cal}")
    hora = int(m.group(4) or (23 if fim and m.group(4) is None else 0))
    minuto = 59 if fim and m.group(4) is None else 0
    if not 0 <= hora <= 23:
        raise TempoError(f"hora inválida em {texto!r}")
    return cftime.datetime(ano, mes, dia, hora, minuto, calendar=cal)


def indice(valores, unidades: str, calendario: str | None) -> xr.CFTimeIndex:
    """Índice de tempo (CFTimeIndex) a partir dos valores numéricos do arquivo."""
    cal = normaliza_calendario(calendario)
    datas = cftime.num2date(np.asarray(valores), unidades, calendar=cal,
                            only_use_cftime_datetimes=True, only_use_python_datetimes=False)
    return xr.CFTimeIndex(np.atleast_1d(datas))


def selecionar(tempos: xr.CFTimeIndex, inicio=None, fim=None) -> np.ndarray:
    """Índices dos tempos entre inicio e fim (inclusive). inicio/fim podem ser texto."""
    cal = tempos.calendar if len(tempos) else "standard"
    if isinstance(inicio, str):
        inicio = parse_data(inicio, cal)
    if isinstance(fim, str):
        fim = parse_data(fim, cal, fim=True)
    mask = np.ones(len(tempos), bool)
    if inicio is not None:
        mask &= np.asarray(tempos >= inicio)
    if fim is not None:
        mask &= np.asarray(tempos <= fim)
    return np.nonzero(mask)[0]


def rotulo(t) -> str:
    """AAAAMMDDHH, para nomes de arquivo."""
    return f"{t.year:04d}{t.month:02d}{t.day:02d}{t.hour:02d}"
