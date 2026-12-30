# Bot de reglas sin IA (perps, 50 €)

Paper trading en Hyperliquid con reglas fijas, sin modelo de IA ni claves. Corre en paralelo a claudefi
para comparar los dos con el mismo capital inicial.

## Reglas (`strategy.py`)

- **Régimen:** tendencia de BTC en velas de 4h. Alcista si precio > EMA20 > EMA50, bajista si precio < EMA20 < EMA50,
  neutral en otro caso.
- **Entradas** (cada 4 horas, al cerrar la vela de 4h):
  - largo si el régimen es alcista, la moneda está en subida (velas de 4h) y su RSI de 1h está por debajo de 75;
  - corto si el régimen es bajista, la moneda está en bajada y su RSI de 1h está por encima de 25;
  - con régimen neutral no abre nada;
  - no abre en monedas con volatilidad diaria (7 días) superior al 5 %. Las posiciones ya abiertas no se tocan.
- **Salidas:** cuando la tendencia de la moneda o el régimen de BTC se ponen en contra, o con el stop-loss automático
  al perder el 67 % del margen (con 5x, un movimiento del precio de 13,3 %).
- **Take-profit:** cuando el precio va un 3 % a favor (15 % del margen) se cierra la posición entera. La moneda se
  vuelve a analizar en la siguiente vela de 4h.
- **Tamaño:** margen base de 2,5 € (5 % del capital inicial) con apalancamiento 5x, ajustado entre 1 y 4 € según la
  volatilidad de la última semana. 12 monedas (BTC, ETH, SOL, HYPE, XRP, DOGE, AAVE, ENA, SUI, LINK, AVAX, BNB).
- **Costes:** 0,065 % por lado sobre el nocional (comisión más deslizamiento). El bot no cuenta el funding; el
  backtest sí.

## Por qué cambiaron las reglas (24/12/2026)

La versión 1 decidía con velas de 1h y 5 € por operación. Se eligió con 7 meses de datos; con 5 años, funding y la
liquidez real de 50 €, sale esto (48 arranques de 12 meses, que se solapan entre sí):

| | v1 | v2 |
| --- | --- | --- |
| Profit factor | 1,17 | 1,60 |
| Capital final mediano | 82 € | 97 € |
| Peor capital final | 7 € | 19 € |
| Arranques con ganancia | 67 % | 92 % |
| Caída mediana / peor | 59 % / 88 % | 38 % / 68 % |

Límites: la v2 se eligió entre unas 35 variantes mirando estos mismos datos, y las 12 monedas son las que hoy siguen
siendo grandes, así que en vivo hay que esperar menos.

## Take-profit y 5x (v4, 30/12/2026)

En vivo, 16 de 22 operaciones llegaron a ir un 3 % a favor y casi todas lo devolvieron. Por decisión del usuario, la
v4 cierra la posición entera al +3 % y sube el apalancamiento a 5x, con el stop al mismo nivel de precio. Variantes
probadas, con los mismos datos y arranques:

| | Capital final mediano | Peor | Ganan | Caída mediana |
| --- | --- | --- | --- | --- |
| v2, 3x sin take-profit | 96 € | 19 € | 92 % | 38 % |
| 3x, cerrar la mitad al +3 % | 87 € | 40 € | 98 % | 25 % |
| 3x, cerrar todo al +3 % | 74 € | 50 € | 98 % | 36 % |
| **v4, 5x, cerrar todo al +3 %** | 90 € | 27 € | 94 % | 51 % |
| v4 con costes dobles | 59 € | 1 € | 67 % | 63 % |

Las posiciones abiertas antes de la v4 siguen calculándose a 3x, con el take-profit de la v4.

El apalancamiento 10x con el mismo margen y take-profit del 1 al 5 % pierde dinero (profit factor 0,85-0,94).

## Filtro de volatilidad (v5, 30/12/2026)

Con el take-profit fijo del 3 %, las monedas muy movidas llegan al stop demasiado a menudo. La v5 no abre posiciones
en monedas cuya volatilidad diaria supera el 5 %. Con los mismos datos y arranques:

| | Operaciones | Aciertos | Profit factor | Capital final mediano | Peor | Ganan | Caída mediana |
| --- | --- | --- | --- | --- | --- | --- | --- |
| v4, sin filtro | 8788 | 75 % | 1,12 | 90 € | 27 € | 94 % | 51 % |
| **v5, máximo 5 %** | 5786 | 73 % | 1,21 | 106 € | 51 € | 100 % | 41 % |
| v5 con costes dobles | 5786 | 73 % | 1,13 | 82 € | 12 € | 90 % | 45 % |

Se probaron límites del 4, 5 y 6 % (profit factor 1,23, 1,21 y 1,16, frente a 1,12 sin filtro). El límite se eligió
mirando estos mismos datos, así que en vivo hay que esperar menos.

`replay.py` repite el backtest con el mismo código del bot (`fetch` descarga los datos de Binance y `run` lo calcula).

## Funcionamiento

- Workflow `.github/workflows/rules_bot.yml`: bloques de ~5h40m que se encadenan solos. El estado (`state.json`) y
  los logs se guardan en la rama `rules-bot-state`. Al final de cada bloque manda el informe a Telegram
  (los mismos secrets `TELEGRAM_TOKEN` y `CHAT_ID`).
- La primera vez lánzalo a mano: *Actions → Bot de reglas sin IA → Run workflow*.
- Para pararlo: variable de repositorio `RULES_BOT_ENABLED` = `false`, o desactiva el workflow. Para empezar de cero,
  borra la rama `rules-bot-state`.

Cada operación cerrada guarda la versión de reglas con la que se abrió (`v`) y su apalancamiento (`lev`); el informe separa las nuevas.
