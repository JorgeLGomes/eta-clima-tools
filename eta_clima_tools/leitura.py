"""Metadados, seleção e gravação do recorte, com os dois modos de leitura.

Modo remoto: lê só os blocos HDF5 necessários por HTTP Range (núcleo do
netcdf-subset-tools). Serve para mapas e recortes de área em períodos curtos.

Modo local: lê de uma cópia local do arquivo inteiro (ver local.py). Serve para
séries longas num ponto e para os serviços climáticos.

Nos arquivos do data.inpe.br cada bloco é um dia do domínio inteiro, então uma
série num ponto toca todos os blocos do período. O modo automático escolhe o local
quando a fração de blocos lidos passa de LIMITE_LOCAL (ou quando a cópia já existe).
"""
from __future__ import annotations

import os
from dataclasses import dataclass
from datetime import datetime, timezone

import cftime
import h5py
import numpy as np

from netcdf_subset_tools import subset as nst

from . import __version__, tempo

LIMITE_LOCAL = float(os.environ.get("ETA_LIMITE_LOCAL", "0.25"))
MEM_BLOCO = 2**20  # bytes por bloco de saída (aprox.), para séries pontuais não virarem 10 mil blocos minúsculos


class LeituraError(Exception):
    pass


# --------------------------------------------------------------- metadados ---

def _abrir(fonte: str):
    if fonte.startswith(("http://", "https://")):
        return nst._open_remote(fonte, 2**18, "blockcache")
    return open(fonte, "rb")


def _ler_meta(fonte: str, variavel: str) -> nst.VarMeta:
    with _abrir(fonte) as f:
        if f.read(4) != b"\x89HDF":
            raise LeituraError(f"{fonte} não é NetCDF4/HDF5")
        f.seek(0)
        with h5py.File(f, "r") as h:
            if variavel not in h:
                cands = [k for k, v in h.items() if isinstance(v, h5py.Dataset) and v.ndim >= 2]
                if len(cands) != 1:
                    raise LeituraError(f"variável {variavel} não está em {fonte}")
                variavel = cands[0]
            d = h[variavel]
            dims = [dl[0].name.lstrip("/") if len(dl) else f"dim{i}" for i, dl in enumerate(d.dims)]
            coords, cattrs, cdtypes = {}, {}, {}
            for dim in dims:
                if dim in h:
                    coords[dim] = h[dim][()]
                    cattrs[dim] = nst._clean_attrs(h[dim].attrs)
                    cdtypes[dim] = h[dim].dtype
            axes = nst._detect_axes(dims, cattrs)
            tempos = None
            if "T" in axes and axes["T"] in coords:
                ta = cattrs[axes["T"]]
                tempos = tempo.indice(coords[axes["T"]], ta.get("units"), ta.get("calendar"))
            return nst.VarMeta(
                url=fonte, name=variavel, dims=tuple(dims), shape=d.shape,
                chunks=d.chunks or d.shape, dtype=d.dtype, filters=nst._filter_names(d),
                attrs=nst._clean_attrs(d.attrs), global_attrs=nst._clean_attrs(h.attrs),
                coords=coords, coord_attrs=cattrs, coord_dtypes=cdtypes, axes=axes,
                times=tempos, aux={}, dim_sizes={},
                chunk_index=nst._chunk_index(d) if d.chunks is None else {},
            )


def carregar_meta(fonte: str, variavel: str) -> nst.VarMeta:
    """Metadados de uma variável (URL ou arquivo local). Os de URL ficam em cache e são
    revalidados pelo ETag; o índice de blocos já consultado volta junto do cache."""
    if not fonte.startswith(("http://", "https://")):
        return _ler_meta(fonte, variavel)
    ver = nst._validator(fonte)
    chave = f"{fonte}|{variavel}"
    hit = nst.cache_get("eta-meta", chave)
    if hit is not None and hit["meta"].validator == ver:
        meta = hit["meta"]
        ck = nst.cache_get("blocos", chave)
        if ck is not None and ck.get("validator") == ver:
            meta.chunk_index.update(ck["index"])
        return meta
    with nst.h5_lock():
        meta = nst.retry(_ler_meta, fonte, variavel)
    meta.validator = ver
    nst.cache_put("eta-meta", chave, {"meta": meta})
    return meta


def calendario(meta) -> str:
    return tempo.normaliza_calendario(meta.coord_attrs.get(meta.axes.get("T"), {}).get("calendar"))


# ----------------------------------------------------------------- seleção ---

@dataclass
class Area:
    """Caixa (lon_min, lat_min, lon_max, lat_max) ou ponto (lon, lat)."""
    lon_min: float | None = None
    lat_min: float | None = None
    lon_max: float | None = None
    lat_max: float | None = None

    @classmethod
    def ponto(cls, lon: float, lat: float) -> "Area":
        return cls(lon, lat, lon, lat)

    @classmethod
    def caixa(cls, lon_min, lat_min, lon_max, lat_max) -> "Area":
        return cls(lon_min, lat_min, lon_max, lat_max)


def selecao(meta, area: Area | None, inicio=None, fim=None):
    """(índices por dimensão, novas longitudes). inicio/fim: texto ou cftime."""
    a = area or Area()
    q = nst.Query(lat_min=a.lat_min, lat_max=a.lat_max, lon_min=a.lon_min, lon_max=a.lon_max)
    sel, new_lon = nst.build_selection(meta, q)
    tdim = meta.axes.get("T")
    if tdim in meta.dims and meta.times is not None:
        sel[meta.dims.index(tdim)] = tempo.selecionar(meta.times, inicio, fim)
    return sel, new_lon


def blocos(meta, sel) -> int:
    """Quantos blocos a seleção toca (sem consultar o índice)."""
    return int(np.prod([len({int(i) // c for i in idx}) for idx, c in zip(sel, meta.chunks)]))


def bytes_estimados(meta, sel, tamanho_arquivo: int | None) -> int:
    """Bytes a ler no modo remoto, pela média de bytes por bloco do arquivo."""
    if not tamanho_arquivo:
        return blocos(meta, sel) * int(np.prod(meta.chunks)) * meta.dtype.itemsize
    return int(blocos(meta, sel) * tamanho_arquivo / max(meta.n_chunks, 1))


def fracao_blocos(meta, sel) -> float:
    return blocos(meta, sel) / max(meta.n_chunks, 1)


def escolhe_modo(meta, sel, modo: str = "auto", tem_copia: bool = False) -> str:
    if modo in ("remoto", "local"):
        return modo
    if modo != "auto":
        raise LeituraError(f"modo desconhecido: {modo} (use auto, remoto ou local)")
    return "local" if tem_copia or fracao_blocos(meta, sel) > LIMITE_LOCAL else "remoto"


# ----------------------------------------------------------------- gravação ---

@dataclass
class Parte:
    meta: object          # VarMeta (sempre lido da URL, para o histórico)
    sel: list
    new_lon: object = None
    local: str | None = None  # caminho da cópia local; None = leitura remota


def _bloco_tempo(sizes, dims, tdim) -> tuple:
    """Blocos da saída: vários tempos por bloco quando a área é pequena."""
    n_esp = int(np.prod([n for d, n in zip(dims, sizes) if d != tdim])) or 1
    nt = max(1, min(MEM_BLOCO // (4 * n_esp), 4096))
    return tuple(min(nt, n) if d == tdim else n for d, n in zip(dims, sizes))


def gravar(partes: list[Parte], saida: str, *, complevel: int = 4, quiet: bool = False,
           concurrency: int | None = None) -> str:
    """Grava o recorte em NetCDF4, juntando as partes no eixo do tempo."""
    import netCDF4

    tn = nst.tuning()
    concurrency = concurrency or tn.concurrency
    meta0, sel0, new_lon = partes[0].meta, partes[0].sel, partes[0].new_lon
    tdim = meta0.axes.get("T")
    tpos = meta0.dims.index(tdim) if tdim in meta0.dims else None
    sizes = [len(i) for i in sel0]
    if tpos is not None:
        sizes[tpos] = sum(len(p.sel[tpos]) for p in partes)
    if 0 in sizes:
        raise LeituraError("a seleção ficou vazia (confira o período e a área)")
    cal = calendario(meta0)
    for p in partes[1:]:
        if calendario(p.meta) != cal:
            raise LeituraError("as partes usam calendários diferentes")

    total = sum((int(np.prod([len(i) for i in p.sel])) * p.meta.dtype.itemsize if p.local else
                 nst.remote_bytes(p.meta, p.sel)) for p in partes)
    prog = nst.Progress(total, quiet)
    os.makedirs(os.path.dirname(os.path.abspath(saida)), exist_ok=True)
    tmp = saida + ".part"
    with nst.HDF_LOCK:
        nc = netCDF4.Dataset(tmp, "w", format="NETCDF4")
    try:
        with nst.HDF_LOCK:
            g = dict(meta0.global_attrs)
            stamp = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            g["history"] = (f"{stamp}: recorte gerado por eta-clima-tools {__version__}"
                            + (f"\n{g['history']}" if "history" in g else ""))
            g["source_url"] = " ".join(p.meta.url for p in partes)
            nc.setncatts(g)
            for dim, n in zip(meta0.dims, sizes):
                nc.createDimension(dim, n)
            for dim, idx in zip(meta0.dims, sel0):
                if dim not in meta0.coords:
                    continue
                cv = nc.createVariable(dim, meta0.coord_dtypes[dim].newbyteorder("="), (dim,))
                cv.setncatts({k: v for k, v in meta0.coord_attrs[dim].items() if k != "_FillValue"})
                if dim == tdim and len(partes) > 1:
                    datas = np.concatenate([np.asarray(p.meta.times)[p.sel[tpos]] for p in partes])
                    cv[:] = cftime.date2num(list(datas), meta0.coord_attrs[dim].get("units"), calendar=cal)
                elif dim == meta0.axes.get("X") and new_lon is not None:
                    cv[:] = new_lon
                else:
                    cv[:] = meta0.coords[dim][idx]
            var = nc.createVariable(meta0.name, meta0.dtype.newbyteorder("="), meta0.dims,
                                    zlib=complevel > 0, complevel=max(1, complevel),
                                    chunksizes=_bloco_tempo(sizes, meta0.dims, tdim),
                                    fill_value=meta0.fill_value)
            var.setncatts({k: v for k, v in meta0.attrs.items() if k != "_FillValue"})

        toff = 0
        for p in partes:
            offs = [toff if i == tpos else 0 for i in range(len(p.sel))]
            if p.local:
                _copiar_local(p.local, p.meta, p.sel, offs, var, tpos, prog)
            elif p.meta.fast_path:
                nst._copy_fast(p.meta, p.sel, offs, var, concurrency,
                               nst.batch_for(p.meta, concurrency, tn.mem_budget), prog)
            else:
                nst._copy_h5py(p.meta, p.sel, offs, var, prog)
            if tpos is not None:
                toff += len(p.sel[tpos])
    finally:
        with nst.HDF_LOCK:
            nc.close()
    prog.close()
    os.replace(tmp, saida)
    return saida


def _copiar_local(caminho, meta, sel, offs, var, tpos, prog, passo: int = 64):
    """Lê da cópia local em fatias de `passo` tempos (cada bloco do arquivo é um tempo)."""
    with nst.h5_lock(), h5py.File(caminho, "r") as h:
        d = h[meta.name]
        if d.shape != tuple(meta.shape):
            raise LeituraError(f"{caminho}: forma {d.shape} difere da do servidor {meta.shape}")
        lo = [int(i.min()) for i in sel]
        hi = [int(i.max()) + 1 for i in sel]
        tsel = sel[tpos] if tpos is not None else np.arange(1)
        for k in range(0, len(tsel), passo):
            tk = tsel[k:k + passo]
            fat = [slice(a, b) for a, b in zip(lo, hi)]
            idx = [i - a for i, a in zip(sel, lo)]
            if tpos is not None:
                fat[tpos] = slice(int(tk.min()), int(tk.max()) + 1)
                idx[tpos] = tk - int(tk.min())
            bloco = d[tuple(fat)][np.ix_(*idx)]
            outer = [np.arange(len(i)) + o for i, o in zip(sel, offs)]
            if tpos is not None:
                outer[tpos] = np.arange(k, k + len(tk)) + offs[tpos]
            with nst.HDF_LOCK:
                nst._assign(var, outer, bloco)
            prog.add(bloco.nbytes)
