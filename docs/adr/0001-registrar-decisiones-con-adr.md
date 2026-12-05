# ADR-0001 · Registrar las decisiones del grupo como ADR numeradas en docs/adr/

- **Estado:** aceptada · **Fecha:** 2026-12-04 · **Autor:** Carlos Andrés Wilches Guerra (A10)
- **Relacionadas:** todas; el índice con estado y dueño está en [README.md](README.md)

## Contexto

En el Parcial 2 cada quien explicaba sus decisiones en su README y en la sustentación salían
respuestas como «lo hice así porque así funcionaba». El Parcial 3 pide al menos 12 ADR numeradas
(contexto, decisión, consecuencias y alternativas) que sean coherentes con el código, y la
sustentación pide la fórmula «Elegí X frente a Y porque el requisito era Z; el costo es C y lo
mitigo con M; la evidencia es esta medición».

## Decisión

Elegí **un archivo Markdown por decisión en `docs/adr/NNNN-titulo.md`, con la plantilla de Michael
Nygard más una tabla de alternativas descartadas** frente a una wiki o a decisiones sueltas en los
README, porque el requisito era que cada decisión viaje con el código que la implementa y se revise
en el mismo Pull Request.

Reglas que seguimos:

- La numeración es del grupo, no de cada acción, y un número no se reutiliza.
- La sección «Decisión» se escribe con la fórmula de la sustentación, y «Consecuencias» dice el
  costo, cómo se mitiga y qué medición o prueba lo respalda.
- Una ADR aceptada no se reescribe para cambiar de idea: se escribe otra que la **reemplaza**, y la
  vieja queda como «reemplazada por ADR-XXXX». Así se ve cómo evolucionó el sistema.
- El código cita la ADR donde se nota la decisión (por ejemplo `# ADR-0017` en el Dockerfile), para
  que quien lea el código sepa dónde está el porqué.

## Consecuencias

- Las decisiones se discuten en el PR junto al código que las implementa, no después.
- La etapa «reglas» de la tubería revisa que cada ADR esté enlazada en el índice: una ADR que
  nadie encuentra no sirve (`.github/workflows/calidad.yml`, paso «Cada ADR está en el índice»).
- **Costo:** escribirlas toma tiempo y se pueden desactualizar si el código cambia sin que nadie
  las mire. **Mitigación:** la plantilla del PR pregunta qué ADR toca el cambio, y las ADR citan
  archivos y pruebas concretas que se rompen si la decisión cambia.

## Alternativas consideradas

| Alternativa | Por qué no |
|---|---|
| Wiki de GitHub | No viaja con el código ni pasa por la revisión del Pull Request |
| Decisiones dentro de cada README | Quedan dispersas, sin número ni estado (no se sabe cuál reemplazó a cuál) |
| MADR completo | Más secciones de las que usamos; Nygard + alternativas cubre lo que pide la rúbrica |
