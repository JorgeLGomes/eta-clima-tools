# Changelog

## 0.1.6 (2026-12-21)

- `--interpolar` (em `recorte`, `clima`, `indices` e `conjunto`): PNG em contornos preenchidos,
  interpolados entre os pontos de grade, em vez de uma caixa por ponto. Biblioteca base
  netcdf-subset-tools v1.21.

## 0.1.5 (2026-12-21)

- `conjunto`: o arquivo registra as simulações usadas. Os modelos forçantes entram no nome
  (`..._conjunto-Eta-BESM-MIROC5_...`) e nos atributos globais (`membros`, `n_membros`,
  `modelos_forcantes`, `driving_model_id`, `source`, `title`, períodos), e `membros` também vai em
  cada variável.

## 0.1.4 (2026-12-21)

- PNG com as cores e os níveis das figuras operacionais do SisMOM (as mesmas escalas do
  sismom-subset): chuva diária e acumulada, temperatura (tas, tasmax, tasmin, ts), pressão ao
  nível do mar, vento a 10 m e umidade específica, com a conversão de unidade feita pela
  unidade do arquivo. Anomalias e as outras variáveis seguem com a escala automática.

## 0.1.3 (2026-12-21)

- Uso interno no INPE: com o acervo em disco (`/pesq/dados/grpeta/Public/daily/CMIP5` no cluster,
  `/dados/grpeta/Public/daily/CMIP5` nas servidoras, ou `--acervo DIR` / `ETA_CLIMA_ACERVO`), o
  catálogo vem dos NetCDF do disco e os arquivos são lidos direto, sem baixar e sem rede.
  `--acervo nenhum` volta ao data.inpe.br. Novo comando `eta-clima acervo`.
- Com o acervo em disco, a trava de arquivo do HDF5 fica desligada (`HDF5_USE_FILE_LOCKING=FALSE`,
  só leitura), porque em NFS ela pode parar a abertura. O recorte avisa antes de abrir cada
  arquivo, e o Ctrl+C diz onde o programa estava.
- Disco que não responde: se os primeiros bytes de um arquivo do acervo não chegam em 20 s
  (`ETA_CLIMA_ACERVO_ESPERA`), ele é lido do data.inpe.br, com aviso, em vez de travar.

## 0.1.2 (2026-12-20)

- Ajuda do comando: `eta-clima --help` indica o `--help` de cada comando e lista os formatos
  de saída com a descrição; `recorte`, `clima`, `indices` e `conjunto` também listam os formatos.
- Exemplos de uso no `--help` de cada comando e o novo comando `eta-clima exemplos [comando]`.

## 0.1.1 (2026-12-19)

- Espaço em disco: antes de baixar uma cópia, o espaço livre é conferido. Sem espaço, o modo
  `auto` passa para o remoto e avisa, e o modo `local` para com uma mensagem clara (também
  quando o disco enche no meio do download, que continua de onde parou).
- Opção `--dados DIR` para a pasta das cópias locais (o mesmo que `ETA_CLIMA_DADOS`), e o
  `eta-clima cache` mostra o espaço livre.
- Tag `stable`, movida pelo workflow `stable.yml` para a versão de cada release publicada;
  o README instala por `@stable`.

## 0.1.0 (2026-12-19)

Primeira versão.

- Estrutura do pacote e comando `eta-clima` (catalogo, variaveis, info, recorte, baixar, cache).
- Descoberta dos arquivos pelo catálogo STAC `EtaCCDay_CMIP5-1`, com cache de um dia.
- Junção automática do histórico com o RCP quando o período começa antes de 2006.
- Calendários não padrão (`360_day`) com cftime no recorte.
- Modo remoto (blocos por HTTP Range, núcleo do netcdf-subset-tools) e modo local
  (download paralelo com retomada e verificação de SHA-256), com escolha automática.
- Serviços climáticos: agregações mensais, sazonais e anuais, climatologias com
  `climatology_bounds` e anomalias absoluta e percentual (`eta-clima clima`).
- Índices de extremos ETCCDI (`eta-clima indices`): CDD, CWD, Rx1day, Rx5day, R95p,
  R20mm, PRCPTOT, TXx, TNn, TX90p e TN10p, anuais ou a média do período.
- Conjunto de simulações do Eta (`eta-clima conjunto`): média, desvio, mínimo, máximo e
  concordância de sinal, para variáveis e índices ETCCDI, com calendários diferentes.
- As simulações são identificadas como Eta-<modelo forçante> (Eta-BESM, Eta-HadGEM2-ES...)
  nas opções (`--simulacao`, `--membros`), nos nomes dos arquivos, nos metadados e nas
  listagens.
- API HTTP (FastAPI, `eta_clima_tools.api`): simulações, variáveis, recorte, clima, índices
  e conjunto, com `dry_run`, limite de MB por pedido no modo remoto e Dockerfile.
- Biblioteca base netcdf-subset-tools v1.18: as conversões (csv, tif, png...) mostram
  as datas do calendário `360_day`.
