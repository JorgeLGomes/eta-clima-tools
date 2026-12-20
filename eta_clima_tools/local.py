"""Cópia local dos arquivos inteiros (modo local).

O arquivo é baixado em partes, várias em paralelo (HTTP Range), num arquivo
temporário .part. Um arquivo .estado.json guarda quais partes já chegaram, então um
download interrompido continua de onde parou. Se o arquivo mudar no servidor (ETag
diferente), o download recomeça. No fim, o tamanho e, quando o catálogo informa, o
SHA-256 são conferidos antes de o arquivo ganhar o nome definitivo.

Pasta das cópias: --dados no comando, $ETA_CLIMA_DADOS ou ~/.cache/eta_clima/arquivos,
com uma subpasta por variável. Antes de baixar, o espaço livre da pasta é conferido
(com uma folga de $ETA_CLIMA_FOLGA_MB, padrão 512 MB).
"""
from __future__ import annotations

import errno
import hashlib
import json
import os
import shutil

from netcdf_subset_tools import subset as nst

DADOS_DIR = os.environ.get("ETA_CLIMA_DADOS") or os.path.join(
    os.environ.get("XDG_CACHE_HOME") or os.path.join(os.path.expanduser("~"), ".cache"),
    "eta_clima", "arquivos")
PARTE = int(os.environ.get("ETA_CLIMA_PARTE_MB", "16")) * 2**20
CONEXOES = int(os.environ.get("ETA_CLIMA_CONEXOES", "4"))
FOLGA = int(os.environ.get("ETA_CLIMA_FOLGA_MB", "512")) * 2**20


class DownloadError(Exception):
    pass


class SemEspaco(DownloadError):
    pass


def _gb(n: float) -> str:
    return f"{n / 1e9:,.1f} GB"


def _existente(path: str) -> str:
    """A pasta existente mais próxima de path (para medir o espaço antes de criá-la)."""
    path = os.path.abspath(path)
    while not os.path.isdir(path):
        pai = os.path.dirname(path)
        if pai == path:
            break
        path = pai
    return path


def espaco_livre(pasta: str | None = None) -> int:
    return shutil.disk_usage(_existente(pasta or DADOS_DIR)).free


def _estado(destino: str) -> dict | None:
    est_path = destino + ".estado.json"
    if not (os.path.isfile(est_path) and os.path.isfile(destino + ".part")):
        return None
    try:
        with open(est_path, encoding="utf-8") as fh:
            return json.load(fh)
    except (OSError, ValueError):
        return None


def _ja_baixado(estado: dict | None, total: int) -> int:
    if not estado or estado.get("tamanho") != total or not estado.get("parte"):
        return 0
    parte = estado["parte"]
    return sum(min(parte, total - i * parte) for i in estado.get("feitas", []))


def falta_baixar(url: str, tamanho: int, pasta: str | None = None) -> int:
    """Bytes que ainda faltam para a cópia local (0 se ela já existe)."""
    destino = caminho_local(url, pasta)
    if os.path.isfile(destino):
        return 0
    return tamanho - _ja_baixado(_estado(destino), tamanho)


def cabe(url: str, tamanho: int | None, pasta: str | None = None) -> bool:
    """Se há espaço na pasta de cópias para terminar de baixar o arquivo."""
    if not tamanho:
        return True
    falta = falta_baixar(url, int(tamanho), pasta)
    return falta == 0 or falta + FOLGA <= espaco_livre(pasta)


def _msg_sem_espaco(url, pasta, falta, livre, ja) -> str:
    nome = url.rsplit("/", 1)[-1]
    msg = (f"sem espaço para a cópia local de {nome}: faltam {_gb(falta)} (mais a folga de "
           f"{_gb(FOLGA)}, ETA_CLIMA_FOLGA_MB) e há {_gb(livre)} livres em {pasta or DADOS_DIR}. Aponte as cópias para outra pasta com --dados DIR "
           f"(ou a variável ETA_CLIMA_DADOS), libere espaço ou use --modo remoto.")
    if ja:
        msg += (f" O que já foi baixado ({_gb(ja)}) fica em {caminho_local(url, pasta)}.part e o "
                f"download continua de onde parou; ao trocar de pasta, mova a subpasta "
                f"{nome.split('_', 1)[0]}/ junto.")
    return msg


def caminho_local(url: str, pasta: str | None = None) -> str:
    nome = url.rsplit("/", 1)[-1]
    var = nome.split("_", 1)[0]
    return os.path.join(pasta or DADOS_DIR, var, nome)


def tem_copia(url: str, pasta: str | None = None) -> bool:
    return os.path.isfile(caminho_local(url, pasta))


def _grava_estado(path: str, estado: dict):
    tmp = path + ".tmp"
    with open(tmp, "w", encoding="utf-8") as fh:
        json.dump(estado, fh)
    os.replace(tmp, path)


def _sha256(path: str) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for bloco in iter(lambda: fh.read(2**22), b""):
            h.update(bloco)
    return h.hexdigest()


def baixar(url: str, *, tamanho: int | None = None, sha256: str | None = None,
           pasta: str | None = None, conexoes: int | None = None, parte: int | None = None,
           quiet: bool = False, verificar: bool = True) -> str:
    """Baixa o arquivo para a pasta de cópias (se ainda não estiver lá) e devolve o caminho."""
    destino = caminho_local(url, pasta)
    if os.path.isfile(destino):
        return destino
    os.makedirs(os.path.dirname(destino), exist_ok=True)
    conexoes = max(1, conexoes or CONEXOES)
    parte = max(2**16, parte or PARTE)
    info = nst.retry(nst.filesystem().info, url, what="consulta")
    total = int(info.get("size") or tamanho or 0)
    if not total:
        raise DownloadError(f"o servidor não informou o tamanho de {url}")
    if tamanho and int(tamanho) != total:
        raise DownloadError(f"tamanho no catálogo ({tamanho}) difere do servidor ({total}) em {url}")
    validador = str(info.get("ETag") or f"{info.get('Last-Modified')}|{total}")

    tmp, est_path = destino + ".part", destino + ".estado.json"
    estado = _estado(destino)
    if estado and (estado.get("validador") != validador or estado.get("parte") != parte):
        estado = None
    ja = _ja_baixado(estado, total)
    livre = espaco_livre(os.path.dirname(destino))
    if total - ja + FOLGA > livre:
        raise SemEspaco(_msg_sem_espaco(url, pasta, total - ja, livre, ja))
    if not estado or estado.get("validador") != validador or estado.get("tamanho") != total \
            or estado.get("parte") != parte:
        estado = {"url": url, "validador": validador, "tamanho": total, "parte": parte, "feitas": []}
        with open(tmp, "wb") as fh:
            fh.truncate(total)
        _grava_estado(est_path, estado)

    n = -(-total // parte)
    feitas = set(estado["feitas"])
    faltam = [i for i in range(n) if i not in feitas]
    prog = nst.Progress(total, quiet)
    prog.add(sum(min(parte, total - i * parte) for i in feitas))
    try:
        _baixa_partes(url, tmp, est_path, estado, feitas, faltam, parte, total, conexoes, prog)
    except OSError as e:
        if e.errno != errno.ENOSPC:
            raise
        ja = _ja_baixado(estado, total)
        raise SemEspaco(_msg_sem_espaco(url, pasta, total - ja, espaco_livre(os.path.dirname(destino)),
                                        ja)) from e
    prog.close()

    if os.path.getsize(tmp) != total:
        raise DownloadError(f"{tmp}: tamanho final {os.path.getsize(tmp)} ≠ {total}")
    if verificar and sha256:
        got = _sha256(tmp)
        if got != sha256:
            os.remove(tmp)
            os.remove(est_path)
            raise DownloadError(f"SHA-256 não confere em {url} (baixe de novo)")
    os.replace(tmp, destino)
    os.remove(est_path)
    with open(destino + ".json", "w", encoding="utf-8") as fh:
        json.dump({"url": url, "validador": validador, "tamanho": total, "sha256": sha256}, fh)
    return destino


def _baixa_partes(url, tmp, est_path, estado, feitas, faltam, parte, total, conexoes, prog):
    with open(tmp, "r+b") as fh:
        for k in range(0, len(faltam), conexoes):
            lote = faltam[k:k + conexoes]
            starts = [i * parte for i in lote]
            ends = [min(s + parte, total) for s in starts]
            dados = nst._fetch_ranges(url, starts, ends, conexoes)
            for i, s, e, d in zip(lote, starts, ends, dados):
                if len(d) != e - s:
                    raise DownloadError(f"parte {i} de {url} veio com {len(d)} bytes (esperado {e - s})")
                fh.seek(s)
                fh.write(d)
                prog.add(len(d))
            fh.flush()
            os.fsync(fh.fileno())
            feitas.update(lote)
            estado["feitas"] = sorted(feitas)
            _grava_estado(est_path, estado)


def listar(pasta: str | None = None) -> list[tuple[str, int]]:
    """(caminho, bytes) das cópias completas e dos downloads pela metade (.part)."""
    raiz = pasta or DADOS_DIR
    out = []
    for d, _, fs in os.walk(raiz):
        for f in sorted(fs):
            if f.endswith((".nc", ".nc.part")):
                p = os.path.join(d, f)
                out.append((p, os.path.getsize(p)))
    return sorted(out)


def limpar(pasta: str | None = None) -> int:
    raiz = pasta or DADOS_DIR
    n = len(listar(raiz))
    shutil.rmtree(raiz, ignore_errors=True)
    return n
