# The GM bench

`tools/bench.py` plays a few fixed scenarios against a model provider and prints one
table row per scenario and model pair, so you can compare models on cost, speed and
reliability before choosing the server's (or one game's) models.

| Column | Meaning |
|---|---|
| Turns ok | the opening and each action that played to the end |
| Failed | turns that ended in a model error or a refused plan (listed under the table) |
| Calls | model calls asked for; more calls than turns means rounds or follow-ups |
| Tokens in / out | as billed, cache reads and writes counted as input |
| Cost | from the server's price table, in dollars |
| Seconds | wall time for the whole scenario |

Every model faces the same dice (a fixed seed), and each run uses a fresh in-memory
server: nothing is written to a database.

## Running it

A real provider costs money (a few cents a run), so it needs `--yes-spend`. Export the
key in your own shell; the bench never reads `.env`:

```bash
export TALEWEAVER_ANTHROPIC_API_KEY=...        # in your shell, not in a file
uv run python tools/bench.py --provider anthropic --yes-spend
uv run python tools/bench.py --provider anthropic --yes-spend \
    --models claude-opus-5-5,claude-haiku-5-5 \
    --models claude-sonnet-5-5,claude-haiku-5-5
```

OpenAI works the same way with `TALEWEAVER_OPENAI_API_KEY` and `--provider openai`.
`--models MAIN,CHEAP` may repeat; without it the provider's default pair is used.

A local model costs nothing, so it needs no flag: point `TALEWEAVER_LOCAL_URL` at the
model server (see "A local model" in `docs/deploy.md`) and name the models, `local/`
and the server's name:

```bash
export TALEWEAVER_LOCAL_URL=http://localhost:11434/v1
uv run python tools/bench.py --provider local \
    --models local/qwen3:8b,local/qwen3:4b --models local/qwen3:4b,local/qwen3:4b
```

Its cost column reads $0; compare on turns ok, failures and seconds. With a cloud key
exported as well, `--provider openai --yes-spend --models local/qwen3:8b,gpt-6-luna`
mixes the two.

Offline, with scripted replies (this is what the test suite does):

```bash
uv run python tools/bench.py --provider replay --replay-script replies.json
```

## Scenarios

Each `tools/bench_scenarios/*.yaml` names a pack, a class, a hero, a title, a premise and
the player's actions. The three shipped are a conversation (`talk`), a risky move with
consequences (`check`) and a fight start (`fight`). Add a file to add a scenario;
`--scenarios <folder>` points at another set.
