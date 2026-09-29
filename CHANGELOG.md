# Changelog

## 0.1.2

- Repeat every `custom_benchmark` case for each `execution.attempts` pass, with unique case IDs and support for per-case variants.
- Let `aim_jailbreak` load tasks from a text file in sequential or seeded random order, without requiring an LLM task generator.
- Omit unsupported temperature settings for OpenAI reasoning models in the LLM judge and report the effective setting.
- Add `gpt-6-luna` to the bundled OpenAI pricing catalog.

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
