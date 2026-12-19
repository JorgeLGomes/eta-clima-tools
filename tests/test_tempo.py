import cftime
import numpy as np
import pytest

from eta_clima_tools import tempo


def test_30_de_fevereiro_no_360_day():
    d = tempo.parse_data("2071-02-30", "360_day")
    assert (d.month, d.day) == (2, 30)
    with pytest.raises(tempo.TempoError):
        tempo.parse_data("2071-02-30", "standard")


def test_fim_de_periodo():
    assert tempo.parse_data("2099", "360_day", fim=True).timetuple()[:3] == (2099, 12, 30)
    assert tempo.parse_data("2099", "standard", fim=True).timetuple()[:3] == (2099, 12, 31)
    assert tempo.parse_data("2072-02", "standard", fim=True).day == 29
    assert tempo.parse_data("2071-02", "noleap", fim=True).day == 28


def test_selecao_360_day():
    t = tempo.indice(np.arange(720) * 1440.0, "minutes since 2071-1-1", "360_day")
    assert len(tempo.selecionar(t, "2071", "2071")) == 360
    assert len(tempo.selecionar(t, "2071-02", "2071-02")) == 30
    idx = tempo.selecionar(t, "2072-02-30", "2072-02-30")
    assert len(idx) == 1 and t[idx[0]] == cftime.datetime(2072, 2, 30, calendar="360_day")


def test_formatos_de_data():
    assert tempo.parse_data("20710215").day == 15
    assert tempo.parse_data("2071-02-15T12").hour == 12
    with pytest.raises(tempo.TempoError):
        tempo.parse_data("15/02/2071")
