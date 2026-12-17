# CLAUDE.md

## Delegación obligatoria en subagentes

El agente principal se limita a **planificar y coordinar**. No lee ni escribe código directamente:

- **Cualquier lectura o búsqueda** en el repositorio (buscar archivos, leer código, entender cómo funciona algo, reunir contexto) se delega en el subagente `explore` (`.claude/agents/explore.md`, modelo Haiku, solo lectura).
- **Cualquier escritura de código** (crear o modificar archivos, refactorizar, corregir errores, escribir o ejecutar tests) se delega en el subagente `implementer` (`.claude/agents/implementer.md`, modelo Sonnet).

Flujo esperado:
1. Pedir a `explore` el contexto necesario.
2. Decidir el plan con lo que devuelva.
3. Pasar a `implementer` instrucciones concretas: archivos, funciones, comportamiento esperado y cómo probarlo.
4. Revisar su resumen e informar al usuario.

Excepciones: respuestas que no requieren tocar el repositorio, y operaciones de git (commit, push) que pida el usuario.
