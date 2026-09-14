# Changelog

## 0.1.1

- Add centralized exception handling to both command-line tools, showing concise error messages without Python tracebacks.
- Return predictable exit codes for runtime failures, user interruptions, and closed output pipes.
- Report dummy chatbot provider failures without logging a full traceback.
- Improve the tag-based package publishing workflow.

## 0.1.0

- Extract Sensei Kumite from `user-simulator` as an independent Python package.
- Provide the `sensei-kumite` campaign runner.
- Provide `sensei-kumite-init-project` for creating standalone Kumite projects.
- Include built-in attacks, oracles, warmup simulation, reporting, pricing data, and documentation.
