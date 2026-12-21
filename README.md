# eta-clima-tools

Extração, conversão e serviços climáticos para as projeções do modelo Eta
publicadas no [data.inpe.br](https://data.inpe.br/dados/modelo-eta/).

Os dados são simulações do modelo regional Eta (INPE). Cada simulação recebe as
condições de contorno de um modelo global do CMIP5 (o modelo forçante) e é
identificada por ele: no domínio SAM-20 (20 km), Eta-BESM, Eta-CanESM2, Eta-MIROC5 e
Eta-HadGEM2-ES; no SEB-05 (5 km), Eta-HadGEM2-ES. Cenários historical, RCP4.5 e
RCP8.5, de 1961 a 2099, com cerca de 37 variáveis diárias. A descoberta dos arquivos
é feita pelo catálogo STAC (coleção `EtaCCDay_CMIP5-1`).

Nos comandos, `--simulacao` (ou `-g`) escolhe a simulação: `Eta-BESM` ou só `BESM`.

A leitura remota por blocos HDF5, o cache e as conversões vêm do
[netcdf-subset-tools](https://github.com/JorgeLGomes/netcdf-subset-tools), usado
como biblioteca base.

> Estado: versão 0.1.0. O recorte, os dois modos de leitura, as
> agregações, as climatologias, as anomalias, os índices ETCCDI, o conjunto de
> simulações do Eta e a API HTTP já funcionam.

## Dois modos de leitura

Nos arquivos do data.inpe.br **cada bloco interno guarda um dia do domínio inteiro**
(blocos `(1, lat, lon)`, gzip nível 1). Por isso, o custo de leitura depende do
número de dias, não do tamanho da área. Veja a [medição](docs/medicao_blocos.md).

| Modo | Como lê | Bom para |
|------|---------|----------|
| `remoto` | só os blocos necessários, por HTTP Range | mapas e recortes de área em períodos curtos |
| `local` | baixa o arquivo inteiro (em partes paralelas, com retomada) e lê da cópia | séries longas num ponto, serviços climáticos |
| `auto` (padrão) | `local` quando o recorte tocaria mais de 25% dos blocos do arquivo, ou quando a cópia já existe; `remoto` se não houver espaço para a cópia | |

As cópias ficam em `~/.cache/eta_clima/arquivos`, ou na pasta de `--dados DIR` ou de
`$ETA_CLIMA_DADOS`. Cada arquivo tem de 1,4 a 6 GB, então em servidores com cota pequena
no home aponte para uma área de projeto:

```bash
export ETA_CLIMA_DADOS=/p/projetos/.../eta_dados     # ou --dados /p/projetos/.../eta_dados
```

Antes de baixar, o espaço livre é conferido (com folga de 512 MB). Sem espaço, o modo
`auto` lê só os blocos (remoto) e avisa; o modo `local` para com uma mensagem que diz
quanto falta. Um download interrompido continua de onde parou (também depois de mover
a pasta inteira), e o SHA-256 informado pelo catálogo é conferido no fim.

## Uso interno no INPE: acervo em disco

Nas máquinas do INPE os mesmos NetCDF já estão num disco compartilhado:
`/pesq/dados/grpeta/Public/daily/CMIP5` no cluster e `/dados/grpeta/Public/daily/CMIP5` nas outras
servidoras. Quando uma dessas pastas existe, a ferramenta monta o catálogo a partir dos
arquivos do disco e lê direto deles: **nada é baixado**, não há cópia local nem limite
de espaço, e o data.inpe.br não é consultado (funciona em nós sem internet). Os
comandos são os mesmos; o `--modo` deixa de importar.

```bash
eta-clima acervo                    # pasta usada, simulações e arquivos encontrados
eta-clima recorte -v pr -d SAM-20 -g Eta-BESM -c rcp45 -i 2071 -f 2099 --ponto -46.6 -23.5 -o saida/

export ETA_CLIMA_ACERVO=/outra/pasta    # ou --acervo DIR: outra pasta com os NetCDF
eta-clima recorte ... --acervo nenhum   # ignora o disco e lê do data.inpe.br
```

Os arquivos são achados pelo nome, no padrão do data.inpe.br
(`pr_SAM-20_CCCma-CanESM2_rcp45_r1i1p1_INPE-Eta_v1_day_2071010100-2099123100.nc`), em
qualquer subpasta. `eta-clima acervo` mostra os `.nc` fora do padrão, que ficam de fora.
A lista de arquivos fica em cache por uma hora (`ETA_CLIMA_ACERVO_TTL`, em segundos);
`eta-clima acervo --reindexar` varre de novo. A API HTTP usa o acervo do mesmo jeito.

Se o disco não entregar os primeiros bytes de um arquivo em 20 s (um volume NFS com
arquivos em camada lenta, por exemplo), aquele arquivo é lido do data.inpe.br, com aviso,
em vez de o programa ficar parado. `ETA_CLIMA_ACERVO_ESPERA` muda o prazo, em segundos;
com `0`, espera o disco o tempo que for preciso.

## Instalação

```bash
pip install "eta-clima-tools[all] @ git+https://github.com/JorgeLGomes/eta-clima-tools@stable"
```

A tag `stable` aponta sempre para a última versão publicada. Para fixar uma versão,
troque `@stable` pela tag dela, por exemplo `@v0.1.0`.

O extra `[gis]` traz o rasterio (tif, cog, xml, wms) e o `[mapas]`, o matplotlib (png).

Os PNG pintam uma caixa com o valor de cada ponto de grade. Com `--interpolar` (em `recorte`,
`clima`, `indices` e `conjunto`), o mapa sai em contornos preenchidos, interpolados entre os
pontos, como o shaded do GrADS.

## Uso

`eta-clima --help` lista os comandos e os formatos de saída; `eta-clima <comando> --help`
mostra todas as opções e exemplos de cada comando, e `eta-clima exemplos [comando]` mostra
os exemplos prontos para copiar.

```bash
# o que existe no catálogo
eta-clima catalogo
eta-clima variaveis -d SAM-20 -g Eta-BESM -c rcp45

# layout dos blocos, calendário e custo de uma série num ponto
eta-clima info -v pr -d SEB-05 -g Eta-HadGEM2-ES -c rcp45 -p 2071

# chuva sobre SP em fevereiro de 2071 (o Eta-HadGEM2-ES usa o calendário 360_day: 30/02 existe)
eta-clima recorte -v pr -d SEB-05 -g Eta-HadGEM2-ES -c rcp45 \
    -i 2071-02-01 -f 2071-02-30 --bbox -48 -25 -44 -21 -F nc tif -o saida/

# série de 1991 a 2050 num ponto: junta o histórico com o RCP4.5 sozinho
eta-clima recorte -v tas -d SAM-20 -g Eta-BESM -c rcp45 -i 1991 -f 2050 --ponto -46.6 -23.5 -o saida/

# climatologia sazonal de 2071-2099 e anomalia percentual em relação a 1981-2005
# (a referência sai do histórico da mesma simulação Eta)
eta-clima clima -v pr -d SAM-20 -g Eta-BESM -c rcp45 -p 2071-2099 -r 1981-2005 \
    --freq sazonal --anomalia percentual --bbox -50 -25 -40 -15 -F nc png -o saida/

# baixar antes (por exemplo, à noite) e recortar depois sem rede
eta-clima baixar -v pr -d SAM-20 -g Eta-MIROC5 -c rcp85 -i 2071 -f 2099
eta-clima cache
```

## Serviços climáticos

`eta-clima clima` recorta a série diária (no modo auto, um período de 30 anos vai pela
cópia local), agrega e calcula a climatologia e, com `--referencia`, a anomalia.

- `--freq`: `mensal` (12 campos), `sazonal` (DJF, MAM, JJA, SON) ou `anual`.
- `--estat`: soma para `pr`, `prsn`, `evspsbl` e `mrros` (totais em mm), média para o resto;
  `max` e `min` também valem.
- Períodos incompletos são descartados (ex.: o DJF que começaria em dezembro do ano
  anterior ao período).
- `--anomalia absoluta` (futuro − referência) ou `percentual` (variação em %).
- O NetCDF sai com `cell_methods` e `climatology_bounds` (CF), no calendário do arquivo.

As funções estão em `eta_clima_tools.clima` (`agregar`, `climatologia`, `anomalia`)
e trabalham com qualquer DataArray diário do xarray.

## Índices de extremos (ETCCDI)

`eta-clima indices` calcula, por ano, os índices CDD, CWD, Rx1day, Rx5day, R95p,
R20mm e PRCPTOT (de `pr`), TXx e TX90p (de `tasmax`) e TNn e TN10p (de `tasmin`).
Com `--media`, grava a média do período.

```bash
eta-clima indices -d SAM-20 -g Eta-BESM -c rcp85 -p 2071-2099 --base 1961-1990 \
    -x CDD Rx5day TX90p --media --bbox -50 -25 -40 -15 -F nc png -o saida/
```

- Dia chuvoso: pr >= 1 mm.
- R95p, TX90p e TN10p usam os percentis do período base (`--base`, padrão 1961-1990,
  que vem do histórico da mesma simulação Eta). TX90p e TN10p usam o percentil por dia do
  calendário, com janela de 5 dias.
- CDD e CWD contam as sequências dentro de cada ano, e anos incompletos são descartados.
- Nos anos dentro do período base não é feito o bootstrap do ETCCDI.
- Os cálculos carregam a série diária na memória: para 30 anos, prefira uma área
  regional (o domínio SAM-20 inteiro passa de 15 GB por variável).

## Conjunto de simulações do Eta

`eta-clima conjunto` calcula a climatologia (ou a média de um índice ETCCDI) em cada
simulação do Eta e combina: média, desvio padrão, mínimo e máximo entre as simulações
e, com `--referencia`, a anomalia e a concordância de sinal (% das simulações com o
mesmo sinal da média). Simulações com calendários diferentes (360_day no
Eta-HadGEM2-ES, herdado do modelo forçante) são casadas mês a mês. Por padrão entram
todas as simulações do domínio e do cenário que têm a variável (no SAM-20: Eta-BESM,
Eta-CanESM2, Eta-HadGEM2-ES e Eta-MIROC5); `--membros` escolhe outras.

```bash
# mudança percentual da chuva sazonal, 2071-2099 contra 1981-2005, conjunto Eta (4 simulações)
eta-clima conjunto -a pr -d SAM-20 -c rcp85 -p 2071-2099 -r 1981-2005 \
    --freq sazonal --anomalia percentual --bbox -50 -25 -40 -15 -F nc png -o saida/

# média do conjunto para um índice
eta-clima conjunto -a CDD -d SAM-20 -c rcp45 -p 2041-2070 -r 1981-2005 --bbox -50 -25 -40 -15
```

O NetCDF sai com as variáveis `<alvo>_media`, `_desvio`, `_min`, `_max` e, nas
anomalias, `_concordancia`.

## API HTTP

```bash
pip install "eta-clima-tools[api] @ git+https://github.com/JorgeLGomes/eta-clima-tools@stable"
uvicorn eta_clima_tools.api:app --host 0.0.0.0 --port 8000
# ou: docker build -t eta-clima-api . && docker run -p 8000:8000 -v $PWD/dados:/dados eta-clima-api
```

Documentação interativa em `/docs`. Cada resposta é um arquivo (NetCDF ou o
`formato` pedido); vários arquivos vão num `.zip`. `dry_run=true` devolve só quanto
seria lido do data.inpe.br.

| Caminho | O que faz |
|---------|-----------|
| `GET /simulacoes?dominio=&cenario=` | simulações do Eta e seus períodos |
| `GET /simulacoes/{dominio}/{simulacao}/{cenario}/variaveis` | variáveis e índices disponíveis |
| `GET /recorte/{dominio}/{simulacao}/{cenario}/{var}?inicio=&fim=` | recorte diário |
| `GET /clima/{dominio}/{simulacao}/{cenario}/{var}?periodo=&referencia=&freq=` | climatologia e anomalia |
| `GET /indices/{dominio}/{simulacao}/{cenario}/{indice}?periodo=&base=&media=` | índice ETCCDI |
| `GET /conjunto/{dominio}/{cenario}/{alvo}?periodo=&referencia=&membros=` | conjunto de simulações do Eta |

Todos aceitam `bbox=lon_min,lat_min,lon_max,lat_max` ou `ponto=lon,lat` e
`formato=nc,csv,png...`.

```bash
curl -OJ "http://localhost:8000/recorte/SEB-05/Eta-HadGEM2-ES/rcp45/pr?inicio=2071-02-01&fim=2071-02-30&bbox=-48,-25,-44,-21&formato=nc,png"
curl "http://localhost:8000/conjunto/SAM-20/rcp85/pr?periodo=2071-2099&referencia=1981-2005&freq=sazonal&bbox=-48,-25,-44,-21&dry_run=true"
```

Configuração:

| Variável | Padrão | Uso |
|----------|--------|-----|
| `ETA_API_MODO` | `remoto` | `remoto` lê só blocos e aplica o limite abaixo; `auto`/`local` guardam cópias inteiras em `$ETA_CLIMA_DADOS` (precisa de disco: 1,4 a 4,8 GB por arquivo) |
| `ETA_API_MAX_MB` | `2000` | MB lidos do data.inpe.br por pedido no modo remoto; acima disso a API responde 413 |
| `ETA_API_CONEXOES` | `8` | conexões simultâneas com o data.inpe.br |

Como cada dia custa um bloco do domínio inteiro, uma climatologia de 30 anos passa do
limite no modo remoto. Para servir esses pedidos, rode a API com `ETA_API_MODO=auto`
num servidor com disco, ou pré-carregue as cópias com `eta-clima baixar`.

## Como biblioteca

```python
from eta_clima_tools import recortar, Area

arquivos = recortar("pr", "SAM-20", "Eta-BESM", "rcp45", "2071", "2080",
                    Area.ponto(-46.6, -23.5), saida="saida/")
```

## Variáveis de ambiente

| Variável | Padrão | Uso |
|----------|--------|-----|
| `ETA_STAC_URL` | `https://data.inpe.br/bdc/stac/v1` | catálogo STAC |
| `ETA_STAC_COLECAO` | `EtaCCDay_CMIP5-1` | coleção |
| `ETA_CLIMA_DADOS` | `~/.cache/eta_clima/arquivos` | cópias locais (o mesmo que `--dados`) |
| `ETA_CLIMA_FOLGA_MB` | `512` | espaço que deve sobrar no disco depois de uma cópia |
| `ETA_CLIMA_CONEXOES` | `4` | conexões do download |
| `ETA_CLIMA_PARTE_MB` | `16` | tamanho de cada parte do download |
| `ETA_LIMITE_LOCAL` | `0.25` | fração de blocos a partir da qual o modo auto usa a cópia local |
| `SISMOM_CACHE` | `~/.cache/sismom_subset` | cache de catálogo, metadados e índice de blocos |

## Limitações conhecidas

- Nos mapas de climatologia, o título mostra a data inicial do período (ex.:
  01/03/2071 para MAM) em vez do nome da estação.
- As unidades vêm como no arquivo original (`mm/dia`, `grau Celsius`).

## Testes

```bash
pip install -e ".[dev]"
pytest
```

Os testes não usam a rede: sobem um servidor HTTP local com suporte a Range e
arquivos sintéticos no mesmo formato dos do data.inpe.br.
