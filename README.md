# eta-clima-tools

Extração, conversão e serviços climáticos para as projeções do modelo Eta (CMIP5)
publicadas no [data.inpe.br](https://data.inpe.br/dados/modelo-eta/).

A descoberta dos arquivos é feita pelo catálogo STAC (coleção `EtaCCDay_CMIP5-1`):
4 GCMs (BESM, CanESM2, MIROC5, HadGEM2-ES) no domínio SAM-20 e o HadGEM2-ES no
SEB-05, cenários historical, RCP4.5 e RCP8.5, de 1961 a 2099, com cerca de 37
variáveis diárias.

A leitura remota por blocos HDF5, o cache e as conversões vêm do
[netcdf-subset-tools](https://github.com/JorgeLGomes/netcdf-subset-tools), usado
como biblioteca base.

> Estado: versão inicial (0.1.0.dev0). O recorte e os dois modos de leitura já
> funcionam. Os serviços climáticos (climatologias, anomalias, conjunto de GCMs e
> índices ETCCDI) e a API HTTP vêm nas próximas etapas.

## Dois modos de leitura

Nos arquivos do data.inpe.br **cada bloco interno guarda um dia do domínio inteiro**
(blocos `(1, lat, lon)`, gzip nível 1). Por isso, o custo de leitura depende do
número de dias, não do tamanho da área. Veja a [medição](docs/medicao_blocos.md).

| Modo | Como lê | Bom para |
|------|---------|----------|
| `remoto` | só os blocos necessários, por HTTP Range | mapas e recortes de área em períodos curtos |
| `local` | baixa o arquivo inteiro (em partes paralelas, com retomada) e lê da cópia | séries longas num ponto, serviços climáticos |
| `auto` (padrão) | `local` quando o recorte tocaria mais de 25% dos blocos do arquivo, ou quando a cópia já existe | |

As cópias ficam em `~/.cache/eta_clima/arquivos` (ou `$ETA_CLIMA_DADOS`). Um download
interrompido continua de onde parou, e o SHA-256 informado pelo catálogo é conferido
no fim.

## Instalação

```bash
pip install "eta-clima-tools[all] @ git+https://github.com/JorgeLGomes/eta-clima-tools"
```

O extra `[gis]` traz o rasterio (tif, cog, xml, wms) e o `[mapas]`, o matplotlib (png).

## Uso

```bash
# o que existe no catálogo
eta-clima catalogo
eta-clima variaveis -d SAM-20 -g BESM -c rcp45

# layout dos blocos, calendário e custo de uma série num ponto
eta-clima info -v pr -d SEB-05 -g HadGEM2-ES -c rcp45 -p 2071

# chuva sobre SP em fevereiro de 2071 (o HadGEM2-ES usa o calendário 360_day: 30/02 existe)
eta-clima recorte -v pr -d SEB-05 -g HadGEM2-ES -c rcp45 \
    -i 2071-02-01 -f 2071-02-30 --bbox -48 -25 -44 -21 -F nc tif -o saida/

# série de 1991 a 2050 num ponto: junta o histórico com o RCP4.5 sozinho
eta-clima recorte -v tas -d SAM-20 -g BESM -c rcp45 -i 1991 -f 2050 --ponto -46.6 -23.5 -o saida/

# baixar antes (por exemplo, à noite) e recortar depois sem rede
eta-clima baixar -v pr -d SAM-20 -g MIROC5 -c rcp85 -i 2071 -f 2099
eta-clima cache
```

Como biblioteca:

```python
from eta_clima_tools import recortar, Area

arquivos = recortar("pr", "SAM-20", "BESM", "rcp45", "2071", "2080",
                    Area.ponto(-46.6, -23.5), saida="saida/")
```

## Variáveis de ambiente

| Variável | Padrão | Uso |
|----------|--------|-----|
| `ETA_STAC_URL` | `https://data.inpe.br/bdc/stac/v1` | catálogo STAC |
| `ETA_STAC_COLECAO` | `EtaCCDay_CMIP5-1` | coleção |
| `ETA_CLIMA_DADOS` | `~/.cache/eta_clima/arquivos` | cópias locais |
| `ETA_CLIMA_CONEXOES` | `4` | conexões do download |
| `ETA_CLIMA_PARTE_MB` | `16` | tamanho de cada parte do download |
| `ETA_LIMITE_LOCAL` | `0.25` | fração de blocos a partir da qual o modo auto usa a cópia local |
| `SISMOM_CACHE` | `~/.cache/sismom_subset` | cache de catálogo, metadados e índice de blocos |

## Limitações conhecidas

- Nas conversões para outros formatos (csv, tif, png...), os arquivos com calendário
  `360_day` ainda saem sem rótulo de data, porque a biblioteca base usa pandas para o
  tempo. O NetCDF sai correto. A correção está prevista para a próxima etapa.
- As unidades vêm como no arquivo original (`mm/dia`, `grau Celsius`).

## Testes

```bash
pip install -e ".[dev]"
pytest
```

Os testes não usam a rede: sobem um servidor HTTP local com suporte a Range e
arquivos sintéticos no mesmo formato dos do data.inpe.br.
