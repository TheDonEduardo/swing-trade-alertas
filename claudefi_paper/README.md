# claudefi: paper trading con 50 €

Ejecuta [claudefi](https://github.com/claudefi/claudefi) (commit fijo `e86dea3`) en GitHub Actions,
solo en el mercado **perps (Hyperliquid)**, en modo simulado y con **50** de capital inicial.

- `setup.sh`: descarga claudefi y lo parchea (saldo 2500 → 50 y modelos Claude → `LLM_MODEL`).
- `report.py`: lee la base SQLite y manda el resumen a Telegram y al resumen del job.
- `.github/workflows/claudefi_paper.yml`: bloques de ~5h45m cada 6 h. El estado se guarda en la rama `claudefi-state`.

## Puesta en marcha

1. Crea una clave gratis en https://openrouter.ai/keys.
2. En GitHub: *Settings → Secrets and variables → Actions*:
   - Secret `OPENROUTER_API_KEY` = tu clave.
   - (Opcional) Variable `CLAUDEFI_MODEL`: otro modelo de OpenRouter. Por defecto se usa `nvidia/nemotron-3-ultra-550b-a55b:free`.
   - (Opcional) Variable `CLAUDEFI_CYCLE_MIN`: minutos entre ciclos. Por defecto son 120.
   - (Opcional) Variables `CLAUDEFI_STOP_LOSS_PCT` y `CLAUDEFI_TAKE_PROFIT_PCT`: cierre automático cuando la
     posición pierde o gana ese % de su margen. Por defecto, 25 y 0 (stop a ~8 % de movimiento del precio con 3x;
     sin take-profit). `0` los desactiva.
   - (Opcional) Variable `CLAUDEFI_SENTIMENT_LLM` = `true` para que el sentimiento de mercado lo calcule el
     modelo. Por defecto se calcula con reglas, para ahorrar peticiones.
3. El workflow tiene que estar en la rama por defecto (`main`) para que funcione el cron.
   Lánzalo a mano la primera vez desde *Actions → claudefi paper trading → Run workflow*.
4. Cada bloque lanza el siguiente al terminar (el cron de GitHub no es fiable). Para pararlo, cancela la ejecución en curso, desactiva el workflow en *Actions* o crea la variable `CLAUDEFI_ENABLED` = `false`. Para empezar de cero, borra la rama `claudefi-state`.

## Notas

- Las cuentas internas de claudefi van en USD. Aquí tomamos 1 unidad = 1 €, así que el % de P&L es el mismo.
- claudefi lleva 4 mercados con saldo propio, pero solo opera perps. Los otros tres se quedan
  con 50 cada uno sin tocar (si se pusieran a 0, su límite de drawdown global bloquearía las operaciones).
  El informe solo cuenta perps.
- Sin crédito comprado, OpenRouter limita los modelos `:free` a unas 50 peticiones al día. Cada ciclo hace
  1 petición al agente (los mercados ya van en el prompt) y 1 más al juez si abre o cierra, de ahí el ciclo de 120 min. Con 10 $ de crédito el límite sube a 1000 al día y
  puedes bajarlo a 30.
- Hay entre 0 y 15 min muertos entre bloques. El monitor de posiciones (stop loss / take profit)
  solo funciona mientras hay un bloque en marcha.
- Dirección: el agente mira primero el régimen de mercado (tendencia de BTC en velas de 4h, EMA20 frente a
  EMA50) y la tendencia de cada símbolo (1h). En régimen bajista busca cortos; en alcista, largos; en lateral
  suele esperar. Un RSI sobrevendido o un funding negativo ya no son motivo para ir en largo contra la tendencia.
- Una sola decisión por ciclo: si el modelo manda varias, se ejecuta la primera y las demás se rechazan
  (antes se quedaba con la última y se perdían cierres).
- Backtest de las reglas: `python3 claudefi_paper/backtest_fetch.py BTC,ETH,SOL,...` descarga ~7 meses de velas de
  Hyperliquid en `candles.json` y `python3 claudefi_paper/backtest.py` compara variantes (con comisiones; sin funding
  ni límite de posiciones simultáneas). Resultado del 19/12: el filtro de régimen es imprescindible (sin él, o operando
  en régimen neutral, se pierde) y conviene entrar sin esperar retroceso y no poner take-profit.
