# Orcha Companion experiments

Persona tests and fine-tuning work for an AI companion chat, built on a
self-hosted Qwen2.5-1.5B model served through the
[Orcha gateway](https://github.com/subhammahanty235/Orcha-cloud-Gateway).

- `harness/`: test scripts (Python standard library only).
- `chats/`: transcripts and candidate logs from each iteration, plus the safety
  baseline.
- `docs/fine-tuning-plan.md`: the plan for LoRA fine-tuning on Apple Silicon.
- `CLAUDE.md`: full context, findings and next steps.

This repository is private: it contains raw outputs of an uncensored model on
safety test prompts.
