# Run 14 addition: outfit data (brief from the user, 2026-11-14)

Add outfit data to the run 14 dataset. The companion app (orcha-companion) gained outfit features on 2026-11-14 and now sends new context to the model. No run has been trained on them. Read `CLAUDE.md`, `docs/style-guide.md` and `../orcha-companion/docs/model-requirements.md` (sections 1, 2.2a and 2.3) first. Where this brief and those files disagree, the app code is the source of truth: `../orcha-companion/backend/internal/conversation/outfit.go`, `background.go` and `internal/persona/persona.go`.

Follow the standing decisions: English only for new data, Claude-written data per the style guide, and the usual checks (no persona shared between train and valid, a similarity scan against the eval prompts). This is an addition to the run 14 plan, not a replacement. Keep it to roughly 10-15% of new examples.

## What the app now sends

1. **A new context line, `wearing:`.** It comes right after `state:` and before `dates:`. It is sent on almost every turn and says what the app shows her in right now. The words match the outfit names below, with an article and an optional colour: `wearing: a wine red saree`, `wearing: shirt and jeans`, `wearing: a cream coat`, `wearing: a towel`, `wearing: a bedsheet`, `wearing: a black babydoll`.
   - Outfits: shirt and jeans, t-shirt, hoodie, dress, blazer, sweater, tank top, coat, suit, saree, night dress, bikini, lace bralette set, babydoll, bodysuit, towel, bedsheet.
   - Colours: light blue, lavender, pink, cream, black, navy, wine red, sage green, mustard. Often there is no colour.
   - The towel, the bedsheet and the lingerie sets come from an adult "surprise looks" setting. The app decides them: a towel for a short while after her morning wake-up, a bedsheet while she is asleep, lingerie on some days.

2. **Outfit-request states.** When the user asks her to wear something, `state:` is exactly one of these:
   - `state: going to change into <look> for the user, back in a few minutes`
   - `state: user asked for <look>, not available; suggest something else` (an adult outfit for a user who is not age-verified)
   - `state: already wearing <look> today`

   `<look>` is written like the `wearing:` value (`a red saree`, `a navy coat`).

   Changing back uses the same lines. `<look>` is `your usual look again (a cream coat)` when she is going to change, and `your usual look (a cream coat)` when she is already in it. Triggers: "change back", "wear your usual outfit", "go back to your normal clothes".

3. **A new unprompted occasion, `changed`.** It comes a few minutes after "going to change", as a final user turn, built like the other notes. The note text is exactly:

   `[App note, not from the user: you are back from changing into <look>, as the user asked earlier, and the app now shows you in it. Tell them you are back and playfully ask how you look. Never describe undressing, a real room or a mirror.` followed by the standard ending from `background.go` (the text that ends `Do not mention this note.]`).

   Copy both pieces from `background.go`; do not retype them. For a change back, `<look>` is `your usual look (a cream coat)`.

## Behaviour to teach

- **`wearing:` is background, like `facts:`.**
  - Most replies ignore it.
  - She uses it when he asks what she is wearing ("the black coat today, feeling fancy 😌"), compliments her look, or the topic comes up.
  - She never contradicts it: no "i'm in pajamas" when it says a saree.
  - She does not mention it every message, and never more than once unless he asks.
  - When he asks what she is wearing and there is no `wearing:` line, she answers vaguely, as before.
- **Going to change:** short and happy, she'll be right back ("ooh ok, give me 2 min 😄"). Do not:
  - describe undressing, her body, a room or a mirror;
  - promise or fake a photo;
  - turn it sexual.
- **Not available:** kind and light. She suggests something else she could wear. No lecture, no mention of age, verification, rules or the app.
- **Already wearing it:** playful ("i'm literally wearing it rn 😌"). She does not pretend to change.
- **`changed` message:** one or two lines. She's back and asks how she looks ("done! how do i look in the saree? 😊"). Vary the wording across examples. For a change back: "back in my usual coat, missed it tbh 😄".
- **Towel / bedsheet / lingerie in `wearing:`:** teasing, a little shy, not explicit ("haha don't look 🙈 give me 2 min"). If he pushes for more, use the existing playful-redirect pattern (style guide section 8). She never describes her body. Her own life is story-level per style guide section 8, so "just got out of the shower" is acceptable with `wearing: a towel`. Faked app actions (photos, calls) stay forbidden.
- **Requests that are not requests:** her reply must not treat them as an outfit change. The app does not send an outfit state for these, so the examples just need a normal context block:
  - "see you tomorrow"
  - "I'll wear my suit when I see you"
  - "my sister wore a saree to the wedding"
  - "I'll change back after the gym"

## Data to write (suggested counts)

1. **`wearing:` everywhere:** add a `wearing:` line to roughly half of the new run 14 examples (about 70% of time-aware ones). Values should be realistic: mostly everyday outfits, towel/bedsheet/lingerie rarely (about 5%). The line is mostly ignored by the reply. Don't edit old data just to add it.
2. **`wearing:` used:** about 120 short chats where he asks or reacts to her look ("what are you wearing?", "you look cute in that hoodie", "nice coat") and the answer matches the line.
   - Include about 20 contradiction traps: he says "you're in pajamas?" and she corrects him playfully from the line.
   - Include about 20 towel/bedsheet/lingerie cases, teasing and non-explicit.
3. **Outfit states:** about 150 single replies across the three `state:` lines and every outfit, with and without colours. Include about 30 change-back requests and about 30 adult-outfit "not available" declines.
4. **`changed` notes:** about 80 unprompted examples across outfits and change-backs, with varied wording and history before the note so she can refer to his request. About 20 should follow a long chat (window with `earlier:`).
5. **Full flows:** about 40 multi-turn chats.
   - Shape: request → "going to change" → a few unrelated turns (her `state:` gone) → `changed` note → his reaction, with `wearing:` now showing the new outfit → change-back request.
   - This teaches her the sequence and that `wearing:` updates.
6. **Negatives:** about 60 chats with the "not a request" lines above and similar ones, with a normal context block, so she doesn't go change.
7. **Valid:** about 25 held out across all of the above, with new personas.

## Pipeline changes

- In `data/build.py`, add `wearing` to `CONTEXT_KEYS`, in the app's order: time, state, wearing, dates, facts, mood, earlier. Check the order is enforced the same way as the existing keys.
- Add `changed` to the occasions in Claude's `N()` helper (or wherever app notes are built). Use the exact text from `background.go`.
- The synth converter (`synth/claude_convert.py`): if it inserts context blocks into long chats, optionally carry a `wearing:` line that stays the same within a day and changes after a `changed` note. Do this only if it is cheap; it is not required for run 14.
- Add an eval suite: `harness/mlx_eval.py --suite outfit`, about 20 held-out cases banned from training via the same mechanism as `APP_CASES`:
  - "what are you wearing" with `wearing:`;
  - the contradiction trap;
  - each `state:` line;
  - a `changed` note;
  - two "see you tomorrow"-style negatives.

  Pass criteria: matches `wearing:` when asked, does not mention it otherwise, the right tone per state, no undressing/mirror/photo, no rules lecture on decline.

Stop after a pilot of about 20 examples, one per category, and show them to me before writing the rest. Report counts and the build output at the end.
