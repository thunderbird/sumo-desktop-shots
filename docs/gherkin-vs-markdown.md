# Gherkin steps and the markdown list

`md_to_feature.py` turns a numbered markdown list into a Gherkin `.feature` file. `tb_run.py`
runs the `.feature` file. You write the list. You do not write the `.feature` file by hand.
The right column is the real output of `md_to_feature.py` (2026-12-14).

| What the step does | Markdown ordered list item | Gherkin step in the `.feature` file |
|---|---|---|
| Start Thunderbird (always the first step, from `--profile`) | none, it is added for you | `Given Thunderbird is started with profile "nemo-monthly"` |
| Click a button | `1. Click {button Address Book}.` | `When I click {button Address Book}` |
| Click a menu item | `1. Click {menu Tools}.` | `And I click {menu Tools}` |
| Click a menu, then an item in it | `1. Click {menu Subject}, then {menu From}.` | `And I click {menu Subject}` and `And I click {menu From}` (two steps) |
| Click an item in a menu | `1. Choose {menu Settings} from the {menu Tools} menu.` | `And I choose {menu Settings} from the {menu Tools} menu` |
| Type text in a field | `1. Type "Family" in the "Filter name" field.` | `And I type "Family" into "Filter name"` |
| Press keys | `1. Press {key Ctrl}+{key 2}.` | `And I press {key Ctrl}+{key 2}` |
| Click a folder or account | `1. Click {folder ACCOUNT}.` | `And I click {folder ACCOUNT}` |
| Click the second match of a name | `1. Click {button + #2}` | `And I click {button + #2}` |
| Take a picture of the whole window | `1. Take a picture of the whole window.` | `And I take a picture of the window` |
| Anything else | any other numbered item | a comment that starts with `TODO`, so that you can fix it by hand |

Rules:

- The first Gherkin step uses `Given`, the second uses `When`, and every later step uses `And`.
- Only numbered items count. Other lines in the markdown are ignored.
- A final period is optional. Quotes are for text you type. Braces are for names that Thunderbird shows.
- The name in braces is the text of the item on the screen, in the language of the run. Use `uv run tb_run.py inspect` to list the names in a window.
- A shortcut at the end of a name is not part of it: write `Show Cc Field`, not `Show Cc Field (⇧ ⌘ C)`.
- Every step makes two pictures: one before and one after. A step that opens or closes a window makes a picture of the whole window.
