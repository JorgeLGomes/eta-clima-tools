"""Linha de comando: eta-clima.

    eta-clima catalogo [--dominio SAM-20] [--simulacao Eta-BESM] [--cenario rcp45]
    eta-clima variaveis --dominio SAM-20 --simulacao Eta-BESM --cenario rcp45
    eta-clima info --var pr --dominio SEB-05 --simulacao Eta-HadGEM2-ES --cenario rcp45 --periodo 2071
    eta-clima recorte --var pr --dominio SAM-20 --simulacao Eta-BESM --cenario rcp45 \\
        --inicio 2071 --fim 2080 --ponto -46.6 -23.5 -o saida/
    eta-clima clima --var pr --dominio SAM-20 --simulacao Eta-BESM --cenario rcp45 \\
        --periodo 2071-2099 --referencia 1981-2005 --freq sazonal --anomalia percentual -F nc png
    eta-clima indices --dominio SAM-20 --simulacao Eta-BESM --cenario rcp85 --periodo 2071-2099 \\
        --indices CDD Rx5day TX90p --base 1961-1990 --media --bbox -50 -25 -40 -15
    eta-clima conjunto --alvo pr --dominio SAM-20 --cenario rcp85 --periodo 2071-2099 \\
        --referencia 1981-2005 --freq sazonal --anomalia percentual --bbox -50 -25 -40 -15
    eta-clima baixar --var pr --dominio SAM-20 --simulacao Eta-BESM --cenario rcp45 --inicio 2071 --fim 2099
    eta-clima cache [--limpar] [--dados DIR]
    eta-clima acervo [--acervo DIR] [--reindexar]
    eta-clima exemplos [comando]
"""
from __future__ import annotations

import argparse
import os
import sys

from netcdf_subset_tools import subset as nst

from . import __version__, acervo, catalogo, clima, figuras, indices, leitura, local, recorte, servicos, tempo
from .leitura import Area

ERROS = (acervo.AcervoError, catalogo.CatalogoError, clima.ClimaError, indices.IndiceError, leitura.LeituraError, local.DownloadError, tempo.TempoError,
         nst.SubsetError, nst.ConvertError)


def _comuns(p, periodo=True):
    p.add_argument("--dominio", "-d", required=True, help="SAM-20 ou SEB-05")
    p.add_argument("--simulacao", "--gcm", "-g", dest="gcm", required=True,
                   help="simulação do Eta pelo modelo forçante: Eta-BESM, Eta-CanESM2, Eta-MIROC5 ou "
                        "Eta-HadGEM2-ES (o prefixo Eta- é opcional)")
    p.add_argument("--cenario", "-c", required=True, help="historical, rcp45 ou rcp85")
    if periodo:
        p.add_argument("--var", "-v", required=True, help="variável (pr, tas, tasmax...)")
        p.add_argument("--inicio", "-i", required=True, help="AAAA, AAAA-MM ou AAAA-MM-DD")
        p.add_argument("--fim", "-f", required=True, help="AAAA, AAAA-MM ou AAAA-MM-DD (inclusive)")


# Exemplos por comando: (o que faz, comando). Aparecem no --help de cada comando e em
# "eta-clima exemplos". Todos usam simulações e períodos que existem no data.inpe.br.
EXEMPLOS = {
    "catalogo": [
        ("todas as simulações do Eta no catálogo", "eta-clima catalogo"),
        ("só o domínio SEB-05 (5 km)", "eta-clima catalogo -d SEB-05"),
    ],
    "variaveis": [
        ("variáveis da simulação Eta-BESM no RCP4.5", "eta-clima variaveis -d SAM-20 -g Eta-BESM -c rcp45"),
    ],
    "info": [
        ("blocos, calendário e custo de leitura de um arquivo",
         "eta-clima info -v pr -d SEB-05 -g Eta-HadGEM2-ES -c rcp45 -p 2071"),
    ],
    "recorte": [
        ("chuva diária sobre SP em fev/2071, em NetCDF e GeoTIFF (360_day: 30/02 existe)",
         "eta-clima recorte -v pr -d SEB-05 -g Eta-HadGEM2-ES -c rcp45 -i 2071-02-01 -f 2071-02-30 \\\n"
         "      --bbox -48 -25 -44 -21 -F nc tif -o saida/"),
        ("série de 1991 a 2050 num ponto, em CSV (junta o histórico com o RCP4.5)",
         "eta-clima recorte -v tas -d SAM-20 -g Eta-BESM -c rcp45 -i 1991 -f 2050 \\\n"
         "      --ponto -46.6 -23.5 -F csv -o saida/"),
        ("no INPE, ignora o acervo em disco e lê do data.inpe.br",
         "eta-clima recorte -v pr -d SAM-20 -g Eta-BESM -c rcp45 -i 2071-01-01 -f 2071-01-31 \\\n"
         "      --bbox -50 -25 -40 -15 --acervo nenhum -o saida/"),
    ],
    "clima": [
        ("climatologia sazonal 2071-2099 e anomalia percentual contra 1981-2005, com mapas",
         "eta-clima clima -v pr -d SAM-20 -g Eta-BESM -c rcp45 -p 2071-2099 -r 1981-2005 \\\n"
         "      --freq sazonal --anomalia percentual --bbox -50 -25 -40 -15 -F nc png -o saida/"),
        ("temperatura média mensal de 2041-2070",
         "eta-clima clima -v tas -d SAM-20 -g Eta-MIROC5 -c rcp85 -p 2041-2070 --freq mensal \\\n"
         "      --bbox -50 -25 -40 -15 -o saida/"),
    ],
    "indices": [
        ("média 2071-2099 de CDD, Rx5day e TX90p (percentis de 1961-1990)",
         "eta-clima indices -d SAM-20 -g Eta-BESM -c rcp85 -p 2071-2099 --base 1961-1990 \\\n"
         "      -x CDD Rx5day TX90p --media --bbox -50 -25 -40 -15 -F nc png -o saida/"),
        ("série anual de PRCPTOT num ponto",
         "eta-clima indices -d SAM-20 -g Eta-CanESM2 -c rcp45 -p 2041-2070 -x PRCPTOT \\\n"
         "      --ponto -46.6 -23.5 -F csv -o saida/"),
    ],
    "conjunto": [
        ("mudança percentual da chuva sazonal no conjunto Eta (4 simulações do SAM-20)",
         "eta-clima conjunto -a pr -d SAM-20 -c rcp85 -p 2071-2099 -r 1981-2005 \\\n"
         "      --freq sazonal --anomalia percentual --bbox -50 -25 -40 -15 -F nc png -o saida/"),
        ("média do índice CDD em duas simulações",
         "eta-clima conjunto -a CDD -d SAM-20 -c rcp45 -p 2041-2070 -r 1981-2005 \\\n"
         "      --membros Eta-BESM Eta-MIROC5 --bbox -50 -25 -40 -15"),
    ],
    "baixar": [
        ("baixa antes (por exemplo, à noite) os arquivos de 2071-2099 para uma área de projeto",
         "eta-clima baixar -v pr -d SAM-20 -g Eta-MIROC5 -c rcp85 -i 2071 -f 2099 --dados /p/projetos/eta_dados"),
    ],
    "acervo": [
        ("no cluster ou nas servidoras do INPE: mostra o acervo em disco que será lido",
         "eta-clima acervo"),
        ("varre a pasta de novo depois que chegaram arquivos novos", "eta-clima acervo --reindexar"),
        ("escolhe a pasta do acervo (outra montagem ou um espelho)", "eta-clima acervo --acervo /pesq/dados/grpeta/Public/daily/CMIP5"),
    ],
    "cache": [
        ("lista as cópias locais e o espaço livre", "eta-clima cache"),
        ("apaga as cópias locais", "eta-clima cache --limpar"),
    ],
}


def _texto_exemplos(cmds=None) -> str:
    linhas = []
    for c in cmds or EXEMPLOS:
        for desc, cmd in EXEMPLOS.get(c, []):
            linhas.append(f"  # {desc}\n  {cmd}")
    return "\n\n".join(linhas)


def _exemplos(p, nome):
    """Acrescenta os exemplos do comando ao fim do --help."""
    if nome not in EXEMPLOS:
        return
    p.formatter_class = argparse.RawDescriptionHelpFormatter
    bloco = "exemplos:\n" + _texto_exemplos([nome])
    p.epilog = bloco + ("\n\n" + p.epilog if p.epilog else "")


def _lista_formatos() -> str:
    desc = getattr(nst, "DESCRIPTIONS", {})
    w = max(len(f) for f in nst.FORMATS)
    return "\n".join(f"  {f:<{w}}  {desc.get(f, '')}".rstrip() for f in nst.FORMATS)


def _formatos(p):
    """Opção -F com a lista dos formatos no help do comando."""
    p.add_argument("--formatos", "-F", nargs="+", default=["nc"], metavar="FMT",
                   help=f"formatos de saída, um ou mais (padrão: nc): {', '.join(nst.FORMATS)}. "
                        "Descrição de cada um no fim desta ajuda.")
    p.add_argument("--interpolar", action="store_true",
                   help="png: interpola entre os pontos de grade (contornos preenchidos, como o shaded "
                        "do GrADS) em vez de pintar uma caixa com o valor de cada ponto")
    p.formatter_class = argparse.RawDescriptionHelpFormatter
    p.epilog = ("formatos de saída (-F):\n" + _lista_formatos() +
                "\n\nOs outros formatos são convertidos a partir do NetCDF, que só fica na saída se nc\nestiver na lista (ex.: -F nc png).")


def parser() -> argparse.ArgumentParser:
    ap = argparse.ArgumentParser(
        prog="eta-clima", formatter_class=argparse.RawDescriptionHelpFormatter,
        description=("Extração das projeções do modelo Eta (CMIP5) do data.inpe.br, com leitura remota "
                     "por blocos ou por cópia local do arquivo. Nas máquinas do INPE com o acervo em "
                     "disco (/pesq/dados/grpeta/Public/daily/CMIP5 ou /dados/grpeta/Public/daily/CMIP5), lê direto do "
                     "disco, sem baixar (veja eta-clima acervo)."),
        epilog=("formatos de saída (-F em recorte, clima, indices e conjunto):\n" + _lista_formatos()))
    ap.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = ap.add_subparsers(dest="cmd", required=True, metavar="<comando>",
                           title="comandos", description="cada comando tem a sua ajuda, com todas as opções e exemplos: "
                                       "eta-clima <comando> --help (ex.: eta-clima recorte --help).\n"
                                       "eta-clima exemplos mostra os exemplos de todos os comandos.")

    p = sub.add_parser("catalogo", help="lista as simulações do Eta (domínio, modelo forçante, cenário e períodos)")
    p.add_argument("--dominio", "-d")
    p.add_argument("--simulacao", "--gcm", "-g", dest="gcm")
    p.add_argument("--cenario", "-c")

    p = sub.add_parser("variaveis", help="variáveis disponíveis numa combinação")
    _comuns(p, periodo=False)

    p = sub.add_parser("info", help="layout dos blocos, calendário e custo de leitura de um arquivo")
    _comuns(p, periodo=False)
    p.add_argument("--var", "-v", required=True)
    p.add_argument("--periodo", "-p", required=True, help="um ano dentro do período do arquivo")

    p = sub.add_parser("recorte", help="recorta por área e período")
    _comuns(p)
    g = p.add_mutually_exclusive_group()
    g.add_argument("--bbox", nargs=4, type=float, metavar=("LON_MIN", "LAT_MIN", "LON_MAX", "LAT_MAX"))
    g.add_argument("--ponto", nargs=2, type=float, metavar=("LON", "LAT"))
    p.add_argument("--modo", "-m", choices=("auto", "remoto", "local"), default="auto",
                   help="auto (padrão): local quando a leitura tocaria muitos blocos do arquivo")
    _formatos(p)
    p.add_argument("-o", "--saida", default=".", help="pasta de saída ou nome .nc")
    p.add_argument("--conexoes", "-j", type=int, help="conexões simultâneas")
    p.add_argument("-q", "--quiet", action="store_true")

    p = sub.add_parser("clima", help="climatologia de um período e anomalia em relação a uma referência")
    _comuns(p, periodo=False)
    p.add_argument("--var", "-v", required=True)
    p.add_argument("--periodo", "-p", required=True, help="AAAA-AAAA, ex.: 2071-2099")
    p.add_argument("--referencia", "-r", help="AAAA-AAAA, ex.: 1981-2005 (gera a anomalia)")
    p.add_argument("--anomalia", choices=("absoluta", "percentual"), default="absoluta")
    p.add_argument("--freq", choices=tuple(clima.FREQS), default="mensal")
    p.add_argument("--estat", choices=clima.ESTATS,
                   help="padrão: soma para pr/prsn/evspsbl/mrros, média para o resto")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--bbox", nargs=4, type=float, metavar=("LON_MIN", "LAT_MIN", "LON_MAX", "LAT_MAX"))
    g.add_argument("--ponto", nargs=2, type=float, metavar=("LON", "LAT"))
    p.add_argument("--modo", "-m", choices=("auto", "remoto", "local"), default="auto")
    _formatos(p)
    p.add_argument("-o", "--saida", default=".", help="pasta de saída")
    p.add_argument("--manter-diario", action="store_true", help="guarda o recorte diário em saida/diario")
    p.add_argument("--conexoes", "-j", type=int)
    p.add_argument("-q", "--quiet", action="store_true")

    p = sub.add_parser("indices", help="índices de extremos ETCCDI anuais (ou a média do período)")
    _comuns(p, periodo=False)
    p.add_argument("--indices", "-x", nargs="+", metavar="IND",
                   help=f"padrão: todos ({', '.join(indices.INDICES)})")
    p.add_argument("--periodo", "-p", required=True, help="AAAA-AAAA")
    p.add_argument("--base", "-b", default="1961-1990",
                   help="período base dos percentis (R95p, TX90p, TN10p); padrão 1961-1990")
    p.add_argument("--media", action="store_true", help="grava a média do período em vez da série anual")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--bbox", nargs=4, type=float, metavar=("LON_MIN", "LAT_MIN", "LON_MAX", "LAT_MAX"))
    g.add_argument("--ponto", nargs=2, type=float, metavar=("LON", "LAT"))
    p.add_argument("--modo", "-m", choices=("auto", "remoto", "local"), default="auto")
    _formatos(p)
    p.add_argument("-o", "--saida", default=".", help="pasta de saída")
    p.add_argument("--conexoes", "-j", type=int)
    p.add_argument("-q", "--quiet", action="store_true")

    p = sub.add_parser("conjunto", help="conjunto de simulações do Eta: média, dispersão e concordância de sinal")
    p.add_argument("--alvo", "-a", required=True, help="variável (pr, tas...) ou índice ETCCDI (CDD, TX90p...)")
    p.add_argument("--dominio", "-d", required=True)
    p.add_argument("--cenario", "-c", required=True)
    p.add_argument("--membros", "--gcms", "-g", dest="membros", nargs="+",
                   help="simulações do Eta (ex.: Eta-BESM Eta-MIROC5); padrão: todas as disponíveis")
    p.add_argument("--periodo", "-p", required=True, help="AAAA-AAAA")
    p.add_argument("--referencia", "-r", help="AAAA-AAAA: gera a anomalia e a concordância de sinal")
    p.add_argument("--anomalia", choices=("absoluta", "percentual"), default="absoluta")
    p.add_argument("--freq", choices=tuple(clima.FREQS), default="mensal", help="só para variáveis")
    p.add_argument("--estat", choices=clima.ESTATS)
    p.add_argument("--base", "-b", default="1961-1990", help="período base dos índices de percentil")
    g = p.add_mutually_exclusive_group()
    g.add_argument("--bbox", nargs=4, type=float, metavar=("LON_MIN", "LAT_MIN", "LON_MAX", "LAT_MAX"))
    g.add_argument("--ponto", nargs=2, type=float, metavar=("LON", "LAT"))
    p.add_argument("--modo", "-m", choices=("auto", "remoto", "local"), default="auto")
    _formatos(p)
    p.add_argument("-o", "--saida", default=".", help="pasta de saída")
    p.add_argument("--conexoes", "-j", type=int)
    p.add_argument("-q", "--quiet", action="store_true")

    p = sub.add_parser("baixar", help="baixa os arquivos inteiros para a cópia local")
    _comuns(p)
    p.add_argument("--conexoes", "-j", type=int, help=f"conexões simultâneas (padrão {local.CONEXOES})")
    p.add_argument("-q", "--quiet", action="store_true")

    p = sub.add_parser("cache", help="cópias locais e cache de metadados")
    p.add_argument("--limpar", action="store_true", help="apaga as cópias locais")
    p.add_argument("--limpar-metadados", action="store_true", help="apaga o cache de catálogo e índices")

    p = sub.add_parser("acervo", help="acervo em disco do INPE: pasta, simulações e arquivos encontrados")
    p.add_argument("--reindexar", action="store_true",
                   help="varre a pasta de novo (a lista fica em cache por uma hora)")

    p = sub.add_parser("exemplos", help="exemplos de uso de todos os comandos (ou de um)",
                       formatter_class=argparse.RawDescriptionHelpFormatter,
                       description="Mostra exemplos prontos para copiar. Sem argumento, mostra todos.",
                       epilog="exemplos:\n  eta-clima exemplos\n  eta-clima exemplos recorte")
    p.add_argument("comando", nargs="?", choices=tuple(EXEMPLOS), metavar="COMANDO",
                   help=f"um dos comandos: {', '.join(EXEMPLOS)}")

    for nome, p in sub.choices.items():
        _exemplos(p, nome)
    for nome, p in sub.choices.items():
        if nome != "exemplos":
            p.add_argument("--acervo", metavar="DIR",
                           help="pasta do acervo em disco com os NetCDF do data.inpe.br, lidos direto, sem "
                                "baixar (padrão: $ETA_CLIMA_ACERVO, ou /pesq/dados/grpeta/Public/daily/CMIP5 ou "
                                "/dados/grpeta/Public/daily/CMIP5 quando existem); 'nenhum' lê do data.inpe.br")
    for nome, p in sub.choices.items():
        if nome not in ("catalogo", "variaveis", "exemplos", "acervo"):
            p.add_argument("--dados", metavar="DIR",
                           help="pasta das cópias locais dos arquivos inteiros (padrão: $ETA_CLIMA_DADOS "
                                "ou ~/.cache/eta_clima/arquivos)")
    return ap


def _area(a) -> Area | None:
    if getattr(a, "ponto", None):
        return Area.ponto(*a.ponto)
    if getattr(a, "bbox", None):
        return Area.caixa(*a.bbox)
    return None


def cmd_catalogo(a):
    combos = catalogo.combinacoes(catalogo.filtrar(catalogo.itens(), a.dominio, a.gcm, a.cenario))
    if not combos:
        print("nenhum item com esses filtros")
        return 1
    print(f"{'domínio':8} {'simulação':15} {'cenário':10} períodos")
    for (d, g, c), its in sorted(combos.items()):
        print(f"{d:8} {catalogo.simulacao(g):15} {c:10} " + ", ".join(f"{i.inicio}-{i.fim}" for i in its))
    return 0


def cmd_variaveis(a):
    its = catalogo.filtrar(catalogo.itens(), a.dominio, a.gcm, a.cenario)
    if not its:
        raise catalogo.CatalogoError("nenhum item com esses filtros")
    vars_ = sorted(set.intersection(*(set(i.ativos) for i in its)))
    print(" ".join(vars_))
    return 0


def cmd_info(a):
    ano = int(a.periodo[:4])
    ativo = catalogo.arquivos(catalogo.itens(), a.var, a.dominio, a.gcm, a.cenario, ano, ano)[0]
    if acervo.em_disco(ativo.href) and not acervo.responde(ativo.href):
        print(f"o disco não respondeu em {acervo.ESPERA:g} s; consultando o data.inpe.br", file=sys.stderr)
        ativo = acervo.no_servidor(ativo)
    meta = leitura.carregar_meta(ativo.href, a.var)
    t = meta.times
    print(f"arquivo:     {ativo.nome}")
    print(f"tamanho:     {(ativo.tamanho or 0) / 1e9:.2f} GB")
    print(f"dimensões:   {dict(zip(meta.dims, meta.shape))}")
    print(f"blocos:      {meta.chunks}  ({meta.n_chunks} blocos, filtros {', '.join(meta.filters)})")
    print(f"calendário:  {leitura.calendario(meta)}  ({t[0]} a {t[-1]})")
    print(f"unidades:    {meta.attrs.get('units', '')}")
    if acervo.em_disco(ativo.href):
        print(f"acervo:      {ativo.href} (lido direto do disco, sem baixar)")
        return 0
    sel, _ = leitura.selecao(meta, Area.ponto(*_centro(meta)))
    mb = leitura.bytes_estimados(meta, sel, ativo.tamanho) / 1e6
    print(f"série inteira num ponto, modo remoto: ~{mb:,.0f} MB "
          f"({leitura.fracao_blocos(meta, sel):.0%} dos blocos); "
          f"modo auto usaria: {leitura.escolhe_modo(meta, sel)}")
    return 0


def _centro(meta):
    lon = meta.coords[meta.axes["X"]]
    lat = meta.coords[meta.axes["Y"]]
    return float(lon[len(lon) // 2]), float(lat[len(lat) // 2])


def cmd_recorte(a):
    out = recorte.recortar(a.var, a.dominio, a.gcm, a.cenario, a.inicio, a.fim, _area(a),
                           saida=a.saida, modo=a.modo, formatos=a.formatos,
                           conexoes=a.conexoes, quiet=a.quiet)
    for f in out:
        print(f)
    return 0


def cmd_clima(a):
    out = servicos.produto(a.var, a.dominio, a.gcm, a.cenario, a.periodo, a.freq, a.estat, _area(a),
                           a.referencia, a.anomalia, a.saida, a.formatos, a.modo, a.conexoes,
                           a.manter_diario, a.quiet)
    for f in out:
        print(f)
    return 0


def cmd_indices(a):
    out = servicos.produto_indices(a.indices, a.dominio, a.gcm, a.cenario, a.periodo, a.base,
                                   _area(a), a.media, a.saida, a.formatos, a.modo, a.conexoes,
                                   a.quiet)
    for f in out:
        print(f)
    return 0


def cmd_conjunto(a):
    out = servicos.produto_conjunto(a.alvo, a.dominio, a.cenario, a.periodo, a.membros, a.freq, a.estat,
                                    _area(a), a.referencia, a.anomalia, a.base, a.saida, a.formatos,
                                    a.modo, a.conexoes, a.quiet)
    for f in out:
        print(f)
    return 0


def cmd_baixar(a):
    ativos = catalogo.arquivos(catalogo.itens(), a.var, a.dominio, a.gcm, a.cenario,
                               int(a.inicio[:4]), int(a.fim[:4]))
    for at in ativos:
        if acervo.em_disco(at.href):
            if acervo.responde(at.href):
                print(f"{at.href} (no acervo em disco: nada a baixar)")
                continue
            print(f"{at.nome}: o disco não respondeu em {acervo.ESPERA:g} s; baixando do data.inpe.br",
                  file=sys.stderr)
            at = acervo.no_servidor(at)
        print(local.baixar(at.href, tamanho=at.tamanho, sha256=at.sha256,
                           conexoes=a.conexoes, quiet=a.quiet))
    return 0


def cmd_cache(a):
    if a.limpar:
        print(f"{local.limpar()} arquivo(s) apagado(s) de {local.DADOS_DIR}")
    if a.limpar_metadados:
        print(f"{nst.clear_cache()} entrada(s) apagada(s) de {nst.CACHE_DIR}")
    if not (a.limpar or a.limpar_metadados):
        lst = local.listar()
        for p, n in lst:
            print(f"{n / 1e9:8.2f} GB  {p}")
        print(f"{len(lst)} arquivo(s) em {local.DADOS_DIR} ({local.espaco_livre() / 1e9:,.1f} GB livres)")
    return 0


def cmd_acervo(a):
    pasta = acervo.raiz()
    if pasta is None:
        print("nenhum acervo em disco: os arquivos vêm do data.inpe.br "
              f"(procurado em {', '.join(acervo.PADRAO)}; use --acervo DIR ou ETA_CLIMA_ACERVO)")
        return 1
    idx = acervo.indice(pasta, refazer=a.reindexar)
    print(f"acervo: {pasta}")
    print(f"{len(idx['arquivos'])} NetCDF no padrão do data.inpe.br "
          f"({sum(n for _, n in idx['arquivos']) / 1e12:,.2f} TB)")
    if idx["arquivos"]:
        combos = catalogo.combinacoes(acervo.itens(pasta))
        print(f"\n{'domínio':8} {'simulação':15} {'cenário':10} períodos (variáveis)")
        for (d, g, c), its in sorted(combos.items()):
            print(f"{d:8} {catalogo.simulacao(g):15} {c:10} "
                  + ", ".join(f"{i.inicio}-{i.fim} ({len(i.ativos)})" for i in its))
    ign = idx["ignorados"]
    if ign:
        print(f"\n{len(ign)} .nc fora do padrão (não entram no catálogo), por exemplo:")
        for p in ign[:10]:
            print(f"  {p}")
    return 0


def cmd_exemplos(a):
    cmds = [a.comando] if a.comando else list(EXEMPLOS)
    for c in cmds:
        print(f"== {c} ==\n{_texto_exemplos([c])}\n")
    print("Mais opções: eta-clima <comando> --help")
    return 0


def main(argv=None) -> int:
    a = parser().parse_args(argv)
    if getattr(a, "acervo", None):
        acervo.usar(a.acervo)
    if getattr(a, "dados", None):
        local.DADOS_DIR = os.path.abspath(os.path.expanduser(a.dados))
    if getattr(a, "interpolar", False):
        try:
            figuras.interpolar(True)
        except RuntimeError as e:
            print(f"erro: {e}", file=sys.stderr)
            return 2
    try:
        return globals()[f"cmd_{a.cmd}"](a)
    except ERROS as e:
        print(f"erro: {e}", file=sys.stderr)
        return 2
    except KeyboardInterrupt:
        print("\ninterrompido (o download continua de onde parou na próxima vez)"
              f"{_onde_parou()}", file=sys.stderr)
        return 130


def _onde_parou() -> str:
    """Onde o Ctrl+C pegou o programa: ajuda a achar o que estava demorando."""
    import traceback
    tb = traceback.extract_tb(sys.exc_info()[2])
    if not tb:
        return ""
    proprios = [f for f in tb if "eta_clima_tools" in f.filename] or tb
    f, ultimo = proprios[-1], tb[-1]
    return (f"\n  parou em {os.path.basename(f.filename)}:{f.lineno} ({f.name})"
            f"; dentro de {os.path.basename(ultimo.filename)}:{ultimo.lineno} ({ultimo.name})")
