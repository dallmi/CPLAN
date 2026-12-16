// ================================================================== agent pack
/**
 * The agent's data files 01-10, built in the cloud (Office Script, run by Power Automate).
 *
 * A second implementation of pipeline/report/agent_pack.py and the scope it stands on.
 * Python stays the reference: tests/test_cloud_agent_pack.py runs both over the same
 * exports and requires the same files. This half stands on week-ahead.core.ts; the
 * generator puts the two together, with this `main` in place of the page's.
 *
 * Modes (the flow calls them in this order):
 *   probe     builds a small pack from made-up rows, through all the steps below
 *   start     the first characters of every export + the pack export -> `context`, what
 *             every later step needs to know about all files, `packs`, the pack list for
 *             the figures, and `details`, the same list for the Week Ahead
 *   reduce    one slice of one export -> `lines` (finished rows of 05), `index` (what
 *             the figures need of each row) and `week` (what the Week Ahead needs)
 *   figures   every `index` + the pack list -> files 01-04 and 06-09, the header of 05,
 *             and which lines of 05 are older copies and do not count
 *   week      every `week` + the pack list -> file 10
 *
 * 05 is the one file too large for a single call, so its rows are finished slice by
 * slice and the flow joins them. Its order is therefore the exports' own, where Python
 * sorts by last change; nothing reads a meaning from that order.
 *
 * The rules at the top of week-ahead.core.ts hold here too: no try...catch outside
 * `main`, no function that takes a function.
 */

interface PackResult {
  message: string;
  consumed: number;
  state: string;
  context: string;
  packs: string;
  details: string;
  lines: string;
  index: string;
  week: string;
  files: string;
  head: string;
  drop: string;
}

interface AgentTables {
  activityFields: string[][];
  packsHeader: string[];
  packFields: string[];
  calendarHeader: string[];
  breakdownHeader: string[];
  periodsHeader: string[];
  rosterHeader: string[];
  measures: string[];
  quarterMeasures: string[];
  tautological: { [block: string]: string[] };
  periodBlocks: string[];
  calendarSkipBlocks: string[];
  partitionFields: string[];
  splitFields: string[];
  semicolonFields: string[];
  breakdownFields: { [variant: string]: string[] };
  glossary: Values;
  describe: { [variant: string]: string[][] };
  periodLabel: string;
  regionOrder: string[];
  largeBands: string[];
  reportedFields: string[];
  maxListedWeeks: number;
  rosterBefore: number;
  rosterAhead: number;
  reportFrom: string;
  reportTo: string;
  excludePriorities: number[];
  excludeObjectives: string[];
  priorityWords: { [word: string]: number };
  weekAheadColumns: string[];
  names: Values;
}

//@@AGENT_TABLES@@

interface Context {
  present: string[];
  packNames: Values;
  packKeys: string[];
  withPacks: boolean;
}

interface PackRow { key: string; cells: string[]; }

// One visible row as `reduce` hands it to `figures`. Texts are positions in the slice's
// `texts`; days are counts since 1970. A row without a start date counts, but is in no file.
interface IndexRow {
  start: number | null;
  end: number | null;
  endsBefore: boolean;
  completeness: number;
  lead: number | null;
  band: number;
  division: number;
  group: number;
  country: number;
  executives: number;
  bod: number;
  geb: number;
  geb1: number;
  priority: number;
  team: number;
  channel: number;
  pack: number;
  field: number;
  tracking: number;
  blank: number;
  reason: number;
  members: number[];
  title: number;
}

interface IndexPart {
  part: string;
  source: string;
  last: boolean;
  hidden: number;
  texts: string[];
  // Every visible row by position. `figures` gets all slices in one call of 5 MB at most, so
  // the last change is in seconds from CHANGED_FROM and a row is one text (see packRow).
  ids: Cell[];
  modified: (number | null)[];
  rows: string[];
}

interface Entry {
  id: string;
  internal: boolean;
  archived: boolean;
  row: IndexRow;
  texts: string[];
}

interface Block { block: string; value: string; overlaps: string; entries: Entry[]; }

interface Grid { first: number; count: number; }

const REASONS = ["", "date window", "priority", "objectives"];
const NOT_SPECIFIED = "Not specified";
const EOL = "\r\n";
const CHANGED_FROM = 1600000000;

function main(
  workbook: ExcelScript.Workbook,
  mode: string = "probe",
  now: string = "",
  source: string = "",
  text: string = "",
  last: boolean = true,
  state: string = "",
  context: string = "",
  exportedAt: string = ""
): PackResult {
  const members = readMembers(workbook);
  try {
    if (mode === "probe") {
      selfCheck(members);
      const out = packResult("Agent pack: " + (members ? members.length + " entries in the member list."
        : "The workbook holds no member list.") + " Self-check passed (1). " + converted());
      return out;
    }
    if (mode === "start") {
      const out = startPack(text, context);
      return out;
    }
    if (mode === "reduce") {
      const out = reducePack(members, now, source, text, last, state, context, exportedAt);
      return out;
    }
    if (mode === "figures") {
      const out = figures(members, now, text, context);
      return out;
    }
    if (mode === "week") {
      const out = weekFile(members, now, text, context);
      return out;
    }
  } catch (error) {
    const raised = explained(mode, error as Error);
    throw new Error(raised.message + (mode === "probe" ? " " + converted() : ""));
  }
  throw new Error("Unknown mode: " + mode);
}

function packResult(message: string): PackResult {
  return { message: message, consumed: 0, state: "", context: "", packs: "", details: "", lines: "", index: "", week: "",
    files: "", head: "", drop: "" };
}

// ------------------------------------------------------------------ small helpers
function textOf(value: Cell): string {
  return value === null ? "" : value;
}

/** One CSV line as Python's csv module writes it. */
function csvLine(cells: (string | number)[]): string {
  return cells.map((cell) => {
    const text = String(cell);
    return /[",\r\n]/.test(text) ? '"' + text.replace(/"/g, '""') + '"' : text;
  }).join(",") + EOL;
}

function weekLabel(monday: number): string {
  return "W" + pad(isoWeekOf(monday), 2);
}

function isoWeekOf(monday: number): number {
  const year = yearOf(monday + 3);
  return Math.floor((monday + 3 - dayOf(year, 1, 1)) / 7) + 1;
}

function weekName(monday: number): string {
  return yearOf(monday + 3) + "-" + weekLabel(monday);
}

function mondayOf(day: number): number {
  return day - weekday(day);
}

function monthOf(day: number): number {
  return new Date(day * DAY_MS).getUTCMonth() + 1;
}

function quarterOf(day: number): number {
  return Math.floor((monthOf(day) - 1) / 3) + 1;
}

/** The last day of a run: an end before its start is read as a typo (ReportConfig.covers). */
function lastDay(start: number, end: number | null): number {
  return end === null ? start : Math.max(start, end);
}

/** "{:.0%}" */
function percent(part: number, total: number): string {
  return roundHalfEven(part / total * 100) + "%";
}

function splitSemicolon(value: string): string[] {
  return plain(value).split(";").map((part) => strip(part)).filter((part) => part !== "");
}

function executiveNames(value: string): string {
  return splitPeople(value).map((name) => personName(name)).join("; ");
}

function regionGroups(value: string): string {
  return joinedRegion(value, 0);
}

function variantOf(members: Member[] | null): string {
  if (members === null) return "none";
  return members.some((member) => member.level === "BoD") ? "board" : "split";
}

// ------------------------------------------------------------------ start
function startPack(heads: string, packText: string): PackResult {
  const given: { source: string; head: string }[] = JSON.parse(heads);
  const present = new Set<string>();
  for (const name of ["internal", "external"]) {
    if (!given.some((entry) => entry.source === name)) {
      throw new Error(name + ": no export found. The pack was not rebuilt.");
    }
  }
  for (const entry of given) {
    const body = entry.head.charCodeAt(0) === 0xfeff ? entry.head.substring(1) : entry.head;
    const first = parseCsv(body, detectDelimiter(body), false).records.shift();
    if (!first) throw new Error(entry.source + ": the header is longer than the piece that was read, or missing.");
    const columns = matchColumns(headerNames(first), TABLES.activityColumns);
    if (!columns.has("hide_from_public")) {
      throw new Error(entry.source + ": no 'hide from public' column. The export changed shape; refusing to guess " +
        "whether its rows may be published.");
    }
    columns.forEach((_index, name) => { present.add(name); });
  }
  const list = readPackList(packText);
  const context: Context = { present: [], packNames: {}, packKeys: [], withPacks: true };
  present.forEach((name) => { context.present.push(name); });
  for (const pack of list) {
    if (pack.key === "") continue;
    context.packNames[pack.key] = pack.cells[AGENT.packFields.indexOf("pack_name")];
    context.packKeys.push(pack.key);
  }
  const out = packResult(given.length + " exports, " + list.length + " packs" +
    (given.length < Object.keys(SOURCES).length ? ". WARNING: an archive is missing" : ""));
  out.context = JSON.stringify(context);
  out.packs = JSON.stringify(list);
  out.details = JSON.stringify(readPacks(packText));
  return out;
}

/** The pack list, newest first, one row per identifier; cells in the order of `packFields`. */
function readPackList(text: string): PackRow[] {
  const body = text.charCodeAt(0) === 0xfeff ? text.substring(1) : text;
  const records = parseCsv(body, detectDelimiter(body), true).records;
  const first = records.shift();
  const columns = matchColumns(first ? headerNames(first) : [], TABLES.packColumns);
  if (!columns.has("cpid")) {
    throw new Error("The pack list is missing or has no identifier column. The pack was not rebuilt.");
  }
  const order = sortedOrder(records.map((record) => {
    const modified = parseDate(cellOf(record, columns, "modified"));
    return [modified === null, modified === null ? 0 : -modified];
  }));
  const seen = new Set<string>();
  const rows: PackRow[] = [];
  for (const index of order) {
    const record = records[index];
    const id = textOf(cellOf(record, columns, "cpid"));
    if (seen.has(id)) continue;
    seen.add(id);
    const cells = AGENT.packFields.map((name) => {
      const raw = cellOf(record, columns, name);
      if (name === "start_date" || name === "end_date" || name === "launch_date") {
        const time = parseDate(raw);
        return time === null ? "" : iso(zurichDay(time));
      }
      const read = TABLES.packLookupColumns.indexOf(name) >= 0 ? parseLookup(raw, ", ") : raw;
      return textOf(name === "short_description" ? stripHtml(read) : read);
    });
    rows.push({ key: packKey(id), cells: cells });
  }
  return rows;
}

// ------------------------------------------------------------------ reduce
function onlyExcludedObjectives(value: string): boolean {
  const labels = splitMulti(value);
  return labels.length > 0 && AGENT.excludeObjectives.length > 0 && labels.every((label) =>
    AGENT.excludeObjectives.some((prefix) => label.toLowerCase().indexOf(prefix.toLowerCase()) === 0));
}

/** Why the distributed workbook leaves a row out, as a position in REASONS. */
function reportReason(start: number, end: number | null, priority: string, objectives: string): number {
  if (AGENT.reportFrom !== "" && lastDay(start, end) < dayFromIso(AGENT.reportFrom)) return 1;
  if (AGENT.reportTo !== "" && start > dayFromIso(AGENT.reportTo)) return 1;
  const number = priorityNumber(priority);
  if (number !== null && AGENT.excludePriorities.indexOf(number) >= 0) return 2;
  return onlyExcludedObjectives(objectives) ? 3 : 0;
}

/** The texts of one slice, each written once. */
function textAt(texts: string[], known: Map<string, number>, text: string): number {
  const found = known.get(text);
  if (found !== undefined) return found;
  texts.push(text);
  known.set(text, texts.length - 1);
  return texts.length - 1;
}

function reducePack(members: Member[] | null, now: string, source: string, text: string, last: boolean,
                    state: string, contextText: string, exportedAt: string): PackResult {
  const context: Context = JSON.parse(contextText);
  const saved: { page: string; number: number } = state === "" ? { page: "", number: 0 } : JSON.parse(state);
  const page = reduceSlice(now, source, text, last, saved.page, exportedAt);
  const weekPart: Part = JSON.parse(page.rows);
  const read: { delimiter: string; headers: string[] } = JSON.parse(page.state);

  // The same records a second time, now for every column the pack shows.
  let body = text;
  if (state === "" && body.charCodeAt(0) === 0xfeff) body = body.substring(1);
  const records = parseCsv(body, read.delimiter, last).records;
  if (state === "") records.shift();
  const columns = matchColumns(read.headers, TABLES.activityColumns);

  const present = new Set<string>(context.present);
  const known = new Set<string>(context.packKeys);
  const internal = SOURCES[source] === "internal";
  const archived = source !== SOURCES[source];
  const required = (internal ? TABLES.completenessInternal : TABLES.completenessCommon)
    .filter((name) => present.has(name));
  const monday = mondayOf(zurichDay(requireTime(now, "now")));
  const rosterFirst = monday - 7 * AGENT.rosterBefore;
  const rosterLast = monday + 7 * AGENT.rosterAhead + 6;
  const variant = variantOf(members);

  const part: IndexPart = {
    part: source + ":" + saved.number, source: source, last: last, hidden: weekPart.hidden,
    texts: [""], ids: [], modified: [], rows: []
  };
  const positions = new Map<string, number>();
  positions.set("", 0);
  const lines: { k: number; t: string }[] = [];
  for (const record of records) {
    if (isHidden(cleanCell(record, columns, "hide_from_public"))) continue;
    const at = part.ids.length;
    const id = cleanCell(record, columns, "tracking_id");
    part.ids.push(id);
    const changed = parseDate(cleanCell(record, columns, "modified"));
    part.modified.push(changed === null ? null : changed / 1000 - CHANGED_FROM);

    const segments = id === null ? [] : id.split("-");
    const trackingPack = segments.length >= 2 ? segments[0] + "-" + segments[1] : "";
    const field = shownText(record, columns, "communication_pack_cpid");
    const fieldKey = packKey(field);
    const trackingKey = packKey(trackingPack);
    let pack = "";
    let packSource = "";
    if (fieldKey !== "" && known.has(fieldKey)) {
      pack = fieldKey;
      packSource = "pack field";
    } else if (trackingKey !== "" && known.has(trackingKey)) {
      pack = trackingKey;
      packSource = "tracking ID";
    } else if (fieldKey !== "") {
      pack = fieldKey;
      packSource = "pack field";
    }
    // The two single routes are only ever counted for packs in the list.
    const packTexts = [textAt(part.texts, positions, pack),
      textAt(part.texts, positions, known.has(fieldKey) ? fieldKey : ""),
      textAt(part.texts, positions, known.has(trackingKey) ? trackingKey : "")];

    const startTimeOf = parseDate(cleanCell(record, columns, "start_date"));
    const endTimeOf = parseDate(cleanCell(record, columns, "end_date"));
    if (startTimeOf === null) {
      part.rows.push(packRow([null, packTexts[0]], []));
      continue;
    }
    const start = zurichDay(startTimeOf);
    const end = endTimeOf === null ? null : zurichDay(endTimeOf);
    const created = parseDate(cleanCell(record, columns, "created"));
    const lead = created === null ? null : Math.floor((startTimeOf - created) / DAY_MS);

    const values: Values = {};
    for (const name of ["channel", "priority", "lead", "lead_team", "target_audience", "business_division", "region",
      "campaign", "strategic_objectives", "communication_pack", "activity_name"]) {
      values[name] = shownText(record, columns, name);
    }
    const missing: string[] = [];
    for (const name of context.present) {
      const empty = name === "start_date" ? false : name === "end_date" ? end === null
        : name === "other_executives" ? isBlank(otherExecutives(record, columns))
          : isBlank(shownCell(record, columns, name));
      if (empty) missing.push(name);
    }
    const gaps = required.filter((name) => missing.indexOf(name) >= 0).length;
    values.completeness = String(required.length === 0 ? 100
      : roundHalfEven((required.length - gaps) / required.length * 100));

    const bodGeb = shownText(record, columns, "bod_geb");
    const people = splitPeople(bodGeb).map((name) => personName(name));
    const addresses = plain(parseEmails(stripHtml(cleanCell(record, columns, "bod_geb"))));
    const slots = addresses === "" ? [] : addresses.split(";");
    const emails = people.map((_name, i) => slots.length === people.length ? slots[i] : "");
    const levels = people.map((name, i) => members === null ? "" : levelOf(members, name, emails[i]));
    const matched: number[] = [];
    if (members !== null) {
      members.forEach((member, i) => {
        if (people.some((name, j) => (member.email !== "" && member.email === casefold(strip(emails[j]))) ||
            (member.name !== "" && member.name === normaliseName(name)))) matched.push(i);
      });
    }
    values.executives = people.join("; ");
    values._executives = people.length > 0 ? "Yes" : "No";
    values.executives_bod = people.filter((_name, i) => levels[i] === "BoD").join("; ");
    values.executives_geb = people.filter((_name, i) => levels[i] === "GEB").join("; ");
    values.executives_geb1 = people.filter((_name, i) => levels[i] === "GEB-1").join("; ");
    values.senior_executives = executiveNames(otherExecutives(record, columns));

    const band = audienceBand(shownText(record, columns, "audience"));
    values.audience_band = band;
    values.region_group = regionGroups(values.region);
    values.country = joinedRegion(values.region, 1);
    values.tracking_id = textOf(id);
    values.source_type = SOURCES[source];
    values.start_date = iso(start);
    values.end_date = end === null ? "" : iso(end);
    values.lead_time_days = lead === null ? "" : String(lead);
    values.is_archived = archived ? "True" : "False";
    values.tracking_cluster_id = segments.length ? segments[0] : "";
    values.tracking_pack_id = trackingPack;
    values.tracking_pack_number = segments.length >= 2 ? segments[1] : "";
    values.pack_cpid_used = pack;
    values.pack_source = packSource;
    values.pack_name_used = pack === "" ? "" : has(context.packNames, pack) ? context.packNames[pack]
      : values.communication_pack;
    values.communication_pack_cpid = field;
    values.pack_known = pack === "" ? "" : known.has(pack) ? "Yes" : "No";
    const startWeek = mondayOf(start);
    const endWeek = mondayOf(lastDay(start, end));
    const weeks = (endWeek - startWeek) / 7 + 1;
    values._start_week = weekName(startWeek);
    values._end_week = weekName(endWeek);
    if (weeks <= AGENT.maxListedWeeks) {
      const names: string[] = [];
      for (let week = startWeek; week <= endWeek; week += 7) names.push(weekName(week));
      values._active_weeks = names.join(" ");
    } else values._active_weeks = weekName(startWeek) + " to " + weekName(endWeek) + " (" + weeks + " weeks)";
    values._quarter_label = "Q" + quarterOf(startWeek + 3) + " " + yearOf(startWeek + 3);
    const reason = reportReason(start, end, values.priority, values.strategic_objectives);
    values.in_report = reason ? "No" : "Yes";
    values.report_exclusion = REASONS[reason];
    lines.push({ k: at, t: csvLine(activityColumns(variant).map((column) => values[column[0]])) });

    let blank = 0;
    AGENT.reportedFields.forEach((name, i) => { if (missing.indexOf(name) >= 0) blank += Math.pow(2, i); });
    const inRoster = start <= rosterLast && lastDay(start, end) >= rosterFirst;
    const put = [values.business_division, values.region_group, values.country, values.executives,
      values.executives_bod, values.executives_geb, values.executives_geb1, values.priority, values.lead_team,
      values.channel].map((value) => textAt(part.texts, positions, value));
    part.rows.push(packRow(([start, end, endTimeOf !== null && endTimeOf < startTimeOf ? 1 : 0, Number(values.completeness),
      lead, TABLES.bands.indexOf(band)] as (number | null)[]).concat(put).concat(packTexts)
      .concat([blank, reason, inRoster ? textAt(part.texts, positions, values.activity_name) : 0]), matched));
  }
  const out = packResult(page.message);
  out.consumed = page.consumed;
  out.state = JSON.stringify({ page: page.state, number: saved.number + 1 });
  out.index = JSON.stringify(part);
  out.week = page.rows;
  out.lines = JSON.stringify({ part: part.part, rows: lines });
  return out;
}

function otherExecutives(record: string[], columns: Map<string, number>): string {
  return textOf(parseLookup(stripHtml(cleanCell(record, columns, "other_executives")), "; "));
}

/** The columns of 05: field and header. The leadership split only where there is a list. */
function activityColumns(variant: string): string[][] {
  const columns = AGENT.activityFields.slice();
  if (variant === "board") columns.push(["executives_bod", "BoD members"]);
  if (variant !== "none") columns.push(["executives_geb", "GEB members"], ["executives_geb1", "GEB-1 members"]);
  columns.push(["pack_known", "pack_known"], ["in_report", "in_report"], ["report_exclusion", "report_exclusion"]);
  return columns;
}

// ------------------------------------------------------------------ figures
/** A row of the index as one short text: "" for null, "_" for 0, the member positions at the end. */
function packRow(row: (number | null)[], members: number[]): string {
  return row.map((value) => value === null ? "" : value === 0 ? "_" : String(value)).concat([members.join(" ")])
    .join(",").replace(/_,/g, "_");
}

function readRowOf(packed: string): IndexRow {
  const cells = packed.replace(/_/g, "0,").split(",");
  const row = cells.map((cell) => cell === "" ? null : Number(cell.split(" ")[0]));
  const n = (position: number): number => Number(row[position]);
  const bare = row[0] === null;
  return {
    start: bare ? null : n(0), end: bare || row[1] === null ? null : n(1), endsBefore: n(2) === 1,
    completeness: n(3), lead: row[4] === null ? null : n(4), band: n(5), division: n(6), group: n(7), country: n(8),
    executives: n(9), bod: n(10), geb: n(11), geb1: n(12), priority: n(13), team: n(14), channel: n(15),
    pack: bare ? n(1) : n(16), field: n(17), tracking: n(18), blank: n(19), reason: n(20), title: n(21),
    members: bare || cells[22] === "" ? [] : cells[22].split(" ").map((cell) => Number(cell))
  };
}

function fieldValue(entry: Entry, field: string): string {
  const row = entry.row;
  if (field === "source_type") return entry.internal ? "internal" : "external";
  const at = field === "business_division" ? row.division : field === "region_group" ? row.group
    : field === "country" ? row.country : field === "executives" ? row.executives
      : field === "executives_bod" ? row.bod : field === "executives_geb" ? row.geb
        : field === "executives_geb1" ? row.geb1 : field === "priority" ? row.priority
          : field === "lead_team" ? row.team : field === "channel" ? row.channel : -1;
  if (at < 0) throw new Error("The pack has no rule for the breakdown field " + field + ".");
  return entry.texts[at];
}

function bandName(row: IndexRow): string {
  return row.band < 0 ? TABLES.bandUnknown : TABLES.bands[row.band];
}

function priorityRank(value: string): number {
  const number = priorityNumber(value);
  if (number !== null) return Math.max(0, 5 - number);
  const word = plain(value).toLowerCase();
  return Object.prototype.hasOwnProperty.call(AGENT.priorityWords, word) ? AGENT.priorityWords[word] : 1;
}

function valueKey(field: string, name: string): Key[] {
  if (field === "priority") return [name === NOT_SPECIFIED, -priorityRank(name), name];
  if (field !== "region_group") return [name === NOT_SPECIFIED, name];
  const at = AGENT.regionOrder.indexOf(name);
  return [name === NOT_SPECIFIED, at < 0 ? AGENT.regionOrder.length : at, name];
}

/** The portfolio, the audience bands, then one group per breakdown field (iter_blocks). */
function blocksOf(entries: Entry[], fields: string[], present: string[]): Block[] {
  const blocks: Block[] = [{ block: "TOTAL", value: "all activities", overlaps: "no", entries: entries }];
  for (const band of TABLES.bands.concat([TABLES.bandUnknown])) {
    const mine = entries.filter((entry) => bandName(entry.row) === band);
    if (mine.length > 0) blocks.push({ block: "audience_band", value: band, overlaps: "no", entries: mine });
  }
  for (const field of fields) {
    if (["business_division", "priority", "lead_team", "channel"].indexOf(field) >= 0 && present.indexOf(field) < 0) {
      continue;
    }
    const partition = AGENT.partitionFields.indexOf(field) >= 0;
    const found = new Map<string, Entry[]>();
    const names: string[] = [];
    for (const entry of entries) {
      const value = fieldValue(entry, field);
      let mine = AGENT.semicolonFields.indexOf(field) >= 0 ? splitSemicolon(value) : splitMulti(value);
      if (mine.length === 0) {
        if (AGENT.splitFields.indexOf(field) >= 0) continue;
        mine = [NOT_SPECIFIED];
      }
      if (partition && mine.length > 1) {
        throw new Error(field + " names " + mine.length + " values on one activity, where the pack promises one. " +
          "The pack was not rebuilt; agentpack.cmd names the activity.");
      }
      for (const name of mine) {
        const list = found.get(name);
        if (list === undefined) {
          found.set(name, [entry]);
          names.push(name);
        } else list.push(entry);
      }
    }
    for (const index of sortedOrder(names.map((name) => valueKey(field, name)))) {
      blocks.push({ block: field, value: names[index], overlaps: partition ? "no" : "yes",
        entries: found.get(names[index]) || [] });
    }
  }
  return blocks;
}

function numbersUp(values: number[]): number[] {
  return values.slice().sort((a, b) => a - b);
}

function median(values: number[]): number {
  const sorted = numbersUp(values);
  const middle = Math.floor(sorted.length / 2);
  return sorted.length % 2 === 1 ? sorted[middle] : (sorted[middle - 1] + sorted[middle]) / 2;
}

/** The figures of a block, in the order of `measures`. */
function measuresOf(entries: Entry[]): number[] {
  return [
    entries.length,
    entries.filter((e) => e.row.executives !== 0).length,
    entries.filter((e) => AGENT.largeBands.indexOf(bandName(e.row)) >= 0).length,
    entries.filter((e) => e.row.pack === 0).length,
    entries.filter((e) => e.row.band < 0).length,
    Math.floor(median(entries.map((e) => e.row.completeness))),
    entries.filter((e) => e.row.lead !== null && e.row.lead < TABLES.shortNoticeDays).length
  ];
}

function suppressed(block: string): string[] {
  return Object.prototype.hasOwnProperty.call(AGENT.tautological, block) ? AGENT.tautological[block] : [];
}

function calendarCsv(blocks: Block[], grid: Grid): string {
  const out = [csvLine(AGENT.calendarHeader)];
  for (const block of blocks) {
    if (AGENT.calendarSkipBlocks.indexOf(block.block) >= 0) continue;
    const starting: number[] = [];
    const active: number[] = [];
    for (let i = 0; i < grid.count; i++) {
      starting.push(0);
      active.push(0);
    }
    for (const entry of block.entries) {
      const start = Number(entry.row.start);
      const first = (mondayOf(start) - grid.first) / 7;
      const final = (mondayOf(lastDay(start, entry.row.end)) - grid.first) / 7;
      starting[first]++;
      for (let i = first; i <= final; i++) active[i]++;
    }
    for (let i = 0; i < grid.count; i++) {
      if (starting[i] === 0 && active[i] === 0) continue;
      const monday = grid.first + 7 * i;
      out.push(csvLine([block.block, block.value, block.overlaps, yearOf(monday + 3), weekLabel(monday), iso(monday),
        starting[i], active[i]]));
    }
  }
  return out.join("");
}

function breakdownCsv(blocks: Block[]): string {
  const out = [csvLine(AGENT.breakdownHeader)];
  for (const block of blocks) {
    const hide = suppressed(block.block);
    measuresOf(block.entries).forEach((figure, i) => {
      if (hide.indexOf(AGENT.measures[i]) >= 0) return;
      out.push(csvLine([block.block, block.value, block.overlaps, AGENT.measures[i], figure]));
    });
  }
  return out.join("");
}

function periodLines(block: Block, grain: string, period: string, entries: Entry[], measures: string[],
                     zeroWhenEmpty: boolean): string {
  const hide = suppressed(block.block);
  const start = [block.block, block.value, block.overlaps, grain, period];
  if (entries.length === 0) {
    return zeroWhenEmpty && hide.indexOf("activities") < 0
      ? csvLine((start as (string | number)[]).concat(["activities", 0])) : "";
  }
  const figuresOfPeriod = measuresOf(entries);
  return AGENT.measures.map((measure, i) => hide.indexOf(measure) >= 0 || measures.indexOf(measure) < 0 ? ""
    : csvLine((start as (string | number)[]).concat([measure, figuresOfPeriod[i]]))).join("");
}

function grouped(entries: Entry[], byQuarter: boolean): { names: string[]; lists: Map<string, Entry[]> } {
  const lists = new Map<string, Entry[]>();
  const names: string[] = [];
  for (const entry of entries) {
    const day = Number(entry.row.start);
    const name = yearOf(day) + (byQuarter ? "-Q" + quarterOf(day) : "");
    const list = lists.get(name);
    if (list === undefined) {
      lists.set(name, [entry]);
      names.push(name);
    } else list.push(entry);
  }
  return { names: names.sort((a, b) => compareText(a, b)), lists: lists };
}

function periodsCsv(blocks: Block[], today: number): string {
  const out = [csvLine(AGENT.periodsHeader)];
  const cut = monthOf(today) * 100 + dateNumber(today);
  for (const block of blocks) {
    if (AGENT.periodBlocks.indexOf(block.block) < 0) continue;
    const years = grouped(block.entries, false);
    for (const name of years.names) {
      out.push(periodLines(block, "year", name, years.lists.get(name) || [], AGENT.measures, false));
    }
    const quarters = grouped(block.entries, true);
    for (const name of quarters.names) {
      out.push(periodLines(block, "quarter", name, quarters.lists.get(name) || [], AGENT.quarterMeasures, false));
    }
    for (const year of [yearOf(today), yearOf(today) - 1]) {
      const mine = block.entries.filter((entry) => {
        const day = Number(entry.row.start);
        return yearOf(day) === year && monthOf(day) * 100 + dateNumber(day) <= cut;
      });
      out.push(periodLines(block, "ytd", year + " YTD", mine, AGENT.measures, true));
    }
  }
  return out.join("");
}

/** First and last Monday of the roster inside the grid; null when the two do not meet. */
function rosterSpan(grid: Grid, today: number): number[] | null {
  const monday = mondayOf(today);
  const first = Math.max(grid.first, monday - 7 * AGENT.rosterBefore);
  const final = Math.min(grid.first + 7 * (grid.count - 1), monday + 7 * AGENT.rosterAhead);
  return first <= final ? [first, final] : null;
}

function rosterCsv(entries: Entry[], span: number[] | null): string {
  if (span === null) return "";
  const keys: Key[][] = [];
  const lines: string[] = [];
  for (const entry of entries) {
    const row = entry.row;
    const start = Number(row.start);
    const final = Math.min(mondayOf(lastDay(start, row.end)), span[1]);
    for (let monday = Math.max(mondayOf(start), span[0]); monday <= final; monday += 7) {
      keys.push([yearOf(monday + 3), weekLabel(monday), iso(start), entry.id]);
      lines.push(csvLine([yearOf(monday + 3), weekLabel(monday), iso(monday), iso(monday + 6),
        monday === mondayOf(start) ? "yes" : "no", entry.id, entry.texts[row.title], entry.texts[row.channel],
        entry.texts[row.priority], iso(start), row.end === null ? "" : iso(row.end), entry.texts[row.team],
        entry.texts[row.pack]]));
    }
  }
  if (lines.length === 0) return "";
  return csvLine(AGENT.rosterHeader) + sortedOrder(keys).map((index) => lines[index]).join("");
}

/** Activities per known pack, through one of the three identifiers of a row. */
function packCounts(entries: Entry[], which: string, known: Set<string>): Map<string, number> {
  const counts = new Map<string, number>();
  for (const entry of entries) {
    const row = entry.row;
    const key = entry.texts[which === "pack" ? row.pack : which === "field" ? row.field : row.tracking];
    if (key !== "" && known.has(key)) counts.set(key, (counts.get(key) || 0) + 1);
  }
  return counts;
}

function packsCsv(list: PackRow[], entries: Entry[], all: Entry[], known: Set<string>): string {
  const inScope = packCounts(entries, "pack", known);
  const overall = packCounts(all, "pack", known);
  const byField = packCounts(entries, "field", known);
  const byTracking = packCounts(entries, "tracking", known);
  const reported = new Set<string>();
  for (const entry of entries) if (entry.row.reason === 0) reported.add(entry.texts[entry.row.field]);
  const out = [csvLine(AGENT.packsHeader)];
  for (const pack of list) {
    const id = pack.cells[0];
    const at = id.lastIndexOf("-");
    const number = id.substring(at + 1);
    const cells: (string | number)[] = [id, at < 0 ? "" : id.substring(0, at), number || id];
    out.push(csvLine(cells.concat(pack.cells.slice(1)).concat([inScope.get(pack.key) || 0, overall.get(pack.key) || 0,
      byField.get(pack.key) || 0, byTracking.get(pack.key) || 0,
      pack.key !== "" && reported.has(pack.key) ? "Yes" : "No"])));
  }
  return out.join("");
}

function section(title: string): string[] {
  let rule = "";
  while (rule.length < title.length) rule += "-";
  return ["", title, rule];
}

function packSizes(entries: Entry[]): number[] {
  const sizes = new Map<string, number>();
  for (const entry of entries) {
    const key = entry.texts[entry.row.pack];
    if (key !== "") sizes.set(key, (sizes.get(key) || 0) + 1);
  }
  const counts: number[] = [];
  sizes.forEach((count) => { counts.push(count); });
  return counts;
}

function qualityText(entries: Entry[], context: Context, list: PackRow[], known: Set<string>, duplicates: number,
                     hidden: number, members: Member[] | null): string {
  const total = entries.length;
  const lines = ["CPLAN REPORT - DATA QUALITY", "", "Period covered: " + AGENT.periodLabel + "."]
    .concat(section("FIELD COMPLETENESS")).concat(["  field | filled | missing | % missing"]);
  AGENT.reportedFields.forEach((name, i) => {
    if (context.present.indexOf(name) < 0) return;
    const missing = entries.filter((entry) => Math.floor(entry.row.blank / Math.pow(2, i)) % 2 === 1).length;
    lines.push("  " + name + " | " + (total - missing) + " | " + missing + " | " + percent(missing, total));
  });
  const without = entries.filter((entry) => entry.row.pack === 0).length;
  const sizes = packSizes(entries);
  const inScope = packCounts(entries, "field", known);
  const unmatched = entries.filter((entry) => {
    const key = entry.texts[entry.row.pack];
    return key !== "" && !known.has(key);
  }).length;
  const counted = (label: string, count: number): string => "  " + label + " | " + count;
  return lines.concat(section("PACK COVERAGE")).concat(["  measure | count",
    counted("With a pack link", total - without), counted("Without a pack link", without),
    counted("Distinct packs", sizes.length),
    counted("Packs holding one activity", sizes.filter((size) => size === 1).length),
    counted("Packs holding 2-10", sizes.filter((size) => size >= 2 && size <= 10).length),
    counted("Packs holding 11-50", sizes.filter((size) => size >= 11 && size <= 50).length),
    counted("Packs holding more than 50", sizes.filter((size) => size > 50).length),
    counted("Largest pack", sizes.reduce((most, size) => Math.max(most, size), 0)),
    counted("Packs in the list", list.length),
    counted("Packs with no activity in scope", list.filter((pack) => !inScope.get(pack.key)).length),
    counted("Activities whose pack is not in the list", unmatched)
  ]).concat(section("RECORD ANOMALIES")).concat(["  anomaly | count",
    counted("End date before start date", entries.filter((entry) => entry.row.endsBefore).length),
    counted("Missing end date", entries.filter((entry) => entry.row.end === null).length),
    counted("Blank tracking ID (after de-duplication)", entries.filter((entry) => isBlank(entry.id)).length),
    counted("Duplicate tracking IDs removed on load", duplicates),
    counted("Hidden activities excluded on load", hidden),
    counted("Archived", entries.filter((entry) => entry.archived).length)
  ]).concat(members === null ? [] : section("GEB LIST").concat(["  measure | count",
    counted("GEB list entries", members.length),
    counted("GEB list entries never matched", members.filter((_member, i) =>
      !entries.some((entry) => entry.row.members.indexOf(i) >= 0)).length)])).concat([""]).join(EOL);
}

function glossaryText(variant: string, present: string[]): string {
  const skipped = TABLES.completenessInternal.filter((name) => present.indexOf(name) < 0)
    .sort((a, b) => compareText(a, b));
  const text = AGENT.glossary[variant];
  const marker = "\n\nRULES THE WORKBOOK STATES ONLY BY LAYOUT\n";
  const at = text.indexOf(marker);
  if (at < 0) throw new Error("The glossary lost its rules section.");
  const extra = skipped.length === 0 ? "" : "\n\nFIELDS NOT IN THIS EXPORT\n------------------------" +
    skipped.map((name) => "\n  " + name + ": not in the export, so not counted.").join("");
  return (text.substring(0, at) + extra + text.substring(at)).split("\n").join(EOL);
}

function summaryText(entries: Entry[], rowsRead: number, hidden: number, grid: Grid, today: number,
                     span: number[] | null, variant: string): string {
  const total = entries.length;
  const count = (test: boolean[]): number => test.filter((hit) => hit).length;
  const lines = ["CPLAN REPORT - EXECUTIVE SUMMARY", "",
    "Period covered: " + AGENT.periodLabel + ". Every figure is a count of activities.", "",
    "Data as of " + iso(today) + " (CPLAN pack generation date). Activities entered in the source system after " +
      "that date are not represented here.",
    "", "Scope is a hard filter. An activity that fails any criterion in REPORT below is absent from every figure in " +
      "this pack, so a question about a date outside the period is OUT OF SCOPE -- not zero."];
  if (hidden > 0) {
    lines.push("", "This pack is not the whole plan. " + hidden + " activity row(s) were excluded before it was built, " +
      "because the source marks them as not for general circulation. They are absent from every count, every calendar " +
      "and every list here, and you cannot retrieve them -- their titles, dates and owners are in no file you have. " +
      "Never describe this data as complete or exhaustive, and when a total carries the answer, say that " + hidden +
      " more exist that this pack cannot see.");
  }
  const reasons = [0, 0, 0, 0];
  for (const entry of entries) reasons[entry.row.reason]++;
  lines.push("", "THIS PACK IS WIDER THAN THE DISTRIBUTED WORKBOOK. The workbook plans, and leaves out what nobody " +
    "plans against; this pack answers questions, and leaves it in. The workbook does not contain " +
    (total - reasons[0]) + " of the activities counted here.");
  if (total > reasons[0]) {
    lines.push("");
    for (const name of REASONS.slice(1).sort((a, b) => compareText(a, b))) {
      const n = reasons[REASONS.indexOf(name)];
      if (n > 0) lines.push("  Kept here, dropped by the workbook - " + name + ": " + n);
    }
  }
  lines.push("", "Every row in the activities file carries `in_report` (Yes/No) and `report_exclusion`. Counting only " +
    "`in_report = Yes` reproduces the workbook's figures exactly. Quote the full count unless the question is about " +
    "the workbook, and say which of the two you used whenever the difference could matter.");

  const monday = mondayOf(today);
  lines.push("", "THE DATA DATE AS A WEEK", "-----------------------",
    "  The data date " + iso(today) + " falls in ISO week " + weekName(monday) + ", which runs " + iso(monday) + " to " +
      iso(monday + 6) + ".",
    "  The two weeks after it run " + iso(monday + 7) + " to " + iso(monday + 13) + " and " + iso(monday + 14) + " to " +
      iso(monday + 20) + ".",
    "  \"This week\" means the week of the data date, never the week you are reading this in. Say which week you " +
      "answered for.");
  const roster = AGENT.names.roster;
  if (span !== null) {
    lines.push("  " + roster + " lists what is RUNNING in each week from " + weekName(span[0]) + " (" + iso(span[0]) +
      ") to " + weekName(span[1]) + " (" + iso(span[1] + 6) + "). Read a week off it; do not filter the activities " +
      "file by hand.");
  } else {
    lines.push("  There is no week roster in this pack (" + roster + "): the data date falls outside the weeks this " +
      "plan covers, which means the pack is describing a period that has passed. Answer a question about \"this " +
      "week\" by saying so, not with a count.");
  }

  const row = (label: string, value: string | number): string => "  " + label + ": " + value;
  lines.push.apply(lines, section("REPORT"));
  for (const entry of AGENT.describe[variant]) lines.push(row(entry[0], entry[1]));
  lines.push(row("Data as of", iso(today)), row("Weeks covered", grid.count), row("Rows read", rowsRead));
  for (const reason of ["no start date", "date window", "archived", "GEB/GEB-1", "audience band", "objectives",
    "priority"]) {
    lines.push(row("Excluded: " + reason, reason === "no start date" ? rowsRead - total : 0));
  }
  lines.push(row("Activities in scope", total));

  const share = (label: string, n: number): string =>
    row(label, n) + "  (" + percent(n, total) + " of the " + total + " in scope)";
  lines.push.apply(lines, section("VOLUME"));
  lines.push(row("Activities in scope", total), share("Internal", count(entries.map((e) => e.internal))),
    share("External", count(entries.map((e) => !e.internal))));
  for (const band of TABLES.bands.concat([TABLES.bandUnknown])) {
    lines.push(share(band, count(entries.map((e) => bandName(e.row) === band))));
  }

  const starts = entries.map((e) => Number(e.row.start));
  const toDate = count(starts.map((day) => day <= today));
  const soon = count(starts.map((day) => day > today && day <= today + 30));
  lines.push.apply(lines, section("HORIZON"));
  lines.push(row("Planned to date", toDate), row("Next 30 days from the data date", soon),
    row("Rest of the period", total - toDate - soon),
    row("Running on the data date", count(entries.map((e) =>
      Number(e.row.start) <= today && lastDay(Number(e.row.start), e.row.end) >= today))));

  const perWeek: number[] = [];
  for (let i = 0; i < grid.count; i++) perWeek.push(0);
  for (const day of starts) perWeek[(mondayOf(day) - grid.first) / 7]++;
  let peak = 0;
  let longest = 0;
  let current = 0;
  perWeek.forEach((n, i) => {
    if (n > perWeek[peak]) peak = i;
    current = n === 0 ? current + 1 : 0;
    longest = Math.max(longest, current);
  });
  const middle = median(perWeek);
  const peakDay = grid.first + 7 * peak;
  const busiest = numbersUp(perWeek).slice(-5).reduce((sum, n) => sum + n, 0);
  lines.push.apply(lines, section("LOAD"));
  lines.push(
    // Python prints the median of an even number of weeks as a float: 3.0, 3.5.
    row("Median activities per week", perWeek.length % 2 === 0 && Math.floor(middle) === middle ? middle + ".0" : middle),
    row("Peak week", weekLabel(peakDay) + " (" + pad(dateNumber(peakDay), 2) + " " + MONTHS[monthOf(peakDay) - 1] + ")"),
    row("Activities in the peak week", perWeek[peak]), row("Weeks with no activity", perWeek.filter((n) => n === 0).length),
    row("Longest run of empty weeks", longest), row("Share in the five busiest weeks", percent(busiest, total)));

  lines.push.apply(lines, section("LEADERSHIP AND AUDIENCE"));
  lines.push(row("With GEB/GEB-1 involvement", count(entries.map((e) => e.row.executives !== 0))));
  if (variant !== "none") {
    lines.push(row("With GEB involvement (a subset of GEB/GEB-1 involvement)", count(entries.map((e) => e.row.geb !== 0))));
  }
  if (variant === "board") {
    lines.push(row("With BoD involvement (a subset of GEB/GEB-1 involvement)", count(entries.map((e) => e.row.bod !== 0))));
  }
  const portfolio = measuresOf(entries);
  lines.push(row("Large audience (top two bands)", portfolio[AGENT.measures.indexOf("large_audience")]));

  const leads: number[] = [];
  for (const entry of entries) if (entry.row.lead !== null) leads.push(entry.row.lead);
  lines.push.apply(lines, section("PLANNING DISCIPLINE"));
  lines.push(row("Median lead time (days)", leads.length ? roundHalfEven(median(leads)) : "not measurable"),
    row("Planned at under " + TABLES.shortNoticeDays + " days' notice", portfolio[AGENT.measures.indexOf("short_notice")]),
    row("Lead time not measurable", total - leads.length));
  lines.push.apply(lines, section("DATA QUALITY"));
  lines.push(row("Median planning completeness (%)", portfolio[AGENT.measures.indexOf("median_completeness")]),
    row("Without a pack link", portfolio[AGENT.measures.indexOf("without_pack")]), "");
  return lines.join(EOL);
}

function checkComplete(parts: { source: string; last: boolean }[]): string[] {
  const missing: string[] = [];
  for (const source of Object.keys(SOURCES)) {
    const mine = parts.filter((part) => part.source === source);
    if (mine.length > 0 && !mine.some((part) => part.last)) {
      throw new Error(source + ": the export was not read to its end. The pack was not rebuilt.");
    }
    if (mine.length > 0) continue;
    if (source === SOURCES[source]) throw new Error(source + ": no export found. The pack was not rebuilt.");
    missing.push(source);
  }
  return missing;
}

function figures(members: Member[] | null, now: string, text: string, packText: string): PackResult {
  const parts: IndexPart[] = JSON.parse(text);
  const given: { context: Context; packs: PackRow[] } = JSON.parse(packText);
  const missing = checkComplete(parts);
  const today = zurichDay(requireTime(now, "now"));
  const variant = variantOf(members);

  // The newest copy of every tracking ID counts; rows without one count as the same (load_activities).
  const everything: { entry: Entry; part: string; at: number; modified: number | null; id: Cell }[] = [];
  let hidden = 0;
  for (const part of parts) {
    hidden += part.hidden;
    part.ids.forEach((id, at) => {
      everything.push({ part: part.part, at: at, modified: part.modified[at], id: id, entry: {
        id: textOf(id), internal: SOURCES[part.source] === "internal", archived: part.source !== SOURCES[part.source],
        texts: part.texts, row: readRowOf(part.rows[at]) } });
    });
  }
  const seen = new Set<Cell>();
  const all: Entry[] = [];
  const drop: { [part: string]: number[] } = {};
  for (const part of parts) drop[part.part] = [];
  for (const index of sortedOrder(everything.map((one) =>
    [one.modified === null, one.modified === null ? 0 : -one.modified]))) {
    const one = everything[index];
    if (seen.has(one.id)) drop[one.part].push(one.at);
    else {
      seen.add(one.id);
      all.push(one.entry);
    }
  }
  const entries = all.filter((entry) => entry.row.start !== null);
  if (entries.length === 0) throw new Error("The exports hold no dated activities. The pack was not rebuilt.");

  let first = Number(entries[0].row.start);
  let final = first;
  for (const entry of entries) {
    const start = Number(entry.row.start);
    first = Math.min(first, start);
    final = Math.max(final, lastDay(start, entry.row.end));
  }
  const grid: Grid = { first: mondayOf(first), count: (mondayOf(final) - mondayOf(first)) / 7 + 1 };
  const span = rosterSpan(grid, today);
  const roster = rosterCsv(entries, span);
  // Python leaves the file out here. In the cloud an old roster would stay beside the new summary.
  if (roster === "") throw new Error("Nothing is planned around today. The pack was not rebuilt; are the exports current?");

  const context = given.context;
  const known = new Set<string>(context.packKeys);
  const blocks = blocksOf(entries, AGENT.breakdownFields[variant], context.present);
  const names = AGENT.names;
  const out = packResult(entries.length + " activities in " + grid.count + " weeks. " + all.length + " rows read, " +
    (everything.length - all.length) + " older copies, " + hidden + " hidden, " + given.packs.length + " packs." +
    (missing.length ? " WARNING: no export for " + missing.join(", ") + "." : "") +
    (members ? "" : " WARNING: no member list, GEB and GEB-1 are not split."));
  // The summary is last: where it is new, everything beside it is.
  out.files = JSON.stringify([
    { name: names.glossary, body: glossaryText(variant, context.present) },
    { name: names.quality, body: qualityText(entries, context, given.packs, known, everything.length - all.length,
      hidden, members) },
    { name: names.calendar, body: calendarCsv(blocks, grid) },
    { name: names.breakdown, body: breakdownCsv(blocks) },
    { name: names.packs, body: packsCsv(given.packs, entries, all, known) },
    { name: names.periods, body: periodsCsv(blocks, today) },
    { name: names.roster, body: roster },
    { name: names.summary, body: summaryText(entries, all.length, hidden, grid, today, span, variant) }
  ]);
  out.head = csvLine(activityColumns(variant).map((column) => column[1]));
  out.drop = JSON.stringify(drop);
  return out;
}

// ------------------------------------------------------------------ the Week Ahead file
/** The page's activities in the page's order, read off the page's own week view. */
function weekOrder(data: PageData): { week: number; key: string }[] {
  const rows: Rows = {};
  for (const name of TABLES.rowNames) rows[name] = "";
  rows.row = "{{ key }};";
  rows.event = "{{ rows }}";
  rows.day = "{{ rows }}";
  rows.week = "{{ days }}";
  const order: { week: number; key: string }[] = [];
  for (const week of data.horizon.weeks) {
    const keys = weekHtml(rows, data, week, "").match(/a\d+/g);
    for (const key of keys || []) order.push({ week: week.index, key: key });
  }
  return order;
}

function weekFile(members: Member[] | null, now: string, text: string, packText: string): PackResult {
  const parts: Part[] = JSON.parse(text);
  const details: PackInfo[] = JSON.parse(packText);
  checkComplete(parts);
  const time = requireTime(now, "now");
  const data = buildData(parts, details, members, time,
    parts.reduce((newest, part) => Math.max(newest, part.exportedAt), 0));
  const exported = iso(data.exportDay);
  const generated = iso(data.generatedDay) + "T" + data.generatedTime;
  const levels = data.levelsAvailable ? 1 : 0;
  const lines = weekOrder(data).map((place, order) => {
    const a = data.activities.filter((one) => one.key === place.key)[0];
    const week = data.horizon.weeks.filter((one) => one.index === place.week)[0];
    const event = data.events.filter((one) => one.key === a.event)[0];
    const people = "[" + a.people.map((person) => '{"name": ' + JSON.stringify(person.name) + ', "level": ' +
      JSON.stringify(person.level) + "}").join(", ") + "]";
    return csvLine([order, place.week, week.isoWeek, week.isoYear, iso(week.first), iso(week.last), week.focus ? 1 : 0,
      a.key, a.tracking_id, a.title, a.description, a.day, a.start, a.end, people, a.type, a.channel, a.priority || "",
      a.priority_label, a.band, bandRank(a.band), a.lead, a.lead_team, a.divisions, a.region, a.campaign, a.pack,
      a.short_notice ? 1 : 0, a.completeness, a.support ? 1 : 0, a.series, a.event, event ? event.title : "",
      event ? event.lead : "", event ? event.lead_team : "", exported, generated, levels]);
  });
  if (lines.length === 0) {
    lines.push(csvLine(AGENT.weekAheadColumns.map((name) => name === "export_date" ? exported
      : name === "generated" ? generated : name === "levels_available" ? levels : "")));
  }
  const out = packResult("Week " + data.horizon.weeks[0].isoWeek + ": " + data.leaders + " GEB/GEB-1 activities.");
  out.files = JSON.stringify([{ name: AGENT.names.weekAhead, body: csvLine(AGENT.weekAheadColumns) + lines.join("") }]);
  return out;
}

// ------------------------------------------------------------------ self-check
/** Every step over made-up rows: seconds instead of a whole run. */
function selfCheck(members: Member[] | null): void {
  const now = "2026-03-11T06:30:00.1234567Z";
  const people = '"[{""Claims"":""i:0#.f|membership|a@example.invalid"",""DisplayName"":""Placeholder, Anna""}]"';
  const head = "Tracking ID,Title,Activity,Start date,End date,Created,Modified,BOD GEB,Region,Channel,Priority," +
    "Estimated audience size,Time zone,Communication pack:C,Hide from public\r\n";
  const row = (id: string, day: string, changed: string, who: string, hidden: string): string =>
    "CP-1-" + id + ",Check " + id + ",<p>Text</p>," + day + "T08:00:00Z," + day + "T09:00:00Z," +
    "2026-03-01T08:00:00Z," + changed + "T08:00:00Z," + who + ",Global,Intranet,1 - High,500,,," + hidden + "\r\n";
  const exports: string[][] = [
    ["internal", head + row("A", "2026-03-12", "2026-03-02", people, "FALSE") +
      row("B", "2026-03-13", "2026-03-02", "", "FALSE")],
    ["external", head + row("C", "2026-03-19", "2026-03-02", people, "FALSE") +
      row("D", "2026-03-19", "2026-03-02", people, "TRUE")],
    ["internal_archive", head + row("A", "2026-03-10", "2026-03-01", "", "FALSE")]
  ];
  const started = startPack(JSON.stringify(exports.map((entry) => ({ source: entry[0], head: entry[1] }))),
    "LTID,Title,Start date,End date\r\nCP-1,Check pack,2026-03-12,2026-03-19\r\n");
  const index: string[] = [];
  const week: string[] = [];
  let lines = "";
  for (const entry of exports) {
    let position = 0;
    let state = "";
    while (position < entry[1].length) {
      const slice = reducePack(members, now, entry[0], entry[1].substring(position, position + 450),
        position + 450 >= entry[1].length, state, started.context, now);
      index.push(slice.index);
      week.push(slice.week);
      lines += slice.lines;
      state = slice.state;
      position += slice.consumed;
    }
  }
  const given = '{"context":' + started.context + ',"packs":' + started.packs + "}";
  const counted = figures(members, now, "[" + index.join(",") + "]", given);
  const ahead = weekFile(members, now, "[" + week.join(",") + "]", started.details);
  const expected = "3 activities in 2 weeks. 3 rows read, 1 older copies, 1 hidden, 1 packs.";
  if (counted.message.indexOf(expected) !== 0) throw new Error("Self-check: unexpected result: " + counted.message);
  const everything = counted.files + counted.drop + ahead.files + lines;
  for (const part of ["TOTAL,all activities,no,2026,W11,2026-03-09,2,2", "TOTAL,all activities,no,with_executives,2",
    "CP-1,CP,1,Check pack", "TOTAL,all activities,no,year,2026,activities,3", "2026,W12,2026-03-16,2026-03-22,yes,CP-1-C",
    "Anna Placeholder", '"internal_archive:0":[0]', "Peak week: W11 (09 Mar)", "Check pack,CP-1,tracking ID"]) {
    if (everything.indexOf(part) < 0) {
      throw new Error("Self-check: the pack lacks " + part);
    }
  }
  if (everything.indexOf("[object") >= 0 || everything.indexOf("Check D") >= 0 || index.join("").indexOf("{}") >= 0) {
    throw new Error("Self-check: the pack holds something it must not.");
  }
}
