"""Servidor HTTP local com suporte a Range e NetCDF sintéticos no formato do data.inpe.br
(um bloco por dia com o domínio inteiro, gzip nível 1 + shuffle)."""
import hashlib
import http.server
import json
import os
import threading

import cftime
import numpy as np
import pytest

from netcdf_subset_tools import subset as nst

NY, NX = 20, 24
LAT = np.linspace(-26.8, -12.2, NY)
LON = np.linspace(-54.2, -34.8, NX)


def valor(t, j, i):
    """Valor sintético conhecido em cada (tempo, lat, lon)."""
    return np.float32(t * 0.01 + j * 100 + i)


def cria_nc(path, var, calendario, ano_ini, ano_fim):
    import netCDF4
    unidades = f"minutes since {ano_ini}-1-1 00:00:00"
    d0 = cftime.datetime(ano_ini, 1, 1, calendar=calendario)
    d1 = cftime.datetime(ano_fim + 1, 1, 1, calendar=calendario)
    nt = (d1 - d0).days
    nc = netCDF4.Dataset(path, "w", format="NETCDF4")
    nc.CORDEX_domain = "SEB-05"
    nc.createDimension("time", nt)
    nc.createDimension("lat", NY)
    nc.createDimension("lon", NX)
    t = nc.createVariable("time", "f8", ("time",))
    t.units, t.calendar, t.standard_name = unidades, calendario, "time"
    t[:] = np.arange(nt) * 1440.0
    la = nc.createVariable("lat", "f8", ("lat",))
    la.units, la[:] = "degrees_north", LAT
    lo = nc.createVariable("lon", "f8", ("lon",))
    lo.units, lo[:] = "degrees_east", LON
    v = nc.createVariable(var, "f4", ("time", "lat", "lon"), zlib=True, complevel=1, shuffle=True,
                          chunksizes=(1, NY, NX), fill_value=np.float32(1e20))
    v.units = "mm/dia"
    tt, jj, ii = np.meshgrid(np.arange(nt), np.arange(NY), np.arange(NX), indexing="ij")
    v[:] = valor(tt, jj, ii)
    nc.close()
    return nt


class _Range(http.server.SimpleHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send_head(self):
        path = self.translate_path(self.path)
        if not os.path.isfile(path):
            self.send_error(404)
            return None
        size = os.path.getsize(path)
        etag = f'"{int(os.path.getmtime(path))}-{size}"'
        rng = self.headers.get("Range")
        f = open(path, "rb")
        if rng and rng.startswith("bytes="):
            a, b = rng[6:].split("-")
            a, b = int(a), min(int(b) if b else size - 1, size - 1)
            self.send_response(206)
            self.send_header("Content-Range", f"bytes {a}-{b}/{size}")
            self.send_header("Content-Length", str(b - a + 1))
            f.seek(a)
            self._resta = b - a + 1
        else:
            self.send_response(200)
            self.send_header("Content-Length", str(size))
            self._resta = size
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("ETag", etag)
        self.end_headers()
        return f

    def copyfile(self, src, dst):
        dst.write(src.read(self._resta))


@pytest.fixture(autouse=True)
def cache_isolado(tmp_path, monkeypatch):
    monkeypatch.setattr(nst, "CACHE_DIR", str(tmp_path / "cache"))
    # os testes não podem achar um acervo em disco da máquina (/dados/grpeta/...)
    monkeypatch.setenv("ETA_CLIMA_ACERVO", "nenhum")
    from eta_clima_tools import acervo
    acervo.usar(None)
    nst._VALIDATORS.clear()
    yield


@pytest.fixture(scope="session")
def servidor(tmp_path_factory):
    raiz = tmp_path_factory.mktemp("srv")
    dados = raiz / "data"
    dados.mkdir()
    arquivos = {}
    for cen, nome_cen, a0, a1 in (("Historical", "Historical", 2003, 2005), ("RCP4.5", "RCP4.5", 2006, 2008)):
        (dados / "pr").mkdir(exist_ok=True)
        nome = f"pr_SEB-05_INPE-Eta-HadGEM2-ES_{nome_cen}_r1i1p1_INPE-Eta_v1_day_{a0}010100-{a1}123100.nc"
        p = dados / "pr" / nome
        cria_nc(str(p), "pr", "360_day", a0, a1)
        arquivos[(cen, a0, a1)] = p

    handler = lambda *a, **k: _Range(*a, directory=str(raiz), **k)  # noqa: E731
    srv = http.server.ThreadingHTTPServer(("127.0.0.1", 0), handler)
    th = threading.Thread(target=srv.serve_forever, daemon=True)
    th.start()
    base = f"http://127.0.0.1:{srv.server_address[1]}"
    feats = []
    for (cen, a0, a1), p in arquivos.items():
        sha = hashlib.sha256(p.read_bytes()).hexdigest()
        feats.append({
            "id": f"SEB_05_INPE_Eta_HadGEM2_ES_{cen}_r1i1p1_INPE_Eta_v1_day_{a0}-{a1}",
            "bbox": [-54.2, -26.8, -34.84, -12.15],
            "assets": {"pr": {"href": f"{base}/data/pr/{p.name}", "roles": ["data"],
                              "bdc:size": p.stat().st_size, "checksum:multihash": "1220" + sha}},
        })
    stac = raiz / "stac" / "collections" / "Teste" / "items"
    stac.parent.mkdir(parents=True)
    stac.write_text(json.dumps({"features": feats, "links": []}))
    yield {"base": base, "arquivos": arquivos, "stac": f"{base}/stac", "raiz": raiz}
    srv.shutdown()
