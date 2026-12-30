# ArmSpace

A small starting point for an agent that works in your connected apps (Gmail and Google Drive by default) through Composio, built on [Deep Agents](https://github.com/langchain-ai/deepagents) (`create_deep_agent`). It plans with a todo list, keeps notes in a virtual filesystem, and hands read-heavy lookups to an `app-researcher` subagent. Before any send, share, delete, edit or upload, it stops and asks you to approve.

## Folders
```
composio-agent-template/
├── backend/     Python API and agent (server.py and the files below), requirements.txt, .env,
│                holidays/, plus the git-ignored memories/, outputs/ and data/
├── frontend/    Next.js web app (npm run dev / npm run tunnel / npm run build)
└── venv/        Python virtual environment (git-ignored; dev.mjs also finds backend/venv)
```

## Backend files (`backend/`)
| File | What it does |
|---|---|
| `composio_setup.py` | Creates the Composio client and one session per user |
| `connect.py` | Optional: connect an account from the terminal (the web app has its own sign-in) |
| `auth.py` | Web sign-in: device cookies and the confirmed connection per user |
| `db.py` | Database connection (Azure SQL, Cloudflare D1 or MySQL) and table definitions |
| `migrate_to_azure.py` | One-time copy of all MySQL or D1 data into Azure SQL Database |
| `d1.py` | Cloudflare D1 driver: runs SQL over D1's HTTPS API for SQLAlchemy |
| `migrate_to_d1.py` | One-time copy of all MySQL data into D1 |
| `summaries.py` | Daily and monthly summaries: storage, the `month-summarizer` subagent, and the nightly/month-end job |
| `company_holidays.py` | Company holidays: reading PDF/Excel/CSV lists, the `holidays/` folder, storage |
| `day_mail.py` | `read_day_emails`: reads a day's received and sent mail completely (every thread, every message, quoted and forwarded parts) and returns notes per conversation |
| `eod.py` | Sending EOD reports: recipients (reporting manager + fixed list), attachments, the `send_eod_report` tool |
| `db_tools.py` | The assistant's database tools: fetch, insert, update (scoped to the signed-in user) |
| `agent.py` | `create_deep_agent(...)` with the Composio tools, an `app-researcher` subagent and an `interrupt_on` approval gate |
| `chat.py` | Terminal chat that shows the approval prompt |
| `server.py` | Web server: JSON API for the agent, and serves the built `frontend/out` |
| `datetime_tools.py` | India-time date tools (see below) |
| `memory.py` | Long-term memory per user in `memories/<id>/AGENTS.md` (see below) |
| `workbench.py` | Workbench: the Tech & Automation team's shared board of Claude Code projects, per member (see below) |
| `dashboard.py` | The CEO's dashboard: the Tech & Automation team's projects, deliverables, EODs, leave and Claude Code activity (see below) |

## Setup
Requires Python 3.10 or newer.

```bash
python -m venv venv                     # in the project folder (next to backend/ and frontend/)
# Windows:      venv\Scripts\activate
# macOS/Linux:  source venv/bin/activate
pip install -r backend/requirements.txt
cp backend/.env.example backend/.env    # Windows: copy backend\.env.example backend\.env
```

Fill in `backend/.env`:
- `COMPOSIO_API_KEY`: from https://platform.composio.dev, under Settings -> API Keys
- `AZURE_OPENAI_*` and `OPENAI_API_VERSION`: your Azure OpenAI resource and deployment. If your endpoint ends in `/openai/v1`, the API version is ignored.
- `CLAUDE_DEPLOYMENT`: the name of a Claude deployment on the same Foundry resource. When set, every LLM call uses Claude (served at `https://<resource>.services.ai.azure.com/anthropic`). The resource name and key come from `AZURE_OPENAI_ENDPOINT` and `AZURE_OPENAI_API_KEY` unless `ANTHROPIC_FOUNDRY_BASE_URL` (or `ANTHROPIC_FOUNDRY_RESOURCE`) and `ANTHROPIC_FOUNDRY_API_KEY` are set, as they must be when Claude is on a different resource.
- `COMPOSIO_TOOLKITS`: the apps the agent may use, comma-separated (default `gmail,googledrive`)
- `COMPOSIO_RM_TOOLKITS`: extra optional apps for Relationship Managers only (default `googlecalendar`; empty turns it off)

## 1. Use the web app (easiest)
The UI is Next.js with plain JavaScript and needs Node.js 20.9 or newer. Build it once, and again after you change anything in `frontend/`:
```bash
cd frontend
npm install
npm run build      # writes a static site to frontend/out
cd ../backend
python server.py
```
Open http://127.0.0.1:8000.

**Signing in (anyone, from their own device)**
1. Enter your work email, pick your role, and answer **Do you have a reporting manager?** If yes, enter their email: they go in To on your EOD reports.
2. Click **Continue with Google**. This opens Composio's sign-in page, where you sign in with Google and allow access. It connects your Gmail for the assistant and brings you back.
3. The server asks Gmail which account just signed in. If it isn't the email you typed, sign-in is refused and that connection is removed, so nobody can get into someone else's inbox by typing their address.
   The role and manager are saved to your `users` row only after this check, so nobody can set them for someone else. People who signed up before these questions existed are asked once.
4. Connect any other apps in `COMPOSIO_TOOLKITS` (for example Google Drive) with one click each.

That browser then stays signed in for 90 days (a secure, httpOnly cookie). A new device or browser repeats step 2. **Sign out** in the left rail ends it. Signed-in devices and each person's confirmed connection are stored in MySQL (see below). The assistant only ever uses that confirmed connection.

**Letting other people use it**: run the server where their devices can reach it and tell it its address:
- Same Wi-Fi/office network: set `HOST=0.0.0.0` and `PUBLIC_URL=http://<this computer's IP>:8000` in `backend/.env`.
- Over the internet: put it behind HTTPS (a hosting provider, or a reverse proxy) and set `PUBLIC_URL=https://your-domain`. Use HTTPS for anything beyond your own network, because the sign-in cookie must not travel unencrypted.

Each person signs in with their own Google account, and their memory, chats and notes stay separate.

**Choosing a workspace**: after sign-in, a screen offers **Meetings** or **EOD**. You can switch at any time with the Meetings / EOD switch at the top of the left rail (each switch starts a new conversation).
- **Meetings** works from Granola (the `granola_mcp` toolkit in `COMPOSIO_OPTIONAL_TOOLKITS`). Connect Granola once from the welcome card or under "Connected apps". Then use the starters (today's meetings, action items this week, the latest transcript, …), click a day in the rail to summarize that day's meetings, or ask anything.
  The rail's **Upcoming meetings** (next 14 days) merges three sources and shows each meeting once with its sources: **Invite** (calendar invites in Gmail, read from the invite's calendar data: time, organizer, Meet/Zoom/Teams link, repeats and cancellations), **Email** (meetings arranged in ordinary emails without an invite, such as "let's meet Thursday at 3pm" or a Zoom/Calendly confirmation; the model reads each email once) and **Granola**. Click one for a prep brief (attendees, agenda, earlier meetings and emails, open points). The list is cached for 5 minutes; the refresh button fetches it again (`backend/upcoming.py`, `GET /api/meetings/upcoming`).
- **Google Calendar (Relationship Managers only)**: RMs see **Google Calendar** under "Connected apps" and connect it once with one click (other roles don't get it, and the server refuses to connect it for them). Once connected:
  - **Upcoming meetings** includes their calendar's events (tagged **Calendar**), merged with invites, emails and Granola, so a meeting found in several places is shown once. Events they declined, cancelled ones and working-location / out-of-office / focus-time entries are left out.
  - **Client folders** also use the last 30 days of calendar meetings with other people, matched to clients by attendee email or name.
  - **EOD**: calendar meetings with other people that have ended and that Granola didn't record are written into the EOD from the calendar entry only (purpose and who it was with, never invented discussion). Meetings Granola recorded still come from Granola's notes.
  - The assistant can answer "what's on my calendar", "when am I meeting X", "am I free Thursday afternoon". Creating, moving or deleting an event goes through the approval card like an email; reading the calendar never asks.
- **Clients (Relationship Managers only)**: the Meetings rail shows the RM's clients from the company's client master list (Excel, CSV or PDF, e.g. the investor master with Investor Name, RM Name, Email ID, AUM, First Investment Date, Mapping, FAMILY ID). There is no upload in the app: import the list in the backend every month with `python backend/clients.py import "Investor-Report.xlsx"` (and `python backend/clients.py status` shows how many clients each RM gets). Joint RM values such as "Manju - Binto" or "Ratheesh Binto" belong to the second person; Dormant, Employee, Suspense and company rows are shown to nobody. Meetings from the last 30 days (Granola) and the Upcoming list are sorted into **Existing / <client>** (on the list, matched by email or name) and **Prospects / <client>** (people you met who aren't on the list, or rows the list marks as prospects, or with no AUM and no first investment). Click a client to summarize every meeting with them, or a meeting for its summary or prep brief. The list is one company-wide master file (`backend/data/clients/master.json`), and each RM only sees the rows whose **RM Name** starts with their first name from their sign-in email (ashish@armstrong-cap.com → "Ashish Lal"; if two RMs share a first name, the user's saved name decides). It stores only name, email, family ID, branch, city, RM, AUM, first investment date and status, never PAN, mobile, date of birth or address; `backend/clients.py` is the one place to switch to a database later.
- **EOD** is the email workspace described below.
- **Summarize a day**: click a day in the left rail (the last 7 days are listed), or pick another date. Fill in "Only from" to limit it to one sender. You can also just type in the box at the bottom.
- **Write today's EOD**: the big card on the welcome screen (and the chip above the message box) asks for a detailed EOD report from today's emails and meetings. If Granola is connected, `read_day_emails` also reads the day's Granola meetings (Granola's notes and AI summary of each) and turns every work meeting into the same notes as an email conversation, so the meetings are written into the EOD in the user's usual format (for Back Office: one table row per meeting, with the meeting's own start and end times). See [EOD reports](#eod-reports) below.
- **Approvals**: before any send, share, delete, edit or upload, a "This needs your OK" block shows a preview of exactly what will happen (for an email: To, Subject and the message). Approve it, or Decline and say what should change.
- **Notes**: click **Add to notes** under any reply. The Notes panel opens on the right with the summary as editable text, a to-do checklist and a free-text box. **Save notes** writes `backend/outputs/notes-<date>-<title>.md` (notes are kept as files only, not in the database). **Share with assistant** sends your version back so it uses it from now on.

**Run it locally with one command** (live reload for the UI):
```bash
cd frontend
npm install        # first time only
npm run dev
```
Open http://localhost:3000. `npm run dev` runs `frontend/scripts/dev.mjs`, which:
- reuses the Python API if `server.py` is already running on http://127.0.0.1:8000, or otherwise starts it with the project's `venv` Python (its log shows in the same window);
- starts the Next.js dev server on port 3000, which forwards `/api` calls to the Python API (see `frontend/next.config.mjs`).

Ctrl+C stops both. `npm run dev:web` starts only the web app. Set `API_URL` to use the API on another address or port.

**Open it from other devices (Cloudflare Tunnel, free):** install `cloudflared` once (`winget install --id Cloudflare.cloudflared`), then instead of `npm run dev` run:
```bash
cd frontend
npm run tunnel
```
It starts a Cloudflare quick tunnel to the web app, starts the Python API with `PUBLIC_URL` set to the tunnel's address (so Google sign-in comes back to it), and prints a box with **Public address (share this)**. The address is random and changes every time you start it, so don't copy it into `backend/.env`. It stays up only while this window and this PC are running. Stop any other `npm run dev` / `python server.py` first.

| Frontend file | What it does |
|---|---|
| `frontend/app/layout.js` | Page shell: title, icon, fonts, global styles |
| `frontend/app/page.js` | Loads the app in the browser |
| `frontend/app/globals.css` | All styling. Colors and fonts are variables at the top. Light and dark themes |
| `frontend/components/App.jsx` | Main screen: sign-in, conversation, composer; holds the app state |
| `frontend/components/Rail.jsx` | Left rail: new conversation, last 7 days, another date, sender filter |
| `frontend/components/Messages.jsx` | Welcome screen, your messages, assistant replies, errors, the working indicator |
| `frontend/components/Confirm.jsx` | The "needs your OK" block with action previews |
| `frontend/components/NotesPanel.jsx` | Notes panel: summary, to-do checklist, save and share |
| `frontend/components/SignIn.jsx`, `Icon.jsx` | Sign-in screen and icons |
| `frontend/lib/api.js` | Calls to `server.py` |
| `frontend/lib/utils.js` | Helpers: markdown and email HTML rendering (sanitized), dates, storage |

Fonts (Newsreader and IBM Plex Sans) are bundled through npm, so the app works offline and loads nothing from a CDN.

The server only listens on your own computer (127.0.0.1) and has no login, so don't expose it to a network as-is.

## 2. Or chat in the terminal
The terminal chat skips the web sign-in, so connect the account once first:
```bash
cd backend
python connect.py <your-id> gmail googledrive
```
```bash
python chat.py <your-id>
```
Use the same id you used with `connect.py`. Example request:
`find the latest email from <sender> and save its PDF attachment to Drive`

Each session is also saved as markdown in `backend/outputs/<your-id>-<date>-<time>.md`: your message, the agent's reply and its plan for every turn. The folder is git-ignored because it can contain email and file content.

Reads run right away. Any write pauses with `Approve? [y/N]`. If you decline, you can say what to change.

## What the deep agent adds
- **Planning**: `write_todos` keeps a task list for multi-step requests. `chat.py` prints it after each reply.
- **Virtual filesystem**: `ls`, `read_file`, `write_file`, `edit_file`, `glob`, `grep` store scratch notes in the agent's state (the default `StateBackend`). Nothing touches your disk or your Drive. To use a real folder, pass `backend=FilesystemBackend(root_dir="./workspace")` in `build_agent`.
- **Subagents**: the `task` tool starts `app-researcher` (defined in `agent.py`) or the built-in `general-purpose` subagent in a fresh context, so long email or file listings don't fill the main conversation. Subagents inherit the approval gate.

## Database (Azure SQL Database, Cloudflare D1 for testing, or MySQL)
### Azure SQL Database
The same tables, in SQL Server on Azure, reached with `pyodbc` and Microsoft's **ODBC Driver 18 for SQL Server** (Windows: [download](https://learn.microsoft.com/sql/connect/odbc/download-odbc-driver-for-sql-server); Azure App Service for Linux already has it). Text columns are `NVARCHAR` so any language is stored correctly.

1. Azure portal -> **SQL databases -> Create**. Create a new logical server (e.g. `armspace-sql`) with **SQL authentication** (or Microsoft Entra), and a database (e.g. `armspace`). *General Purpose, Serverless* is the cheapest to start; it pauses when idle and takes up to a minute to wake.
2. Server -> **Networking**: add a firewall rule for your computer's IP. When the app runs on Azure (App Service), tick **Allow Azure services and resources to access this server**, or use a private endpoint.
3. In `backend/.env`:
   ```
   DB_BACKEND=azuresql
   AZURE_SQL_SERVER=armspace-sql.database.windows.net
   AZURE_SQL_DATABASE=armspace
   AZURE_SQL_AUTH=sql
   AZURE_SQL_USER=...
   AZURE_SQL_PASSWORD=...
   ```
   On Azure you can drop the password: give the App Service a managed identity, run `CREATE USER [<app-name>] FROM EXTERNAL PROVIDER; ALTER ROLE db_datareader ADD MEMBER [<app-name>]; ALTER ROLE db_datawriter ADD MEMBER [<app-name>]; ALTER ROLE db_ddladmin ADD MEMBER [<app-name>];` in the database, and set `AZURE_SQL_AUTH=ActiveDirectoryMsi`.
4. `pip install -r backend/requirements.txt`, then copy your existing data (safe to run again, nothing is duplicated):
   ```bash
   cd backend
   python migrate_to_azure.py              # from MySQL (MYSQL_* settings)
   python migrate_to_azure.py --from d1    # or from Cloudflare D1 (CLOUDFLARE_* settings)
   python migrate_to_azure.py --check      # only compare row counts
   ```
5. `python server.py` prints `Database: Azure SQL (...), database [armspace]`. Tables are created automatically.

Differences from MySQL worth knowing: string comparisons are case-insensitive (the default collation). In the portal's **Query editor**, use T-SQL: `SELECT id, role, manager_email FROM users;`, `FORMAT(summary_date, 'dd-MM-yyyy')` instead of `DATE_FORMAT`, and `SELECT TOP 10 ...` instead of `LIMIT 10`.

### Cloudflare D1 (current, for testing)
D1 is Cloudflare's SQL database (SQLite underneath). The app reaches it over Cloudflare's HTTPS API through `d1.py`, a small driver that lets SQLAlchemy's SQLite dialect run every existing query unchanged.

1. Cloudflare dashboard -> **Storage & Databases -> D1** -> **Create database** (e.g. `eod-automation`). Copy its **Database ID**.
2. Your **Account ID** is on the right side of the dashboard's Overview page (or in the URL).
3. **My Profile -> API Tokens -> Create Token -> Custom token**, permission **Account · D1 · Edit**, limited to your account.
4. In `backend/.env`:
   ```
   DB_BACKEND=d1
   CLOUDFLARE_ACCOUNT_ID=...
   CLOUDFLARE_D1_DATABASE_ID=...
   CLOUDFLARE_API_TOKEN=...
   ```
5. Copy your existing MySQL data across (keeps the `MYSQL_*` settings as the source; safe to run again, nothing is duplicated):
   ```bash
   cd backend
   python migrate_to_d1.py          # copies every table, then compares row counts
   python migrate_to_d1.py --check  # only compare
   ```
6. `python server.py` prints `Database: Cloudflare D1 (SQLite 3.x), database ...`. Tables are created automatically.

Good to know for testing: D1 over HTTP has no transactions (each statement is saved on its own), and every query is a network round trip, so pages that read a lot are a little slower than with local MySQL. Set `DB_BACKEND=mysql` to switch back; nothing else changes.

You can look at the data in the dashboard (D1 -> your database -> **Console**), with the same queries as below minus the `` `eod-automation`. `` prefix, e.g. `SELECT id, role, manager_email FROM users;`. SQLite stores dates as text (`2026-11-24`), so use `strftime('%d-%m-%Y', summary_date)` instead of `DATE_FORMAT`.

### MySQL
Set `DB_BACKEND=mysql` (or leave it out) and the app stores its data in MySQL. Set these in `backend/.env` (the schema must already exist; tables are created automatically on first start and never dropped):
```
MYSQL_HOST=127.0.0.1
MYSQL_PORT=3306
MYSQL_USER=root
MYSQL_PASSWORD=...
MYSQL_DATABASE=eod-automation
```
`python server.py` prints `Database: MySQL 8.x, schema ...` when it connects, or a plain explanation if it can't (wrong password, unknown schema, service not running).

| Table | What's in it |
|---|---|
| `users` | One row per person (their verified email), their `role`, `has_manager` and `manager_email` (Cc on EOD reports), `display_name` (the sign-off on emails and EODs, read from their sent mail), first seen and last sign-in |
| `devices` | Signed-in browsers. Only a SHA-256 hash of the cookie is stored, so the table can't be used to log in |
| `connected_accounts` | The Composio connection each person confirmed per app; the assistant only uses these |
| `conversations`, `messages` | Every chat and both sides of each turn |
| `memories` | Each person's long-term memory (the AGENTS.md document) |
| `daily_summaries` | One summary of each person's email per day. Key: (email, date) |
| `monthly_summaries` | One consolidated summary per person per month, built from that month's daily rows. Key: (email, month) |
| `leave_days` | Days a person marked as leave. Key: (email, date) |
| `holidays` | Company holidays, the same for everyone: date, name, source file, who uploaded it. Key: date |

Deleting a row in `users` removes everything of theirs. The markdown copies in `outputs/` are still written for convenience. Older `data/*.json` sign-in files are imported once and renamed to `*.json.imported`.

## EOD reports
Click **Write today's EOD**. The assistant calls `read_day_emails` (in `day_mail.py`), which does the reading in code so nothing can be skipped:
1. Searches the day's **received** and **sent** mail, every page.
2. Opens every conversation from both, and every message in it, with its full text. HTML-only messages are converted to text. Quoted replies and forwarded chains inside a message are part of its body, so they are read line by line too.
3. Gives each whole conversation to the model separately (6 at a time) to pull out every work detail: what was asked, what you did or replied, figures, decisions, approvals, problems, deadlines, next steps. Newsletters and notifications are marked "not work".
4. Returns those notes plus a coverage line, e.g. "Read 22 of 22 conversations in full (25 messages)". If any conversation couldn't be read, the assistant retries once, then tells you instead of sending a report with gaps.

Then it writes the report in the usual shape (numbered topic sections with 3-4 lines each, Next Plan of Action, Regards) and hands it to `send_eod_report`. Nothing is sent yet: a "This needs your OK" card shows the exact email with To, Cc and Subject.
- **Approve & send** sends it from your Gmail.
- **Add points** opens one or more boxes (+ adds another). Write freely: a few words, or a whole paragraph describing several tasks. The assistant splits each paragraph into its tasks, puts each into the section it belongs to (or a new numbered section), writes it out in full, and shows the new version for approval again. Repeat as often as you like.
- **Attach files** adds attachments to the EOD email (up to 10 files, 20 MB in total; Gmail-blocked types like .exe are refused). They are kept in `backend/uploads/` until the email is sent, so they stay attached when you add points, and are deleted after sending. Only these files are uploaded: Composio's automatic file upload stays off, so the assistant can't attach other files from the computer.
- **Decline** stops, optionally with what to change.

Recipients are set by the server, never by the model:
- **To**: your reporting manager (if you have one) and `manju@armstrong-cap.com` (change the fixed part with `EOD_TO` in `backend/.env`).
- **Cc**: `ranjitha@armstrong-cap.com` (change with `EOD_CC` in `backend/.env`).
- Change or remove your reporting manager any time under **Your EOD goes to** in the left rail (`POST /api/manager`).

The assistant can only add someone else in Cc if you ask it to, and they show on the card before anything is sent. Leave days and holidays are skipped as usual.

Check who gets each person's EOD:
```sql
SELECT id, role, has_manager, manager_email FROM `eod-automation`.users;
```

## Tech & Automation: Claude Code work and the Daily Work Report
For the **Tech & Automation** role, the EOD rail has two extra cards.

**Claude Code** puts the day's coding sessions into the EOD (`backend/claude_code.py`). Claude Code keeps its history on each person's own computer, so it is uploaded from there:
1. Click **Connect Claude Code**. The card shows **Connected** only after the command below has reached the server from your computer; until then it says so and offers a new command. The server makes a personal upload key (only its SHA-256 is stored, in `claude_tokens`) and shows a one-line command for Windows or macOS/Linux. It is shown once.
2. Run it in a terminal on the computer you use Claude Code on (needs Python 3.8+). It downloads `backend/armspace_claude_sync.py` (served at `/api/claude-code/uploader.py`), saves the server address and key to `~/.armspace/credentials.json` (readable only by you; Claude's own `~/.claude/.credentials.json` is never read), adds a hook to `~/.claude/settings.json` (backup in `settings.json.armspace-backup`) and uploads today's and yesterday's sessions.
3. From then on Claude Code syncs by itself when a session ends, and at most every 10 minutes while working.

Uploaded per session (`claude_sessions`): prompts, Claude's replies and one line per action ("Edit backend/eod.py", "Bash: Run the tests"), with project folder, branch and times. Never uploaded: tool output, file contents, thinking, subagent transcripts. Anything that looks like a key, token, password or credential is replaced with `[removed]` on the computer, and again on the server. A key can only upload; it can't read anything, and it stops working on **Disconnect** or if the role changes. `python armspace_claude_sync.py status | sync | disconnect` on the computer; `python backend/claude_code.py status|show <email> [YYYY-MM-DD]` on the server.

`read_day_emails` then also reads that day's sessions and turns each one into EOD notes, like Granola meetings, and the EOD describes it as the person's own work, never mentioning Claude.

**Daily work report** (`backend/work_report.py`): one fixed company template for everyone, `WORK_REPORT_TEMPLATE` in `backend/.env` (default `E:/MyDownloads/Daily_Work_Report_24_26_Nov_2026_Updated.xlsx` on the server computer); the template file is never changed. Each person has their own running copy (table `work_reports`), started from the template on their first EOD, or from **their own Excel**: the card's **Upload your Excel** (any .xlsx with a header row containing Date, Activity and Description; columns are found by their header text) makes that file their workbook, and every EOD from then on adds its rows under the last filled row of it and attaches it. **Upload a different Excel** replaces it (after asking, when it already has rows), **Download** gets the current file, **Use company template** goes back to the template (`POST /api/work-report/upload`, `DELETE /api/work-report`): the person named in its Emp Name keeps the rows already in it, anyone else starts with an empty table under their own name. Tech & Automation EODs have 2-3 lines under each numbered heading, and each heading becomes a row: Date, Activity List, Brief Description, Execution Time Taken (the working day of 8:30, `WORKING_MINUTES=510`, split between the day's tasks by the weight the assistant gives each one, rounded to 5 minutes and always adding up to exactly 8:30; equal shares if it gave none), Activity Status (from the sheet's own dropdown) and Next plan of action. The approval card shows the rows; when the EOD is sent the file is attached as `Daily_Work_Report_<DD_Mon_YYYY>.xlsx` and saved as that person's copy for the next day (sending the same day again replaces that day's rows; a declined draft changes nothing). **Download** in the rail gets the latest copy; `python backend/work_report.py import|status|export <email> ...` manages a copy from the backend. **Interns** get the same card and attachment with their own company sheet, `backend/templates/Intern_EOD_Report.xlsx` (EOD Report: Sr., Date, Client Name, RM Who Assigned the Task, Activity Type, Task / Activity, Brief Description, Start Time, End Time, Time Taken, Status, Next Plan; override with `INTERN_WORK_REPORT_TEMPLATE`), or their own uploaded Excel in that format: each EOD heading becomes a row with the client, who assigned it and the activity type (from the sheet's Lists dropdowns), and Start / End times laid out across the sheet's Working Hours by each task's weight (or the times the intern gave); the sheet's Time Taken formula and row numbers stay as they are.

## Workbench (Tech & Automation team)
A shared project board for the Tech & Automation team, next to Meetings and EOD (home screen and rail switch). **Team**: everyone with the Tech & Automation role, plus the emails in `WORKBENCH_TEAM` (`backend/.env`, comma separated) for people with another role (e.g. `divyanshu@armstrong-cap.com`, who is a Relationship Manager). Each member connects their own Claude Code once (Workbench rail → Claude Code → Connect, and run the command shown), and their work shows up on the board after each Claude Code session.

**Projects come from GitHub** (`backend/github_repos.py`): every non-archived repo of `GITHUB_OWNER` (default `Tech-Armstrong`) is a project, refreshed every 10 minutes. Public repos are listed without a token; set `GITHUB_TOKEN` for private ones. Claude Code work in a local folder counts towards the repo it belongs to (the folder's git remote, else the same name); a local folder with no repo is not shown, though its sessions still go into the EOD. Projects added by hand in the Workbench stay. If GitHub has never answered since the server started, the board falls back to the projects people worked on in Claude Code. `python backend/github_repos.py` prints what would be listed.

- **Project filter and team** (above both views): show all projects or pick some (with search); the team strip shows who has Claude Code connected (green dot). At the bottom of the filter, **Add project** adds one by hand (name, description, start date), e.g. before anyone has opened it in Claude Code; if someone later works on a folder with the same name, it becomes that project. The bin next to each project deletes it, after asking: one added by hand is removed with its agendas and deliverables; one from Claude Code is hidden, and comes back if someone works on it in Claude Code again.
- **Map**: every project as a node (oldest start date at the top) with its status, **start date**, who worked on it, tasks done and anything overdue. Click a project: it opens in place to show its **description** (click it to edit; the start date can be changed there too), and the team members branch out of it. Click its **name** to rename it (hover shows the pencil, and the folder names behind it). Renaming to the name of another project asks *Same project? Merge them into one*: merging puts both projects' tasks and deliverables together, and both folders count from then on.
- **Each person sees their own progress**: when a team member signs in with their own account, the Workbench, its map and Sprints show only their own work: the deliverables credited to them, plus GitHub work that has no name yet so they can claim theirs, and only themselves on each project. The team login (techops) sees the whole team, and the CEO dashboard still shows everyone.
- **A person on a project**: click a member to open their page for that project. Their card holds the project's **Deliverables**: ONE list for the whole team (the same on every member's page; anyone can add, edit or tick one), point by point, numbered in priority order (drag the grip, or focus an item and press Alt+↑/↓, to reorder; tick when delivered). When adding one, pick **In progress** or **Overdue** to say where it goes; each deliverable's stage can be changed later from the menu on its row (*Not started*, *In progress*, *Overdue*). Below the card are two read-only nodes, **In progress** and **Overdue**, listing the deliverables marked that way (plus any older to-do tasks: open ones in progress, those past their due date overdue). Every deliverable can have a due date (click the date to change it), double-click to edit, × to remove. *Switch to* jumps to a teammate on the same project; the back arrow, the breadcrumb or Esc goes back. A ticked deliverable shows **Completed by <name> · <date>** (whoever ticked it; unticking clears it); in the per-person counts, Sprints and the CEO dashboard a ticked deliverable counts for who ticked it and an open one for who it is for. GitHub commits tick them as well; a deliverable from a commit has a **Who did this?** menu (the team, or Other) to say who made it (see **GitHub commits update deliverables** above).
- **Sprints**: a week at a time (Monday to Sunday; arrows for earlier weeks), everyone's deliverables in four columns: *Planned* (added that week, or due then and not started), *In progress*, *Overdue* and *Delivered* (ticked that week). The server keeps each deliverable's history (the day it was added and each change of stage), so past weeks show how things stood then. Click a card to open that person on the map. Project status is changed in the project details card on the map.

**GitHub commits update deliverables** (`backend/github_sync.py`). Every push to a repo with the webhook (see `GITHUB_WEBHOOK_SECRET` in `backend/.env.example`) is matched to its Workbench project: the project whose local folder is that repo (each Claude Code uploader reads its folders' GitHub remote from `.git/config`, so `historical-sif` on someone's computer is the repo `sif-parser`), else the same name, else `GITHUB_REPO_PROJECTS`. A repo with no project yet becomes one (In progress) with its first push, unless a project for it was deleted in the Workbench. Everyone commits as the team login (techops) from their own computer, so no personal name or email is on GitHub and ArmSpace doesn't guess who made a commit: what a commit ticks or adds has no name until someone picks it. The Workbench lists that work under **Who did this?** at the top (each with its project and commit link), and every deliverable from a commit has the same menu on its row: pick a team member or **Other**. A team member can name work that has no name yet or is already theirs; the team login can change any of them. Clones of the same repo in differently named folders (e.g. `ArmSpace` and `ArmSpace-main`) count as one project, the one the repo's commits go to, even if one folder was merged into another project by hand before. A repo without the webhook (GitHub user accounts have no account-wide webhook, so each repo needs its own) is caught up from GitHub's API: the live server checks every 30 minutes (only repos pushed since the last check; `GITHUB_POLL=on/off` overrides, local servers don't check by default so two servers never add the same commit), and **Sync GitHub** at the top of the Workbench does it at once for the last 7 days (also `python backend/github_sync.py sync`). To get every repo's pushes within seconds instead, `python backend/github_hooks.py` adds the webhook to every team repo that lacks it (shows what it would do; `--apply` makes the changes; needs a `GITHUB_TOKEN` that may manage webhooks and the same `GITHUB_WEBHOOK_SECRET` as the live server). The AI then compares the new commits with the project's open deliverables. A deliverable a commit finishes is ticked, and one it only works on is marked *In progress*. A commit that matches none is added as a new deliverable, already ticked. Each deliverable links to its commits. Every commit is handled once; merge commits are skipped. `python backend/github_sync.py recent` lists the last commits and what happened to each (for example "no Workbench project for the repo").

The same project on different computers is matched by its folder name, ignoring case, spaces and punctuation (`historical-mf`, `historical_mf` and `Historical MF` are one project). When two people's folders are named differently (e.g. `HistMF`), rename one to the other's name and merge: the old name is kept as another name of the project (`merged_into` in `workbench_projects`), so later syncs from that folder land in the merged project, and a renamed project also picks up folders with its new name. Start date = the earliest first activity of anyone on the team, unless set by hand; status = *In progress* if anyone worked on it in the last 14 days, else *On hold*, until someone sets it. Status, start date and description are shared by the whole team, and each member's tasks and deliverables (in priority order) are kept per project (table `workbench_projects`); each member's project list from their uploader is in `claude_projects` (names, dates, session counts and the first paragraph of the project's README, or the description in package.json / pyproject.toml; nothing from inside the sessions). The uploader (`armspace_claude_sync.py` version 3) sends the full project list and updates itself from then on; anyone who connected with version 1 should run the connect command once more. API: `GET /api/workbench`, `POST /api/workbench/projects` (add), `DELETE /api/workbench/projects/{name}`, `PATCH /api/workbench/projects/{name}` (`{status?, start_date?, name?, merge?, description?}`; a name taken by another project needs `merge: true`, or `{member, agenda?, deliverables?}` for one person's lists). Backend: `python backend/workbench.py team|show`.

### Shared Tech & Automation login
The Tech & Automation team signs in through one shared login, listed in `TECH_SHARED_LOGINS` (`backend/.env`, comma separated, e.g. `techops@armstrong-cap.com`). On the sign-in screen, typing that address asks only for **your name** (no role or manager question: the role is Tech & Automation and there is no reporting manager).

The name decides whose account opens:
- Team members with an address of their own are listed in `TECH_TEAM_EMAILS` (e.g. `aishwarya.conveyingconcepts@gmail.com,divyanshu@armstrong-cap.com`). Their name opens that account; it is matched against the account's display name, or the email's first part if there is none. They can also type their own address instead of the shared login, and Google sign-in accepts either mailbox.
- Anyone else gets an account at a plus address made from their name, e.g. `techops+rahul@armstrong-cap.com`. Case, spaces and punctuation are ignored. They sign in to Google with the shared mailbox.

The same name typed differently opens the same account: “aishwarya”, “Aishwarya Singh” and a small typo all match. Two people with the same first name stay apart when their surnames differ.

The rail (EOD and Workbench) lists everyone on the login under **Profiles on techops**. Plus-address profiles have a bin to delete one made by mistake, together with its EODs, chats, Claude Code work and Work Report. Team members' own accounts can't be deleted there. The endpoints are `GET /api/profiles` and `DELETE /api/profiles/{email}`; you can't delete the profile you're signed in with.

To bring one account's data into another, run `python backend/accounts.py move <old email> <new email>`. It is a dry run; add `--apply` to do it, and add `--create` if the new account has never signed in. Chats, EODs, memories, leave, Work Report, Claude Code (the uploader keeps working, no reconnect) and Workbench lists move. Where both accounts have the same day, the newer one wins. The old account is deleted.

EODs, the Daily Work Report, Claude Code uploads (connect Claude Code once per person) and Workbench lists are kept per person, and EODs are signed with the person's name.

## The dashboard and moving between sections

After sign-in, ArmSpace opens on the **dashboard** (`frontend/components/Home.jsx`): a greeting with one line on what needs you today (leave requests to approve, who's out, your next leave), a tile for every section the person has (Meetings, EOD, Client Tracker for RMs, Workbench for the Tech & Automation team, Crew) with its status and quick actions ("Write today's EOD" opens EOD and starts the report), and a **Today** column: requests waiting, who's out, your leave balance, the next holiday and quick actions. Clicking your name (top right) opens your details in Crew.

Inside any section the sidebar starts with **Dashboard** (back to the dashboard; each section keeps its conversation) and a row of section icons to jump straight to another one. The name at the bottom of the sidebar opens **My details** in Crew.

## Crew (people: details, leave, approvals)

Crew (`backend/crew.py`, `frontend/components/Crew.jsx`, `CrewPeople.jsx`) is the people section, for everyone:

- **My details**: personal, contact, emergency contact, education (highest qualification, degree, college, year of passing, grade, certifications), insurance (provider, policy number, sum insured, valid till, nominee), bank and ID (PAN, Aadhaar and account number shown masked, with Show). Only the person and HR see them; HR keeps the job fields (employee ID, designation, department, date of joining, location, employment type). Your full name here becomes the name on your EODs.
- **Leave**: leave balances for the leave year, reminders (requests waiting for you, details still missing), and a small month calendar of company holidays with the month's holidays listed. Apply (type, dates, full day or first / second half, reason). The working days are counted as you pick (weekly offs and company holidays don't count, and are listed), and a request over the balance can't be sent. Every request goes to **HR, the person's reporting manager and the CEO** together. Any one of them can approve or decline; the first decision counts, and the person and the other approvers get a pop-up saying who decided. Pending requests and approved leave that hasn't started can be cancelled.
- **Directory**: everyone's name, role, designation, department, email and manager, and who is on leave today.
- **Approvals** (HR, reporting managers and the CEO, via the Crew button on the CEO dashboard): requests waiting, with an optional note, approve or decline; the team's balances; recent decisions.
- **Admin** (Human Resources only): everyone's details and per-person leave quotas, all leave requests (approve, decline, cancel approved leave), the **leave policy** (leave types with days a year, blank = no limit, and whether half days are allowed; weekly offs; the month the leave year starts; defaults Casual 12, Sick 6, Earned 15, Religious 3, Saturday and Sunday off, January to December), the holiday list upload, and a leave report (CSV).

Approved leave marks those working days as leave days, so summaries and EODs skip them exactly as leave marked in chat. Balances count only requests made in Crew.

**Pop-ups at sign-in** (`CrewNotices.jsx`, `GET /api/crew/notices`): when someone opens ArmSpace, a friendly card tells a manager who in their team has applied for leave and who is on leave today or in the next 3 days ("Priya Shah is on leave today, back on Wed 30 Dec."), tells approvers about requests waiting for them, and tells the person when their own request was approved or declined. Each note shows once on that device.

**In chat**: "apply leave tomorrow, fever", "how many leave days do I have?", "who's out this week?" use the assistant's `request_leave` (the user confirms the request in a card before it is sent), `leave_balance` and `who_is_out_of_office`.

Tables: `crew_profiles` (one JSON document per person), `leave_requests`, `crew_settings`. API: `/api/crew/me`, `/summary`, `/notices`, `/me/profile`, `/leave` (apply, `/count`, `/{id}/cancel`, `/{id}/decide`), `/team`, `/calendar`, `/directory`, and for HR `/admin/people`, `/admin/requests`, `/settings`, `/admin/report.csv`.

## CEO dashboard
The CEO's address is listed in `CEO_EMAILS` (`backend/.env`, comma separated, e.g. `manju@armstrong-cap.com`). Typing it on the sign-in screen asks nothing else: no role, no reporting manager. After Google sign-in (the same identity check as everyone else) the account gets the role *CEO*, which can't be picked by anyone else, and opens straight on a read-only dashboard of the Tech & Automation team instead of the workspaces:
- **The week** (Monday to Sunday; arrows for earlier weeks): projects in progress, and the deliverables in progress, overdue and delivered that week, read from each deliverable's history (the same as the Workbench's Sprints view), with who and which project.
- **Projects**: status, start date, people, deliverables delivered and anything overdue; click one for its description and each person's deliverables in priority order with their stage.
- **Team**: per person, leave this week, Claude Code sessions this week (or "not connected"), projects, in progress and overdue counts, and their EODs from the last two weeks beside it (arrows step back through them; "Read in full").

The page reads like a report rather than a board: the week's four figures, then the deliverables as one table grouped Overdue, In progress, Delivered (overdue first), the projects as a table that opens per row, and one row per person.

Only deliverables count in these numbers (not older to-do tasks), so the week, the projects and the people agree. API: `GET /api/dashboard` (CEO only; anyone else gets 403).

**Preview for the team:** with `DASHBOARD_PREVIEW=1` in `backend/.env`, Tech & Automation members see *Preview the CEO dashboard* under the Home cards. It opens the same page with the same data, greeted as the CEO, with *Back to ArmSpace* in place of Sign out; their own role doesn't change. Remove the setting (and restart the backend) to turn it off.

## EOD skills per role
A role's EOD can be a skill file, `backend/skills/eod/<role>/SKILL.md` (for example `relationship-manager`), plain text anyone can edit. `## Writing the report` is what the assistant follows when it writes that role's EOD (which sources go in, which only when relevant, the shape); `## Reading each email and meeting` is used when each email thread and meeting is turned into notes. The file is read on every EOD, so an edit applies to the next one without a restart. Roles without a skill file use the formats in `backend/role_formats.py`. Every role has one (Relationship Manager, Back Office, Intern, Tech & Automation, Human Resources, Research & Analytics, Sales, Accounts), each saying which of that role's mail is work, what stays out and the report's shape; `ROLE_FORMATS` is empty and only a role added without a file falls back to the general shape. For example, Back Office counts a request from backoffice@armstrong-cap.com as the user's completed task when they acknowledged it in a reply (someone else's acknowledgement means it isn't theirs); Intern leaves out information-only mail ("please go through it") and notices of later events.

**Doubtful mail: the user decides.** When reading a conversation or meeting, the model can answer *UNSURE* (e.g. the user was only in Cc and a colleague replied, or it may be information only) instead of guessing; such items come back in `work_threads` / `meetings` with an `unsure` reason. Before sending the EOD, the assistant asks one short numbered question in the chat ("1. Mail about … – you were only in Cc"), the user replies ("1 yes, 2 no", "all", "none"), and the report is written with what they kept. Each role's skill (`backend/skills/eod/<role>/SKILL.md`, "When you're not sure") lists what counts as doubtful for that role. Clear non-work (promotions, alerts, personal mail) is never asked about.

**Events announced earlier.** Every EOD also searches the three weeks before each day for mail that names that day's date ("24th December", "24/12/2026"...) and asks the model whether it announces a work event on that day (a training, session or meeting). Those come back as `day_events` and go into that day's report as attended, with their times; the notice itself is left out of the day it arrived.

**Client Tracker in the RM's EOD.** Besides conversations logged, meetings and reminders done, references and reviews, every save of the tracker is compared with the one before (`tracker.changes`), and the RM's own changes are kept in `tracker_events`: prospects added or onboarded, AUM or SIP changes, stage or priority changes, meetings scheduled, moved or cancelled, follow-ups set or moved. Changes made by the Google Calendar sync, timestamp-only saves and bulk restores (more than 50 changes at once) are left out. The EOD reads the day's changes with the rest; the RM skill says which always go in, which only when they are business, and which go to Next Plan of Action.

**Daily Work Report for RMs.** Each Relationship Manager uploads their own running Daily Work Report from the rail (columns Date, Activity List, Client Name, Brief Description of Activity, Execution Time Taken, Activity Status, Next plan of action details), and every EOD adds the day's rows below the ones already in it. Until they upload, they start from an empty copy of that sheet (`backend/templates/RM_EOD_Report.xlsx`, or `RM_WORK_REPORT_TEMPLATE`). The AI writes each row in the sheet's short style ("SIP start", "Review"), one per numbered heading of the email. In the approval card they can change only each row's Start and End time (even though the sheet has no such columns); the Execution Time written to the sheet follows from them, and status and next plan come from the report (the server ignores other edits from an RM).

**EOD sheet for Back Office.** Back Office keep one running EOD sheet in the team's format (sheet `EOD`: Date | Activity | RM | Client Name | Brief Description of Activity | Status), with a date-only row for each day and that day's tasks under it. The EOD email carries the same table (Activity, RM, Client Name, a 1-2 line Brief Description, Status Completed / WIP, per `backend/skills/eod/back-office/SKILL.md`), and when it is sent each table row is written under a new row with the day's date, styled like the sheet's last day: Activity and RM in the spelling the sheet already uses, dates as text if the sheet's are, the green / yellow Completed and WIP colours on Status. Sending the same day again replaces that day's block. The repo keeps only a blank copy (`backend/templates/Back_Office_EOD_Report.xlsx`, or `BACK_OFFICE_WORK_REPORT_TEMPLATE`); the Back Office person uploads their real sheet from the rail (EOD → Daily work report → Upload your Excel), so its client data never enters the repo.

**Daily Work Report for Research & Analytics.** Their sheet is Date | Activity List | Brief Description of Activity | Activity Status, with the date only on each day's first task (the day's other tasks have none). The EOD email has 1-2 lines under each numbered heading (`backend/skills/eod/research-analytics/SKILL.md`); each heading becomes one row in the sheet's short style: Activity in the words the sheet already uses ("Research", "Market Development Updates", "Portfolio Review"), a one-line Description of about 6-12 words, and Status from the sheet's dropdown. Sending the same day again replaces that day's rows. The repo keeps only a blank copy (`backend/templates/Research_Analytics_EOD_Report.xlsx`, or `RESEARCH_WORK_REPORT_TEMPLATE`); a person's real sheet is uploaded from the rail or loaded with `python backend/work_report.py import <email> <file>`, so its client data never enters the repo.

## Client Tracker
For **Relationship Managers only**, a third workspace (after Meetings and EOD) is the Client Tracker from the standalone `Client-Tracker` project: follow-ups, quarterly reviews, reminders, meetings and references per client. The page is `frontend/public/tracker/index.html` (the standalone page with its runtime changed to save to the server; the dashboard code is unchanged) and opens inside ArmSpace, following its light/dark choice.

Each user's tracker is one JSON document in the `tracker_data` table (`backend/tracker.py`), read with `GET /api/tracker` and saved with `PUT /api/tracker` after every change. Users only ever reach their own tracker, and other roles don't see the workspace at all (the API refuses them too). A save from an outdated copy (another tab or device saved first) is refused and the page reloads the newer data. To bring in an existing export: **Restore backup** in the tracker's toolbar (with `tracker-data.json`), or from the backend:
```bash
python backend/tracker.py import ashish@armstrong-cap.com "D:/Projects/Client-Tracker/data/tracker-data.json"
python backend/tracker.py status ashish@armstrong-cap.com
```

## RM meeting analysis (backend only)
For Relationship Managers, every past Granola meeting with a client or prospect is analysed into the machine-readable schema in `backend/schemas/wealth_meeting_v2.json` (topics, funds, client behaviour, advisor behaviour, conversation dynamics, coaching signals, outcome, flags). `backend/meeting_metadata.py` reads the **full transcript** (every page, with timestamps), has the model fill the schema using the schema's own `llm_instruction`, then checks the answer against the schema: unknown enum values become null, numbers/booleans/dates are coerced, missing fields are added and extra ones dropped; the backend sets `meeting_id`, `llm_model_used` and `processed_at`. Internal meetings (only colleagues) are recorded as skipped. Client matching is the same as the client folders.

The result goes to the `meeting_metadata` table only. It is **never shown to advisors**: there is no API endpoint or screen for it, and the assistant's database tools can't reach the table. It runs by itself every 30 minutes (meetings of the last 3 days that started at least 45 minutes ago, each analysed once), or by hand:
```bash
python backend/meeting_metadata.py run                                   # every RM with Granola
python backend/meeting_metadata.py run --user ashish@armstrong-cap.com --days 7 [--redo]
python backend/meeting_metadata.py list [--user ...]                     # titles and status, no content
python backend/meeting_metadata.py show <meeting_id>                     # one stored JSON
```
Granola labels speakers by audio source ("Microphone" = the advisor's device, "System audio" = the call), not by person, so talk ratios are estimates and `speaker_diarization_available` is false. To change the schema, edit or add a file in `backend/schemas/` and point `SCHEMA_PATH` at it; the checker follows whatever the schema says.

## Meeting history graph (Neo4j, Relationship Managers)
Every Relationship Manager's Granola meetings with a client or prospect are summarized once and kept in a Neo4j graph, so each client's history keeps growing (`backend/meeting_graph.py`):

```
(:User {id})-[:HAS_MEETING]->(:Meeting {id, title, start, end, summary, overview, key_points, products_discussed,
                                        client_concerns, decisions, action_items, follow_up, ...})
(:Meeting)-[:WITH_CLIENT]->(:Client {key, name, status, family_id})
(:Person {key, email, name})-[:ATTENDED]->(:Meeting)
```
- **User** is the RM (sign-in email). **Meeting** is one Granola meeting (its note id). **Client** is the investor or prospect, keyed by the master list's FAMILY ID or else the normalized name, so every meeting with them hangs off one node even when they were only named in the title. **Person** is each attendee (email, or name when there's no email); the RM is the User node.
- Which meetings count and who the client is come from the same matching as the client folders (`meeting_metadata.client_meetings`). Internal meetings and meetings without a transcript are left out. The model writes the summary from the **full transcript**: overview, key points, products discussed, client concerns, decisions, action items (owner, due) and follow-up.
- It runs by itself every 30 minutes for the last 3 days (a meeting is picked up 45 minutes after it starts). Stored meetings aren't summarized again; failed ones are retried.
- The assistant gets a read-only `meeting_history` tool (RMs only) and uses it first for questions about past client meetings and for the client folders. It only ever reads the signed-in RM's own meetings; the generic database tools can't reach Neo4j.

**Setup**
1. Create an instance at https://console.neo4j.io (AuraDB; Free for testing, Professional for production) and save its credentials.
2. In `backend/.env` (and in App Service -> Environment variables for the live app): `NEO4J_URI=neo4j+s://<id>.databases.neo4j.io`, `NEO4J_USERNAME`, `NEO4J_PASSWORD`. Without them the feature is off.
3. Create the constraints, then backfill:
   ```bash
   python backend/meeting_graph.py schema                     # constraints + index, and node/relationship counts
   python backend/meeting_graph.py backfill --days 90         # every RM with Granola (or --user <email>, --redo)
   python backend/meeting_graph.py list --user <rm email>     # what's stored
   ```
In Neo4j Browser, `CALL db.schema.visualization()` shows the model, and e.g. `MATCH (u:User {id: $rm})-[:HAS_MEETING]->(m)-[:WITH_CLIENT]->(c:Client) WHERE c.name CONTAINS 'Mehta' RETURN m ORDER BY m.start DESC` one client's history.

## Daily and monthly summaries
Each person's email is summarized per day and consolidated per month, in MySQL:

- **`daily_summaries`**: one row per person per day: `user_id` (their email), `summary_date`, `summary`, and `source` (`chat` if they asked for it, `auto` if the nightly job made it). Asking again for the same day replaces that day's row.
- **`monthly_summaries`**: one row per person per month: `user_id`, `month` (stored as the 1st, e.g. `2026-11-01` for November 2026), the consolidated `summary` and `days_included`.

The email is the primary key of `users`. The two summary tables key on (email, date) and (email, month), because each person has many days and months. Dates are stored as MySQL `DATE` values and shown as `DD-MM-YYYY` (for example `16-11-2026`).

How rows get filled:
1. **When someone summarizes a day**, from the day rail or by asking ("summarize 16 nov"), the assistant saves that summary for that date.
2. **Every night after 23:00 India time**, the server summarizes the day for everyone who signed in with Google and has no row yet, and catches up yesterday if the server was off. This reads mail and costs model calls per person per day. Turn it off with `AUTO_DAILY_SUMMARIES=false`.
3. **When a month ends**, the `month-summarizer` subagent consolidates its daily rows into `monthly_summaries`: an overview, the main topics, key dates and anything still open. It reads only the saved daily summaries, not the mailbox. If more days are saved later, the month is rebuilt. The same subagent handles "summarize November" or "consolidate this month" in chat.

In chat people can also ask "how was November?" (answered from saved summaries first) or "consolidate this month".

### Leave days
Leave days come from:
- **Crew**: apply for leave there; once it's approved, those working days are marked as leave. The EOD rail shows them as **On leave** and skips them.
- **Chat**: "I wasn't off on the 14th" or past days that need skipping without a request. The assistant uses its `mark_leave` tool.

Leave days are stored in `leave_days` and skipped everywhere: they can't be summarized from the rail, the nightly job doesn't summarize them, EOD and weekly reports leave them out, and the monthly summary doesn't count them as missing (it lists them in one line at the end). If you ask about a leave day directly, the assistant says it's marked as leave and asks whether to summarize it anyway.

### Company holidays
One holiday list for the whole company, in the `holidays` table.
- **From the `backend/holidays/` folder**: every PDF, Excel (.xlsx) or CSV file in it is read when the server starts (oldest first, so the newest file for a year wins). The 2026 list is already there.
- **HR upload**: people whose role is **Human Resources** upload it in **Crew → Admin → Holidays & reports** (the EOD rail only lists the upcoming holidays). The file is read straight away, replaces the holidays for the years it covers, and is saved into `backend/holidays/`. Other roles can't upload: the server checks the role, not just the UI.
- **File format**: one holiday per line or row with a date and a name, e.g. `16 February 2026 Monday Maha Shivaratri`, `16-02-2026, Maha Shivaratri` or `2026-02-16,Maha Shivaratri`. Numeric dates are read day first.

Holidays show in the calendar with their name, can't be summarized, and are skipped like leave days: no nightly summary, not part of EOD, weekly or monthly reports, and never counted as missing. The monthly summary lists them in one line. Everyone sees the next few holidays in the rail. To keep the files elsewhere, set `HOLIDAYS_DIR`.

### Database tools the assistant can use
The assistant doesn't write raw SQL. It has three structured tools, always limited to the signed-in person's own rows (the code adds `user_id`, the model can't choose it):

| Tool | What it does | Tables |
|---|---|---|
| `fetch_records` | Read rows with filters (`column`, `__gte`, `__lte`, `__gt`, `__lt`, `__contains`, `__in`), sorting and a limit (max 100) | `daily_summaries`, `monthly_summaries`, `leave_days`, `conversations`, `messages` |
| `insert_record` | Add a row | `daily_summaries`, `monthly_summaries` |
| `update_records` | Change rows. **Asks for approval first**, showing what will change | `daily_summaries`, `monthly_summaries` |

Sign-in tables (`users`, `devices`, `connected_accounts`) and `memories` are never reachable from these tools, and there is no delete. Dates can be given as `16-11-2026`, `16 nov` or `today`, and come back as `DD-MM-YYYY`. To allow another table or column, add it to `TABLES` in `db_tools.py`.

Settings in `backend/.env`: `DAILY_SUMMARY_HOUR` (default 23), `AUTO_DAILY_SUMMARIES` (default true) and `SUMMARY_SCHEDULER` (`off` disables the background job). The job runs inside `python server.py`, every 30 minutes, so the server must be running for it to happen.

## Memory across chats
The assistant remembers things between chats and restarts, separately for each user, in the MySQL table `memories` (one markdown document per person):
- **People**: who someone is and their email, e.g. "Alisha (manager): alisha@…". Once it knows, it won't ask again.
- **About me**: your name and how you sign emails.
- **Preferences**: how you like summaries, reports and emails written, and corrections you've given.
- **Recurring tasks**: e.g. where your weekly EOD report goes.

It saves these quietly while it works. The file is read at the start of each new conversation, so something learned now is used from your next conversation on (and right away in the current one).

The assistant works on a local copy, `backend/memories/<your-id>/AGENTS.md`, which is refreshed from MySQL when it starts and saved back after every turn. To change what it knows, edit the `content` column in `memories` (with the server stopped), or just tell it "forget X" or "Alisha's email is now …". It never stores passwords, OTPs, bank or card numbers, or email contents.

## Dates and time zone
Composio returns times in UTC. `datetime_tools.py` gives the agent three tools so it works in India time (`Asia/Kolkata`) instead:
- `current_datetime`: today's date and time in IST.
- `resolve_date_range`: turns "16 nov", "16/11", "yesterday" or "1 nov to 15 nov" into exact IST day bounds, with a ready Gmail filter (`after:<epoch> before:<epoch>`) and Drive filter. A date without a year means the current year.
- `to_local_time`: converts UTC timestamps in app results to IST.

To use a different zone, set `AGENT_TIMEZONE` in `backend/.env` (for example `Asia/Dubai`). These tools never ask for approval.

## How approval works
The model gets Composio's meta tools (`COMPOSIO_SEARCH_TOOLS`, `COMPOSIO_MULTI_EXECUTE_TOOL`, ...) instead of hundreds of app tools, which keeps its context small. `build_interrupt_on` in `agent.py` gives Deep Agents' `interrupt_on` a `when` check that looks at every action inside `COMPOSIO_MULTI_EXECUTE_TOOL`:
- The verb after the app prefix decides it. `GMAIL_FETCH_EMAILS` and `GOOGLEDRIVE_FIND_FILE` run right away. `GMAIL_SEND_EMAIL` and `GOOGLEDRIVE_UPLOAD_FILE` ask first.
- To skip the prompt for a specific action, add its exact slug to `AUTO_APPROVE`, for example `GMAIL_CREATE_EMAIL_DRAFT`.

## Adding apps
Add Composio slugs to `COMPOSIO_TOOLKITS` (for example `gmail,googledrive,googlecalendar,slack,notion`), then restart the server. People are asked to connect the new app the next time they open the web app.

## Notes
- Chat history lives in memory and resets each time you start `chat.py`. To keep it, pass a persistent checkpointer to `make_agent` such as `langgraph-checkpoint-postgres`.
- Google tokens are stored by Composio, not on your machine. Never commit `.env`.
