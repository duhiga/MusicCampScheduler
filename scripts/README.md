# Scripts

- `install-deps.sh`, `setup-nginx.sh`: used to deploy the site. See the main README.
- `schedule.py`: command line tool for scheduling a day of camp. It is written for an AI or an administrator to use.
- `campdb.py`: connects `schedule.py` to the database, and takes backups.

## schedule.py

It needs the Python packages in `webapp/requirements.txt`, so run it with the repo's virtual environment:

```bash
.venv/bin/python scripts/schedule.py --help
.venv/bin/python scripts/schedule.py day tomorrow
```

It uses the database in `SCHEDULER_DATABASE_URL`, or `DATABASE_URL` in `.env` if that isn't set. The first line of every command's output says which database it used.

| Read | |
|---|---|
| `day`, `review`, `requests`, `fairness` `[date]` | Look at a day. The date defaults to tomorrow. |
| `free PERIOD`, `suggest PERIOD` | Who is free, and small groups that would use them |
| `player NAME`, `group ID`, `templates`, `music` | Look something up |
| `backup` | Save the whole database into `backups/` |

| Change | |
|---|---|
| `orchestra TEMPLATE PERIOD` | Fill a large group that has a template, such as an orchestra, creating it if it isn't there |
| `create`, `fill`, `edit`, `swap`, `delete` | Work on one group |
| `schedule`, `unschedule` | Put a request into a period, or take it back out |
| `confirm ID ID...` | Confirm groups, with the same checks as the website |

What it guarantees:

- Changes are only shown, not saved, unless you add `--apply`.
- Nothing is saved unless there is a backup of the same database from the last 12 hours. If there isn't one, it takes one first.
- Only `confirm` confirms a group, and nothing changes a group once it is confirmed. To unconfirm one, use the website. It only deletes groups that it made itself.
- It only moves people that it seated itself, going by the group's history. Anyone seated by a person, whether an admin or in a request, stays where they are unless they are named with `--with-permission "Name"`. In the same way, a group that a person put in a period stays there without `--move-with-permission`. If the history doesn't say, it counts as a person's choice.
- It follows the camp's own rules (below), and won't save anything if it can't find them.
- It makes the same checks as the website, takes the same locks and writes to the group history as "AI scheduler", so it is safe to use while people are on the site.
- It won't run against a database whose tables don't match this version of the code.

### Who gets picked

`orchestra`, `fill` and `--fill` run the website's autofill, and `suggest` and `free` rank people with the same function, `rankplayers` in `webapp/app/tablefunctions.py`. To change whose turn it is, change it there and they all follow. `suggest` still chooses the mix of groups itself, to get as many people playing as it can. `free`, `fairness` and `review` show adjusted plays, which include a credit for the periods someone wasn't at camp for.

### Rules for a camp

Nothing about a particular camp is written in the scripts. Templates, levels, periods and locations come from the database, and the instruments from the `Instruments` setting. Anything else, such as which instruments can't go to which locations, goes in a block of rules in the camp's guide: `ai-guide.md` in the root of the repo, or the file in `SCHEDULER_GUIDE`. `Rules` in `campdb.py` describes the format. Instruments that are switched off for a location on the website are respected as well.

### Backups

Backups hold personal details and everyone's login links, so `backups/` is in `.gitignore`. To look at one, restore it into a **new** database:

```bash
createdb camp_check
xz -dc backups/FILE.sql.xz | psql -d camp_check
```

To rehearse on an old backup, add `--database URL --now "2026-01-05 18:30"` before the command.
