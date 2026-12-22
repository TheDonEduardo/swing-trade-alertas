# CLAUDE.md

## Delegación (obligatoria para el agente principal)

- Toda lectura o búsqueda en el repositorio se delega en `explore` (el de `.claude/agents/`, no el `Explore` integrado).
- Toda escritura de código, incluidos tests, scripts y workflows, se delega en `implementer`.
- El agente principal se limita a planificar, coordinar, revisar los resúmenes y hablar con el usuario.
- Cada encargo debe entenderse por sí solo: objetivo, rutas, restricciones y cómo comprobarlo. El subagente no ve la conversación.
- Si eres `explore` o `implementer`, esta sección no se te aplica: haz el trabajo directamente.

## Contexto y coste

- Pasa rutas concretas y evita salidas largas de comandos.
- No cambies de modelo ni de effort a mitad de sesión sin motivo: invalida la caché de prompts.
- Si un subagente falla, diagnostica antes de repetir: si le falta conocimiento, sube el modelo; si le falta esfuerzo, sube el effort.
- Sugiere al usuario `/clear` al pasar a una tarea independiente y `/compact` cuando el contexto crezca demasiado.
- En este archivo solo van hechos que no se deducen del código.

## Hechos del proyecto

- Las ramas `claudefi-state` y `rules-bot-state` guardan el estado de los bots. Borrarlas reinicia el paper trading desde cero.
- Los workflows de los dos bots se encadenan solos y corren desde `main`: lo que se fusiona ahí se aplica en el siguiente bloque.
- `rules_bot` y `claudefi_paper` corren en paralelo para compararlos: mantén el mismo capital inicial (50) en ambos.
- Tras cambiar `rules_bot/strategy.py`, ejecuta `rules_bot/replay.py` y compara con el resultado de `rules_bot/README.md`.
- claudefi no está en el repo: se modifica con `claudefi_paper/patches/`, sobre un commit fijo.
