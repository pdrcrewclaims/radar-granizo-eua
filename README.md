# Radar de Granizo EUA

Página diária com mapa, rankings de granizo (1 polegada ou mais) e clima nos EUA,
com notificação pelo ntfy.

- `radar.py` — o programa (só biblioteca padrão do Python).
- `test_radar.py` — testes: `python -m unittest -v test_radar`
- `.github/workflows/radar.yml` — roda todo dia às 13:17 UTC e pelo botão manual.
- `docs/` — a página publicada pelo GitHub Pages (gerada pelo programa).

## Comandos

| Comando | O que faz |
| --- | --- |
| `python radar.py` | Atualiza os dados, gera a página e envia a notificação |
| `python radar.py --gerar` | Só gera a página |
| `python radar.py --teste` | Envia um apito de teste (prioridade 5) |

O tópico do ntfy fica só no GitHub Secret `NTFY_TOPIC`. Ele nunca aparece no
código, nos logs ou na página.

## Mudar o horário

Em `.github/workflows/radar.yml`, linha `cron: "17 13 * * *"`: o primeiro número
é o minuto e o segundo é a hora, em UTC (Texas = UTC−6 no inverno, UTC−5 no verão).

## Desligar

No GitHub: aba **Actions** → **Radar de Granizo EUA** → botão **···** → **Disable workflow**.

## Fontes

- Relatos: Iowa Environmental Mesonet, Local Storm Reports
- Previsão de granizo: NOAA Storm Prediction Center (Day 1)
- Clima: National Weather Service (api.weather.gov)

Relatos preliminares. Áreas com pouca população podem ter menos relatos do que granizo real.
