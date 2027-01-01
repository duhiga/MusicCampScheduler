# MusicCampScheduler

Scheduler and dashboard application for a music camp.

This app runs the music camp scheduler site. The original target audience is around 100 people at a camp roughly one week long. The intended model is that people are allocated into groups (orchestras, bands, quartets, etc.) over several periods in a day. People can mark themselves as "absent" at least one day in advance and will not be allocated to groups in that session. People can also request groups by saying they'd like to play a piece of music, or generate a custom group with their own instrumentation. Once running, the website must be maintained by an administrator, and by conductors who confirm groups and allocate players.

## Requirements

- A server running **Ubuntu 24.04** that you can SSH into, with a sudo-capable user
- A domain name whose DNS A record (and AAAA, if you use IPv6) points at the server
- Ports 80 and 443 open to the internet (including any cloud firewall or security group)

## Deployment

### 1. Get the code

```bash
git clone <this-repo-url> MusicCampScheduler
cd MusicCampScheduler
```

If `git` isn't installed yet, run `sudo apt-get install -y git` first.

### 2. Install dependencies (Docker, Docker Compose, git)

```bash
chmod +x scripts/install-deps.sh scripts/setup-nginx.sh
sudo ./scripts/install-deps.sh
```

Log out and back in afterwards so your user picks up the `docker` group, then `cd` back into the repo.

### 3. Configure your environment

```bash
cp .env.example .env
```

Edit `.env` and set a value for every variable, including the database password and your admin UUID. Keep the admin UUID private: it is part of the URL used to administer the site. `Instruments` can't include one called `None`: that name is reserved for places in a group without an instrument.

Then place your `key.json` credentials file in the **repo root**, next to `docker-compose.yml`:

```bash
cp /path/to/your/key.json ./key.json
chmod 600 key.json
```

- `docker-compose.yml` mounts it read-only into the app container at `/app/app/key.json`, so it is never baked into the Docker image.
- The file **must exist before** you run `docker compose up`. If it doesn't, Docker creates an empty *directory* called `key.json` and the app fails to start. If that happens, run `docker compose down`, then `rm -rf key.json`, copy in the real file and start again.
- `key.json` is listed in `.gitignore`, so it won't be committed. Never commit it.

### 4. Start the app

```bash
docker compose up -d --build
```

The app listens on `127.0.0.1:8080` only, so it is not yet reachable from the internet.

### 5. Set up nginx and HTTPS

```bash
sudo ./scripts/setup-nginx.sh yourdomain.com you@example.com 8080
```

This installs nginx and certbot, proxies your domain to the app, obtains a Let's Encrypt certificate, redirects HTTP to HTTPS, and enables automatic certificate renewal. The final argument is the app's local port and defaults to `8080`.

### Viewing logs

```bash
docker compose logs -f --tail=100 web1
```

Logs are rotated automatically by Docker, so they won't fill the disk.

#### Viewing logs in your browser with Dozzle (optional)

[Dozzle](https://dozzle.dev) is a small web UI with live log streaming, search, filtering and a dropdown to switch between containers. It is included in `docker-compose.yml` but does **not** start with the normal `docker compose up`.

Start it only when you want to look at logs:

```bash
docker compose --profile tools up -d dozzle
```

Stop it when you're done:

```bash
docker compose --profile tools stop dozzle
```

Dozzle only listens on `127.0.0.1:9999` on the server, so you reach it through an SSH tunnel:

- **VS Code Remote-SSH:** open the **Ports** tab. Port `9999` is usually detected automatically; if not, click "Forward a Port" and enter `9999`. Then open `http://localhost:9999` in your own browser.
- **Plain SSH:** run `ssh -L 9999:127.0.0.1:9999 youruser@yourserver` on your own machine, then open `http://localhost:9999`.

**Security notes:**

- Dozzle has no login by default, and access to the Docker socket gives whoever can reach it control over the host. The localhost-only port binding is what keeps it private. **Never** change it to a public port (for example `9999:8080`) or put it behind your public nginx site.
- Stop it when you're not using it, as shown above.

## First-time site setup

1. Make copies of `config.xml.example`, `campers.csv.example` and `musiclibrary.csv.example`, remove the `.example` extensions, and fill them with your own camp information.
2. Navigate to `https://yourdomain.com/YourAdminUUIDHere/setup/`, replacing the domain and the admin UUID you configured in `.env`.
3. Upload your `config.xml` and wait for the server to say success. If you get errors, check the logs; you probably made a typo.
4. Repeat step 3, uploading `campers.csv` and then `musiclibrary.csv`, one at a time. You should see "Success" after each upload.
5. Go to `https://yourdomain.com/YourAdminUUIDHere/useradmin/`. You should see all your users.
6. Log in to an admin user's dashboard (not the Administrator user, which can only do database setup and nothing else) and check that all the periods and configuration uploaded successfully. Using the site as an admin is fairly intuitive: create groups from scratch using the homepage "+Full Group" button, or go to the group scheduling page to automate scheduling for all user requests.

   Admins can do everything, so they don't need any of the other roles. To share the work, set these on a person's page in user administration, or with a `1` in that column of `campers.csv`:
   - **Duty Manager** (`isdutymanager`) can do everything an admin can on the Duties page.
   - **Schedule Manager** (`isschedulemanager`) can create, edit, delete and confirm groups and events, including small groups and instrumentations, and use the Group Scheduler. Only they and admins can see unconfirmed groups. Everyone else just sees that a group is pending.

   Both columns go at the end of the file, in the order shown in `campers.csv.example`, and can be left out.

   Each day's schedule has a banner saying that it is still being scheduled, until every period on that day is confirmed. When a day is ready, an admin or schedule manager presses **Confirm Scheduling** on the banner, which confirms all of that day's periods. Admins can also confirm and unconfirm any periods on the Periods page. This is separate from confirming groups, and doesn't change them.
7. Go back to the useradmin page and tick everyone's box using the very top checkbox. Send email invites and you should be all set. If you do this a few days before camp starts, it gives everyone a chance to upload any extra music they are bringing and make a few group requests, so you can schedule day 1.

## Duties

Duties are jobs that people sign themselves up for, such as cleaning up after dinner. Put them inside the periods in `config.xml`, with how many people each one needs:

```xml
<Period Name="Dinner" StartTime="18:00" EndTime="19:00" Meal="1">
  <Duty Name="Dinner Setup" Description="Set the tables and put out water before dinner." StartTime="17:30" EndTime="18:00" People="5"></Duty>
  <Duty Name="Dinner Cleanup" Description="Clear and wipe the tables, and help wash up." People="5"></Duty>
</Period>
```

Like periods, they recur every day of camp. Set `MinimumDuties` in `.env` to the number of duties each person has to do. People are reminded on their home page until they have signed up for that many, as long as there are places left. They can sign up there or on the Duties page. Admins and duty managers can also allocate, move and remove anyone on the Duties page. Once people have enough, the sign up buttons on the home page go away, but they can still sign up for extra duties on the Duties page.

The description is optional. A duty is at the same time as its period, unless you give it a `StartTime` and `EndTime`. The sign up button is with its period, and once someone signs up it gets its own entry in their schedule at the time of the duty. Use the times for jobs like setting up, which happen before the period starts.

To add duties, or change their descriptions, times or how many people they need, upload `config.xml` again. People who are already signed up keep their places. Duties that you take out of the file aren't deleted.

Some more things you can put on a `Duty`:

- `AllCampers="1"` for a duty that everyone does. It is highlighted on the schedule of everyone who is at camp then, nobody signs up for it, and it doesn't count towards `MinimumDuties`. It doesn't need `People`.
- `AllDay="1"` for a duty that goes on all day, instead of a `StartTime` and `EndTime`. It is at the top of the schedule of whoever does it, with a bar down the side of the rest of that day. It can go in any period that is on every day it's needed.
- `Date="2027-01-05"` for a duty on one day only. If there is another duty with the same name in that period, this replaces it on that day. Use `People="0"` to hide a duty on that day.
- `<Task>Sweep the floor</Task>` inside the `Duty`, once for each thing that has to be done. They are shown as a list under the description.

Admins and duty managers can also do this for a single day on the Duties page: add a duty, change its name, description, tasks and times, make it all day or for all campers, or change how many people it needs. Set the number to 0 if a duty isn't needed that day, for example on the last day of camp. It is then hidden from everyone except admins and duty managers, and doesn't count towards the duties of anyone who had signed up for it. Duties that were added or changed on the website are left alone when you upload `config.xml`.

They can also delete a duty, which takes everyone off it. If the duty is still in `config.xml`, uploading that file again adds it back. Set the number of people to 0 instead if you might upload it again.

## How autofill chooses players

Autofill fills each empty chair with someone who is free, at the right level, and has had the fewest turns. It compares the number of times they have played the group's music, then prefers primary instruments, then compares how often they have played in that kind of group, and then their total plays.

People who arrive late would have no plays and be picked for everything, so they are credited with plays for the periods they weren't at camp for. Each one is worth what the average player of their instrument and level got from it. If nobody else of their level was available in that period, it's the average for everyone within the group's level range. The credit covers total plays and that kind of group, but not the music, and is only used to decide who is next. The plays shown on the website are always real ones. Being marked absent while at camp doesn't earn any credit.

To run the tests for this: `.venv/bin/python -m unittest discover webapp/tests`

## Families

People who come to camp together can be put in a family, with one or more leaders. Leaders get a tab for each person in their family under the dates on their home page, where they can see that person's schedule, mark them absent and sign them up for duties. On the Duties page they can also add, move and remove their family, who are shown in teal. They can only do what the person could do themselves, so they can't use duties that are full or in the past.

Leaders can also request a group for someone in their family, with the tabs on the group request page. It counts towards that person's group requests, not the leader's. The group says that it was requested by that person, and its history says which leader did it.

Admins set this up on the Families page. Drag someone onto the empty space to start a family, drag more people into it, and drag them to Leaders or use the star to make them a leader. On a phone, use the buttons instead. A person can only be in one family. It can also be changed for one person at a time on their page in user administration.

## Previous camps on the stats page

The Stats page includes previous camps if their databases are still on the same Postgres server. List them in `.env`, separated by commas:

```
HistoryDatabases=camp_2025,camp_2026
```

Before setting up a new camp, keep the last one by copying its database, for example to `camp_2027` (stop `web1` first, as Postgres can't copy a database that is in use):

```bash
docker compose stop web1
docker compose exec postgres createdb -U <POSTGRES_USER> --maintenance-db=template1 -T <POSTGRES_DB> camp_2027
```

Add the name to `HistoryDatabases`, then run `docker compose up -d`, which restarts the app with the new setting. These databases are only ever read. Any that can't be read are left out of the page and noted in the logs.

People are matched between years by first and last name, so someone who is entered under a different name one year won't see that year. Music is matched by name too: if the same piece shows up twice under different names, add a line for it to `WORKS` in `webapp/app/musicnames.py`.

## Maintenance

- **Update the app:** `git pull && docker compose up -d --build`
- **Update security fixes for Postgres:** `docker compose pull && docker compose up -d`
- **Certificate renewal** is automatic. Check it with `sudo certbot renew --dry-run`.
- **Rotate or replace `key.json`:** overwrite the file in the repo root, then run `docker compose restart web1`. No rebuild is needed.
- **Don't run `docker compose down -v`** unless you want to delete the database.