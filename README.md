# Ganymede Sync

A local Dofus quest journal for Codex. Keep one record per character, add only new screenshots, and pick up where you left off in Ganymede. Python 3.10+ and the standard library are sufficient.

Open this project in Codex and use `$dofus-quests`. Codex reads the screenshots and passes structured observations to the CLI. The CLI stores original image bytes, quest history and manual guide changes in a private SQLite file next to the script.

## Setup

Set `GANYMEDE_CONFIG` to your local Ganymede `conf.json` path if the default WSL path differs. Use the exact profile name for each character.

```sh
export GANYMEDE_CONFIG="/mnt/c/Users/YOUR_NAME/AppData/Roaming/com.ganymede.ganymede-app/conf.json"
python3 quests.py create "My character"
python3 quests.py list
python3 quests.py sync "My character" --history
```

The journal reads saved Ganymede progress when you list, inspect, compare or update characters. It records changes including unchecked boxes and backward movement. It never writes Ganymede. A profile ID change requires review. If a save is unavailable, ordinary journal commands warn and remain usable. Explicit sync reports an error.

For a text-only update, pipe JSON into the CLI. Attach image paths after the character name to archive evidence with the patch.

```sh
echo '{"active":{"Quest A":{"stage":"First visit"}}}' | python3 quests.py update "My character"
python3 quests.py show "My character" "Quest A"
python3 quests.py guide "My character" "$(dirname "$GANYMEDE_CONFIG")/guides/98.json"
```

Moving through a guide does not establish quest completion. Guide comparison uses exact normalized quest tags. See the [skill](.agents/skills/dofus-quests/SKILL.md) for correction and recovery commands. Back up journal.sqlite3 privately while the tool is idle. Run tests with `python3 -m unittest -v`.
