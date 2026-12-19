# Bot de reglas sin IA (perps, 50 €)

Paper trading en Hyperliquid con reglas fijas, sin modelo de IA ni claves. Corre en paralelo a claudefi
para comparar los dos con el mismo capital inicial.

## Reglas (`strategy.py`)

- **Régimen:** tendencia de BTC en velas de 4h. Alcista si precio > EMA20 > EMA50, bajista si precio < EMA20 < EMA50,
  neutral en otro caso.
- **Entradas** (cada 2 horas, con velas de 1h cerradas):
  - largo si el régimen es alcista, la moneda está en subida y su RSI está por debajo de 75;
  - corto si el régimen es bajista, la moneda está en bajada y su RSI está por encima de 25;
  - con régimen neutral no abre nada.
- **Salidas:** cuando la tendencia de la moneda se da la vuelta, o con el stop-loss automático al perder el 25 % del
  margen (con 3x equivale a un movimiento del precio de ~8,3 %). Sin take-profit.
- **Tamaño:** 5 € de margen por operación (10 % del capital inicial) con apalancamiento 3x, en 12 monedas
  (BTC, ETH, SOL, HYPE, XRP, DOGE, AAVE, ENA, SUI, LINK, AVAX, BNB), mientras haya liquidez.
- **Costes:** 0,065 % por lado sobre el nocional (comisión más deslizamiento). El funding no se cuenta.

`replay.py` repite el backtest con este mismo código: da 632 operaciones, 34 % de aciertos, profit factor 1,34 y
+52 € en ~7 meses, idéntico a la variante H de `claudefi_paper/backtest.py`.

## Funcionamiento

- Workflow `.github/workflows/rules_bot.yml`: bloques de ~5h40m que se encadenan solos. El estado (`state.json`) y
  los logs se guardan en la rama `rules-bot-state`. Al final de cada bloque manda el informe a Telegram
  (los mismos secrets `TELEGRAM_TOKEN` y `CHAT_ID`).
- La primera vez lánzalo a mano: *Actions → Bot de reglas sin IA → Run workflow*.
- Para pararlo: variable de repositorio `RULES_BOT_ENABLED` = `false`, o desactiva el workflow. Para empezar de cero,
  borra la rama `rules-bot-state`.
