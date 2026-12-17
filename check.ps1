<#
CPLAN preflight check for hand-copied files (no git pull available on corp).

Verifies that every critical file is present AND is the current version (each
file is identified by a marker string that only exists in its latest state),
purges stale Python bytecode caches, and proves that the Python interpreter
actually loads the new code. Prints a download URL for every outdated file.

This script is in its own manifest, and reports itself first: an outdated copy
answers with an outdated list of files, which is the one wrong answer nothing
else here can catch.

Read-only apart from the __pycache__ cleanup. Safe to run any time.

Usage (or double-click check.cmd):
  .\check.ps1
#>
$ErrorActionPreference = "Stop"
$root = $PSScriptRoot
# The branch every download URL below is built from. `feature/cplan-v6-postgres`
# was merged and deleted; every URL this script printed pointed at a ref that no
# longer exists, which is a 404 at the end of a correct STALE report -- the one
# moment the operator is actually following instructions.
$rawBase = "https://raw.githubusercontent.com/dallmi/CPLAN/main"

# This script's own version, and the one entry in the manifest that is about
# this script. Everything below checks other files; nothing checked this one,
# so an operator running a months-old check.ps1 got a confident "all files
# current" from a months-old manifest -- the failure the whole file exists to
# prevent, aimed at itself.
#
# Bump it in the same commit as ANY change to this file: the date, or the
# suffix when the date is already today's. `tests/test_check_manifest.py` fails
# until it is bumped, and says so.
$manifestVersion = "2026-12-17.1"

# file (repo-relative) = marker string that only the CURRENT version contains.
# Maintained together with the code: when a listed file changes upstream, its
# marker here is updated in the same commit.
$manifest = @(
    # First, because an outdated copy of this script answers every question
    # below with an outdated list, and does it in green.
    @{ Path = "check.ps1";                     Marker = '$manifestVersion = "2026-12-17.1"'; Why = "this script itself - an old copy checks a new repository against an old manifest and reports it fine" },
    @{ Path = "pipeline\api\database.py";      Marker = "_CREATE_NO_WINDOW";                 Why = "detached DB start, cache eviction, readiness probe" },
    @{ Path = "pipeline\api\database.py";      Marker = "_evict_cached_server_instance";     Why = "retry-poisoning fix" },
    @{ Path = "fix-db.ps1";                    Marker = "Win32_Process";                     Why = "orphaned postgres.exe killer" },
    @{ Path = "pipeline\api\setup_roles.py";   Marker = "DROP VIEW IF EXISTS v_change_log";  Why = "view-dependency fix for actor column" },
    @{ Path = "pipeline\api\ensure_db.py";     Marker = "def ensure_database";               Why = "schema creation before setup_roles - without it a first setup dies on 'relation activities does not exist'" },
    @{ Path = "pipeline\api\views.py";         Marker = "missing_business_division";         Why = "v_planning_completeness realigned to the unified variant-aware rule" },
    @{ Path = "pipeline\api\session.py";       Marker = "build_session_dependencies";        Why = "shared SET ROLE session module" },
    @{ Path = "pipeline\api\setup_portal.py";  Marker = "not accounts";                      Why = "disable guards + user list hides group roles" },
    @{ Path = "pipeline\portal\app.py";        Marker = "Refusing to start";                 Why = "portal fails closed without auth" },
    # The failed-sign-in throttle. These files ship together or not at all: the
    # portal and the studio import login_guard, login_guard needs the counters
    # setup_portal creates, and both need auth.py's three-way credential probe.
    # A machine that received some of them and not the others must be reported
    # as stale, not as "all files current" -- that half-copied state is a
    # portal that starts, serves its landing page, and then answers every
    # sign-in with an error.
    @{ Path = "pipeline\api\login_guard.py";   Marker = "MISSING_GUARD_MESSAGE";             Why = "the shared login rate limit - a NEW file; without it neither server starts" },
    @{ Path = "pipeline\api\auth.py";          Marker = "CredentialCheck";                   Why = "a database that could not answer is not counted as a password guess" },
    @{ Path = "pipeline\api\setup_portal.py";  Marker = "begin_login_attempt";               Why = "the login counters + --clear-login-block; re-run setup.cmd after copying this one" },
    @{ Path = "pipeline\api\app.py";           Marker = "too_many_attempts";                 Why = "the studio's login shares the portal's limit - otherwise it is bypassed by changing the port" },
    @{ Path = "pipeline\portal\app.py";        Marker = "too_many_attempts";                 Why = "the portal's login is throttled" },
    @{ Path = "pipeline\scripts\start_cplan.py";  Marker = "proxy_headers";                  Why = "studio refuses to start without the throttle, and never trusts X-Forwarded-For" },
    @{ Path = "pipeline\scripts\start_portal.py"; Marker = "proxy_headers";                  Why = "portal refuses to start without the throttle, and never trusts X-Forwarded-For" },
    # Passwords are hashed before they reach a SQL statement, so that the
    # cleartext can never be written to the server log. These four ship
    # together, and each half-copied combination breaks something different:
    #   - scram.py missing: setup_roles and the portal both import it at module
    #     scope, so setup.cmd's role step and start.cmd both die with
    #     ModuleNotFoundError - and setup.ps1 reports that as "is the database
    #     reachable?", which sends the operator to the wrong place entirely.
    #   - new setup_portal.py, old portal\app.py: the portal starts and serves
    #     normally, but its create_user/reset_password calls still send
    #     cleartext, which the new functions refuse - so every Invite and every
    #     Reset password answers 422 forever, an admin can create no accounts,
    #     and a locked-out user cannot be given a new password.
    #   - new portal\app.py, old setup_portal.py: the old functions take the
    #     verifier for a password and hash it again, and the account is created
    #     with a password nobody knows, silently and with no error anywhere.
    # None of that is visible from the outside, so it must be caught here.
    @{ Path = "pipeline\api\scram.py";         Marker = "def verifier_for";                  Why = "the SCRAM verifier builder - a NEW file; without it neither setup_roles nor the portal can even be imported" },
    @{ Path = "pipeline\api\setup_portal.py";  Marker = "p_verifier";                        Why = "create_user/reset_password refuse cleartext; re-run setup.cmd after copying this one" },
    @{ Path = "pipeline\portal\app.py";        Marker = "verifier_for";                      Why = "the portal hashes before it sends - an older copy sends cleartext and every Invite/Reset answers 422" },
    @{ Path = "pipeline\api\setup_roles.py";   Marker = "_verifier_literal";                 Why = "the --create-user/--reset-password CLI hashes too - otherwise the bootstrap admin's password lands in the log" },
    # static\app.js was split into static\js\*.js; the entry pointed at the old
    # path and so reported MISSING on every run, which trains an operator to
    # read a red result as normal -- exactly the habit the entries above rely
    # on not existing.
    @{ Path = "pipeline\portal\static\js\home.js"; Marker = 'target="_blank"';                Why = "tiles open in a new tab; server messages on row actions" },
    @{ Path = "pipeline\portal\static\index.html"; Marker = 'rel="icon"';                     Why = "portal landing page incl. favicon" },
    # Marker was "kit-pass", a class the design-system adoption deleted, so this
    # entry reported STALE forever -- same problem as the entry above it.
    @{ Path = "pipeline\portal\static\styles.css"; Marker = "--bordeaux-1";                  Why = "portal styling on the design-system tokens" },
    # The rest of the split frontend. home.js above is one of nine ES modules
    # that import each other; naming only the one whose marker happened to
    # survive the split would report "all files current" for a copy missing any
    # of the other eight -- a portal that loads its shell and then dies on a
    # module it cannot resolve. The second index.html entry pins that the page
    # points at the split module at all, which the favicon marker cannot see.
    @{ Path = "pipeline\portal\static\index.html"; Marker = 'src="js/app.js"';                Why = "the landing page loads the split module, not the old single file" },
    @{ Path = "pipeline\portal\static\js\app.js"; Marker = "wireInvite";                      Why = "portal entry module -- imports the eight below, so a missing one breaks the page at load" },
    @{ Path = "pipeline\portal\static\js\api.js"; Marker = "revokeRole";                      Why = "portal server calls" },
    @{ Path = "pipeline\portal\static\js\state.js"; Marker = "accountsFromRows";              Why = "portal client state, role ranking and sign-in formatting" },
    @{ Path = "pipeline\portal\static\js\ui.js"; Marker = "generatePassword";                 Why = "portal shared rendering, toasts, layer stack and the initial-password generator" },
    @{ Path = "pipeline\portal\static\js\users.js"; Marker = "wireUsers";                     Why = "portal users table incl. search, filters and sorting" },
    @{ Path = "pipeline\portal\static\js\matrix.js"; Marker = "wireMatrix";                   Why = "portal user x project access matrix" },
    @{ Path = "pipeline\portal\static\js\drawer.js"; Marker = "wireDrawer";                   Why = "portal person drawer incl. the confirmed destructive actions" },
    @{ Path = "pipeline\portal\static\js\invite.js"; Marker = "wireInvite";                   Why = "portal invite flow" },
    @{ Path = "pipeline\portal\static\js\password-words.js"; Marker = "PASSWORD_WORDS";       Why = "word list behind the initial-password generator -- without it ui.js fails to resolve its import" },
    @{ Path = "pipeline\portal\static\project.html"; Marker = 'src="/project.js"';            Why = "portal project page" },
    @{ Path = "pipeline\portal\static\project.js"; Marker = "function loadUserChip";          Why = "portal project page behaviour" },
    @{ Path = "pipeline\studio\app.js";        Marker = "bod_geb:'GEB/GEB-1'";           Why = "four-tab studio, pack drawer, Excel exports, the read-only snapshot switch, and the GEB/GEB-1 relabel" },
    @{ Path = "pipeline\studio\styles.css";    Marker = "channel-chip";                  Why = "channel colour, packs table, pack drawer, five-tile row" },
    @{ Path = "pipeline\studio\index.html";    Marker = "<label>GEB/GEB-1<input";        Why = "four-tab nav, view switcher, pack drawer, both Excel exports, snapshot script tag, and the GEB/GEB-1 relabel" },
    @{ Path = "pipeline\studio\snapshot.js";   Marker = "SnapshotPlanningRepository";     Why = "read-only repository for the standalone export -- without it the standalone build produces a page that cannot load data" },
    @{ Path = "pipeline\scripts\build_studio_standalone.py"; Marker = "__CPLAN_SNAPSHOT__"; Why = "standalone studio export (snapshot.ps1, and step 3 of the daily refresh)" },
    @{ Path = "pipeline\scripts\daily_refresh.py"; Marker = "run_standalone_step";        Why = "daily refresh exports the standalone studio as its third step" },
    @{ Path = "snapshot.ps1";                  Marker = "build_studio_standalone";       Why = "standalone studio launcher" },
    @{ Path = "pipeline\studio\xlsx.js";       Marker = "byte for byte, into the coming-up page";                  Why = "the workbook writer -- without this file both exports refuse and say so" },
    @{ Path = "pipeline\studio\analytics.js";  Marker = "Deliberately NOT tracking_pack_id";                        Why = "missing campaign/pack no longer pinned to zero" },
    @{ Path = "pipeline\scripts\cplan_db.py";  Marker = "def stop";                          Why = "clean database stop" },
    @{ Path = "pipeline\scripts\start_portal.py"; Marker = "DEFAULT_PORT";                   Why = "portal launcher" },
    # The calendar report, complete. Every module report_calendar.py reaches at
    # import time is listed: a hand-copy that misses any one of them turns every
    # report run into ModuleNotFoundError, and a manifest that covered only some
    # of them would report the rest "OK" and send the operator looking elsewhere.
    # Derived from the import closure of report_calendar.py, not from memory.
    @{ Path = "report.ps1";                    Marker = "GebMembers";                        Why = "report launcher incl. the GEB member list flag" },
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "--geb-members";               Why = "the report entry point; loads the GEB member list and swaps the split breakdown fields in" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "parse_sp_person_emails";        Why = "the ETL every sheet is built from -- the plural parser keeps one email slot per person, which the singular one cannot do for a multi-person column" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "lookup into a time-zone list";  Why = "the time zone arrives as lookup JSON; unparsed it overflows varchar(64) and takes the whole daily refresh down with it, before one row is written" },
    # The width check for that same field. Listed so a machine without it is
    # told to fetch it: the answer it gives -- does any time zone in today's
    # export exceed the column -- is only available before the refresh, and
    # after the refresh it arrives as a psycopg traceback instead.
    @{ Path = "pipeline\scripts\check_time_zones.py"; Marker = "def column_limit";           Why = "names any time zone too long for the column, before the INSERT does it as a truncation error that ends the whole refresh" },
    @{ Path = "pipeline\scripts\check_time_zones.py"; Marker = "def report_context";         Why = "reads the export through the ETL's own transform() - an older copy re-implements the column matching and counts the lookup's row ids as time zones" },
    @{ Path = "pipeline\scripts\check_time_zones.py"; Marker = "def report_unmapped";        Why = "names a source zone TIME_ZONE_MAP does not translate - the one failure here that is otherwise silent" },
    # The two halves of one decision, and the half-copied state is worse than
    # either old one: the ETL writes IANA zones the studio's select cannot
    # offer, so a synced activity's drawer reads "Not set" for a field that is
    # filled, and the next save on that drawer clears it.
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "TIME_ZONE_MAP";                 Why = "the source's display names are translated to IANA zones; without it the studio stores 'Japan Standard Time - GMT+9:00' where a zone belongs" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "def is_hidden_value";           Why = "reads the source's hide-from-public flag; an older copy drops the column at the first step and every activity marked as not for general circulation flows into every output, including the uploaded agent pack" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "keep the order of the export"; Why = "activities changed at the same moment keep one fixed order -- an older copy leaves it to the machine, and the Week Ahead page can differ from the one the cloud flow writes" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "def exclude_hidden";             Why = "removes those rows and the marker with them, and counts what it removed; an older copy carries the flag but acts on none of it" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "excluded_total";                Why = "meta.json states how many rows were held back; the dashboard reads that file, and without the key it prints totals it cannot explain" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "hidden_by_file";                 Why = "the exclusion is applied where the ETL and the calendar report share a loader, and the per-file count travels with it; an older copy excludes nothing and every output carries the hidden activities" },
    @{ Path = "pipeline\studio\index.html";    Marker = "Asia/Ho_Chi_Minh";                  Why = "the time-zone select offers every zone the ETL now maps to - an older copy shows 'Not set' on a synced activity that has one" },
    @{ Path = "timezones.ps1";                 Marker = "check_time_zones";                  Why = "the launcher for that check - double-clickable via timezones.cmd" },
    @{ Path = "pipeline\scripts\check_time_zones.py"; Marker = "exclude_hidden";           Why = "the zone check leaves out the rows the source holds back, like every other consumer; an older copy measures and prints values that belong to activities not for general circulation" },
    @{ Path = "timezones.ps1";                 Marker = "Context";                           Why = "-Context reaches the per-zone region and lead-team breakdown; without it the switch is silently ignored" },
    @{ Path = "pipeline\scripts\check_dates.py"; Marker = "def report_clock";           Why = "the date check: formats, times, unreadable values, and which clock the start times are on - a NEW file; without it dates.cmd fails" },
    @{ Path = "pipeline\scripts\check_dates.py"; Marker = "off_hours_channels";         Why = "reads 'typed locally' on the Zurich clock, not the UTC digits, gives each zone its own verdict and lists off-hours starts by channel - an old copy misreads the export's UTC values" },
    @{ Path = "pipeline\scripts\check_dates.py"; Marker = "def report_periods";          Why = "breaks the clock question down by quarter of entry and takes --since - an old copy measures all years at once" },
    @{ Path = "pipeline\scripts\check_dates.py"; Marker = "which is wrong for these";     Why = "the verdict matches the page, which shows the hour as entered with its zone - an old copy says the page converts" },
    @{ Path = "dates.ps1";                     Marker = "planners type local time; the verdict says where they do not"; Why = "the help text matches the page, which no longer converts times" },
    @{ Path = "dates.ps1";                     Marker = '[string]$Since';                    Why = "-Since reaches the date check; without it the switch is silently ignored" },
    @{ Path = "dates.ps1";                     Marker = "check_dates";                       Why = "the launcher for the date check - double-clickable via dates.cmd" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "def match_columns";           Why = "column matching and date parsing are their own functions, shared with the date check - an older copy keeps them inside transform() and check_dates.py fails to import" },
    @{ Path = "pipeline\scripts\check_tracking_ids.py"; Marker = "def find_hint";            Why = "says why a listed ID is missing - without it a wrong channel suffix and a never-created activity read identically" },
    @{ Path = "pipeline\scripts\check_tracking_ids.py"; Marker = "ACTIVITY_SOURCES";         Why = "searches the four activity exports and only those - an older copy can report a pack ID as a found activity" },
    @{ Path = "pipeline\scripts\check_tracking_ids.py"; Marker = "CSV_COLUMNS";              Why = "-Csv writes the result for a spreadsheet; an older copy accepts the switch and produces no file" },
    @{ Path = "pipeline\scripts\check_tracking_ids.py"; Marker = "def _read_xlsx_list";      Why = "reads the ID list from a workbook; without it an .xlsx list is read as text and every ID reports as missing" },
    @{ Path = "pipeline\scripts\check_tracking_ids.py"; Marker = "def write_xlsx";           Why = "the result workbook every run writes; an older copy names a path in the report and leaves no file there" },
    @{ Path = "pipeline\scripts\check_tracking_ids.py"; Marker = "DEFAULT_LIST_NAMES";       Why = "finds the ids.xlsx beside the launcher; without it a run with no -Ids fails on a missing argument instead of reading the list lying there" },
    @{ Path = ".gitignore";                    Marker = "ids.xlsx";                          Why = "keeps the tracking-ID list out of git - it names campaigns and carries notes, and an older copy leaves it sitting in git status waiting to be added" },
    @{ Path = "pipeline\scripts\check_tracking_ids.py"; Marker = "excluded";                Why = "a held-back activity answers 'excluded', not 'missing'; an older copy calls an activity that exists never-created, and somebody acts on that by creating it twice" },
    @{ Path = "trackids.ps1";                  Marker = "check_tracking_ids";                Why = "the launcher for that check - double-clickable via trackids.cmd" },
    @{ Path = "trackids.ps1";                  Marker = "GetFullPath";                       Why = "-Ids is resolved against the caller's folder; without it a relative list path is looked for in the repository root and reads as a missing file" },
    @{ Path = "trackids.ps1";                  Marker = '$Sheet';                            Why = "-Sheet and -Out reach the check; without them both switches are silently dropped and the run answers from the first sheet into the default file" },
    @{ Path = "trackids.ps1";                  Marker = 'if ($idsPath)';                     Why = "-Ids is optional, so a bare run reads the ids.xlsx beside the launcher; an older copy demands the switch and a double-click stops at a prompt" },
    @{ Path = "pipeline\report\membership.py"; Marker = "DEFAULT_FILENAME";                  Why = "GEB membership loader -- report_calendar.py imports it at module scope, so a missing copy turns every report run into ModuleNotFoundError" },
    @{ Path = "pipeline\dashboard\index.html";  Marker = "not for general circulation";     Why = "the dashboard says how many activities were held back; an older copy shows totals of a filtered set with nothing on the page admitting it" },
    @{ Path = "pipeline\mcp\server.py";        Marker = "not for general circulation";     Why = "tells the MCP client its database is already filtered; nothing the client can query reveals the gap, so an older copy answers counts as if they were exhaustive" },
    @{ Path = "pipeline\report\metrics.py";    Marker = "Hidden activities excluded";     Why = "the anomalies block states how many rows were held back; without it the Executive Summary and the agent pack report totals that are quietly smaller than the plan" },
    @{ Path = "pipeline\report\data.py";       Marker = "hidden_excluded";                  Why = "carries that count from the loader to every sheet; an older copy drops it and the figure reads zero on a run that excluded rows" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "scope.hidden_excluded";          Why = "passes it into the Executive Summary's anomalies block" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "scope.hidden_excluded";            Why = "passes it into the pack's anomalies block, which is the only place the agent can learn the data is incomplete" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def _held_back";                    Why = "the paragraph telling the agent the pack is not the whole plan; without it the agent answers totals as if they were exhaustive and has no way to know otherwise" },
    @{ Path = "pipeline\report\config.py";     Marker = "EXECUTIVES_SPLIT";                  Why = "report criteria, audience bands, the reader-facing field titles, and the split column pair every other module reads" },
    @{ Path = "pipeline\report\data.py";       Marker = "_people_with_emails";               Why = "scope building and the GEB/GEB-1 split -- pairs each person with their own email, or drops all of them when the counts disagree" },
    @{ Path = "pipeline\report\derive.py";     Marker = "def split_people_aligned";          Why = "per-row derivations; the aligned splitter keeps empty email slots so person N keeps their own address" },
    @{ Path = "pipeline\report\calendar_sheet.py"; Marker = "SPLIT_FIELDS";                  Why = "the calendar sheet incl. the GEB and GEB-1 blocks and their header counts" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "GEB_SPLIT_TERMS";                 Why = "summary, data quality, audience, mix, activities and glossary sheets" },
    @{ Path = "pipeline\report\grid.py";       Marker = "def build_grid";                    Why = "the calendar's week/month/quarter axis" },
    @{ Path = "pipeline\report\metrics.py";    Marker = "REPORTED_FIELDS";                   Why = "load, lead time, pack and completeness figures" },
    @{ Path = "pipeline\report\regions.py";    Marker = "GROUP_UNMAPPED";                    Why = "region grouping and the unmapped-value report" },
    @{ Path = "pipeline\report\style.py";      Marker = "NUM_FMT_PCT";                       Why = "every colour, number format and sheet-finishing helper the workbook is built from" },
    # The agent pack: the same report rendered for a retrieval index instead of
    # for a reader. Added as a second marker on report_calendar.py rather than
    # replacing the one above, so the file keeps both claims -- resolve_scope is
    # what makes the pack and the workbook two renderings of one report, and a
    # copy from before it cannot build the pack at all (ImportError), while an
    # older agentpack.ps1 would run against a report_calendar.py that has it.
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "def resolve_scope";           Why = "the scope resolution the pack shares with the workbook - without it build_agent_pack.py fails to import" },
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "differ, visibly";            Why = "the shared resolution is documented as period-only now that the pack widens the config it passes in - an older copy claims both hold the same figures, which is the one thing they no longer do" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def pack_files"; Why = "the agent pack itself, built in memory: values instead of formulas, long instead of wide, the layout rules written out as sentences - an older copy writes a pack folder of copies beside the exports" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "CHECKLIST_NAME";                    Why = "the answer key is written OUTSIDE the uploaded folder - inside it, an agent grounds on it and passes the test by reading the answers" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "whenever the image carries a total"; Why = "a chart stating a total must say what it counts - an older copy lets an image carry the wider figure with nothing on it accounting for the gap to the workbook in the reader's hand, and an image cannot be asked which total it meant" },
    # Both halves of what a first real run taught, and a copy missing either
    # one still produces a pack and a checklist that look right. The glossary
    # rule is what stops an agent reporting the previous year's quarter on an
    # in-scope activity as a data error; the derived grading is what stops the
    # checklist calling a question a count while the summary states its answer.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Every question about a period is an overlap test"; Why = "scope is an overlap test - without the sentence, an agent flags a Q4-2025 label inside a 2026 report as an anomaly worth reviewing" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "You might also ask";             Why = "every answer offers its own follow-ups - Copilot Studio has no follow-up chips, only starter prompts on the welcome page, so an older copy leaves each answer a dead end" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "TEAM_SIGNATURE";                 Why = "the agent is the fourth surface signed with the team name, and the footer carries it beside the data vintage on one line - an older copy omits the credit, and an operator adding it by hand makes it a second footer" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "ORGANISATION_PLACEHOLDER";       Why = "the full agent instructions ship organisation-neutral through a public repository - an older copy carries only the addendum and leaves the stale Excel and audience-reach lines in place" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def vintage";                    Why = "the pack states its own generation date and the instructions require it in every answer - it is rebuilt by hand, so without it a reader cannot tell a fresh figure from a month-old one" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "conversationNumber";             Why = "the evaluation set matches the template the product hands out - the documented format belongs to another harness, and a copy carrying it is rejected on import with a format error" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "INSTRUCTIONS_TEXT";              Why = "the agent-level instructions ship with the pack, outside the uploaded folder - a skill is selected when it fits, instructions apply to every turn, and without them nothing guards a turn the skill missed" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def _states";                       Why = "control vs counting question is derived from what the pack states, not asserted by hand - an older copy mis-grades a retrieved answer as a computed one" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "One red element per chart";        Why = "the visual rules are countable - hexes, a white-space ratio, a limit of one red element; an older copy names one colour and then asks for restraint, which is the judgement the agent is already getting wrong" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Say each figure once";             Why = "summary, findings and charts divide the work instead of each restating the same number - an older copy produces an image whose tiles, bars and read-out say the same four figures three times over" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "BRAND_SKILL_TEXT";                Why = "the chart rules ship as a second, data-free skill and the instructions name it the way they name the report pack - an older copy carries them inline and pays for 160 lines of layout rules on every one-line question" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Every turn carries it";           Why = "the vintage footer is owed on follow-up turns too - an older copy says only never omitted, and the line stops after the first answer because a later turn never re-opens the summary" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Three, every time";               Why = "three follow-up questions, not two - an older copy says two is usually right, which reads as permission to stop at two and did" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "## Who is asking";                 Why = "persona priorities, the analysis steps and the question catalogue moved into the reporting skill - an older copy carries all three on every turn, including the ones that answer nothing from the pack" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "never reached for it";           Why = "the pack is no longer a knowledge source and the index-only workbook is gone - an older copy writes a seventh file for a reader that does not exist and describes the folder as something to upload" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "largest area in the image";  Why = "red is bounded by area and composition charts take a red-free sequence - an older copy bounds only the COUNT of red elements, which one donut segment satisfies while covering half the picture" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def pack_config";              Why = "the pack keeps the deprioritised bucket the workbook plans past, and every row says whether the workbook holds it - an older copy answers zero to a priority-4 question, and a newer pack beside an older agent_pack loses the in_report column that reconciles the two totals" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "copy the formatting";        Why = "the follow-up block is labelled as a shape to reproduce - an older copy hangs it off a colon, and the agent reads the block quote as the prompt quoting itself and answers with a plain list nobody spots" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "BREAKDOWN_NAME";             Why = "06-breakdowns.csv crosses two dimensions instead of one - an older copy has no such file, so a question crossing two blocks (which division binds the most executive attention) can only be answered by counting 05-activities.csv by hand" },
    # The sixth file named everywhere the other five already were: the README
    # inside the pack, the skill manifest, and the instructions. An older copy
    # writes 06-breakdowns.csv but never tells the agent it exists, so the file
    # ships and is never opened.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Any figure crossing two dimensions"; Why = "06-breakdowns.csv is named in the skill's own file table, not only produced - an older copy writes the file and leaves every table of contents pointing at five" },
    # A final-review pass over the prose itself: the file count the skill text
    # states in words, the rule count the glossary claims, and which files
    # readme_text tells a reader to prefer, all had to move together with
    # 06-breakdowns.csv and none of them did on the first pass.
    #
    # Marker updated a second time, not added to: it is a quote of this exact
    # sentence, and the sentence legitimately changed again when 07-packs.csv
    # got its own routing row -- a marker that still said "five" here would
    # be stale by construction, watching text nothing shipped since Task 9
    # still contains. The Why below records why the count moved this time.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "_FILE_COUNT_WORDS"; Why = "the skill text counts the files in its own routing table rather than stating a number beside it - an older copy carries one hand-written count per rendering, and with two optional files there are four renderings and nobody builds all four" },
    # A third skill, in a file of its own rather than folded into the other two
    # entries above: the named board catalogue. agent_pack.py imports it at
    # module scope, so a copy that has the new agent_pack.py but not this new
    # file cannot even be imported, and a copy that has neither writes two
    # skills where a board-naming request now expects three.
    @{ Path = "pipeline\report\dashboard_skill.py"; Marker = "def write_zip";              Why = "the board catalogue - a NEW file; without it agent_pack.py fails to import and no board archive is written" },
    @{ Path = "pipeline\report\dashboard_skill.py"; Marker = "matters most here"; Why = "the board file defers the scope check to chart-standards instead of repeating it - a board is the artefact most forwarded and least questioned, so an older copy is where a silent disagreement with the workbook travels furthest" },
    @{ Path = "pipeline\report\dashboard_skill.py"; Marker = "A Source line is not the footnote"; Why = "a board's Source citation and the printed source footnote are both called Source with nothing telling them apart - an older copy lets an agent footnote a panel with a pack filename and column names, breaching the no-filename rule chart-standards states two skills away" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "DASHBOARD_SKILL_ZIP_NAME";        Why = "the third skill archive is wired into write_pack beside the other two - an older copy imports fine but never writes the board catalogue" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "BRAND_SKILL_ZIP_NAME";      Why = "the run names the second skill archive and says it is uploaded once - an older copy writes it and the operator never learns it is there" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "the named boards -- re-upload only when a board changes"; Why = "with --skills the run also lists the third skill archive - an older copy writes it and never tells the operator it exists" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "replace <ORGANISATION>";   Why = "the run says the instructions file needs one find-and-replace before it is pasted - an older copy calls it an addendum and the operator appends a full prompt to a full prompt" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "EVALUATION_NAME";          Why = "the run names the test set and says it is safe to import - an older copy writes it and leaves the operator guessing whether it may be uploaded" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "INSTRUCTIONS_NAME";        Why = "the run names all three artefacts and which one must not be uploaded - an older copy writes the instructions file but never tells the operator it is there" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "resolve_output_root"; Why = "every delivery goes under one output folder - --out-dir, CPLAN_OUT_DIR, else OneDrive Output - and none into Input; an older copy writes the pack and the answer key beside the exports" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "paste these, never upload them"; Why = "the run says which folder is pasted from and that it is never uploaded - an older copy points the operator at a pack folder that restores a second grounding path" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "wider than the workbook";  Why = "the pack is built without the priority and objectives filters and the run says so - an older copy builds the workbook scope, and a question about deprioritised activities is answered with nothing" },
    # The second delivery, for Agent Builder. A copy without these entries has
    # no Agent Builder pack at all, and nothing above notices: every file it
    # does have is current, so the check passes in green.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "def write_paste_items"; Why = "the Agent Builder delivery: what is pasted or read, written beside the knowledge and never inside it - without it the run has no instructions, description or starter prompts to paste" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "INSTRUCTIONS_LIMIT";           Why = "the 8,000-character limit is asserted rather than assumed - an older copy can hold a prompt the field silently truncates, and truncation takes the footer and the follow-ups first because they are last" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "CHART_STANDARDS_NAME";         Why = "the chart geometry ships as a knowledge file because this surface has no skills - an older copy leaves the agent holding the palette with no guidance on which chart to draw" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "BOARD_FILE_NAMES";             Why = "the three boards ship as their own knowledge files here, not one catalogue - an older copy has no board files at all, and Agent Builder has no skill package to fall back on" },
    # A knowledge file cannot announce itself. Added as a second marker: the
    # three board names now live in the instructions prompt too, and an older
    # copy leaves the agent with boards it can only find if a user already
    # knows to ask for one by name.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Draw a board only from its own file"; Why = "the prompt itself names the boards and says to ask which one - an older copy answers a bare 'give me a dashboard' by drawing from no board file at all" },
    # A board's own Footnote line is a different line from the vintage footer,
    # and the read-out is bounded to the figures its own Source line names.
    # An older copy of the repeated block leaves an agent that reads one board
    # file free to print no panel caveats at all, and free to state any figure
    # it likes in the read-out rather than only the ones the board cites.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Neither line stands in for the other"; Why = "distinguishes each panel's own Footnote line, which prints, from the vintage footer that closes the board - an older copy reads as if only the vintage line is ever printed, so a caveat like `never measured reach` goes unstated" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "resolve_builder_output_dir"; Why = "the Agent Builder delivery lands in OneDrive Output beside the pack's Input - an older copy writes it into the checkout, unsynced, and the operator uploads a stale one from the wrong machine" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "write_paste_items"; Why = "the run actually writes the paste-in files, not merely resolves a folder for them - a copy with the resolver and not the call reports a path it never wrote to" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "ONEDRIVE_OUTPUT_DIR";         Why = "the Output folder constant - without it build_agent_pack.py fails to import and NO pack is written at all, not merely the second one" },
    @{ Path = "agentpack.ps1";                 Marker = "cplan-skill.zip";                   Why = "the pack launcher, and the one place that says which of the artefacts must NOT be uploaded" },
    @{ Path = "agentpack.ps1"; Marker = "resolve_builder_output_dir"; Why = "the launcher asks the builder where it wrote instead of carrying its own copy of the rule - an older copy opens the Input folder the pack no longer writes to" },
    @{ Path = "agentpack.ps1";                 Marker = "NOT a";                            Why = "the header says the pack folder is not a knowledge source - an older copy tells the operator to upload it, which restores the second grounding path and with it two vintages of the same figure" },
    # The team signature. Added as second markers rather than replacing the
    # ones above, so each file keeps both claims. A brand is only a brand if it
    # is the same everywhere; a hand-copy carrying the old wording would report
    # "current" on the strength of a marker that predates the naming, which is
    # exactly the inconsistency this is meant to prevent.
    @{ Path = "pipeline\portal\app.py";        Marker = 'title="Insights Portal"';           Why = "the portal is named for what it holds, not for its first product" },
    @{ Path = "pipeline\portal\static\index.html"; Marker = "ECC Measurement &amp; Insights"; Why = "portal landing page carries the signature, and the sign-in copy no longer describes CPLAN alone" },
    @{ Path = "pipeline\portal\static\project.html"; Marker = "ECC Measurement &amp; Insights"; Why = "portal project page carries the signature" },
    @{ Path = "pipeline\portal\static\project.js"; Marker = "Insights Portal";                Why = "the project page's document title follows the portal name" },
    @{ Path = "pipeline\studio\index.html";    Marker = "ECC Measurement &amp; Insights"; Why = "the studio carries the signature too - a mark on one surface is not a brand" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "Produced by ECC Measurement";     Why = "the workbook signs itself; it reaches people who never open either application" },
    @{ Path = "setup.ps1";                     Marker = "pipeline.api.ensure_db";            Why = "config-driven one-time setup incl. the schema step before setup_roles" },
    @{ Path = "start.ps1";                     Marker = "Start-CplanServer";                 Why = "server windows stay open on a crash, so the traceback is readable" },
    @{ Path = "stop.ps1";                      Marker = "Stop-CplanServerOnPort";            Why = "clean shutdown launcher - without it the servers keep their ports and the next start dies with winerror 10048" },
    @{ Path = "refresh.ps1";                   Marker = "-NoExit";                           Why = "daily refresh; studio window stays open on a crash" },
    @{ Path = "portal.ps1";                    Marker = "Start-CplanServer";                 Why = "portal launcher; server window stays open on a crash" },
    # Second markers for files that changed after their first marker was chosen.
    # Every one of the entries below names a string the file's *previous*
    # version did not contain; the marker above it, by then, named something
    # both versions had. Thirty of the fifty-five listed files were in that
    # state at once -- reported "current" on a machine holding the copy from
    # before the change, which is the one answer this script exists not to give.
    # Added rather than substituted, so each file keeps every claim already made
    # about it. `tests/test_check_manifest.py` now fails when a listed file
    # changes and no marker follows, so this cannot silently accumulate again.
    @{ Path = "pipeline\api\views.py";         Marker = "def drop_analysis_views";           Why = "the view teardown a whole-schema drop has to go through first" },
    @{ Path = "pipeline\api\session.py";       Marker = "role vanished (user deleted)";      Why = "the dead-session case on the SET ROLE 401 branch is named, not silent" },
    @{ Path = "pipeline\api\setup_portal.py";  Marker = "_NO_KEY_GIVEN";                     Why = "--clear-login-block tells 'no key given' apart from an empty key" },
    @{ Path = "pipeline\api\scram.py";         Marker = "def _bidi_ok(mapped: str) -> bool:"; Why = "saslprep checks the mapped string, in PostgreSQL's step order rather than the RFC's" },
    @{ Path = "pipeline\portal\app.py";        Marker = "Insights Portal service:";          Why = "the service names itself for what it holds; CPLAN_* env vars deliberately keep their names" },
    @{ Path = "pipeline\portal\static\styles.css"; Marker = "/* Insights Portal";            Why = "the stylesheet header follows the portal name" },
    @{ Path = "pipeline\portal\static\js\home.js"; Marker = "projectsLoadFailed";            Why = "a failed project read renders as an error state, not as a false empty result" },
    @{ Path = "pipeline\portal\static\js\app.js"; Marker = "!result.ok && result.message";   Why = "the sign-in form repeats which refusal it got - 401, 429 or 503" },
    @{ Path = "pipeline\portal\static\js\api.js"; Marker = "status === 429";                 Why = "the throttled answer is worded identically for every caller" },
    @{ Path = "pipeline\portal\static\js\state.js"; Marker = "projectsLoadFailed: false";    Why = "the load-failure flags home, users and matrix render from" },
    @{ Path = "pipeline\portal\static\js\ui.js"; Marker = "PASSWORD_WORDS";                  Why = "the initial password is four words from the shared list (~44 bits), not the old scheme" },
    @{ Path = "pipeline\portal\static\js\users.js"; Marker = "usersLoadFailed";              Why = "the users table distinguishes 'read failed' from 'no users'" },
    @{ Path = "pipeline\portal\static\js\matrix.js"; Marker = "popoverLayerToken";           Why = "closing the role popover returns focus to the cell that opened it" },
    @{ Path = "pipeline\portal\static\js\drawer.js"; Marker = "drawerLayerToken";            Why = "the drawer remembers its trigger across a reopen, so focus has somewhere to go back to" },
    @{ Path = "pipeline\portal\static\js\invite.js"; Marker = "inviteLayerToken";            Why = "the invite modal gives focus back on every close path" },
    @{ Path = "pipeline\studio\app.js";        Marker = "LOGIN_ERRORS";                      Why = "the studio's sign-in words 429 and 503 exactly as the portal does" },
    @{ Path = "pipeline\studio\styles.css";    Marker = "max(280px";                         Why = "the viewport cap keeps a floor, so a narrow window cannot clamp the list to zero height" },
    @{ Path = "pipeline\studio\xlsx.js";       Marker = 'xSplit="1"';                        Why = "the first column is frozen alongside the header row" },
    @{ Path = "pipeline\studio\analytics.js";  Marker = "function comingUp";                 Why = "the Overview's rolling windows live where a node test can run them" },
    @{ Path = "pipeline\scripts\cplan_db.py";  Marker = "def start(pgdata";                  Why = "--start brings the database up on its own, for pgAdmin after a reboot" },
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "in this repository's root";   Why = "an unreadable member list is reported by name and path, not skipped" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "same filter to the same elements"; Why = "the email slots track parse_sp_lookup's dropped elements - otherwise every later address lands under the wrong name" },
    @{ Path = "pipeline\report\membership.py"; Marker = "DictReader stashes any field";      Why = "a row with an extra column is rejected instead of silently truncated" },
    @{ Path = "pipeline\report\config.py";     Marker = "two hardcoded copies would.";       Why = "the field titles have one home, which describe() and the sheets share" },
    @{ Path = "pipeline\report\data.py";       Marker = "def _people_with_emails(bod_geb, bod_geb_email)"; Why = "the split is derived from the two raw cells after every filter has run" },
    @{ Path = "pipeline\report\calendar_sheet.py"; Marker = "EXECUTIVES_SPLIT, FIELD_TITLES"; Why = "the calendar reads the titles from config.py instead of keeping its own copy" },
    @{ Path = "pipeline\report\grid.py";       Marker = "_by_monday";                        Why = "week lookup is a cached map - the scan it replaced crawled once the grid spanned years" },
    @{ Path = "pipeline\report\metrics.py";    Marker = '"bod_geb", "other_executives"';     Why = "both leadership fields are carried, not just the combined one" },
    @{ Path = "pipeline\report\style.py";      Marker = "_ILLEGAL";                          Why = "control characters are blanked, so one bad byte cannot cost the whole workbook" },
    @{ Path = "setup.ps1";                     Marker = "means the packages are missing (run check.cmd)"; Why = "a missing package is reported as such, not as 'is the database reachable?'" },
    # The GEB member list reads as a workbook as well as a CSV. Added, not
    # substituted: the markers above still hold, and a copy predating the
    # workbook reader answers "current" on their strength alone -- while
    # silently ignoring the .xlsx the operator put next to report.cmd, which
    # is the one symptom this pair has to be able to tell apart.
    @{ Path = "pipeline\report\membership.py"; Marker = "def _read_xlsx";                  Why = "the workbook reader -- without it a geb-members.xlsx is ignored and the report runs unsplit, saying nothing" },
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "membership.default_path";   Why = "the default search finds either format, and refuses to guess when both are present" },
    # A project publishes pictures from one declared directory, and the logo on
    # its tile is one of them. Five files move together here, and two of them
    # were never listed at all: resources.py holds the resolution, pages.py
    # serves the file, and app.py imports the first to fill a field the tile
    # reads. A copy with the new app.py and an old resources.py does not render
    # a logo-less tile -- it fails to import, and the portal does not start.
    @{ Path = "pipeline\portal\resources.py";  Marker = "def assets_dir";                    Why = "the project's picture directory is declared once, at the top of its manifest - without this the portal cannot start, because app.py imports it" },
    @{ Path = "pipeline\portal\pages.py";      Marker = "named_file(assets_dir";             Why = "the gated asset route serves every picture a project publishes, not the manual's alone" },
    @{ Path = "pipeline\portal\app.py";        Marker = "def _project_summary";              Why = "a project tile carries its logo - an older copy sends no such field and every tile stays unmarked" },
    @{ Path = "pipeline\portal\static\js\home.js"; Marker = "tile-logo";                     Why = "the tile renders the mark the API sends, and nothing when there is none" },
    @{ Path = "pipeline\portal\static\styles.css"; Marker = ".tile-logo {";                  Why = "the logo is capped in height and width - unstyled, one large PNG blows up the tile grid" },
    # A home tile leads to the project page, not straight to the workspace. The
    # stale copy here is invisible rather than broken: it opens the studio in a
    # new tab and works, while the manual, the technical documentation, data,
    # the changelog, access and the reports stay unreachable -- exactly the
    # "everything is fine" report the manifest exists to prevent.
    @{ Path = "pipeline\portal\static\js\home.js"; Marker = 'href="/project/';               Why = "a project tile opens the project's own page - an older copy jumps to the workspace and hides the six resource tiles behind a URL nobody is told" },
    @{ Path = "pipeline\portal\static\index.html"; Marker = "Select one to see everything it holds"; Why = "the tile heading describes where a tile now leads; an older copy still promises a new tab" },
    # What the workbook no longer says. All three removals only take away, so a
    # stale copy still produces a workbook that opens and looks right -- it just
    # prints the column, the filenames and the wording that were withdrawn, to
    # the very audience they were withdrawn from. Nothing about the output
    # reveals which version built it, so the markers have to.
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "deliberately no quarter-to-quarter"; Why = "the Mix crosstabs lost the quarter delta; an old copy still prints a settled quarter against one still being planned, and every row reads as a collapse" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = 'No "Source: <file>" rows';            Why = "the Executive Summary no longer names the operator's export files to recipients who have never seen that directory" },
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "Source: {key} = {path.name}";     Why = "the source filenames moved to the console, so an old copy drops them entirely instead of relocating them" },
    # Two blocks a board has to name that neither the workbook nor the pack
    # carried before: priority and lead team, widened in the same place the
    # pack already widens past the workbook. An old copy answers a
    # priority-level or lead-team question by counting 05-activities.csv by
    # hand, which the instructions refuse.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "PARTITION_BREAKDOWN_FIELDS"; Why = "priority and lead team join the breakdown blocks and are marked as a partition, not overlapping -- an old copy has no such blocks at all, and a newer pack beside an older agent_pack loses the short_notice measure the same change adds" },
    # The partition claim above was a label, not a guard: `_split_for` uses
    # the same comma/semicolon splitter as the genuinely multi-valued fields,
    # so a priority label or team name that happens to contain one silently
    # broke the sum `overlaps=no` promises. An old copy ships a priority or
    # lead-team total that quietly disagrees with the portfolio instead of
    # refusing to build.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "is declared in PARTITION_BREAKDOWN_FIELDS, which"; Why = "a partitioning field that splits into more than one value now raises, naming the field and the activity's tracking ID - an old copy writes the wrong total silently instead" },
    # "Activities in scope: 1,380" mixes what is already behind the pack's own
    # generation date with what is still ahead of it, and states neither. An
    # old copy has no HORIZON section, so the split a reader actually needs --
    # what has already happened vs. what is coming in the next 30 days -- is
    # left to be summed out of forty rows of the calendar by hand.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Planned to date"; Why = "the HORIZON section splits the portfolio at the pack's own generation date instead of leaving it to be summed out of the calendar" },
    # Portfolio overview answered "is the plan plausible" with an inventory
    # that never changed what anyone did. An old copy still ships
    # board-portfolio-overview.md and points the routing table at it, so an
    # agent asked where to intervene opens a board that cannot answer.
    # Agent Builder has no skill package, so its own file names and its own
    # prompt have to follow the same rename separately -- neither is read by
    # the other. An old copy still asks `write_builder_pack` for
    # board-portfolio-overview.md, which raises KeyError against the renamed
    # `dashboard_skill.BOARDS`, and its prompt still tells the agent to expect
    # a board this version no longer ships.
    # The checklist graded a question a counting one by searching only the two
    # prose files, from before 06-breakdowns.csv existed. Once lead_team
    # became a breakdown block, its top-team total was stated there outright,
    # and an old copy still called reading it a computation -- a checklist
    # result that passed for a reason it did not claim.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def _csv_text"; Why = "the checklist's haystack now includes 06-breakdowns.csv - an older copy grades a question a control's own answer as a counting question because it only ever searched the two prose files" },
    # A final review pass over the campaign activity overview. The priority
    # donut used to group by raw source text -- two vocabularies live in that
    # one column at once, so it plausibly drew six to ten alphabetised slices
    # against the chart rules' own five-segment cap. An old copy of any file
    # below still builds and still looks like a working board; it just draws
    # that wider donut, or lets a three-week-old pack claim its "next 30 days"
    # tile describes today, or leaves panel 2's Chart line silent about the
    # split, divider and peak marker its own footnote already promises.
    @{ Path = "pipeline\report\derive.py"; Marker = "There is deliberately no"; Why = "the level-collapsing helper is gone and the file records why - an older copy still offers a mapping onto four words the source never says, and the next caller uses it" },
    @{ Path = "pipeline\report\calendar_sheet.py"; Marker = "Priority is not here"; Why = "priority is ranked rather than looked up in a fixed list - an older copy carries a map of four bucket names nothing produces any more, and orders nothing while reading as though it did" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "The label IS the meaning"; Why = "the pack states the source priority label verbatim - an older copy answers in Critical/High/Medium/Low, a vocabulary the source system does not use and nobody can look up" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "let one activity count twice"; Why = "the overlap rule now says a partitioning block sums to the portfolio too, not only block=TOTAL" },

    # A lead team named after two disciplines carries a comma inside its own
    # name. The generic splitter read it as two teams, filed the activity under
    # both, and the guard then refused the whole pack rather than ship a block
    # that no longer sums to the portfolio -- a real run stopped on exactly
    # this. An old copy of any file below either refuses that run again or,
    # worse, splits the name and ships the wider total.
    @{ Path = "pipeline\report\derive.py"; Marker = "def split_semicolon"; Why = "the separator for every field whose one value may itself carry a comma - an older copy has no such splitter, so the fields below fall back to the comma-splitting one" },
    @{ Path = "pipeline\report\calendar_sheet.py"; Marker = "PARTITION_BREAKDOWN_FIELDS"; Why = "the partition claim and the separator that makes it true now live in one place - an older copy still splits a lead team's own comma and leaves agent_pack.py importing a name it does not have" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "a semicolon separates two values here"; Why = "the guard now fires on a real second value, not on punctuation, and its message says which character actually separates - an older copy sends the operator to edit a team name that was correct" },

    # The GEB member list reaches the agent pack. The blocks were already
    # split by the shared scope resolution -- what was missing is that every
    # prose file went on telling the agent no such split exists, and an agent
    # believes the prose over the data, because that is what the prose is for.
    # An old copy of any file below ships a pack whose figures and whose rules
    # contradict each other, which is worse than either state alone.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "GEB_RULE_SPLIT"; Why = "the leadership rule follows the run: with a member list the pack says the blocks separate the levels and names the list as the source, without one it keeps today's never-name-a-GEB-member wording - an older copy prints the second beside an executives_geb block and tells the agent the data in front of it cannot exist" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "a subset of GEB/GEB-1 involvement"; Why = "the summary states the GEB count as a named subset instead of an indented sub-row - an older copy leaves the pack without the figure the workbook prints, and indentation is exactly what a chunked read drops" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "GEB list entries never matched"; Why = "the pack reports how many list entries matched nothing, as the Data Quality sheet does - without it a typo in the list and a genuine GEB-1 person look identical, and both quietly land under GEB-1" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "never add the two"; Why = "the second delivery's prompt carries the same conditional rule as the first - an older copy hands Agent Builder a pack with split blocks and a rule forbidding their use, and the two deliveries then disagree about the same field" },
    @{ Path = "agentpack.ps1";                 Marker = ".\agentpack.ps1 -GebMembers"; Why = "the pack launcher documents the member-list flag it has always forwarded - an older copy leaves the operator with no way to learn that the agent pack can split the levels at all" },

    # The 2026-08-10 render of the overview drew one panel's heading, question,
    # donut and legend straight across the bar labels of the panel beside it,
    # left its own rectangle empty, and closed by routing the reader to a board
    # that does not exist. Both failures were instruction-shaped rather than
    # code-shaped: the layout rules were written to be checked by looking at
    # the finished image, on surfaces where the agent never sees it. An old
    # copy of any file below draws that image again and reports nothing wrong.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Cut the canvas into panel rectangles"; Why = "the layout rules are written as construction rules, and a panel's parts are placed against its own rectangle - an older copy states only that nothing may overlap, which is a property the agent cannot verify without seeing what it drew" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Cut the canvas into panel rectangles"; Why = "the same geometry on the surface with no skills - an older copy leaves this delivery with the check-it-afterwards wording the other one has already dropped" },

    # The scope footnote reached the Studio prompt eighteen minutes after the
    # Agent Builder prompt was cut from it, and eight later edits to that file
    # never picked it up. An old copy draws a board whose headline total is
    # larger than the workbook in the reader's hand, with nothing on the image
    # saying which of the two it is.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "includes M the report excludes"; Why = "an image stating a total prints its scope, on the surface where the checklist asking for it is a retrieved file rather than a loaded one - an older copy asks the question in `09-chart-standards.txt` and states the answer nowhere at all" },

    # The follow-up block is justified by a surface, not by the agent, and it
    # was copied here without the justification being asked again.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Agent Builder offers its own"; Why = "this prompt does not ask for three follow-up questions, because the surface already puts them under every answer - an older copy produces two competing sets on one turn, the model's and the surface's, and nothing says which the agent stands behind" },

    # The activity rows have carried communication_pack_cpid, the bare pack
    # number, since the pack was first exported -- communication_pack, the
    # name beside it, was mapped and lookup-parsed the whole time and simply
    # never written out. An old copy still shows only CP-100 in both
    # 05-activities.csv and the workbook's Activities sheet.
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "The name beside the number"; Why = "the activity rows gain a Pack column stating the pack's name, not only its CP-100 identifier - an older copy leaves a reader unable to ask about a pack by the name it actually has" },

    # The column-matching loop transform_packs renamed by was copied a second
    # time into check_pack_link.py's diagnostic, and the copy silently
    # disagreed with the original: it did not drop a lookup's #Id companion
    # and did not stop a second column from claiming an already-matched
    # label, so it reported both as "mapped" when transform_packs drops both.
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "resolve_pack_columns"; Why = "the pack column-matching rule, factored out of transform_packs so the pack-link diagnostic calls the ETL's own rule instead of a second copy that can drift from it - an older copy has no such function and the diagnostic reimplements the rule instead" },

    # The scoring half of the pack-link diagnostic, and the launcher an
    # operator runs it from without a terminal. An older copy prints only the
    # raw pack-column inventory and has no verdict, no exit-code contract and
    # no double-clickable entry point.
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "PACK_LINK_CANDIDATES"; Why = "the three columns scored against the pack list and the score() function that measures each - an older copy only lists the pack export's raw columns and cannot say which one is the real link" },
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "MIN_LINK_RATE"; Why = "the 80% floor a candidate must clear before the check exits 0 - an older copy has no floor and always exits 0 once the pack export is found, so a broken link would report as fine" },
    @{ Path = "packlink.ps1";                  Marker = "check_pack_link";                Why = "the launcher for that check - double-clickable via packlink.cmd" },

    # The diagnostic could not diagnose its own worst outcome: three
    # candidates at 0% printed activity-side identifiers and nothing to
    # compare them against, so "the exports do not link" and "CP-100 against
    # 100" looked identical to the person making the merge call.
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "pack list sample values"; Why = "the pack list's own identifiers are printed beside the activity-side samples - an older copy prints one side, and a zero for every candidate cannot be told from a format mismatch" },
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "Orphan IDs"; Why = "the orphan column is headed by what it counts, distinct identifiers - an older copy heads it `Orphan act.`, which reads as a row count and is compared against the activity total" },
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "from pipeline.report.packs import MIN_LINK_RATE"; Why = "the pre-merge gate and the runtime warning read one floor - an older copy carries its own 0.8 literal, so moving the report's floor leaves this check passing at a rate the run warns about, with both sides looking internally consistent" },

    # PACKS_COLUMN_MAP carried none of the pack form's own identity fields --
    # a pack could be sized and linked but never named. An old copy maps
    # `Name of communication pack`, `Tracking cluster`, `Category` and `End
    # date` to nothing, so the harmonised pack frame has no pack_name,
    # tracking_cluster, category or end_date column for a pack file to read.
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "The pack's own identity"; Why = "PACKS_COLUMN_MAP widened to map the pack's name, tracking cluster, category and end date - an older copy leaves all four unmapped, so the pack file cannot say what a pack is" },

    # load_packs() is the loader report_calendar.resolve_scope calls: it reads
    # the pack export through transform_packs, de-duplicates on cpid the same
    # way load_activities de-duplicates on tracking_id, and returns None (not
    # an empty frame, not an exception) when a machine has no pack export at
    # all. An old copy has no such function, so nothing can load the pack list
    # for the report path.
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "class PackLoad"; Why = "the pack loader load_packs() and its PackLoad return type - an older copy cannot load the pack export at all, so the report path has no pack list to build a scope from" },

    # Task 6 joins the pack list to the activities: build_scope now takes a
    # pack_load, marks each row's pack_known (Yes/No/blank) and carries the
    # pre-filter per-pack counts the pack file needs. An old copy has no
    # `packs`, `pack_link` or `pack_counts_all` on Scope, so nothing
    # downstream can read a link rate or a pack's activity count.
    @{ Path = "pipeline\report\data.py";       Marker = "pack_counts_all";              Why = "Scope carries the pack frame, the link result and the pre-filter per-pack counts - an older copy has none of the three, so a pack file cannot be built from the scope alone" },

    # The link rate is measured on the same rows the floor was set against.
    # An old copy computes it on the filtered frame at one of the two Scope
    # construction sites and on the unfiltered frame at the other, then
    # compares either to MIN_LINK_RATE - a warning that stays silent through
    # a real breakage whenever the filters keep the well-linked rows.
    @{ Path = "pipeline\report\data.py";       Marker = "for the same reason the floor"; Why = "pack_link is measured on the pre-filter frame, the population check_pack_link.py scores and MIN_LINK_RATE was established over - an older copy measures the normal path on in-scope rows only and compares that to the same floor" },

    # resolve_scope now loads the pack export itself and logs how well the
    # link column resolved, warning below the 80% floor. An old copy never
    # calls load_packs, so build_scope always receives pack_load=None and the
    # workbook run never reports a broken link even when one exists.
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "No pack export found"; Why = "resolve_scope loads the pack export and logs the link rate - an older copy never calls load_packs, so a broken pack link is never reported" },

    # 07-packs.csv: one row per pack in the list, including CP-200, the one
    # nothing points at. An old copy has no pack_rows() and never writes the
    # file, so "which packs have nothing planned" cannot be answered from the
    # pack at all -- the row would simply be missing rather than showing zero.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def pack_rows"; Why = "07-packs.csv gets one row per pack, with an activities_in_scope and an activities_total that can legitimately differ - an older copy has no pack file, so a pack with nothing planned is absent rather than a visible zero" },

    # The Copilot Studio skill archive now carries 07-packs.csv too, guarded
    # the same way the Agent Builder copy loop already is. An old copy writes
    # a hardcoded six-name tuple with zipfile.ZipFile.write, which raises
    # FileNotFoundError the moment a run has no pack export -- turning a
    # supported situation into a crash on exactly the machines that lack one.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "included only when"; Why = "the skill archive includes 07-packs.csv only when pack_dir actually has it - an older copy writes a fixed six-name tuple with zipfile.ZipFile.write, which raises FileNotFoundError for any run with no pack export" },

    # 08-reading-guide.txt, 09-chart-standards.txt, boards renumbered to
    # 10-12, and UPLOAD_DATA_FILES gaining agent_pack.PACKS_CSV_NAME so the
    # pack file sorts ahead of the rule documents in the uploaded folder.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "turn a missing optional input into a crash in"; Why = "the copy loop skips 07-packs.csv when no pack export was synced instead of crashing on a missing source file - an older copy has UPLOAD_DATA_FILES without the pack file at all, and the rule documents numbered one lower" },

    # 03-data-quality.txt's existing PACK COVERAGE section gains two figures
    # only a pack list can supply, once one exists. An old copy answers
    # neither question without opening 07-packs.csv and counting by hand.
    # Corrected from this line's first version, which put a second section
    # of the same name in 01-summary.txt -- a chunked read of either file
    # then saw an identical header and a shared "Distinct packs" row with no
    # way to tell which file it came from.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Packs with no activity in scope"; Why = "the data-quality file states how many listed packs nothing was planned against and how many activities point at a pack the list does not have - an older copy answers neither question without opening 07-packs.csv and counting by hand" },

    # Same fix, its own marker: distinguishes this version from the one that
    # briefly duplicated PACK COVERAGE into 01-summary.txt instead of
    # extending the section data_quality_text already had.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "is not restated here"; Why = "the two new pack-list figures sit in data_quality_text's own PACK COVERAGE section, beside Distinct packs, rather than in a second section of that name in the summary - two sections sharing a name and a first row would leave a chunked read unable to tell them apart" },

    # The glossary's Packs entry described a limitation the pack file removed
    # (no grouping dimension) rather than what a pack is. An old copy still
    # points a reader at "the Data Quality sheet" for pack coverage, which
    # is no longer where that reader would look first.
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "activities grouped around one"; Why = "the Packs glossary entry says what a pack is instead of naming a limitation the pack file already removed - an older copy sends a reader to the Data Quality sheet for coverage that 03-data-quality.txt and 07-packs.csv now state directly" },

    # A knowledge file cannot announce itself: retrieval answers a question,
    # it does not tell the agent which questions have a file waiting. Agent
    # Builder's prompt now points at 07-packs.csv in its own file list, and
    # its reading guide says how to join an activity row to that file. An
    # older copy ships the pack file but never tells the agent it is there.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "including those with nothing planned"; Why = "the prompt's file list names 07-packs.csv - an older copy is silent about the pack file even though it already ships in the upload folder, so the agent never retrieves it" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "worth reporting when it is common"; Why = "the reading guide explains the Pack ID join and that activities_in_scope = 0 is an answer, not a defect - an older copy has no Packs section, so an agent asked a pack's lead or objective has no file it knows to open" },

    # Same pointer, mirrored into the Studio skill with the fuller wording
    # this surface can afford - it has no character limit, unlike the prompt
    # above.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "how many activities sit in it"; Why = "SKILL.md's own file table names 07-packs.csv - an older copy ships the file in the skill archive but never mentions it in the skill text, so the agent never retrieves it" },

    # 00-README.txt is the human-readable table of contents, and it stopped at
    # 05-activities.csv one release after 06-breakdowns.csv taught exactly this
    # lesson: the files readme_text tells a reader to prefer had to move with
    # the new file, and none of them did on the first pass. Same miss, same
    # file, one entity later.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "PACKS_HEADER, pack_rows(scope, report_config)"; Why = "07-packs.csv is built only where a pack list was synced - an older copy has no pack file, so `which packs have nothing planned` has no answer" },

    # pack_known was put on the frame by packs.mark and carried out of it by
    # nothing, while the reading guide told the agent to treat pack_known = No
    # as a finding worth reporting. An old copy instructs the agent to filter
    # on a column no delivered file contains, which is answered from whatever
    # column does exist rather than reported as impossible.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "show_pack_known"; Why = "05-activities.csv carries pack_known wherever a pack list was joined - an older copy leaves the column in the frame only, so the agent is told to read a column no file it holds contains" },

    # SKILL.md is rendered for the archive being written rather than for the
    # packed case alone. An old copy ships one routing table on every machine:
    # on one with no pack export it names 07-packs.csv, which is not in the
    # archive, and counts six files where five shipped.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def skill_text"; Why = "the skill archive's SKILL.md follows the archive - an older copy routes a pack question to 07-packs.csv on a machine that has no pack export, and the agent answers the miss from whichever file looked closest" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "guard covers the pack file and nothing else"; Why = "only the optional pack file is guarded by exists() - an older copy guards all seven names, so a required file that failed to write produces a silently incomplete archive instead of an error" },

    # The same two corrections on the surface with no skills: the reading
    # guide follows the upload folder, the copy loop guards only the optional
    # name, and the pasted prompt - which cannot follow anything - says the
    # pack file is there only sometimes.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "def reading_guide_text"; Why = "08-reading-guide.txt drops its Packs section where no pack export was synced - an older copy explains 07-packs.csv and the pack_known column to an agent whose upload folder holds neither" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Present only where a pack list was synced"; Why = "the pasted prompt describes both states of the pack file - an older copy asserts it unconditionally, and a prompt is pasted once and left while the pack is rebuilt underneath it" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Only those names are guarded"; Why = "the knowledge set guards the optional files alone - an older copy guards all of them, so a required file lost upstream leaves a knowledge set that is quietly one file short" },

    # The upload set now lands in the agent's own folder in the same run. The
    # copy it replaces was done by hand, which is a step that can be skipped -
    # and a skipped copy is invisible, because the folder still looks full.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "def write_knowledge"; Why = "the knowledge files are written straight into the agent's own folder, each whole or not at all, summary last - an older copy writes them twice, once to upload and once to the agent, and a copy that falls behind answers this month's questions from last month's pack" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "MIRRORED_NAME"; Why = "the mirror removes the numbered files an earlier run left behind and touches nothing else - an older copy would leave a board under its old number beside the new one, both retrievable and both looking current" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "def resolve_agent_dir"; Why = "the run finds the agent folder by shape, reports an ambiguous match instead of guessing, and says how to name one - an older copy mirrors nowhere and gives the operator no line saying so" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "MIRROR_MISSING_EXIT"; Why = "a named agent folder that is not there ends the run with its own exit code - an older copy reports a run whose upload set went nowhere as clean" },
    @{ Path = "agentpack.ps1";                 Marker = "-AgentDir"; Why = "the launcher forwards the agent folder and its header says which files are mirrored and which never are - an older copy cannot pass one at all, so an operator with two candidate folders has no way to choose" },

    # Unlisted for a day, and the day cost a run: the pack column moved into a
    # module of its own, every report module imports it, and a machine without
    # it dies on `cannot import name packs` before the first CSV is read -
    # while this script reported every file it knew about as current.
    @{ Path = "pipeline\report\packs.py";      Marker = "PACK_LINK_COLUMN"; Why = "the module holding the measured pack-link column - a NEW file; without it report.cmd, agentpack.cmd and the daily refresh all fail to import, and the traceback names data.py rather than the file that is missing" },
    @{ Path = "pipeline\report\packs.py";      Marker = "MIN_LINK_RATE"; Why = "the floor under the link rate travels with the column - an older copy joins the pack list without ever saying the join went bad, and a badly joined 07-packs.csv looks exactly like a clean one" },
    # The pack column names were first taken from the form's documented field
    # labels rather than from an export. Three were wrong, and no test could
    # see it: the fixture was built from the same guess. A copy from before
    # this correction writes a 07-packs.csv whose Pack and Cluster columns are
    # empty in every row - the file that exists to name packs, naming none.
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "is a quotation of the export"; Why = "the pack map now quotes the export - Title is the pack name and the source misspells the cluster column, so an older copy leaves pack_name and tracking_cluster empty in every row while every test still passes" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "not carry it, and a header over permanently empty cells"; Why = "the pack file dropped its Category column because the export has none - an older copy prints a header over cells that are empty in every row, which reads as a distinction the data made" },
    @{ Path = "pipeline\report\packs.py";      Marker = "18,425 activities against 342 pack rows"; Why = "the link column is now measured rather than assumed, and the comment carries the run it was measured on - without it nobody can tell a chosen column from a guessed one, or know when the measurement is stale" },
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "MIN_PACK_REACH"; Why = "the second floor, on how much of the pack list a candidate answers for - an older copy cannot separate two candidates that both resolve every reference they carry, and stops to ask a human every time" },
    # An answer that lists rows by name reads well and cannot be acted on:
    # two activities can share a name, and none can be looked up in the
    # planning system from one. The rule and the column it points at have to
    # travel together - a prompt citing Cluster ID against a file that has no
    # such column sends the agent after something that is not there.
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "Cluster ID"; Why = "the activity rows now carry the cluster identifier the tracking ID already spells out - an older copy cannot cite it, and the prompt asks for it on every row it names" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Always cite the identifier"; Why = "the rule that every named activity, pack or cluster arrives with its identifier - an older copy answers in names alone, which is unusable once the conversation ends" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "Name a row, cite its identifier"; Why = "the same rule on the Studio surface - the two surfaces state it at different lengths, and a copy carrying neither answers in names" },
    # The pack now covers every year while the workbook keeps its window. The
    # three pieces have to travel together: the widening, the column that
    # marks what the workbook would have dropped, and the suppressed warning.
    # A copy with the widening and not the marking ships rows reading
    # in_report = Yes that the workbook never held.
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "The period goes too"; Why = "the pack drops the report period and report_exclusion picks it up - an older copy either answers only about the report year or, worse, claims out-of-year rows are in the workbook" },
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "unbounded_by_design"; Why = "the wide-calendar warning is suppressed where the unbounded span is the product working - an older copy prints an alarm on every agent-pack run, which is how an alarm stops being read on the workbook run too" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "unbounded_by_design=True"; Why = "the pack command declaring its widening deliberate - without it the run is indistinguishable from an operator who mistyped a year" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "every year, plus the deprioritised bucket"; Why = "the prompt now says the pack is wider in time as well as in scope - an older copy names two of the three ways it is wider, and the agent reconciles against a workbook on the wrong basis" },
    # The grain between one week and the whole period was missing, and its
    # absence was measured on the real agent: over two minutes and repeated
    # timeouts for one year-over-year comparison, because it had to sum fifty
    # week rows per value per year out of the calendar.
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "PERIODS_CSV_NAME"; Why = "the year, quarter and year-to-date rollups - an older copy makes the agent sum the week grain for every period comparison, which times out, and its year-to-date cut is whatever the model guesses" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "11-reading-guide.txt"; Why = "the rule documents moved up behind the new data file - an older copy uploads a folder whose numbering collides at 09 and whose prompt names files by the wrong number" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "PERIOD_BLOCKS"; Why = "which blocks are worth comparing over time - an older copy multiplies every country and every named person by every year and quarter, and the period file dwarfs the pack it belongs to" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "the planner audience's own recurring question"; Why = "channel is broken down at last - an older copy answers which channels are overused from nowhere, because the field appeared in no block of any file" },
    # Which dimensions the aggregate files carry has been decided by estimate
    # twice, and twice the estimate about these exports was wrong. This
    # measures it: cost per dimension in each file, beside coverage and
    # concentration, so value can be weighed against size instead of guessed.
    @{ Path = "pipeline\scripts\check_cardinality.py"; Marker = "CANDIDATES"; Why = "the tool that weighs a breakdown dimension's cost against its worth - a NEW file; without it cardinality.cmd fails outright and the decision goes back to estimating" },
    @{ Path = "cardinality.ps1";               Marker = "check_cardinality"; Why = "the launcher for that check - an operator with no PowerShell entry point cannot run it at all" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "before anyone decides to carry it"; Why = "period_rows takes an explicit block list so a dimension can be costed before it is adopted - an older copy can only measure what it already ships" },
    # The first decisions taken from measurement rather than estimate: country
    # and executives cost ~1,700 calendar rows each at 60% and 11% coverage,
    # and source_type and audience_band cost 118 and 464 period rows at full
    # coverage. Cheap axes in, expensive week-grain blocks out.
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "CALENDAR_SKIP_BLOCKS"; Why = "country and executives are no longer costed by the week - an older copy spends thousands of rows of the pack's largest file on two blocks nobody asks about weekly, and they compete with rows that say something" },
    @{ Path = "pipeline\report\calendar_sheet.py"; Marker = "All three are fields"; Why = "source_type partitions the portfolio - an older copy marks internal against external as overlapping, and a reader adding the two gets a number larger than the plan" },
    @{ Path = "pipeline\scripts\check_cardinality.py"; Marker = "was a real defect"; Why = "the cardinality check loads the GEB member list - an older copy passes None, so the leadership field never splits and the table reports no GEB block on a machine that has the list" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "the very expense the drop was meant to remove"; Why = "both split leadership blocks leave the calendar - an older copy drops only the combined field, which a run WITH a member list never produces, so the expensive block returns on exactly the machines that run this" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "at that base it is noise"; Why = "the glossary says the GEB base is small - an older copy lets the agent report a year-on-year move of a handful as a trend, on a field only a few percent of activities name" },
    # A render on 2026-08-12 broke rules the chart standards already carried:
    # a prose block ran through the tile row, bar labels left the plot. Those
    # rules are judgements about a finished image, on a surface where the
    # model never sees one. These three can be obeyed while drawing.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "coordinate you worked out yourself"; Why = "layout by a grid that reserves space, never by hand-computed positions - an older copy relies on rules that can only be checked after the image exists, on a surface where nobody can look" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "carries panels, not loose prose"; Why = "no free-growing prose block inside the canvas - an older copy draws findings into the image, where they have no fixed height, run into the panels below and arrive twice" },
    # Six test renders, 186 text collisions measured off the rendered artists.
    # 89 came from tile axes nobody turned off; three runs reported having
    # verified the layout programmatically and had walked only their own text.
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "never in a later tidying step"; Why = "a number tile drawn as an axes brings ticks and spines with it, straight across the caption - the single largest source of collisions measured, and an older copy does not mention it" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "Measure what the library drew"; Why = "the self-check has to include the artists the library added - an older copy lets a run report a verified layout after checking only the text it wrote itself, which is what three of six test renders did" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "panel a board declares"; Why = "the prose rule no longer forbids the read-out panel every board requires - an older copy contradicts its own board specs, and a run has to invent its way out of the conflict" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Superseded files are removed, and that half cannot be skipped"; Why = "the knowledge folder drops the previous numbering - an older copy leaves last run's reading guide and boards beside this run's, two of them the same rules under a number the prompt no longer names" },

    # One board stopped being drawn. Its markup is frozen and a tested renderer
    # produces the page byte for byte, so what the agent supplies for it is a
    # JSON object rather than a picture. An old copy of any file below has no
    # contract at all: the agent meets a board it is told to draw, draws it,
    # and the four revision rounds that reached a conformant page are spent
    # again on every run.
    #
    # The grain is the part an old copy gets silently wrong rather than
    # loudly. 08-periods.csv carries every measure at year grain and the
    # activity count alone at quarter grain, so a contract citing quarter for
    # a total and year for a share sets two periods side by side and prints
    # neither.
    @{ Path = "pipeline\report\dashboard_contract.py"; Marker = "CONTRACT_TEXT"; Why = "what the agent returns for the board that is rendered rather than drawn - a NEW file; without it dashboard_skill.py fails to import and no board archive is written at all" },
    @{ Path = "pipeline\report\dashboard_contract.py"; Marker = "One grain, one board"; Why = "every count on the board comes from year grain because the quarter grain carries the count alone - an older copy lets a quarterly total stand beside a yearly leadership share with nothing on the page saying they are different periods" },
    @{ Path = "pipeline\report\dashboard_skill.py"; Marker = "The one board you do not draw"; Why = "the index routes the campaign activity overview to its contract instead of to a panel list - an older copy sends an agent to draw a board whose markup is already frozen, and the drawn one is what the reader gets" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "CONTRACT_FILE_NAMES"; Why = "the contract ships as its own knowledge file on the surface with no skills - an older copy uploads only the drawn boards, and the one board that is rendered has nothing telling the agent what to return for it" },

    # The overview stopped existing twice. It was a drawn panel list and a
    # frozen template at once, which is two answers to one board name, and the
    # rendered one is the artefact - so the panel list is gone and the
    # catalogue routes that board to its contract. Still three boards, two
    # drawn and one rendered.
    #
    # The board is quarterly, and that is what moved the pack. Quarter grain
    # carried the activity count alone on the grounds that nothing asked by
    # quarter; a quarterly board asks. Three shares join it - measured at
    # 1.42x the periods file against 1.84x for all seven, on a surface that
    # retrieves rather than loads and has no budget to spare.
    #
    # An old copy of any file below is the dangerous state rather than the
    # broken one: it still draws the overview from a panel list that no longer
    # matches the rendered page, and cites quarter measures its own pack does
    # not write.
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Somebody asks now"; Why = "quarter grain carries the three shares a quarterly board reads, not the count alone - an older copy writes a pack whose quarter rows cannot fill the contract, and the agent either answers with a year figure or with nothing" },
    @{ Path = "pipeline\report\dashboard_skill.py"; Marker = "Still three boards"; Why = "the overview is routed to its contract and its drawn panel list is gone - an older copy offers both, so one board name has a drawn answer and a rendered one and nothing chooses between them" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "15-contract-campaign-activity-overview.txt"; Why = "the upload numbering follows the overview becoming a contract - an older copy delivers a drawn board file under a number the prompt no longer names, beside the contract that replaced it" },

    # The manifest covered what the pack run imports and nothing else, which
    # left the whole render path outside it. That was survivable while the
    # board was only ever built here; it is not now. A machine holding an old
    # template renders an old board, and its own golden file - stale in the
    # same checkout - agrees with it, so `--check` passes and says CURRENT.
    #
    # The drawn board is listed for the same reason and one more: it is the
    # artefact people are handed in a chat, where nothing carries a version.
    @{ Path = "pipeline\report\dashboard_render.py"; Marker = "activities_in_plan"; Why = "the board's targets and its derivations, with the volume card set against the plan rather than against rows read - an older copy renders a page whose limits are last quarter's, with nothing on the page saying which run it came from" },
    @{ Path = "pipeline\report\template_engine.py"; Marker = "no value for"; Why = "the substitution refuses an unfilled placeholder - an older copy is the one that ships the literal text of a placeholder to a management audience" },
    @{ Path = "pipeline\report\board_image.py"; Marker = "def collisions"; Why = "the drawn board measures its own text boxes rather than trusting its intentions - an older copy hands out a PNG with a sentence lying across a label, which is what twelve test renders produced before the check existed" },
    @{ Path = "pipeline\report\board_image.py"; Marker = "FONT_LADDER"; Why = "the face is resolved through an explicit ladder and reported - an older copy draws with whatever the machine happens to have and says nothing, so two people compare boards that never used the same font" },
    @{ Path = "pipeline\scripts\report_dashboard.py"; Marker = "--image is not available"; Why = "the launcher can draw as well as write, and refuses rather than falling back for a board with no raster renderer - an older copy has no --image at all" },

    # The drawing code ships to the agent. Measured first, then built on the
    # measurement: the sandbox reads knowledge files from /mnt/data, which is
    # its working directory, holds Pillow 12 and 23 DejaVu faces, and can put
    # an image it wrote into the chat. So the code is a file the agent reads
    # and runs, not twenty thousand characters it retypes.
    #
    # The bundle is assembled from the modules on every run rather than kept
    # as a copy, and the font ladder now prefers what the sandbox has over what
    # this machine has -- a ladder favouring the local face would give whoever
    # renders here a prettier board than the readers get.
    #
    # An old copy of any file below is the dangerous state: it ships a bundle
    # built from code that no longer matches the page, and nothing in a chat
    # carries a version for a reader to check.
    @{ Path = "pipeline\report\board_bundle.py"; Marker = "def build"; Why = "the drawing code assembled into one file the sandbox can exec - a NEW file; without it agent_builder.py fails to import and no delivery is written at all" },
    @{ Path = "pipeline\report\board_bundle.py"; Marker = "does not write pages"; Why = "the HTML renderer's helpers are stubbed to refuse inside the bundle - an older copy lets a call that cannot work surface later as a NameError about a template nobody shipped" },
    @{ Path = "pipeline\report\board_image.py"; Marker = "_DEJAVU_FEDORA"; Why = "the font ladder leads with the faces the agent's sandbox actually has, per weight rather than per index - an older copy prefers a local face, so the board rendered here is not the board a reader receives" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "BUNDLE_FILE_NAME"; Why = "the drawing code is delivered as a knowledge file beside the contract - an older copy uploads a contract telling the agent to run a file that was never sent" },
    @{ Path = "pipeline\report\dashboard_contract.py"; Marker = "_CONTRACT_TEMPLATE"; Why = "the contract says to run the shipped renderer rather than to draw, and names it from one place - an older copy asks for a JSON object and leaves the picture to whoever reads it" },

    # Real data, first contact. The board drew, and three things the sample had
    # never tested showed up at once: the lead-time tile read -367 days, the
    # renderer refused rather than fitting, and the agent -- given a refusal
    # and a reader waiting -- dropped four of seven teams to get an image out.
    #
    # The refusal was the worst of the three. Refusing does not stop a board
    # being produced; it moves the cutting to whoever holds the data, and that
    # cut leaves no mark on the finished picture. So the renderer fits now, and
    # where it cannot fit honestly it names what it left out.
    @{ Path = "pipeline\report\board_image.py"; Marker = "def fit_rows"; Why = "the panels fit whatever the period holds instead of refusing - an older copy hands a refusal to a caller who then trims the data silently, and the board says nothing about what left" },
    @{ Path = "pipeline\report\board_image.py"; Marker = "def clip_text"; Why = "a name too long for its column is clipped rather than run under the bars - the collision check compares text with text and a bar track is not text, so an older copy passes the check and covers the chart" },
    @{ Path = "pipeline\report\dashboard_render.py"; Marker = "measured backwards is not a lead time"; Why = "the lead-time tile is gone; the pack states a median over the whole plan and the plan is mostly past - an older copy prints a large negative number as a planning KPI" },
    @{ Path = "pipeline\dashboard\campaign-activity.template.html"; Marker = "repeat(3, 1fr)"; Why = "three tiles, the lead-time one having been removed rather than relabelled - an older copy leaves a fourth column whose figure nothing supplies" },
    @{ Path = "pipeline\report\dashboard_contract.py"; Marker = "the only whole-plan figure"; Why = "one stated exception rather than two - an older copy still asks the agent for a lead-time median the board no longer has a tile for" },

    # The renderer switched on the suffix from the day it was written and the
    # contract never said so, so an agent asked for a PDF had nothing to follow
    # and improvised. A capability nobody is told about is a capability nobody
    # has.
    @{ Path = "pipeline\report\dashboard_contract.py"; Marker = "If a PDF is asked for"; Why = "the contract names the PDF path and what to do when the surface refuses the attachment - an older copy documents only the PNG, and the agent invents its own answer for the other half of the request" },

    # Second contact with a real quarter, and the same class of fault twice
    # more. A team at 100% leadership involvement against a ceiling fixed at
    # 40% drew a bar two and a half times the height of its own plot, climbed
    # out of the panel and over the one above it; the source's own priority
    # labels ran off the legend. Neither is a collision between two pieces of
    # text, which is why nothing caught them: a bar is not text and a panel
    # edge is not a label.
    @{ Path = "pipeline\report\dashboard_render.py"; Marker = "No fixed ceiling for the leadership axis"; Why = "the leadership axis takes its ceiling from the data - an older copy draws any share above 40 percent outside its own panel, silently, in both the page and the picture" },
    @{ Path = "pipeline\report\board_image.py"; Marker = "a legend is a column too"; Why = "the priority legend is clipped to its column like the team names already were - an older copy prints the source's governance labels off the edge of the panel" },

    # The reference line was drawn under the bars, which held while the average
    # sat mid-plot and failed the moment it sat below every bar -- the ordinary
    # case, since a portfolio average is usually lower than the teams a panel
    # ranks. A real quarter put it at 14% against bars of 50 to 100 and it
    # disappeared completely.
    #
    # Beside it, a data fault that had been reported for weeks became a crash:
    # a split whose parts exceed their total drove the bar to a negative width,
    # and Pillow raises on that. A wrong-looking bar next to the complaint the
    # run already printed beats a stack trace where a board should be.
    @{ Path = "pipeline\report\board_image.py"; Marker = "def reference_line"; Why = "the average line is drawn over the bars on a white knockout - an older copy hides it behind them whenever the average is lower than the teams, which is most of the time" },
    @{ Path = "pipeline\report\dashboard_render.py"; Marker = "reach_internal_width"; Why = "the drawn width and the printed share are separate, so an inconsistent split renders instead of raising - an older copy turns a reported data fault into a crash" },
    @{ Path = "pipeline\dashboard\campaign-activity.template.html"; Marker = "reach_internal_width"; Why = "the page draws the split from the clamped width and prints the true share beside it - an older copy lays out a flex row from a percentage above 100 and reads as if the halves were reversed" },

    # The board carried two names -- one in the catalogue, another printed on
    # the page -- and the second one won every time, because it is the one a
    # reader sees. Renaming the contract renames the knowledge file that goes
    # into the agent, and that is the part this manifest cannot reach: the old
    # upload sits in the agent until somebody deletes it there, and until then
    # two contracts answer to one board and retrieval picks.
    @{ Path = "pipeline\report\dashboard_contract.py"; Marker = "contract-campaign-activity-overview.md"; Why = "one board, one name, and it is the one on the page - an older copy names the contract after the role, so the catalogue routes to a file the archive does not contain" },
    @{ Path = "pipeline\report\dashboard_skill.py"; Marker = "Campaign activity overview |"; Why = "the routing table names the board as the page titles it - an older copy sends a reader who asked for the name they were given to no row at all" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "15-contract-campaign-activity-overview.txt"; Why = "the upload is named after the board - an older copy writes the previous filename, and uploading it beside the one already in the agent leaves two contracts under one board name" },

    # The suite proves every board citation resolves; seed data can never say
    # whether it resolves to a figure worth a chart, because the seed has no
    # notion of executive involvement at all. Four of the leadership board's
    # five panels plot one column, so the difference between "nobody is
    # involved" and "nobody fills the field" is most of that board.
    @{ Path = "pipeline\scripts\check_board_fill.py"; Marker = "COUNTS_ABSENCE"; Why = "the fill check that separates the four causes of a zero - a NEW file; without it a board panel plotting an unfilled column is indistinguishable from one plotting a real finding" },
    @{ Path = "boardfill.ps1"; Marker = "check_board_fill"; Why = "the launcher for that check - double-clickable via boardfill.cmd" },

    # First contact with a real pack: fourteen of twenty-three panels read
    # "GONE - the pack has no 06-breakdowns.csv", which invites somebody to go
    # and fix boards that were correct. Every build writes that file, so its
    # absence dates the pack instead of faulting the board.
    @{ Path = "pipeline\scripts\check_board_fill.py"; Marker = "ALWAYS_WRITTEN"; Why = "a pack missing a file every build writes is reported as old rather than as a board citing something that does not exist - an older copy sends a reader to edit boards that are right, and says it fourteen times" },
    @{ Path = "pipeline\scripts\check_board_fill.py"; Marker = "def wrapped"; Why = "the report is broken to a console width - an older copy wraps at whatever width the window has, and the remedy paragraph reached its second reader with the middle of it outside the frame" },
    @{ Path = "pipeline\scripts\check_board_fill.py"; Marker = "def pack_date"; Why = "the report prints the pack generation date beside the path - without it a folder no build has written to since July is indistinguishable from this morning's, and the remedy names the wrong old copy" },

    # The whole three-run detour, in one line: the pack is read from wherever
    # the refresh copies it, and the folder a local build writes to keeps
    # whatever that build last left there. A leftover pack parses like any
    # other, so nothing in the report looks wrong while every verdict is about
    # a folder nobody writes to.
    @{ Path = "pipeline\scripts\check_board_fill.py"; Marker = "def pack_candidates"; Why = "the pack is looked for where the agent reads it, then where the build wrote, and only last in the checkout - an older copy always reads the checkout folder, which keeps whatever the last local build left there and parses exactly like this morning's" },
    @{ Path = "boardfill.ps1"; Marker = "CPLAN_AGENT_DIR"; Why = "the launcher names the variable agentpack.ps1 already uses for the mirror - an older copy sends a reader to the checkout folder with no hint that the pack they mean is elsewhere" },

    # A tracking ID always carries a pack segment, and a standalone activity's
    # is generic - the knowledge base says so, and the diagnostic did not. So
    # every activity without a pack was counted as a reference that failed to
    # resolve, and tracking_pack_id read 10%: the share of activities that have
    # a pack, printed where a reader looks for the share of references that
    # resolve. An older copy shows that 10% with nothing beside it, and the
    # column it belongs to is the one being considered as a replacement.
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "def generic_values"; Why = "the placeholder identifiers are measured and named, and the rate is reported again without them - an older copy counts every standalone activity as a failed reference, so a column that resolves every real reference it carries reads as a broken join" },
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "def classify"; Why = "a miss now says how it missed - cluster prefix, zero padding, a number two packs share, or nothing at all - and an older copy reports one flat total in which a repairable join and a dead identifier are the same number" },
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "def agreement"; Why = "where both columns name a pack they are compared - an older copy cannot see the one failure that matters, a fallback resolving to a pack the source system does not name, because every other figure it prints measures how much resolves and none whether it resolves correctly" },
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "CHAIN_COLUMN"; Why = "the fallback chain is scored beside the three real columns but kept out of select_winners - an older copy cannot say what a chain would buy, and one that scored it as a candidate would report a tie needing a human on every healthy export" },
    @{ Path = "packlink.ps1"; Marker = "-Detail"; Why = "the launcher forwards the flag that writes the per-identifier report to a file - an older copy cannot pass it, so the whole measurement has to be read off a console window on the machine that has the export and typed out by hand" },

    # The tracking ID's pack number, without the cluster prefix in front of it.
    # A candidate of its own: the live export carries the generic cluster over
    # real pack numbers, and every one of those rows is a pack that
    # cluster-and-number misses and the number alone finds. It costs the only
    # thing that told two packs with the same number apart, so the report
    # prints what it finds and what it can no longer distinguish together.
    @{ Path = "pipeline\scripts\check_pack_link.py"; Marker = "def number_join"; Why = "the pack number alone is scored as its own candidate, with the packs that share a number counted beside it - an older copy reports it only as a side category, and only where the number happens to belong to exactly one pack, so nobody can see what the variant would gain or cost" },

    # A pack is named twice on an activity: in the pack field, which someone
    # fills in and often does not, and in the first two segments of the
    # generated tracking ID. Only the first was ever counted, so a pack with a
    # hundred and ten activities carrying its number reported five - and no
    # delivered file held the columns that would have shown why.
    @{ Path = "pipeline\report\packs.py"; Marker = "TRACKING_LINK_COLUMN"; Why = "activities can be counted through the tracking ID's pack segment as well as the pack field - an older copy has one counting route, so a pack whose activities never had the field filled reports a size that is off by a factor of twenty" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "activities_by_tracking_id"; Why = "the pack file carries both counts and its identifier split into cluster prefix and pack number - an older copy states one count with nothing to compare it against, and the number a tracking ID carries sits inside a longer identifier that has to be taken apart by hand" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "Pack ID (tracking)"; Why = "the activity rows carry the pack the tracking ID names, beside the one the field names - an older copy exports only the field, so an activity whose pack is knowable from its tracking ID reads as belonging to no pack" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "How an activity gets its pack"; Why = "the reading guide states the rule that picked each activity's pack and which of the counts to quote - an older copy leaves an agent to pick one of several columns that can differ by a factor of twenty, and every answer looks defensible" },

    # The chain, on trial: the pack field where it names a pack, the tracking
    # ID's segment where it does not. One column now carries values from two
    # places, so the source travels beside it - a merged column that cannot be
    # taken apart turns "this pack has 110 activities" and "someone planned
    # 110 activities into this pack" into the same sentence.
    @{ Path = "pipeline\report\packs.py"; Marker = "def resolve"; Why = "the pack an activity belongs to is resolved through the field first and the tracking ID second, and only ever to a pack the list answers to - an older copy has no such column, so everything downstream reads the field alone" },
    @{ Path = "pipeline\report\data.py"; Marker = "Resolved first, before anything counts"; Why = "the resolved column is put on the frame before any count or filter runs - an older copy leaves the summary counting one population and the pack file another, and an agent reading both is handed a contradiction" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "activities_by_pack_field"; Why = "the pack file states the chain's count with both halves beside it - an older copy states one number with nothing to check it against, and the change of rule is invisible in the file itself" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "pack_cpid_used"; Why = "the activity rows carry the resolved pack, its source and the raw field - an older copy exports the field as `Pack ID`, so counting rows there lands on a different number than the pack file states" },
    @{ Path = "pipeline\report\metrics.py"; Marker = "packs.RESOLVED_COLUMN"; Why = "the summary counts activities with and without a pack through the resolved column - an older copy counts the field, and 01-summary.txt then contradicts 07-packs.csv on the same run" },

    # "What is on this week" was answered with half the list, twice, and the
    # pack is what made that the likely answer: every week-shaped column in it
    # labelled an activity by the week it STARTS in, so no file could say what
    # was RUNNING. An old copy of any file below still ships a pack whose only
    # honest answer to a question about a week is a filter over the largest
    # file in it -- which retrieval returns in fragments, so the list comes
    # back short without looking short.
    @{ Path = "pipeline\report\grid.py";     Marker = "def active_week_indices";        Why = "the grid can say which weeks a run touches, not only which week it starts in - without it the roster, the calendar's active column and Active weeks all fall back to the start week" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "_start_week";                 Why = "the column is called Start week, not ISO week - on a row that also carries End, the shorter name reads as 'the week this is on' and is what taught the filter that answered the question wrongly" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def roster_rows";               Why = "09-week-roster.csv answers 'what is on this week' by being read - an older copy has no such file, and the routing table sends the question back to the activities file" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def active_weeks_cell";         Why = "every week an activity runs through is a literal token on its row - while the week token sat only on rows starting that week, no rule written in prose could make a chunked read return an activity still running" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "'starting', 'active'"; Why = "the calendar counts what runs in a week beside what starts in it, and a week inside a long run finally has a row - an older copy calls one column `activities` and leaves the busy week looking empty" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "def anchor_lines";              Why = "the summary resolves the data date to an ISO week with its Monday and Sunday, and names the roster window - an older copy leaves 'this week' to calendar arithmetic the agent does in its head" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "Running on the data date";      Why = "the summary states how many activities are live on the data date - the three horizon buckets beside it all cut on the start date, and 'Planned to date' is the tile a reader takes for 'what is on'" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "OPTIONAL_DATA_FILES";        Why = "the second delivery copies the roster and tolerates its absence - an older copy either crashes on a pack without one or ships an upload folder missing the file its own prompt names" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "13-board-leadership-attention.txt"; Why = "the rule documents and the drawing code moved up behind 09-week-roster.csv - an older copy uploads a folder whose numbering collides at 09 and whose prompt names files by the wrong number" },
    @{ Path = "pipeline\report\board_bundle.py"; Marker = "DELIVERED_BUNDLE_NAME";       Why = "the delivered renderer is numbered in one place, which the contract and the upload both read - an older copy leaves the two naming it separately, and the contract sent the agent after a number the delivery had stopped writing" },
    @{ Path = "pipeline\report\dashboard_contract.py"; Marker = "board_bundle.DELIVERED_BUNDLE_NAME"; Why = "the contract names the renderer by the delivery's own constant - an older copy hardcodes a number that the next data file makes wrong, and a contract naming a missing file reads to the agent as a broken instruction" },
    @{ Path = "pipeline\mcp\queries.py";     Marker = "active_from";                     Why = "the overlap window is one named pair of arguments - an older copy can only express it as start_before AND end_after in that crossed pairing, which is the shape that kept being got wrong" },
    @{ Path = "pipeline\mcp\queries.py";     Marker = "count_mode";                      Why = "calendar_load counts what runs in a week as well as what starts in it, and says which - an older copy answers 'how busy is that week' with start dates only" },
    @{ Path = "pipeline\mcp\server.py";      Marker = "active_from";                     Why = "the overlap window reaches the tools an agent actually calls - an older copy accepts only the four bounds, so the right filter is unreachable from the surface" },
    @{ Path = "pipeline\mcp\domain.py";      Marker = "the obvious filter is not it";    Why = "the domain resource names the period trap before an agent answers - an older copy lists five traps and not the one that produced a confidently short list" },

    # The week roster held all four activities and the agent still answered
    # with one, naming the roster as its source: it had read a fragment, and a
    # fragment of that file looks exactly like the whole of it. No rule
    # forbidding the wrong file catches that, because the agent believes it
    # followed the rule. What catches it is a counted figure to hold the list
    # against. The same run also showed the time axis stopping at the last
    # START date, which silently dropped the tail of every long run.
    @{ Path = "pipeline\report\data.py";     Marker = "def _resolve_window(days, config, ends=())"; Why = "the time axis reaches the last day anything is still running - an older copy ends it at the last start date, so Active weeks, the calendar's active column and the roster all lose the tail of every long run without a trace" },
    @{ Path = "pipeline\report\agent_pack.py"; Marker = "count it against";              Why = "a week's list is checked against the counted total in 04-calendar.csv - an older copy leaves a partial read indistinguishable from a complete one, which is how a one-of-four answer arrived citing the right file" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Count a week's list against"; Why = "the second delivery carries the same self-check - without it the two agents answer one week two ways, and the compressed prompt is the copy nobody re-reads" },

    # A withdrawn column is invisible in the output that still carries it: the
    # workbook says nothing about which version built it, so an old copy keeps
    # printing the pair to the reader it was withdrawn from -- and this one
    # read as a planning figure while naming, half the time, a backfill.
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "Deliberately no min/max lead-time column"; Why = "the lead-time block lost the Min / max days pair; an old copy still prints two single activities per division, and a negative minimum - an activity entered after its own start date - reads as planning that started late rather than as a row typed in late" },
    @{ Path = "pipeline\report\metrics.py";     Marker = "No min/max here";                Why = "lead_time_stats stops computing the pair; an old copy still returns keys the sheet no longer writes, which is the state a half-copied update leaves behind" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "entered earlier, half later"; Why = "the Glossary defines the two figures the lead-time block is now read from, and names the backfill that lands in the short-notice count - an old copy leaves both columns undefined on the one block that just lost its spread" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "counts as not large"; Why = "the Glossary states which bands 'Large audience' means and that an unknown size is not one of them - an old copy leaves a reader taking a floor for a count, on a row that carries a share of the total beside it" },
    # The coming-up page: written by the daily refresh as its fourth step, and
    # by comingup.cmd on its own. Every file it needs is listed, because a
    # refresh that finds one missing skips the page without failing - so a
    # half-copied update shows up only as a page that stopped changing.
    @{ Path = "pipeline\report\data.py";      Marker = "missing_fields";                    Why = "each activity names which planning fields are blank - the coming-up drawer lists them, and an old copy has no such column, so the page cannot be built" },
    @{ Path = "pipeline\report\coming_up.py"; Marker = "Open-ended: a start and no end";                  Why = "the coming-up data object; packs over 8 weeks or without an end date are series" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = "_calendar_view";           Why = "renders the Week Ahead page: list and calendar views, and inlines the xlsx writer for the Excel export" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "function xlsxTitle"; Why = "the frozen Week Ahead page; list and calendar tabs, the one-pager print mode, and an Excel export with a title and filter line, print setup and wrapping columns" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "function renderChips"; Why = "the filters sit in a bar at the top: multi-select lists with counts, an Advanced row for division, region, lead team and channel, the active filters as removable chips, and a close cross at the top of the detail panel - an old copy still has the chip row under the four-week strip" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "Four shades, relative to the busiest day"; Why = "the next four weeks are one slim row of shaded days instead of four bar charts - an old copy still spends a screen third on the bars" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "function openAbout"; Why = "the notes on the data left the foot of the page for an About this data panel, with the caveat a reader needs under the title - an old copy still ends in two blocks of definitions" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "function fitSheet"; Why = "the One-pager prints its own executive sheet on A4 landscape - figures, what stands out, the week by day, the weeks after - and makes a busy week denser until it fits one page; an old copy prints the screen list shrunk" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "The foot says when the data is from and nothing more"; Why = "the one-pager foot no longer repeats the social posts caveat - an old copy still prints it" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "Only then does a second page follow"; Why = "a week too full for one page gets a second page with every activity, and the days on page 1 point to it - an old copy only counts what it left out" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "three pages is the limit, never a fourth"; Why = "the full list takes two pages at most, page 3 with its own head, and a still fuller week lists each day's most important activities - an old copy runs the list on without a head" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "What the page leaves out, a term and one short line each"; Why = "the About panel lists what is not visible as short term lines - an old copy has four long sentences" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "function savePdf"; Why = "One-pager PDF saves the PDF straight to the downloads, no print dialog; Alt-click opens the dialog - an old copy always opens the print dialog" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "No Print button: the One-pager PDF and the Excel export"; Why = "the header keeps two exports, One-pager PDF and Excel - an old copy still shows a Print button" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "The start time leads the names, quieter than they are"; Why = "the one-pager and the detail panel show each activity's start time - an old copy shows the date only" },
    @{ Path = "pipeline\report\coming_up.py"; Marker = "def _start_time"; Why = "each activity carries its start time - an old copy has none and the new page shows no times" },
    @{ Path = "pipeline\report\coming_up.py"; Marker = "def _zone_label"; Why = "the start time is shown as entered, with the time zone chosen for it (08:00 Abu Dhabi time) - an old copy writes Zurich behind every time" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "The place names the time zone, not where the activity is held"; Why = "the About panel says the place beside a time is its time zone - an old copy does not explain it" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = "The start time first: of everything on the grey line"; Why = "the start time leads each row's grey line - an old copy writes channel and team only" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "Who is on when, {{ focus_phrase }}"; Why = "the calendar tab says this week or next week, as the page shows - an old copy always says next week. Copy it together with coming_up_render.py" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = "Every label that names the focus week"; Why = "fills the week's name into the template - an old copy beside a new template stops on the unknown placeholder" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "The Monday comes from the strip"; Why = "the one-pager works for a week with nothing entered - in an old copy the button does nothing there" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "A double-barrelled name never breaks at its hyphen"; Why = "the one-pager moves a double-barrelled name to the next line whole - an old copy may break it after the hyphen" },
    @{ Path = "pipeline\studio\pdf.js";         Marker = "One ellipsis per cut line"; Why = "goes with the names kept whole in the template - an old copy can draw several ellipses on one shortened line" },
    @{ Path = "pipeline\studio\pdf.js";         Marker = "A word the browser broke over two lines"; Why = "a name broken at its hyphen is drawn line by line - an old copy draws it once, stretched wide and bold-looking across the column" },
    @{ Path = "pipeline\studio\pdf.js";         Marker = "draws laid-out HTML as a vector PDF"; Why = "the PDF writer behind One-pager PDF - without it the button falls back to the print dialog" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = "PDF_WRITER_PATH"; Why = "inlines pdf.js into the Week Ahead page - an old copy leaves a placeholder the new template needs" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = "one short line a term"; Why = "writes the not-visible notes as a term and a short line each - an old copy writes long sentences the new page cannot place" },
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "def _hidden_rows"; Why = "keeps dates and executives of non-public activities just long enough to count them - with an old copy the new data.py fails and the Week Ahead page is not built" },
    @{ Path = "pipeline\report\data.py"; Marker = "def _hidden_executives"; Why = "counts the non-public GEB/GEB-1 activities of the period - an old copy has no count and the new coming_up.py fails" },
    @{ Path = "pipeline\report\coming_up.py"; Marker = "scope.hidden_executives"; Why = "passes that count to the Week Ahead page - an old copy leaves the About panel with the general remark" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "{{ event_coverage }}"; Why = "the Pack term says in words how many activities belong to one - an old copy has no place for it" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "Activities in this pack"; Why = "the page says Pack where it said Event, and the social posts remark under the title is gone - an old copy still shows both" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = "The page calls a grouped pack"; Why = "writes Pack in the rows, the week totals and the calendar - an old copy mixes Event and Pack on one page" },
    @{ Path = "pipeline\report\week_ahead_tool.py"; Marker = "Pack / series"; Why = "the agent's table and Excel use the page's word Pack - an old copy still says Event" },
    @{ Path = "pipeline\scripts\report_coming_up.py"; Marker = "pack without a known span"; Why = "the refresh log says pack like the page - an old copy says event" },
    @{ Path = "pipeline\dashboard\coming-up.template.html"; Marker = "Shown there, but not counted"; Why = "Pack, Series and Supporting explained in one short sentence each - an old copy has the long explanations" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = "each shown as one row"; Why = "writes the short Pack sentence the new template expects - an old copy leaves half a sentence" },
    @{ Path = "pipeline\scripts\report_coming_up.py"; Marker = "pack has no end date";               Why = "exports in, WeekAhead.html out; the log names series packs, open-ended ones included" },
    @{ Path = "pipeline\scripts\report_dashboard.py"; Marker = '"coming-up"';               Why = "the coming-up board is registered, so --check covers it like every other board" },
    @{ Path = "pipeline\scripts\daily_refresh.py"; Marker = "could not be built";           Why = "the refresh writes the coming-up page as its fourth, never-fatal step and names comingup.cmd when it cannot - an old copy stops after the standalone export" },
    @{ Path = "refresh.ps1";                   Marker = "NoComingUp";                        Why = "refresh.cmd can skip the coming-up page; an old copy rejects the switch" },
    @{ Path = "comingup.ps1";                  Marker = "PYTHONIOENCODING";                  Why = "launcher for writing the coming-up page on its own; reads Python's output as UTF-8 - an old copy dies on the box-drawing input table on a default Windows Python" },
    @{ Path = "pipeline\studio\xlsx.js";       Marker = "pageSetUpPr";                       Why = "the xlsx writer the studio and the coming-up Excel export share; an old copy has no title lines, no print setup and no wrapping columns" },
    @{ Path = "comingup.cmd";                  Marker = "comingup.ps1";                      Why = "the double-click entry for the coming-up launcher - without it the .ps1 only opens in an editor on a locked-down machine" },
    # Week Ahead in the agent: the page's data ships as 10-week-ahead.csv, and a
    # stdlib-only tool (bundled from the three modules below) answers with the
    # page's rows as a chat table or the page's workbook. The daily refresh
    # rebuilds the pack as its fifth step. A half-copied update leaves the agent
    # pointing at a tool or a file the delivery does not write.
    @{ Path = "pipeline\report\week_frame.py";   Marker = "def focus_window";                 Why = "the week rule, in a stdlib-only module the agent's sandbox can run - a NEW file; without it coming_up.py fails to import and the page is not built" },
    @{ Path = "pipeline\report\week_frame.py";   Marker = "never the rest of it from today"; Why = "the focus week is always whole from its Monday, this week until Thursday and next week from Friday - an old copy starts it on the day of the refresh. Copy it together with coming_up.py and coming_up_render.py" },
    @{ Path = "pipeline\report\coming_up.py";    Marker = "always whole from"; Why = "goes with the whole focus week in week_frame.py - an old copy beside a new week_frame.py crashes on the dropped partial field" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = 'esc(f"Activities {phrase}")'; Why = "names the focus week this week or next week - an old copy beside a new coming_up.py crashes on the dropped partial field" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "is one whole week, Monday to Sunday"; Why = "tells the agent its default period is a whole week - an old copy says the rest of this week" },
    @{ Path = "pipeline\report\coming_up.py";    Marker = "from pipeline.report.week_frame import"; Why = "the week rule moved into week_frame.py - an old copy still defines its own, which the agent's tool cannot share" },
    @{ Path = "pipeline\report\coming_up_render.py"; Marker = "from pipeline.report.week_frame import"; Why = "dates and the stale-export threshold come from week_frame.py - an old copy keeps its own copies" },
    @{ Path = "pipeline\scripts\report_coming_up.py"; Marker = "def page_data";              Why = "the page's data loader, shared with the agent pack - an old copy has none and build_agent_pack.py fails to import" },
    @{ Path = "pipeline\report\xlsx_writer.py";  Marker = "Python twin";                      Why = "the workbook writer the agent's tool uses, byte for byte the browser's - a NEW file" },
    @{ Path = "pipeline\studio\xlsx.js";         Marker = "Python twin";                      Why = "names its Python twin and the test that holds them together" },
    @{ Path = "pipeline\report\week_ahead_data.py"; Marker = "def write_csv";                 Why = "writes 10-week-ahead.csv in the page's export order - a NEW file; without it build_agent_pack.py fails to import" },
    @{ Path = "pipeline\report\week_ahead_tool.py"; Marker = "def workbook";                  Why = "the agent's Week Ahead tool: filters, chat table, the page's workbook - a NEW file" },
    @{ Path = "pipeline\report\week_ahead_bundle.py"; Marker = "SimpleNamespace";             Why = "bundles the tool into 17-week-ahead-tool.txt for the sandbox - a NEW file; without it agent_builder.py fails to import" },
    @{ Path = "pipeline\report\agent_pack.py";   Marker = "WEEK_AHEAD_CSV_NAME";              Why = "names 10-week-ahead.csv - an old copy has no such name and agent_builder.py fails to import" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "WEEK_AHEAD_CONTRACT_TEXT";        Why = "delivers 10-week-ahead.csv, 16-week-ahead.txt and 17-week-ahead-tool.txt and routes leadership questions to them - an old copy uploads the old numbering and a prompt that knows no Week Ahead" },
    @{ Path = "pipeline\report\board_bundle.py"; Marker = '"18-board-draw.txt"';             Why = "the board bundle stays last behind the Week Ahead files - an old copy names 15-board-draw.txt, which the delivery no longer writes" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "def week_ahead_csv"; Why = "the run builds the Week Ahead data with the rest of the pack - an old copy delivers the tool with no data behind it" },
    @{ Path = "pipeline\scripts\daily_refresh.py"; Marker = "run_agent_pack_step";            Why = "the refresh rebuilds the agent pack as its fifth, never-fatal step - an old copy leaves the agent's next week as old as the last manual run" },
    @{ Path = "refresh.ps1";                     Marker = "NoAgentPack";                      Why = "refresh.cmd can skip the agent pack; an old copy rejects the switch" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "knowledge folder's sweep removes yesterday's file"; Why = "a failed Week Ahead step leaves no 10-week-ahead.csv in the agent's folder - an old copy ships yesterday's under today's summary" },
    # One copy of the agent's knowledge, and one output folder for every
    # delivery (2026-12-03). The pack is built in memory and written straight
    # into the agent's own folder; Input holds the exports alone; --out-dir or
    # CPLAN_OUT_DIR moves every delivery at once. Added as second markers, so
    # each file keeps every claim already made about it.
    @{ Path = "pipeline\scripts\process_cplan.py"; Marker = "def resolve_output_root"; Why = "the one rule for where deliveries go - an older copy has none and build_agent_pack.py and report_coming_up.py fail to import" },
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "out_option=True"; Why = "the pack shares the report's flags without its workbook --out - an older copy makes build_agent_pack.py crash on a conflicting --out" },
    @{ Path = "pipeline\report\week_ahead_data.py"; Marker = "def csv_text"; Why = "the Week Ahead CSV as text, so the pack is built before anything is written - an older copy has none and build_agent_pack.py crashes" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "def knowledge_target"; Why = "the agent folder, else a hand-upload folder, else nothing with exit 3 - an older copy writes the knowledge twice" },
    @{ Path = "pipeline\scripts\check_board_fill.py"; Marker = "resolve_output_root(create=False)"; Why = "the board check looks for the pack where the build now writes it - an older copy reads a pack folder nothing writes any more" },
    @{ Path = "pipeline\scripts\daily_refresh.py"; Marker = "run_agent_pack_step(args.out_dir)"; Why = "refresh --out-dir moves the coming-up page and the agent-builder files - an older copy rejects the flag" },
    @{ Path = "pipeline\scripts\report_coming_up.py"; Marker = "def resolve_page_dir(explicit=None, dashboard_dir=None)"; Why = "the page goes to the dashboard folder, else under the shared output folder - an older copy ignores CPLAN\dashboard and --out-dir" },
    @{ Path = "refresh.ps1"; Marker = "--out-dir"; Why = "refresh.cmd -OutDir moves every delivery - an older copy rejects the parameter" },
    @{ Path = "comingup.ps1"; Marker = "--out-dir"; Why = "comingup.cmd -OutDir moves the page - an older copy rejects the parameter" },
    # The dashboard folder: CPLAN\dashboard in the synced library, found like
    # CPLAN\agent, holds WeekAhead.html and the standalone studio. A half-copied
    # update writes the renamed page beside an old one nobody refreshes.
    @{ Path = "pipeline\scripts\synced_folders.py"; Marker = "def resolve_dashboard_dir"; Why = "finds CPLAN\dashboard the way the agent folder is found - a NEW file; without it the page, the studio export and build_agent_pack.py fail to import" },
    @{ Path = "pipeline\scripts\report_coming_up.py"; Marker = 'OUTPUT_NAME = "WeekAhead.html"'; Why = "the page is WeekAhead.html - an older copy writes CPLAN_coming-up.html" },
    @{ Path = "pipeline\scripts\build_studio_standalone.py"; Marker = "def default_out"; Why = "the standalone studio goes to the dashboard folder - an older copy leaves it in pipeline\output" },
    @{ Path = "pipeline\scripts\daily_refresh.py"; Marker = "build(database_url, default_out())"; Why = "the refresh writes the studio into the dashboard folder - an older copy writes it into the checkout" },
    @{ Path = "pipeline\scripts\build_agent_pack.py"; Marker = "find_synced_dirs(AGENT_DIR_TAIL, REPO_DIR)"; Why = "the agent folder is found by the same search as the dashboard folder" },
    @{ Path = "snapshot.ps1"; Marker = "Saved to : "; Why = "snapshot.cmd opens the file where the script wrote it - an older copy opens the checkout's stale copy" },
    @{ Path = "comingup.ps1"; Marker = "--dashboard-dir"; Why = "comingup.cmd -DashboardDir names the dashboard folder - an older copy rejects the parameter" },
    @{ Path = "refresh.ps1"; Marker = "CPLAN_DASHBOARD_DIR"; Why = "the refresh header names both library folders - an older copy still says coming-up page" },
    @{ Path = "agentpack.ps1"; Marker = "--skills"; Why = "agentpack.cmd -Skills builds the skill delivery on request - an older copy rejects the switch and builds it on every run" },
    @{ Path = ".gitignore"; Marker = "pipeline/output/skills/"; Why = "keeps the skill delivery and the coming-up page out of git on a machine without OneDrive - they carry production figures and the answer key" },
    @{ Path = "pipeline\report\agent_builder.py"; Marker = "Never map a role to a person";     Why = "the contract forbids turning a role into a person's name from outside knowledge, and README step 3 clears the old numbered files before uploading" },
    @{ Path = "pipeline\report\week_ahead_tool.py"; Marker = "Only supporting activities matched"; Why = "an event found only through a supporting activity says so, and no Excel offer is made for weeks the pack does not hold" },
    # The board level: the member list may mark people as BoD, and every
    # consumer of the GEB/GEB-1 split shows them as BoD instead of GEB-1. A
    # half-copied update files the Chairman under GEB-1 again, silently.
    @{ Path = "pipeline\report\membership.py";  Marker = "The email first, across every entry";                     Why = "the member list reads the optional level column (BoD) - an old copy files the Chairman under GEB-1" },
    @{ Path = "pipeline\report\config.py";      Marker = "def split_fields";                 Why = "names the board column once and decides the split columns" },
    @{ Path = "pipeline\report\data.py";        Marker = "executives_bod";                   Why = "derives the BoD column from the member list" },
    @{ Path = "pipeline\scripts\report_calendar.py"; Marker = "split_fields(members)";       Why = "the workbook gets a BoD block when the list names a board member" },
    @{ Path = "pipeline\report\calendar_sheet.py"; Marker = "EXECUTIVES_BOD";                Why = "the BoD block splits on the semicolon like the other people fields" },
    @{ Path = "pipeline\report\table_sheets.py"; Marker = "ACTIVITIES BY BOD MEMBER";           Why = "the Executive Summary names BoD involvement beside GEB involvement" },
    @{ Path = "pipeline\report\agent_pack.py";  Marker = "names the people the list names as GEB";                   Why = "the agent pack carries the BoD column and blocks, and explains them" },
    @{ Path = "pipeline\scripts\check_cardinality.py"; Marker = "EXECUTIVES_BOD, split_fields";     Why = "the cardinality check measures the BoD column too" }
)

Write-Host ""
Write-Host "=== CPLAN file check (manifest $manifestVersion) ===" -ForegroundColor Cyan
$stale = @()
$missingPackages = ""
$checkedPaths = @{}
foreach ($entry in $manifest) {
    $full = Join-Path $root $entry.Path
    $label = $entry.Path
    if (-not (Test-Path $full)) {
        if (-not $checkedPaths.ContainsKey($entry.Path)) {
            Write-Host ("  MISSING  {0}" -f $label) -ForegroundColor Red
            $stale += $entry.Path
            $checkedPaths[$entry.Path] = $true
        }
        continue
    }
    $hit = Select-String -Path $full -Pattern ([regex]::Escape($entry.Marker)) -Quiet
    if ($hit) {
        if (-not $checkedPaths.ContainsKey($entry.Path)) {
            Write-Host ("  OK       {0}" -f $label) -ForegroundColor Green
        }
    }
    else {
        Write-Host ("  STALE    {0}  (missing marker: {1} - {2})" -f $label, $entry.Marker, $entry.Why) -ForegroundColor Red
        if ($stale -notcontains $entry.Path) { $stale += $entry.Path }
    }
    $checkedPaths[$entry.Path] = $true
}

Write-Host ""
Write-Host "=== Python bytecode cache ===" -ForegroundColor Cyan
$caches = Get-ChildItem -Path $root -Recurse -Directory -Filter "__pycache__" -ErrorAction SilentlyContinue |
    Where-Object { $_.FullName -notlike "*\.venv\*" }
if ($caches) {
    $caches | Remove-Item -Recurse -Force -ErrorAction SilentlyContinue
    Write-Host ("  purged {0} __pycache__ folder(s) - stale bytecode cannot shadow the new files" -f $caches.Count) -ForegroundColor Green
}
else {
    Write-Host "  no __pycache__ folders found - nothing to purge" -ForegroundColor Green
}

Write-Host ""
Write-Host "=== Interpreter and environment ===" -ForegroundColor Cyan
$config = @{}
$configPath = Join-Path $root "cplan.config"
if (Test-Path $configPath) {
    foreach ($line in Get-Content $configPath) {
        $t = $line.Trim()
        if ($t -and -not $t.StartsWith("#") -and $t.Contains("=")) {
            $i = $t.IndexOf("="); $config[$t.Substring(0, $i).Trim()] = $t.Substring($i + 1).Trim()
        }
    }
}
$python = $null
if ($config.ContainsKey("PYTHON") -and $config["PYTHON"] -and (Test-Path $config["PYTHON"])) { $python = $config["PYTHON"] }
elseif ($env:CPLAN_PYTHON -and (Test-Path $env:CPLAN_PYTHON)) { $python = $env:CPLAN_PYTHON }
elseif ($env:VIRTUAL_ENV -and (Test-Path (Join-Path $env:VIRTUAL_ENV "Scripts\python.exe"))) { $python = Join-Path $env:VIRTUAL_ENV "Scripts\python.exe" }
elseif (Test-Path (Join-Path $root ".venv\Scripts\python.exe")) { $python = Join-Path $root ".venv\Scripts\python.exe" }

if ($python) {
    Write-Host ("  OK       interpreter: {0}" -f $python) -ForegroundColor Green
    Push-Location $root
    $env:PYTHONPATH = "."
    try {
        $probe = & $python -c "import pipeline.api.database as d; print('NEW' if hasattr(d, '_CREATE_NO_WINDOW') else 'OLD')" 2>&1
        if ("$probe".Trim() -eq "NEW") {
            Write-Host "  OK       Python loads the CURRENT database code (not stale bytecode)" -ForegroundColor Green
        }
        elseif ("$probe".Trim() -eq "OLD") {
            Write-Host "  STALE    Python imports an OLD pipeline.api.database - wrong directory or stale copy elsewhere" -ForegroundColor Red
            $stale += "pipeline\api\database.py"
        }
        else {
            Write-Host ("  WARN     import check failed: {0}" -f "$probe".Trim()) -ForegroundColor Yellow
        }
        # Every runtime import in pipeline/api/requirements.txt, probed in one
        # call. A missing package is as blocking as a stale file: setup.cmd's
        # schema step imports fastapi (via pipeline.api.app) and start.cmd needs
        # uvicorn, so reporting "all files current" without this check sends the
        # user straight into "No module named fastapi".
        $probeDeps = "import importlib.util as u; " +
            "mods=['fastapi','uvicorn','sqlalchemy','psycopg','pyarrow','pgserver','psutil','itsdangerous']; " +
            "print(','.join(m for m in mods if u.find_spec(m) is None))"
        $probeOut = & $python -c $probeDeps 2>&1
        $missing = "$probeOut".Trim()
        if ($missing -eq "") {
            Write-Host "  OK       all required packages installed (fastapi, uvicorn, sqlalchemy, psycopg, pyarrow, pgserver, psutil, itsdangerous)" -ForegroundColor Green
        }
        else {
            Write-Host ("  MISSING  packages: {0}" -f $missing) -ForegroundColor Red
            Write-Host  "           install them into THIS interpreter, then re-run check.cmd:" -ForegroundColor Yellow
            Write-Host ('             "{0}" -m pip install -r pipeline\api\requirements.txt' -f $python) -ForegroundColor Yellow
            $missingPackages = $missing
        }
    }
    finally { Pop-Location }
}
else {
    Write-Host "  WARN     no Python interpreter found (set PYTHON in cplan.config or CPLAN_PYTHON)" -ForegroundColor Yellow
}
if ([string]::IsNullOrEmpty($env:CPLAN_AUTH_SECRET)) {
    Write-Host "  INFO     CPLAN_AUTH_SECRET not set in THIS window (portal needs it; setup.cmd creates it)" -ForegroundColor Yellow
}
else {
    Write-Host "  OK       CPLAN_AUTH_SECRET is set" -ForegroundColor Green
}

Write-Host ""
if ($stale.Count -eq 0 -and -not $missingPackages) {
    # Deliberately no longer "setup.cmd (or start.cmd)": setup.cmd is the only
    # branch that re-applies the database schema, and an update can add objects
    # the servers refuse to start without (the login throttle did). Taking the
    # start.cmd shortcut after copying new files is how an installation ends up
    # with new code on an old database.
    Write-Host "RESULT: all files current. Run fix-db.cmd, then setup.cmd (it re-applies the schema," -ForegroundColor Green
    Write-Host "        which an update can require), then start.cmd." -ForegroundColor Green
}
else {
    if ($stale.Count -gt 0) {
        Write-Host ("RESULT: {0} file(s) outdated or missing. Download them, then run this check again:" -f $stale.Count) -ForegroundColor Red
        foreach ($path in ($stale | Select-Object -Unique)) {
            $url = "$rawBase/" + ($path -replace "\\", "/")
            Write-Host ("  {0}" -f $url) -ForegroundColor Yellow
        }
    }
    if ($missingPackages) {
        Write-Host ("RESULT: missing Python packages ({0}) - setup.cmd and start.cmd cannot run until they are installed (command above)." -f $missingPackages) -ForegroundColor Red
    }
}
