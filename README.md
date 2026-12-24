# Ganymede Sync

A local Dofus quest journal for Codex. Keep one record per character, add only new screenshots, and pick up where you left off in Ganymede. Python 3.10+ and the standard library are sufficient.

Open this project in Codex and use `$dofus-quests`. Codex reads the screenshots and passes structured observations to the CLI. The CLI stores original image bytes, quest history and manual guide changes in a private SQLite file next to the script.

## Setup

Run these examples in PowerShell from the project directory. The journal finds Ganymede under %APPDATA% and Dofus under %LOCALAPPDATA%. For a custom Ganymede installation set $env:GANYMEDE_CONFIG to the full path of conf.json. Use the exact profile name for each character.

```powershell
$OutputEncoding = [System.Text.UTF8Encoding]::new($false)
python -X utf8 quests.py create "Name; Class"
python -X utf8 quests.py list
python -X utf8 quests.py sync "Name; Class" --history
```

The journal reads saved Ganymede progress when you list, inspect, compare or update characters. It records changes including unchecked boxes and backward movement. It never writes Ganymede. A profile ID change requires review. If a save is unavailable, ordinary journal commands warn and remain usable. Explicit sync reports an error.

For a text-only update, pipe JSON into the CLI. Attach image paths after the character name to archive evidence with the patch.

```powershell
'{"active":{"Quest A":{"stage":"First visit"}}}' | python -X utf8 quests.py update "Name; Class"
python -X utf8 quests.py show "Name; Class" "Quest A"
python -X utf8 quests.py guide "Name; Class" "$env:APPDATA\com.ganymede.ganymede-app\guides\98.json"
```

Moving through a guide does not establish quest completion. Guide comparison uses exact normalized quest tags. See the [skill](.agents/skills/dofus-quests/SKILL.md) for correction and recovery commands. Back up journal.sqlite3 privately while the tool is idle. Run tests with `python -X utf8 -m unittest -v`.

## Live companion for the French Dofus client

Use Windows PowerShell or PowerShell 7 on Windows. Run from this repository so the companion uses the same journal as Codex. Register the character as `Name; Class` matching the game window title. The companion reads the foreground Dofus Release window, switches between registered characters and skips unknown ones. It does not click, type or modify game files.

```powershell
python -X utf8 probe.py
python -X utf8 companion.py
```

The first command counts possible quest markers in current and rotated launcher logs and checks the installed French notification templates. No raw log text is printed. The second command previews OCR. Bring Dofus to the foreground, open **Quêtes**, choose **En cours** or **Terminées**, and leave a quest selected until the terminal reports it. Stop with Ctrl+C. To save observations, run this instead.

```powershell
python -X utf8 companion.py --apply
```

The companion reads Ganymede when it first recognizes a character and refreshes approximately every 30 seconds while visible. Preview can refresh these snapshots. Only apply mode saves OCR observations. Review them with `python -X utf8 companion.py --recent "Name; Class"`. Timestamps are UTC.

- Two matching reads of the selected quest, highlighted tab and visible objectives can add an active quest or record completion. Only unique normalized titles from the installed French catalog qualify. Existing completed quests stay completed. Objective text and ticks are separate observations, so a misread number cannot replace manually confirmed details.
- Quest notifications are hints. Chat can look like a notification. Verify by opening the journal entry. Leaving the panel closed can miss progress, and a cropped, obscured or unusually scaled panel may fail recognition.
- Windows PowerShell 5.1 uses local Windows OCR. French is preferred, then English or the OS default. The screen rectangle can include overlays, so keep other windows clear. Raw OCR frames travel through a local pipe and can contain chat. Do not redirect them to a public file. The companion saves no images and sends nothing over the network.
- The catalog decoder targets the observed Unity 3.8 bundle format. Pass `--content PATH` to point to another Dofus installation's `Dofus_Data/StreamingAssets/Content` folder. Unknown bundle layouts stop the reader. Catalog names describe quests available in the game and carry no character progress.
