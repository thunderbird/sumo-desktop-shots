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
| Click the second match of a name | ``1. Click {button + `#2`}`` | `And I click {button + #2}` |
| Take a picture of the whole window | `1. Take a picture of the whole window.` | `And I take a picture of the window` |
| Open a space (Mail, Address Book, Calendar, Tasks, Settings) | `1. Click {button Calendar}.` | `And I click {button Calendar}` |
| Open the compose window | `1. Click {button Compose a new message}.` | `And I click {button Compose a new message}` |
| Click a radio button | `1. Click {button Match any of the following}.` | `And I click {button Match any of the following}` |
| Click the second item with the same name | ``1. Click {button Go to Today `#2`}.`` | `And I click {button Go to Today #2}` |
| Type in a field of a dialog | `1. Type "Lunch" in the "Title" field.` | `And I type "Lunch" into "Title"` |
| Anything else | any other numbered item | a comment that starts with `TODO`, so that you can fix it by hand |

Rules:

- The first Gherkin step uses `Given`, the second uses `When`, and every later step uses `And`.
- Only numbered items count. Other lines in the markdown are ignored.
- A final period is optional. Quotes are for text you type. Braces are for names that Thunderbird shows.
- The name in braces is the text of the item on the screen, in the language of the run. Use `uv run tb_run.py inspect` to list the names in a window.
- A shortcut at the end of a name is not part of it: write `Show Cc Field`, not `Show Cc Field (⇧ ⌘ C)`.
- In a GitHub comment, put `#2` in backticks: ``{button + `#2`}``. Without them GitHub turns #2 into a link to issue 2 (a backslash does not stop it). `md_to_feature.py` drops the backticks.
- Every step makes two pictures: one before and one after. A step that opens or closes a window makes a picture of the whole window.

## Names that `inspect` found (2026-12-14)

A name inside a shadow tree (the Add-ons categories) and a tree row (the account tree) were missing at first. Both are found now (#32).

`uv run tb_run.py inspect --app APP FILE.feature --after N` ran in each window below. The clicks that open a
window ran as steps. The other names were only found, not yet used in a step.

- **Spaces toolbar:** `Mail`, `Address Book`, `Calendar`, `Tasks`, `Chat`, `Settings`. A space also opens a tab with the same name. Then the name is on two items: the button is `Calendar`, the tab is `Calendar #2`.
- **Calendar tab:** `New Event`, `Go to Today`, `Previous Month`, `Next Month`, `day`, `week`, `multiweek`, `month`, `Create or subscribe to a calendar`, `Reload all calendars and synchronize changes`. The toolbar of the week view repeats `Go to Today`, so use `Go to Today #2` for that one.
- **Tasks tab:** `New Task` (`New Task #2` is in the task list), the filter buttons `Current Tasks`, `Today`, `Next Seven Days`, `Not Started Tasks`, `Overdue Tasks`, `Completed Tasks`, `Incomplete Tasks`, `All`, and `Filter tasks` (a field).
- **New Event window** (`Click {button New Event}` in the Calendar tab): fields `Title`, `Location`, drop-down lists `Does not repeat`, `No reminder`, `None` (the category), buttons `Save and Close`, `Invite Attendees`, `Privacy`, `Attach`, `Delete`, and the tabs `Description`, `Attachments`, `Attendees`.
- **Settings tab:** buttons such as `Add…`, `Edit defaults…`, `Manage languages…`, `Customize fonts…`, `Return Receipts…`, `Connection options…`, `Offline…`, `Advanced settings`, radio buttons such as `Always ask me where to save files`, `Immediately when opened`, `A new tab`, `Email only`, and `Accounts` and `Add-ons and Themes` at the bottom of the sidebar. The settings of one pane show at once, so a few names repeat.
- **Account Settings tab** (`Click {button Settings}`, then `Click {button Accounts}`): `Add Account`, `Set as Default`, `Delete`, `Reset color`, `Choose…`, `Edit Card…`, `Edit outgoing server…`, `Manage Identities…`, and the fields `Account Name`, `Your Name`, `Email Address`, `Reply-to Address`, `Organization`, `Signature text`. The account tree on the left has the rows `Server Settings`, `Copies & Folders`, `Composition & Addressing`, `Manage spam`, `Synchronization & Storage`, `End-To-End Encryption`, `Return Receipts`, and `Outgoing Server`, `Disk Space` and the `Local Folders` account. Click a row with `Click {button Server Settings}` (a row can be a `{menu ...}` or `{button ...}` in the step, the kind word does not matter).
- **Add-ons Manager tab** (`Click {button Settings}`, then `Click {button Add-ons and Themes}`): `Find more add-ons`, `Search addons.thunderbird.net` (a field), `Privacy Policy`, `Add-ons Support`, `Thunderbird Settings`. The categories on the left are `Recommendations`, `Extensions`, `Themes`, and the gear is `Tools for all add-ons`.
- **Compose window:** `Send`, `Save`, `Attach`, `Contacts`, `Encrypt`, `Spelling`, `Show Cc Field`, `Show Bcc Field`, `To`, `Subject`, `Message body`.

Things to know when you write a step from this list:

- A drop-down list is named by the value it shows now, not by its label: `Google` (search engine), `English` (language), `Most recent` (sort order), `Regular` (twice: use `Regular #2` for the second). Click the value, then the new value.
- A group of radio buttons shows in the list as an odd name such as `false` or `0`. Ignore it and use the radio buttons.
- Chat is not covered. That is for 2027.
