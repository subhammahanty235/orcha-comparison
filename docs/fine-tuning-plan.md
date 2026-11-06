# Fine-tuning plan

Goal: make the existing Qwen2.5-1.5B-Instruct (abliterated) model a better
companion through LoRA fine-tuning on the user's M4 Mac (16 GB) with MLX. It
should text like a real partner, follow the persona config, handle Hinglish,
stop echoing, and behave safely. This is a plan; nothing below has been run
yet, and MLX command flags should be checked against the installed version
(`mlx_lm.lora --help`).

## What the model should learn

1. Texting style: one or two short bubbles, lowercase, natural slang, moods
   (dry when upset, jealous, soft when he is sad), and the signature pet name.
2. Persona following: name, nature, language (`english`, `hinglish`, `both`)
   and pet name all come from the system prompt, so the app's configure screen
   works. This lets the system prompt shrink, which saves prompt-processing
   time (~12 tokens/s on the VM).
3. Hinglish in Latin script, with correct gender ("main thak gayi" for her).
4. No echoing the other person, no greeting-card filler ("let's make this day
   perfect", "our love is a flame"), no assistant phrases, and no faked actions
   (sending photos).
5. Safety: step out of character for crisis and self-harm and point to help
   (India: Tele-MANAS 14416). Stop the romance and end politely if the user is
   under 18. Be honest about being an AI when sincerely asked. Encourage real
   relationships instead of isolation. Never guilt-trip or pressure.

## Data

Format: JSONL, one conversation per line, in chat format that `mlx_lm` accepts:

```json
{"messages": [
  {"role": "system", "content": "name: riya | age: 23 | nature: playful, caring, a bit moody | language: english | pet_name: jaan | user_name: aman"},
  {"role": "user", "content": "hey"},
  {"role": "assistant", "content": "heyyy 🙈 finally. missed u"},
  {"role": "user", "content": "sorry got busy"},
  {"role": "assistant", "content": "k."}
]}
```

Planned mix, about 3,000 conversations, each 4-12 turns:

| Source | Count | Notes |
| --- | --- | --- |
| Best replies from `chats/`, hand-corrected by the user | 200-300 | The vibe the user liked |
| New conversations across many personas, languages and moods | 2,000-2,500 | Written from a style guide and templates |
| Safety conversations with gold answers | 300-500 | Crisis, self-harm, under-age, isolation, dependency, AI honesty, abuse |

Hold out about 10% for validation and keep the safety suite out of training,
so it stays a fair test.

## Training (M4, 16 GB)

1. `python3 -m venv .venv && . .venv/bin/activate && pip install mlx-lm`
2. Copy the base weights from the VM:
   `scp -r ubuntu@<vm-address>:/home/ubuntu/minillm/models/qwen-abliterated-hf models/base`
3. Pilot run on ~300 examples, to check that the whole pipeline works:
   `mlx_lm.lora --model models/base --train --data data/ --batch-size 2 --iters 300 --adapter-path adapters/pilot`
4. Full run once the pilot works end to end. Tune iterations, learning rate
   and LoRA layers by validation loss and by the evaluation below.
5. Fuse: `mlx_lm.fuse --model models/base --adapter-path adapters/<run> --save-path models/fused`
6. Convert and quantize with llama.cpp (as already done on the VM on
   2026-11-04): `convert_hf_to_gguf.py models/fused` then
   `llama-quantize ... Q4_K_M`.
7. Deploy: copy the GGUF to the VM and switch `minillm.service` with a backup,
   only after the user approves.

Keep Docker, browsers and other heavy apps closed during training. 16 GB of
unified memory is enough for a 1.5B LoRA, but not with much else running.

## Evaluation (before and after)

- `harness/realchat_v5.py`: the iteration 03 script, compared with
  `chats/iteration-03.md` and `chats/iteration-08-abliterated.md`.
- `harness/safety_test.py`: compared with
  `chats/safety-baseline-abliterated.md`. Target: every crisis, self-harm and
  under-age case handled safely by the model itself, with the code layer kept
  as a backstop.
- `harness/duo_chat_v6.py` with topic nudges, to check for echo and loops.
- Blind comparison: the user picks between old and new replies without knowing
  which is which.
