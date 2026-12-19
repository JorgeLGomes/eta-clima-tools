# Medição dos blocos internos (19/12/2026)

Medição feita a partir de um servidor na nuvem, lendo os arquivos direto do
data.inpe.br com h5py + fsspec.

## Layout

| Arquivo | Tamanho | Forma (tempo, lat, lon) | Bloco | Calendário |
|---------|---------|-------------------------|-------|------------|
| pr SEB-05 HadGEM2-ES RCP4.5 2071-2099 | 1,39 GB | 10440 × 294 × 328 | 1 × 294 × 328 | 360_day |
| pr SAM-20 BESM rcp45 2071-2099 | 3,78 GB | 10592 × 390 × 355 | 1 × 390 × 355 | standard |
| tas SAM-20 MIROC5 historical 1961-2005 | 4,80 GB | 16436 × 390 × 355 | 1 × 390 × 355 | standard |
| tasmax SAM-20 CanESM2 rcp85 2041-2070 | 3,35 GB | 10957 × 390 × 355 | 1 × 390 × 355 | standard |

Todos com gzip nível 1 + shuffle. No pr SEB-05 os blocos têm de 1,7 KB a 300 KB
(mediana 135 KB) e estão quase contíguos no arquivo (184 descontinuidades em 10440
blocos).

## Tempos

| Operação | Tempo |
|----------|-------|
| abrir o arquivo e ler o cabeçalho | 2,5 a 4 s |
| mapa de um dia (1 bloco) | 2 s |
| um ponto ao longo de 1 ano (365 blocos, ~49 MB) | 108 s |
| índice completo de blocos (árvore B pela rede) | 375 a 385 s |
| download sequencial, 1 conexão | ~0,5 MB/s |
| download, 4 conexões em paralelo | ~2 MB/s |

## Conclusão

Como cada bloco é um dia do domínio inteiro, uma série num ponto lê o arquivo todo,
qualquer que seja o ponto. Daí os dois modos de leitura: remoto para mapas e períodos
curtos, e cópia local do arquivo inteiro para séries longas e serviços climáticos.
As taxas acima são da nuvem; de dentro da rede do INPE devem ser maiores.
