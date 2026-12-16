// VERSION 3
/**
 * The Week Ahead page, built in the cloud (Office Script, run by Power Automate).
 *
 * A second implementation of pipeline/report/coming_up.py and everything it stands
 * on, for one reason: it needs no machine and no signed-in user. Python stays the
 * reference. tests/test_cloud_week_ahead.py runs both over the same exports and
 * requires the same page, byte for byte -- change the rule there first, then here.
 *
 * Modes (the flow calls them in this order):
 *   probe    says that scripts may run here, how many members the workbook lists, and
 *            builds a small page from made-up rows, through all the steps below
 *   reduce   one slice of one activity export -> the rows the page can need
 *   packs    the pack export -> what the page needs of each pack
 *   render   all reduced rows (in `text`, one JSON list) + packs + page template -> the
 *            finished page. `parts` is not read; it stays in the signature because
 *            the flow's saved settings name it.
 *
 * The exports are sliced because the Excel connector takes 5 MB per request. A slice
 * may end anywhere: the script reads whole records only and returns `consumed`, the
 * number of characters the next slice starts after.
 *
 * The workbook the script runs on is the GEB member list (email, name, level on the
 * first sheet). It is read, never written. An empty workbook means "no list".
 *
 * Rows marked "hide from public" are dropped in `reduce` and only counted. Messages
 * carry counts, never names or titles: they stay in the flow's run history.
 *
 * Excel converts parts of a script to asynchronous code before it runs, and a caller can
 * then be handed a promise instead of the value (2026-12-16: "value.replace is not a
 * function", for text that went through a try...catch). A try...catch also makes the script
 * wait for the workbook each time. So only `main` uses one, and no function takes a function
 * as a parameter. The probe names every function that was converted all the same.
 *
 * Office Scripts rules this file keeps: no `any`, arrow functions in array callbacks,
 * no Intl, no TextEncoder, no network. ASCII only, so it survives copy and paste.
 */

interface RunResult {
  message: string;
  consumed: number;
  state: string;
  rows: string;
  html: string;
}

type Json = string | number | boolean | null | Json[] | { [key: string]: Json };
type Values = { [name: string]: string };
type Cell = string | null;

interface Tables {
  activityColumns: string[][];
  packColumns: string[][];
  lookupColumns: string[];
  packLookupColumns: string[];
  htmlColumns: string[];
  naValues: string[];
  notHidden: string[];
  completenessCommon: string[];
  completenessInternal: string[];
  bands: string[];
  bandUnknown: string;
  bandBounds: { upper: number; band: string }[];
  bandOver: string;
  bandLookup: Values;
  globalValues: string[];
  regionPrefixes: Values;
  countryGroup: Values;
  countryByKey: Values;
  countryAliases: Values;
  cityCountry: Values;
  groupGlobal: string;
  groupUnmapped: string;
  fieldLabels: Values;
  levelNames: Values;
  levelOrder: string[];
  maxEventActivities: number;
  seriesAfterDays: number;
  shortNoticeDays: number;
  staleExportDays: number;
  weeks: number;
  firstNextWeekWeekday: number;
  stripMaxPx: number;
  stripMinPx: number;
  topItems: number;
  rowNames: string[];
  timeZones: Values;
  zonePlaces: Values;
  entities: Values;
  invalidCharrefs: Values;
}

//@@TABLES@@

// One activity as `reduce` hands it to `render`. Times are UTC milliseconds.
interface Row {
  trackingId: Cell;
  title: Cell;
  description: Cell;
  start: number;
  end: number | null;
  created: number | null;
  bodGeb: string;
  bodGebEmail: string;
  source: string;
  channel: string;
  timeZone: string;
  priority: string;
  audience: string;
  targetAudience: string;
  lead: string;
  leadTeam: string;
  divisions: string;
  region: string;
  campaign: string;
  pack: string;
  packId: string;
  trackingPackId: string;
  blank: string[];
}

interface Part {
  source: string;
  last: boolean;
  exportedAt: number;
  columns: string[];
  hidden: number;
  // Per hidden row: a fingerprint of its tracking ID (never the ID, this text is
  // in the flow's run history) and whether it is a GEB/GEB-1 activity of these weeks.
  hiddenRows: { mark: string; led: boolean }[];
  read: number;
  unreadable: number;
  // Every visible row by position: tracking ID and last change decide which copy counts.
  // Only a row of these weeks is carried itself. Kept flat, for the 5 MB of `render`.
  ids: Cell[];
  modified: (number | null)[];
  rows: { at: number; row: Row }[];
}

interface Person { name: string; level: string; }

interface Activity {
  key: string;
  tracking_id: string;
  title: string;
  description: string;
  day: string;
  start: string;
  end: string;
  since: string;
  until: string;
  time: string;
  week: number;
  people: Person[];
  type: string;
  channel: string;
  priority: number | null;
  priority_label: string;
  band: string;
  target_audience: string;
  lead: string;
  lead_team: string;
  divisions: string;
  region: string;
  country: string;
  campaign: string;
  pack: string;
  lead_time_days: number | null;
  short_notice: boolean;
  completeness: number;
  missing: string[];
  pack_key: string;
  pack_count: number;
  support: boolean;
  event: string;
  series: string;
}

interface EventInfo {
  key: string;
  title: string;
  lead: string;
  lead_team: string;
  description: string;
  first_day: string;
  last_day: string;
  activity_keys: string[];
}

interface Week {
  index: number;
  first: number;
  last: number;
  isoWeek: number;
  isoYear: number;
  focus: boolean;
}

interface Horizon { start: number; end: number; weeks: Week[]; }

interface PackInfo {
  key: string;
  title: string;
  lead: string;
  leadTeam: string;
  description: string;
  spanDays: number | null;
  endMissing: boolean;
}

interface Member { email: string; name: string; level: string; }

interface PageData {
  generatedDay: number;
  generatedTime: string;
  exportDay: number;
  horizon: Horizon;
  levelsAvailable: boolean;
  levels: string[];
  executives: { name: string; level: string; count: number }[];
  hidden: number;
  hiddenLed: number;
  activities: Activity[];
  events: EventInfo[];
  leaders: number;
  inEvents: number;
}

function main(
  workbook: ExcelScript.Workbook,
  mode: string = "probe",
  now: string = "",
  source: string = "",
  text: string = "",
  last: boolean = true,
  state: string = "",
  parts: string[] = [],
  exportedAt: string = "",
  packs: string = "",
  template: string = ""
): RunResult {
  if (mode === "probe") {
    const members = readMembers(workbook);
    try {
      selfCheck(members);
    } catch (error) {
      const raised = explained("Self-check", error as Error);
      throw new Error(raised.message + " " + converted());
    }
    return result("Office Scripts run here. " +
      (members ? members.length + " entries in the member list." : "The workbook holds no member list.") +
      " Self-check passed (3). " + converted());
  }
  if (mode === "reduce") return reduceSlice(now, source, text, last, state, exportedAt);
  if (mode === "packs") {
    const list = readPacks(text);
    const out = result(list.length + " packs read");
    out.rows = JSON.stringify(list);
    return out;
  }
  if (mode === "render") {
    const members = readMembers(workbook);
    try {
      const page = renderPage(members, now, text, packs, template);
      return page;
    } catch (error) {
      throw explained("Render", error as Error);
    }
  }
  throw new Error("Unknown mode: " + mode);
}

function result(message: string): RunResult {
  return { message: message, consumed: 0, state: "", rows: "", html: "" };
}

/**
 * An error of the language itself ("x is not a function") names no place in a flow's run
 * history, so the functions it passed through are added. Errors this script raises on
 * purpose stay as they are.
 */
function explained(step: string, raised: Error): Error {
  if (raised.name === "Error") return raised;
  const places = String(raised.stack || "").split("\n").slice(1, 9).map((line) => line.trim()).join(" < ");
  return new Error(step + ": " + raised.name + ": " + raised.message + " [" + places + "]");
}

//@@FUNCTIONS@@

/** Which functions Excel turned into asynchronous ones, apart from the two that read the workbook. Expected: none. */
function converted(): string {
  const found = functionSources().filter((entry) => /awaiter|\basync\b|\bawait\b|\byield\b/.test(entry[1]));
  return "Converted: " + (found.map((entry) => entry[0]).join(", ") || "none") + ".";
}

// ------------------------------------------------------------------ text, as Python reads it
// Python's whitespace, which is not JavaScript's: \s there has no U+FEFF and does have U+0085.
const WS = "[\\t-\\r\\x1c-\\x20\\x85\\xa0\\u1680\\u2000-\\u200a\\u2028\\u2029\\u202f\\u205f\\u3000]";
const WS_RUN = new RegExp(WS + "+", "g");
const WS_ENDS = new RegExp("^" + WS + "+|" + WS + "+$", "g");

function strip(value: string): string {
  return value.replace(WS_ENDS, "");
}

function squeeze(value: string): string {
  return strip(value.replace(WS_RUN, " "));
}

function casefold(value: string): string {
  return value.toLowerCase().replace(/ß/g, "ss");
}

/** A value without the word "nan", which is how an empty cell can arrive as text. */
function plain(value: Cell): string {
  const text = strip(value === null ? "" : value);
  return text.toLowerCase() === "nan" ? "" : text;
}

function trimmed(value: Cell): string {
  return value === null ? "" : strip(value);
}

function has(table: Values, key: string): boolean {
  return Object.prototype.hasOwnProperty.call(table, key) as boolean;
}

function compareText(a: string, b: string): number {
  return a < b ? -1 : a > b ? 1 : 0;
}

type Key = string | number | boolean;

function compareKeys(a: Key[], b: Key[]): number {
  for (let i = 0; i < a.length && i < b.length; i++) {
    if (a[i] < b[i]) return -1;
    if (a[i] > b[i]) return 1;
  }
  return a.length - b.length;
}

/** The order of `keys` sorted ascending; equal keys keep their order on every engine. */
function sortedOrder(keys: Key[][]): number[] {
  return keys.map((_key, index) => index)
    .sort((a, b) => compareKeys(keys[a], keys[b]) || a - b);
}

/** Python's round(): halves go to the even neighbour. */
function roundHalfEven(value: number): number {
  const floor = Math.floor(value);
  const rest = value - floor;
  if (rest !== 0.5) return Math.round(value);
  return floor % 2 === 0 ? floor : floor + 1;
}

// ------------------------------------------------------------------ dates
// A day is a count of days since 1970-01-01. The clock is Zurich's, by the EU rule
// (last Sunday in March to last Sunday in October, 01:00 UTC), so the script does not
// depend on which time zones the cloud's engine knows.
const DAY_MS = 86400000;
const HOUR_MS = 3600000;
const WEEKDAYS = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];
const MONTHS = ["Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec"];

function weekday(day: number): number {
  return (((day + 3) % 7) + 7) % 7;
}

function dayOf(year: number, month: number, date: number): number {
  return Math.round(Date.UTC(year, month - 1, date) / DAY_MS);
}

function pad(value: number, width: number): string {
  let text = String(value);
  while (text.length < width) text = "0" + text;
  return text;
}

function iso(day: number): string {
  const d = new Date(day * DAY_MS);
  return pad(d.getUTCFullYear(), 4) + "-" + pad(d.getUTCMonth() + 1, 2) + "-" + pad(d.getUTCDate(), 2);
}

function dayFromIso(text: string): number {
  return dayOf(Number(text.substring(0, 4)), Number(text.substring(5, 7)), Number(text.substring(8, 10)));
}

function dateNumber(day: number): number {
  return new Date(day * DAY_MS).getUTCDate();
}

function yearOf(day: number): number {
  return new Date(day * DAY_MS).getUTCFullYear();
}

function dayMonth(day: number): string {
  return dateNumber(day) + " " + MONTHS[new Date(day * DAY_MS).getUTCMonth()];
}

function weekdayDayMonth(day: number): string {
  return WEEKDAYS[weekday(day)] + " " + dayMonth(day);
}

function zurichOffset(utc: number): number {
  const year = new Date(utc).getUTCFullYear();
  const march = dayOf(year, 3, 31);
  const october = dayOf(year, 10, 31);
  const from = (march - ((weekday(march) + 1) % 7)) * DAY_MS + HOUR_MS;
  const to = (october - ((weekday(october) + 1) % 7)) * DAY_MS + HOUR_MS;
  return utc >= from && utc < to ? 2 * HOUR_MS : HOUR_MS;
}

/** A Zurich wall-clock time as UTC; null in the hour the clock skips or repeats. */
function fromZurich(wall: number): number | null {
  const fits = [HOUR_MS, 2 * HOUR_MS].filter((offset) => zurichOffset(wall - offset) === offset);
  return fits.length === 1 ? wall - fits[0] : null;
}

function zurichDay(utc: number): number {
  return Math.floor((utc + zurichOffset(utc)) / DAY_MS);
}

function zurichTime(utc: number): string {
  const d = new Date(utc + zurichOffset(utc));
  return pad(d.getUTCHours(), 2) + ":" + pad(d.getUTCMinutes(), 2);
}

function wallClock(y: string, m: string, d: string, h: string, min: string, s: string): number | null {
  const month = Number(m), date = Number(d), hour = Number(h), minute = Number(min), second = Number(s);
  const day = dayOf(Number(y), month, date);
  if (month < 1 || month > 12 || date < 1 || hour > 23 || minute > 59 || second > 59) return null;
  if (dateNumber(day) !== date) return null;
  return day * DAY_MS + hour * HOUR_MS + minute * 60000 + Math.floor(second * 1000);
}

const GERMAN_DATE = /^(\d{1,2})\.(\d{1,2})\.(\d{4})(?:\s+(\d{1,2}):(\d{1,2})(?::(\d{1,2}))?)?$/;
const ISO_DATE = /^(\d{4})-(\d{2})-(\d{2})(?:[T ](\d{2}):(\d{2})(?::(\d{2}(?:\.\d+)?))?\s*(Z|[+-]\d{2}:?\d{2})?)?$/i;

/** A source date as UTC milliseconds. Without a zone it is Zurich time already. */
function parseDate(value: Cell): number | null {
  const text = trimmed(value);
  if (text === "") return null;
  const german = GERMAN_DATE.exec(text);
  if (german) {
    const wall = wallClock(german[3], german[2], german[1], german[4] || "0", german[5] || "0", german[6] || "0");
    return wall === null ? null : fromZurich(wall);
  }
  const parts = ISO_DATE.exec(text);
  if (!parts) return null;
  const clock = wallClock(parts[1], parts[2], parts[3], parts[4] || "0", parts[5] || "0", parts[6] || "0");
  if (clock === null) return null;
  const zone = parts[7] || "";
  if (zone === "") return fromZurich(clock);
  if (zone.toUpperCase() === "Z") return clock;
  const digits = zone.replace(":", "");
  const offset = Number(digits.substring(1, 3)) * HOUR_MS + Number(digits.substring(3, 5)) * 60000;
  return digits.charAt(0) === "-" ? clock + offset : clock - offset;
}

function requireTime(value: string, what: string): number {
  const time = parseDate(value);
  if (time === null) throw new Error(what + " is not a date: " + value);
  return time;
}

/** The focus week, whole from its Monday, and the three weeks after it (week_frame.py). */
function focusWindow(today: number): Horizon {
  const wd = weekday(today);
  const start = today - wd + (wd >= TABLES.firstNextWeekWeekday ? 7 : 0);
  const weeks: Week[] = [];
  for (let index = 0; index < TABLES.weeks; index++) {
    const monday = start + 7 * index;
    const isoYear = yearOf(monday + 3);
    weeks.push({
      index: index, first: monday, last: monday + 6, isoYear: isoYear,
      isoWeek: Math.floor((monday + 3 - dayOf(isoYear, 1, 1)) / 7) + 1,
      focus: index === 0
    });
  }
  return { start: start, end: weeks[weeks.length - 1].last, weeks: weeks };
}

// ------------------------------------------------------------------ CSV
interface Slice { records: string[][]; consumed: number; }

function detectDelimiter(text: string): string {
  const candidates = [",", ";", "\t", "|"];
  const counts = [0, 0, 0, 0];
  let quoted = false;
  for (let i = 0; i < text.length; i++) {
    const c = text.charAt(i);
    if (c === '"') quoted = !quoted;
    else if (!quoted && (c === "\n" || c === "\r")) break;
    else if (!quoted && candidates.indexOf(c) >= 0) counts[candidates.indexOf(c)]++;
  }
  let best = 0;
  for (let i = 1; i < counts.length; i++) if (counts[i] > counts[best]) best = i;
  return candidates[best];
}

/** Every complete record. An unfinished one at the end waits for the next slice. */
function parseCsv(text: string, delimiter: string, last: boolean): Slice {
  const records: string[][] = [];
  let record: string[] = [];
  let field = "";
  let fieldStart = true;
  let quoted = false;
  let consumed = 0;
  let i = 0;
  const finish = () => {
    record.push(field);
    if (record.length > 1 || strip(record[0]) !== "") records.push(record);
    record = [];
    field = "";
    fieldStart = true;
  };
  while (i < text.length) {
    const c = text.charAt(i);
    if (quoted) {
      const close = text.indexOf('"', i);
      if (close < 0) {
        field += text.substring(i);
        i = text.length;
      } else if (text.charAt(close + 1) === '"') {
        field += text.substring(i, close + 1);
        i = close + 2;
      } else {
        field += text.substring(i, close);
        quoted = false;
        i = close + 1;
      }
    } else if (c === '"' && fieldStart) {
      quoted = true;
      fieldStart = false;
      i++;
    } else if (c === delimiter) {
      record.push(field);
      field = "";
      fieldStart = true;
      i++;
    } else if (c === "\n" || c === "\r") {
      i += c === "\r" && text.charAt(i + 1) === "\n" ? 2 : 1;
      finish();
      consumed = i;
    } else {
      field += c;
      fieldStart = false;
      i++;
    }
  }
  if (last) {
    if (quoted) throw new Error("The export ends inside a quoted value: the file is incomplete.");
    if (record.length > 0 || field !== "" || !fieldStart) finish();
    consumed = text.length;
  }
  return { records: records, consumed: consumed };
}

/** Header names as pandas hands them on: a repeated name gets ".1", ".2". */
function headerNames(record: string[]): string[] {
  const seen = new Map<string, number>();
  return record.map((raw) => {
    const count = seen.get(raw) || 0;
    seen.set(raw, count + 1);
    return strip(count === 0 ? raw : raw + "." + count);
  });
}

function decodeHeader(name: string): string {
  return strip(name.replace(/_x([0-9a-fA-F]{4})_/g, (_match: string, hex: string) =>
    String.fromCharCode(parseInt(hex, 16))));
}

function isNoise(name: string): boolean {
  return [name, decodeHeader(name)].some((n) => n.indexOf("@odata.type") >= 0 ||
    /#(WssId|Id|Claims)$/.test(n));
}

/** Output field -> column index (process_cplan.match_columns). */
function matchColumns(headers: string[], labels: string[][]): Map<string, number> {
  const claimed = new Set<string>();
  const found = new Map<string, number>();
  headers.forEach((name, index) => {
    if (isNoise(name)) return;
    const decoded = decodeHeader(name);
    for (const entry of labels) {
      const label = entry[0];
      if (claimed.has(label)) continue;
      const star = label.indexOf("*");
      const hit = star >= 0
        ? decoded.toUpperCase().indexOf(label.substring(0, star).toUpperCase()) === 0 &&
          decoded.toUpperCase().indexOf(label.substring(star + 1).toUpperCase()) >= 0
        : name === label || decoded.indexOf(label) === 0;
      if (hit) {
        claimed.add(label);
        if (!found.has(entry[1])) found.set(entry[1], index);
        break;
      }
    }
  });
  return found;
}

function cellOf(record: string[], columns: Map<string, number>, name: string): Cell {
  const index = columns.get(name);
  if (index === undefined || index >= record.length) return null;
  return TABLES.naValues.indexOf(record[index]) >= 0 ? null : record[index];
}

// ------------------------------------------------------------------ SharePoint values
function stripControl(value: Cell): Cell {
  return value === null ? null : value.replace(/[\x00-\x08\x0b\x0c\x0e-\x1f]/g, "");
}

function unescapeHtml(text: string): string {
  return text.replace(/&(#[0-9]+;?|#[xX][0-9a-fA-F]+;?|[^\t\n\f <&#;]{1,32};?)/g,
    (match: string, body: string) => {
      if (body.charAt(0) === "#") {
        const digits = body.substring(1).replace(";", "");
        const code = /^[xX]/.test(digits) ? parseInt(digits.substring(1), 16) : parseInt(digits, 10);
        if (has(TABLES.invalidCharrefs, String(code))) return TABLES.invalidCharrefs[String(code)];
        if ((code >= 0xd800 && code <= 0xdfff) || code > 0x10ffff) return "�";
        if ((code >= 1 && code <= 8) || code === 11 || (code >= 14 && code <= 31) || (code >= 127 && code <= 159) ||
            (code >= 0xfdd0 && code <= 0xfdef) || (code & 0xfffe) === 0xfffe) return "";
        return String.fromCodePoint(code);
      }
      if (has(TABLES.entities, body)) return TABLES.entities[body];
      for (let length = body.length - 1; length > 1; length--) {
        const head = body.substring(0, length);
        if (has(TABLES.entities, head)) return TABLES.entities[head] + body.substring(length);
      }
      return match;
    });
}

function stripHtml(value: Cell): Cell {
  if (value === null) return null;
  const text = value.replace(/<\/p>/g, "\n")
    .replace(new RegExp("<br" + WS + "*/?>", "g"), "\n")
    .replace(/<[^>]+>/g, "");
  return squeeze(unescapeHtml(text));
}

function stripGuid(value: string): string {
  const bar = value.lastIndexOf("|");
  if (bar < 0) return value;
  const guid = /^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$/;
  return guid.test(strip(value.substring(bar + 1))) ? strip(value.substring(0, bar)) : value;
}

function pythonText(value: Json): string {
  if (value === null) return "None";
  if (value === true) return "True";
  if (value === false) return "False";
  return typeof value === "string" ? value : typeof value === "number" ? String(value) : JSON.stringify(value);
}

function isObject(value: Json): boolean {
  return typeof value === "object" && value !== null && !Array.isArray(value);
}

function property(value: Json, name: string): Json | undefined {
  if (!isObject(value)) return undefined;
  const object = value as { [key: string]: Json };
  return Object.prototype.hasOwnProperty.call(object, name) ? object[name] : undefined;
}

function lookupName(item: Json): string {
  let raw = "";
  const display = property(item, "DisplayName");
  const value = property(item, "Value");
  const label = property(item, "Label");
  if (display !== undefined) raw = display === null ? "" : pythonText(display);
  else if (value !== undefined) raw = pythonText(value);
  else if (label !== undefined) raw = label === null ? "" : pythonText(label);
  return raw === "" ? "" : stripGuid(raw);
}

const JSON_STRING = /"[^"\\\x00-\x1f]*(?:\\(?:["\\\/bfnrt]|u[0-9a-fA-F]{4})[^"\\\x00-\x1f]*)*"/y;
const JSON_PLAIN = /(?:true|false|null|-?(?:0|[1-9][0-9]*)(?:\.[0-9]+)?(?:[eE][+-]?[0-9]+)?)/y;

function matchEnd(pattern: RegExp, text: string, at: number): number {
  pattern.lastIndex = at;
  return pattern.test(text) ? pattern.lastIndex : -1;
}

function skipBlanks(text: string, at: number): number {
  let i = at;
  while (i < text.length && " \t\n\r".indexOf(text.charAt(i)) >= 0) i++;
  return i;
}

/** Where the JSON value that starts at `at` ends, blanks included; -1 when it is broken. */
function jsonEnd(text: string, at: number): number {
  let i = skipBlanks(text, at);
  const open = text.charAt(i);
  if (open !== "{" && open !== "[") {
    const end = matchEnd(open === '"' ? JSON_STRING : JSON_PLAIN, text, i);
    return end < 0 ? -1 : skipBlanks(text, end);
  }
  const close = open === "{" ? "}" : "]";
  i = skipBlanks(text, i + 1);
  if (text.charAt(i) === close) return skipBlanks(text, i + 1);
  while (i < text.length) {
    if (open === "{") {
      const name = matchEnd(JSON_STRING, text, skipBlanks(text, i));
      if (name < 0) return -1;
      const colon = skipBlanks(text, name);
      if (text.charAt(colon) !== ":") return -1;
      i = colon + 1;
    }
    i = jsonEnd(text, i);
    if (i < 0) return -1;
    const next = text.charAt(i);
    if (next === close) return skipBlanks(text, i + 1);
    if (next !== ",") return -1;
    i++;
  }
  return -1;
}

/**
 * The parsed JSON of a lookup cell; undefined when the cell is plain text or broken JSON.
 * Checked first instead of caught: see the note on try...catch at the top.
 */
function cellJson(value: Cell): Json | undefined {
  const text = trimmed(value);
  if (text.charAt(0) !== "{" && text.charAt(0) !== "[") return undefined;
  if (jsonEnd(text, 0) !== text.length) return undefined;
  const parsed: Json = JSON.parse(text);
  return parsed;
}

function parseLookup(value: Cell, separator: string): string {
  if (value === null || value === "") return "";
  const text = strip(value);
  if (text.charAt(0) !== "{" && text.charAt(0) !== "[") return stripGuid(text);
  const parsed = cellJson(value);
  if (parsed === undefined) return value;
  if (!Array.isArray(parsed)) return lookupName(parsed);
  const names: string[] = [];
  for (const item of parsed) {
    if (isObject(item)) names.push(lookupName(item));
    else if (typeof item === "string" && strip(item) !== "") names.push(strip(item));
  }
  return names.filter((name) => name !== "").join(separator);
}

function claimsEmail(item: Json): string {
  const email = property(item, "Email");
  if (email !== undefined && email !== null && email !== "") return pythonText(email);
  const claims = property(item, "Claims");
  const text = typeof claims === "string" ? claims : "";
  const at = text.lastIndexOf("|membership|");
  return at >= 0 ? text.substring(at + "|membership|".length) : "";
}

/** One address per person, in the order and number of the names parseLookup returns. */
function parseEmails(value: Cell): string {
  const parsed = cellJson(value);
  if (parsed === undefined) return "";
  if (!Array.isArray(parsed)) return claimsEmail(parsed);
  const emails: string[] = [];
  for (const item of parsed) {
    if (isObject(item)) {
      if (lookupName(item) !== "") emails.push(claimsEmail(item));
    } else if (typeof item === "string" && strip(item) !== "") emails.push("");
  }
  return emails.some((email) => email !== "") ? emails.join("; ") : "";
}

/** Anything unrecognised counts as hidden: publishing a row cannot be taken back. */
function isHidden(value: Cell): boolean {
  return value !== null && TABLES.notHidden.indexOf(strip(value).toLowerCase()) < 0;
}

/** Tells two tracking IDs apart without naming them; "" for a row without one. */
function fingerprint(value: Cell): string {
  if (value === null || trimmed(value) === "") return "";
  const text = value;
  let a = 0x811c9dc5;
  let b = 0x1b873593;
  for (let i = 0; i < text.length; i++) {
    const unit = text.charCodeAt(i);
    a = Math.imul(a ^ unit, 0x01000193);
    b = Math.imul(b ^ unit, 0x85ebca6b) ^ (b >>> 13);
  }
  return (a >>> 0).toString(16) + "-" + (b >>> 0).toString(16);
}

function isBlank(value: Cell): boolean {
  return value === null || ["", "nan", "NaT"].indexOf(strip(value)) >= 0;
}

// ------------------------------------------------------------------ reduce
const SOURCES: { [key: string]: string } = {
  internal: "internal", external: "external", internal_archive: "internal", external_archive: "external"
};

function reduceSlice(now: string, source: string, text: string, last: boolean, state: string,
                     exportedAt: string): RunResult {
  if (!has(SOURCES, source)) throw new Error("Unknown export: " + source);
  const horizon = focusWindow(zurichDay(requireTime(now, "now")));
  let delimiter = "";
  let headers: string[] = [];
  let offset = 0;
  let body = text;
  if (state !== "") {
    const saved: { delimiter: string; headers: string[] } = JSON.parse(state);
    delimiter = saved.delimiter;
    headers = saved.headers;
  } else {
    if (body.charCodeAt(0) === 0xfeff) {
      body = body.substring(1);
      offset = 1;
    }
    delimiter = detectDelimiter(body);
  }
  const slice = parseCsv(body, delimiter, last);
  if (headers.length === 0 && slice.records.length > 0) {
    const first = slice.records.shift();
    headers = headerNames(first ? first : []);
  }
  if (!last && slice.consumed === 0) {
    throw new Error(source + ": one record is longer than a slice. Prepare the flow with a larger slice size.");
  }
  if (headers.length === 0) throw new Error(source + ": the export is empty.");

  const columns = matchColumns(headers, TABLES.activityColumns);
  if (!columns.has("hide_from_public")) {
    throw new Error(source + ": no 'hide from public' column. The export changed shape; refusing to guess " +
      "whether its rows may be published.");
  }
  const names = TABLES.activityColumns.map((entry) => entry[1]);
  const part: Part = {
    source: source, last: last, exportedAt: requireTime(exportedAt, "exportedAt"),
    columns: names.filter((name, i) => names.indexOf(name) === i && columns.has(name)),
    hidden: 0, hiddenRows: [], read: 0, unreadable: 0, ids: [], modified: [], rows: []
  };
  for (const record of slice.records) {
    if (record.length > headers.length) {
      throw new Error(source + ": a row has " + record.length + " values under " + headers.length + " columns.");
    }
    part.read++;
    const cell = (name: string): Cell => cleanCell(record, columns, name);
    const start = parseDate(cell("start_date"));
    const end = parseDate(cell("end_date"));
    const inWeeks = start !== null && zurichDay(start) <= horizon.end &&
      Math.max(zurichDay(start), end === null ? 0 : zurichDay(end)) >= horizon.start;
    if (isHidden(cell("hide_from_public"))) {
      part.hidden++;
      const people = parseLookup(stripHtml(cell("bod_geb")), "; ");
      part.hiddenRows.push({
        mark: fingerprint(cell("tracking_id")),
        led: inWeeks && splitPeople(people === null ? "" : people).length > 0
      });
      continue;
    }
    if ((start === null && trimmed(cell("start_date")) !== "") ||
        (end === null && trimmed(cell("end_date")) !== "")) part.unreadable++;
    if (start !== null && inWeeks) {
      part.rows.push({ at: part.ids.length, row: readRow(record, columns, start, end, SOURCES[source]) });
    }
    part.ids.push(cell("tracking_id"));
    part.modified.push(parseDate(cell("modified")));
  }
  const out = result(source + ": " + part.read + " rows read");
  out.consumed = slice.consumed + offset;
  out.state = JSON.stringify({ delimiter: delimiter, headers: headers });
  out.rows = JSON.stringify(part);
  return out;
}

/** One cell without control characters. */
function cleanCell(record: string[], columns: Map<string, number>, name: string): Cell {
  return stripControl(cellOf(record, columns, name));
}

/** One cell as the page shows it: without HTML, and a lookup as its names. */
function shownCell(record: string[], columns: Map<string, number>, name: string): Cell {
  const cell = cleanCell(record, columns, name);
  const raw = TABLES.htmlColumns.indexOf(name) >= 0 ? stripHtml(cell) : cell;
  return TABLES.lookupColumns.indexOf(name) >= 0 ? parseLookup(raw, name === "bod_geb" ? "; " : ", ") : raw;
}

function shownText(record: string[], columns: Map<string, number>, name: string): string {
  const found = shownCell(record, columns, name);
  return found === null ? "" : found;
}

function readRow(record: string[], columns: Map<string, number>, start: number, end: number | null,
                 source: string): Row {
  const trackingId = cleanCell(record, columns, "tracking_id");
  const segments = trackingId === null ? [] : trackingId.split("-");
  return {
    trackingId: trackingId,
    title: shownCell(record, columns, "activity_name"),
    description: shownCell(record, columns, "activity_description"),
    start: start, end: end, created: parseDate(cleanCell(record, columns, "created")),
    bodGeb: shownText(record, columns, "bod_geb"),
    bodGebEmail: parseEmails(stripHtml(cleanCell(record, columns, "bod_geb"))),
    source: source,
    timeZone: shownText(record, columns, "time_zone"),
    channel: shownText(record, columns, "channel"),
    priority: shownText(record, columns, "priority"),
    audience: shownText(record, columns, "audience"),
    targetAudience: shownText(record, columns, "target_audience"),
    lead: shownText(record, columns, "lead"),
    leadTeam: shownText(record, columns, "lead_team"),
    divisions: shownText(record, columns, "business_division"),
    region: shownText(record, columns, "region"),
    campaign: shownText(record, columns, "campaign"),
    pack: shownText(record, columns, "communication_pack"),
    packId: shownText(record, columns, "communication_pack_cpid"),
    trackingPackId: segments.length >= 2 ? segments[0] + "-" + segments[1] : "",
    blank: TABLES.completenessInternal.filter((name) =>
      name === "start_date" ? false : name === "end_date" ? end === null : isBlank(shownCell(record, columns, name)))
  };
}

// ------------------------------------------------------------------ derivations
function splitPeople(value: string): string[] {
  return plain(value).split(";").map((part) => strip(part)).filter((part) => part !== "");
}

function splitMulti(value: string): string[] {
  return plain(value).split(/[;,]/).map((part) => strip(part)).filter((part) => part !== "");
}

/** "Last, First" read as "First Last"; anything else left alone. */
function personName(text: string): string {
  const parts = text.split(",").map((part) => strip(part));
  return parts.length === 2 && parts[0] !== "" && parts[1] !== "" ? parts[1] + " " + parts[0] : strip(text);
}

function priorityNumber(value: string): number | null {
  const match = /^(\d+)/.exec(plain(value));
  return match ? Number(match[1]) : null;
}

function priorityLabel(value: string): string {
  const raw = strip(value);
  if (priorityNumber(raw) === null) return raw;
  const at = raw.indexOf(" - ");
  return (at < 0 ? "" : strip(raw.substring(at + 3))) || raw;
}

function audienceBand(value: string): string {
  const text = strip(value);
  if (new RegExp("^\\d(?:" + WS + "|[\\d.,'])*$").test(text)) {
    const digits = /^(\d+)/.exec(text.replace(WS_RUN, "").replace(/[,']/g, ""));
    const count = digits ? Number(digits[1]) : 0;
    for (const bound of TABLES.bandBounds) if (count <= bound.upper) return bound.band;
    return TABLES.bandOver;
  }
  const folded = plain(text).toLowerCase().replace(/[‐-―−]/g, "-")
    .replace(/[.,']/g, "").replace(WS_RUN, "");
  return has(TABLES.bandLookup, folded) ? TABLES.bandLookup[folded] : TABLES.bandUnknown;
}

function regionKey(text: string): string {
  return squeeze(text.toLowerCase());
}

function countryOf(text: string): string {
  const key = regionKey(text);
  for (const table of [TABLES.countryAliases, TABLES.cityCountry, TABLES.countryByKey]) {
    if (has(table, key)) return table[key];
  }
  return "";
}

/** One source value -> its part of the world and its country ("" for none). */
function resolveRegion(value: string): string[] {
  const key = regionKey(value);
  if (TABLES.globalValues.indexOf(key) >= 0) return [TABLES.groupGlobal, ""];
  const colon = value.indexOf(":");
  if (colon >= 0 && value.substring(colon + 1) !== "") {
    const prefix = regionKey(value.substring(0, colon));
    if (has(TABLES.regionPrefixes, prefix)) {
      return [TABLES.regionPrefixes[prefix], countryOf(value.substring(colon + 1))];
    }
    const country = countryOf(prefix);
    return country ? [TABLES.countryGroup[country], country] : [TABLES.groupUnmapped, ""];
  }
  if (has(TABLES.regionPrefixes, key)) return [TABLES.regionPrefixes[key], ""];
  const country = countryOf(value);
  return country ? [TABLES.countryGroup[country], country] : [TABLES.groupUnmapped, ""];
}

/** The start as entered with the zone chosen beside it; 00:00 is a date without a time. */
function startTime(start: number, label: string): string {
  const time = zurichTime(start);
  if (time === "00:00") return "";
  const written = strip(label);
  const key = casefold(squeeze(written));
  const zone = has(TABLES.timeZones, key) ? TABLES.timeZones[key] : written;
  if (zone.indexOf("/") < 0) return time;
  const place = has(TABLES.zonePlaces, zone) ? TABLES.zonePlaces[zone]
    : zone.substring(zone.lastIndexOf("/") + 1).replace(/_/g, " ");
  return time + " " + place + " time";
}

function joinedRegion(value: string, position: number): string {
  const found = splitMulti(value).map((part) => resolveRegion(part)[position]);
  return found.filter((name, i) => name !== "" && found.indexOf(name) === i).join(", ");
}

function packKey(value: string): string {
  const text = strip(value).toUpperCase();
  return text === "NAN" || text === "NAT" ? "" : text;
}

// ------------------------------------------------------------------ member list
function normaliseName(value: string): string {
  return casefold(squeeze(personName(value)));
}

/** The GEB and BoD members on the first sheet; null when the workbook is empty. */
function readMembers(workbook: ExcelScript.Workbook): Member[] | null {
  const range = workbook.getWorksheets()[0].getUsedRange(true);
  if (!range) return null;
  const cells = range.getValues().map((row) => row.map((value) => strip(String(value))));
  if (!cells.some((row) => row.some((value) => value !== ""))) return null;
  const header = cells[0].map((name) => name.toLowerCase());
  const emailAt = header.indexOf("email");
  const nameAt = header.indexOf("name");
  const levelAt = header.indexOf("level");
  if (emailAt < 0 || nameAt < 0) throw new Error("Member list: the columns 'email' and 'name' are required.");
  const members: Member[] = [];
  const seen = new Map<string, string>();
  for (let i = 1; i < cells.length; i++) {
    const row = cells[i];
    if (!row.some((value) => value !== "")) continue;
    const email = casefold(row[emailAt]);
    const name = normaliseName(row[nameAt]);
    if (email === "" && name === "") {
      throw new Error("Member list: row " + (i + 1) + " has neither an email nor a name.");
    }
    const written = levelAt < 0 ? "" : row[levelAt].toLowerCase();
    if (["", "geb", "bod"].indexOf(written) < 0) {
      throw new Error("Member list: row " + (i + 1) + " has an unknown level; use BoD, GEB or leave it empty.");
    }
    const level = written === "bod" ? "BoD" : "GEB";
    for (const key of ["email:" + email, "name:" + name]) {
      if (key === "email:" || key === "name:") continue;
      if (seen.has(key) && seen.get(key) !== level) {
        throw new Error("Member list: row " + (i + 1) + " names someone already listed at another level.");
      }
      seen.set(key, level);
    }
    members.push({ email: email, name: name, level: level });
  }
  if (members.length === 0) throw new Error("Member list: it has a header but no entries.");
  return members;
}

function levelOf(members: Member[], name: string, email: string): string {
  const nameKey = normaliseName(name);
  const emailKey = casefold(strip(email));
  if (emailKey !== "") {
    for (const member of members) if (member.email === emailKey) return member.level;
  }
  if (nameKey !== "") {
    for (const member of members) if (member.name === nameKey) return member.level;
  }
  return "GEB-1";
}

/** Everyone in the leadership field, board first. Without a list nobody has a level. */
function peopleOf(row: Row, members: Member[] | null): Person[] {
  const names = splitPeople(row.bodGeb).map((name) => personName(name));
  if (!members) return names.map((name) => ({ name: name, level: "" }));
  const slots = plain(row.bodGebEmail) === "" ? [] : plain(row.bodGebEmail).split(";");
  const people: Person[] = names.map((name, i) => ({
    name: name, level: levelOf(members, name, slots.length === names.length ? slots[i] : "")
  }));
  const ordered: Person[] = [];
  for (const level of ["BoD", "GEB", "GEB-1"]) {
    for (const person of people) if (person.level === level) ordered.push(person);
  }
  return ordered;
}

// ------------------------------------------------------------------ packs
function readPacks(text: string): PackInfo[] {
  if (text === "") return [];
  const body = text.charCodeAt(0) === 0xfeff ? text.substring(1) : text;
  const records = parseCsv(body, detectDelimiter(body), true).records;
  const first = records.shift();
  if (!first) return [];
  const columns = matchColumns(headerNames(first), TABLES.packColumns);
  if (!columns.has("cpid")) return [];
  const value = (record: string[], name: string): Cell => {
    const raw = cellOf(record, columns, name);
    return TABLES.packLookupColumns.indexOf(name) >= 0 ? parseLookup(raw, ", ") : raw;
  };
  const order = sortedOrder(records.map((record) => {
    const modified = parseDate(value(record, "modified"));
    return [modified === null, modified === null ? 0 : -modified];
  }));
  const seen = new Set<string>();
  const packs: PackInfo[] = [];
  for (const index of order) {
    const record = records[index];
    const id = value(record, "cpid");
    const raw = id === null ? "" : id;
    if (seen.has(raw)) continue;
    seen.add(raw);
    if (packKey(raw) === "") continue;
    const start = parseDate(value(record, "start_date"));
    const end = parseDate(value(record, "end_date"));
    packs.push({
      key: packKey(raw),
      title: trimmed(value(record, "pack_name")),
      lead: trimmed(value(record, "lead")),
      leadTeam: trimmed(value(record, "lead_team")),
      description: trimmed(stripHtml(value(record, "short_description"))),
      spanDays: start !== null && end !== null ? zurichDay(end) - zurichDay(start) : null,
      endMissing: start !== null && end === null
    });
  }
  return packs;
}

// ------------------------------------------------------------------ the page's data
function survivingRows(parts: Part[]): Row[] {
  const entries: { id: Cell; modified: number | null; row: Row | null }[] = [];
  for (const part of parts) {
    const first = entries.length;
    part.ids.forEach((id, i) => entries.push({ id: id, modified: part.modified[i], row: null }));
    for (const found of part.rows) entries[first + found.at].row = found.row;
  }
  const order = sortedOrder(entries.map((entry) =>
    [entry.modified === null, entry.modified === null ? 0 : -entry.modified]));
  const seen = new Set<Cell>();
  const rows: Row[] = [];
  for (const index of order) {
    const entry = entries[index];
    if (seen.has(entry.id)) continue;
    seen.add(entry.id);
    if (entry.row) rows.push(entry.row);
  }
  return rows;
}

/** Hidden leadership activities of these weeks: each once, and not if another copy is visible. */
function countHiddenLed(parts: Part[]): number {
  const seen = new Set<string>();
  for (const part of parts) for (const id of part.ids) seen.add(fingerprint(id));
  let count = 0;
  for (const part of parts) {
    for (const row of part.hiddenRows) {
      if (row.mark !== "" && seen.has(row.mark)) continue;
      seen.add(row.mark);
      if (row.led) count++;
    }
  }
  return count;
}

function bandRank(band: string): number {
  return TABLES.bands.indexOf(band) + 1;
}

function buildData(parts: Part[], packs: PackInfo[], members: Member[] | null,
                   now: number, exportedAt: number): PageData {
  const today = zurichDay(now);
  const horizon = focusWindow(today);
  const present = new Set<string>();
  for (const part of parts) for (const name of part.columns) present.add(name);
  const required = {
    internal: TABLES.completenessInternal.filter((name) => present.has(name)),
    external: TABLES.completenessCommon.filter((name) => present.has(name))
  };
  // Keyed lookups: of two packs whose ids fold to one key, the later one answers.
  const details = new Map<string, PackInfo>();
  for (const pack of packs) details.set(pack.key, pack);

  const rows = survivingRows(parts).map((row) => {
    const start = zurichDay(row.start);
    const end = row.end === null ? start : Math.max(start, zurichDay(row.end));
    const field = packKey(row.packId);
    const tracking = packKey(row.trackingPackId);
    return {
      row: row, start: start, end: end, day: Math.max(start, horizon.start),
      pack: !details.has(field) && details.has(tracking) ? tracking : field,
      people: peopleOf(row, members)
    };
  });

  const packKeys: string[] = [];
  const count = new Map<string, number>();
  const led = new Set<string>();
  const names = new Map<string, string>();
  for (const item of rows) {
    if (item.pack === "") continue;
    if (!count.has(item.pack)) packKeys.push(item.pack);
    count.set(item.pack, (count.get(item.pack) || 0) + 1);
    if (item.people.length > 0) led.add(item.pack);
    const name = strip(item.row.pack);
    if (name !== "" && !names.has(item.pack)) names.set(item.pack, name);
  }
  const titleOf = (pack: string): string => {
    const info = details.get(pack);
    return (info ? info.title : "") || names.get(pack) || pack;
  };
  const isSeries = (pack: string): boolean => {
    const info = details.get(pack);
    return info !== undefined && (info.endMissing || (info.spanDays || 0) > TABLES.seriesAfterDays);
  };
  const size = (pack: string): number => count.get(pack) || 0;
  const eventPacks = packKeys.filter((pack) => led.has(pack) && !isSeries(pack) &&
    size(pack) >= 2 && size(pack) <= TABLES.maxEventActivities).sort((a, b) => compareText(a, b));
  const eventKeys = new Map<string, string>();
  const taken = new Set<string>();
  for (const pack of eventPacks) {
    const base = "e" + pack.replace(/[^A-Za-z0-9_-]/g, "_");
    let key = base;
    for (let n = 2; taken.has(key); n++) key = base + "_" + n;
    taken.add(key);
    eventKeys.set(pack, key);
  }

  const drafts: Activity[] = [];
  for (const item of rows) {
    const row = item.row;
    const leads = item.people.length > 0;
    if (!leads && !eventKeys.has(item.pack)) continue;
    const week = horizon.weeks.filter((w) => w.first <= item.day && item.day <= w.last)[0];
    const fields = row.source === "internal" ? required.internal : required.external;
    const missing = fields.filter((name) => row.blank.indexOf(name) >= 0);
    const leadTime = row.created === null ? null : Math.floor((row.start - row.created) / DAY_MS);
    drafts.push({
      key: "",
      tracking_id: trimmed(row.trackingId), title: trimmed(row.title), description: trimmed(row.description),
      day: iso(item.day), start: iso(item.start), end: iso(item.end),
      since: item.start < horizon.start ? iso(item.start) : "",
      until: item.end > item.day ? iso(item.end) : "",
      time: item.day !== item.start ? "" : startTime(row.start, row.timeZone),
      week: week.index, people: item.people,
      type: row.source.charAt(0).toUpperCase() + row.source.substring(1),
      channel: strip(row.channel), priority: priorityNumber(row.priority),
      priority_label: priorityLabel(row.priority), band: audienceBand(row.audience),
      target_audience: strip(row.targetAudience), lead: strip(row.lead), lead_team: strip(row.leadTeam),
      divisions: strip(row.divisions), region: joinedRegion(row.region, 0), country: joinedRegion(row.region, 1),
      campaign: strip(row.campaign), pack: item.pack !== "" ? titleOf(item.pack) : strip(row.pack),
      lead_time_days: leadTime, short_notice: leadTime !== null && leadTime < TABLES.shortNoticeDays,
      completeness: fields.length === 0 ? 100
        : roundHalfEven((fields.length - missing.length) / fields.length * 100),
      missing: missing, pack_key: item.pack, pack_count: size(item.pack), support: !leads,
      event: eventKeys.get(item.pack) || "",
      series: item.pack !== "" && isSeries(item.pack) ? titleOf(item.pack) : ""
    });
  }
  const activities = sortedOrder(drafts.map((a) => [a.day, a.priority === null, a.priority || 0,
    a.type !== "External", a.band === TABLES.bandUnknown ? -TABLES.bands.length : 1 - bandRank(a.band)]))
    .map((index) => drafts[index]);
  activities.forEach((activity, index) => { activity.key = "a" + index; });

  const events = eventPacks.map((pack) => {
    const mine = activities.filter((a) => a.pack_key === pack);
    const days = mine.map((a) => a.day).sort((a, b) => compareText(a, b));
    const info = details.get(pack);
    return {
      key: eventKeys.get(pack) || "", title: titleOf(pack), lead: info ? info.lead : "",
      lead_team: info ? info.leadTeam : "", description: info ? info.description : "",
      first_day: days[0], last_day: days[days.length - 1], activity_keys: mine.map((a) => a.key)
    };
  });
  const leaders = activities.filter((a) => !a.support);
  const board = members !== null && members.some((member) => member.level === "BoD");
  return {
    generatedDay: today, generatedTime: zurichTime(now), exportDay: zurichDay(exportedAt), horizon: horizon,
    levelsAvailable: members !== null,
    levels: members === null ? [] : (board ? ["BoD"] : []).concat(["GEB", "GEB-1"]),
    executives: executiveIndex(leaders),
    hidden: parts.reduce((sum, part) => sum + part.hidden, 0), hiddenLed: countHiddenLed(parts),
    activities: activities, events: events, leaders: leaders.length,
    inEvents: leaders.filter((a) => a.event !== "").length
  };
}

function executiveIndex(leaders: Activity[]): { name: string; level: string; count: number }[] {
  const found: { name: string; level: string; count: number }[] = [];
  const at = new Map<string, number>();
  for (const activity of leaders) {
    for (const person of activity.people) {
      const index = at.get(person.name);
      if (index === undefined) {
        at.set(person.name, found.length);
        found.push({ name: person.name, level: person.level, count: 1 });
      } else found[index].count++;
    }
  }
  return sortedOrder(found.map((e) => [TABLES.levelOrder.indexOf(e.level), -e.count, casefold(e.name)]))
    .map((index) => found[index]);
}

// ------------------------------------------------------------------ the view
function esc(text: string): string {
  return text.replace(/&/g, "&amp;").replace(/</g, "&lt;").replace(/>/g, "&gt;");
}

function escAttr(text: string): string {
  return esc(text).replace(/"/g, "&quot;").replace(/'/g, "&#x27;");
}

/** json.dumps(value, ensure_ascii=False, sort_keys=True): the page's bytes follow Python's. */
function dump(value: Json): string {
  if (Array.isArray(value)) return "[" + value.map((item) => dump(item)).join(", ") + "]";
  if (isObject(value)) {
    const object = value as { [key: string]: Json };
    const keys = Object.keys(object).sort((a, b) => compareText(a, b));
    return "{" + keys.map((key) => JSON.stringify(key) + ": " + dump(object[key])).join(", ") + "}";
  }
  return JSON.stringify(value);
}

function plural(n: number, one: string, many: string): string {
  return n + " " + (n === 1 ? one : many);
}

function capital(text: string): string {
  return text.charAt(0).toUpperCase() + text.substring(1);
}

function importance(a: Activity): Key[] {
  return [a.priority || 9, a.type !== "External", -bandRank(a.band)];
}

function smallest(keys: Key[][]): number {
  return sortedOrder(keys)[0];
}

function join(parts: string[]): string {
  return parts.filter((part) => part !== "").join(" · ");
}

interface Rows { [name: string]: string; }

function fill(template: string, values: Values, where: string): string {
  return template.replace(/\{\{\s*(\w+)\s*\}\}/g, (_match: string, name: string) => {
    if (!has(values, name)) throw new Error(where + ": no value for " + name);
    return values[name];
  });
}

function one(rows: Rows, name: string, values: Values): string {
  if (!has(rows, name)) throw new Error("The page template has no row [" + name + "].");
  return fill(rows[name], values, "row [" + name + "]");
}

function splitTemplate(text: string): { page: string; rows: Rows } {
  const unix = text.replace(/^﻿/, "").replace(/\r\n/g, "\n");
  const match = /\n?<!--ROWS\n([\s\S]*?)\n-->\s*$/.exec(unix);
  if (!match) throw new Error("The page template is not the one this script was built with (no ROWS block).");
  const rows: Rows = {};
  let name = "";
  let lines: string[] = [];
  const store = () => {
    if (name !== "") rows[name] = lines.join("\n").replace(/^\n+|\n+$/g, "");
  };
  for (const line of match[1].split("\n")) {
    const header = /^\[(\w+)\]$/.exec(line);
    if (header) {
      store();
      name = header[1];
      lines = [];
    } else lines.push(line);
  }
  store();
  return { page: unix.substring(0, match.index).replace(/\n+$/, "") + "\n", rows: rows };
}

function levelsText(a: Activity): string {
  const levels = a.people.map((p) => p.level).filter((level) => level !== "");
  return levels.filter((level, i) => levels.indexOf(level) === i).sort((x, y) => compareText(x, y)).join(" ");
}

function namesJson(a: Activity): string {
  return escAttr(dump(a.people.map((p) => p.name)));
}

function priorityValues(priority: number | null, label: string): Values {
  return {
    pri_class: priority ? String(priority) : "0",
    pri_text: esc(priority ? "P" + priority + " " + label : label || "Not set")
  };
}

function whoHtml(rows: Rows, people: Person[], levelsAvailable: boolean): string {
  return people.map((p) => one(rows, "person", {
    name: esc(p.name), level: esc(levelsAvailable ? p.level : "GEB/GEB-1")
  })).join("") || one(rows, "person_none", {});
}

function rowHtml(rows: Rows, a: Activity, levelsAvailable: boolean, inEvent: boolean): string {
  const sub = [a.time, a.channel, a.lead_team];
  if (a.since) sub.push("since " + weekdayDayMonth(dayFromIso(a.since)));
  if (a.until) sub.push("until " + weekdayDayMonth(dayFromIso(a.until)));
  let flags = "";
  if (a.support) flags += one(rows, "flag_support", {});
  if (a.series) flags += one(rows, "flag_series", { title: esc(a.series) });
  if (a.short_notice) flags += one(rows, "flag_short", {});
  if (a.completeness < 100) {
    flags += one(rows, "flag_gap", {
      completeness: String(a.completeness),
      missing: escAttr("Missing: " + a.missing.map((m) => TABLES.fieldLabels[m] || m).join(", "))
    });
  }
  const day = dayFromIso(a.day);
  const priority = priorityValues(a.priority, a.priority_label);
  return one(rows, "row", {
    key: escAttr(a.key), type: esc(a.type), type_attr: escAttr(a.type),
    pri: a.priority ? String(a.priority) : "", pri_class: priority.pri_class, pri_text: priority.pri_text,
    levels: escAttr(levelsText(a)), week: String(a.week), day: escAttr(a.day), support: a.support ? "1" : "0",
    people: namesJson(a), event: escAttr(a.event), support_class: a.support ? " support" : "",
    when: inEvent ? esc(WEEKDAYS[weekday(day)] + " " + dateNumber(day)) : "",
    title: esc(a.title), sub: esc(join(sub)), band: esc(a.band), flags: flags,
    who: whoHtml(rows, a.support ? [] : a.people, levelsAvailable)
  });
}

/** One event's row for one week: that week's activities only. */
function eventHtml(rows: Rows, event: EventInfo, items: Activity[], week: Week, before: Week | null,
                   levelsAvailable: boolean): string {
  const leaders = items.filter((a) => !a.support);
  const supporting = items.length - leaders.length;
  const people: Person[] = [];
  for (const a of leaders) {
    for (const p of a.people) if (!people.some((known) => known.name === p.name)) people.push(p);
  }
  const ranked = sortedOrder(people.map((p) => {
    const rank = ["BoD", "GEB", "GEB-1"].indexOf(p.level);
    return [rank < 0 ? 3 : rank];
  })).map((index) => people[index]);
  const days = items.map((a) => a.day).sort((a, b) => compareText(a, b));
  const first = weekdayDayMonth(dayFromIso(days[0]));
  const last = weekdayDayMonth(dayFromIso(days[days.length - 1]));
  const sub = ["Pack · " + (first === last ? first : first + " – " + last),
    plural(leaders.length, "GEB activity", "GEB activities") +
      (supporting ? " + " + supporting + " supporting" : "")];
  if (event.lead_team) sub.push(event.lead_team);
  if (before) sub.push("continued from week " + before.isoWeek);
  const top = items[smallest(items.map((a) => importance(a)))];
  const biggest = items[smallest(items.map((a) => [-bandRank(a.band)]))];
  const mixed = items.some((a) => a.type !== items[0].type);
  const priority = priorityValues(top.priority, top.priority_label);
  const children = sortedOrder(items.map((a) => ([a.day, a.support] as Key[]).concat(importance(a))));
  return one(rows, "event", {
    key: escAttr(event.key), week: String(week.index), title: esc(event.title), sub: esc(join(sub)),
    mix: esc(mixed ? "Ext + Int" : items[0].type), band: esc(biggest.band),
    pri_class: priority.pri_class, pri_text: priority.pri_text,
    who: whoHtml(rows, ranked, levelsAvailable),
    rows: children.map((i) => rowHtml(rows, items[i], levelsAvailable, true)).join("\n")
  });
}

function calendarHtml(rows: Rows, data: PageData, leaders: Activity[], phrase: string): Values {
  const focus = data.horizon.weeks[0];
  const current = leaders.filter((a) => a.week === focus.index);
  const days: number[] = [];
  for (let day = focus.first; day <= focus.last; day++) {
    if (weekday(day) < 5 || current.some((a) => a.day === iso(day))) days.push(day);
  }
  const people: Person[] = [];
  for (const a of leaders) {
    for (const p of a.people) if (!people.some((known) => known.name === p.name)) people.push(p);
  }
  const attributes = (a: Activity): Values => ({
    key: escAttr(a.key), type_attr: escAttr(a.type), pri: a.priority ? String(a.priority) : "",
    levels: escAttr(levelsText(a)), day: escAttr(a.day), people: namesJson(a)
  });
  const itemHtml = (a: Activity, name: string): string => {
    const others = a.people.filter((p) => p.name !== name).map((p) => p.name);
    const sub = [a.channel];
    if (others.length) sub.push("with " + others.join(", "));
    if (a.event) sub.push("part of a pack");
    const values = attributes(a);
    values.kind = a.type === "Internal" ? "int" : "ext";
    values.p1 = a.priority === 1 ? " p1" : "";
    values.title = esc(a.title);
    values.sub = esc(join(sub));
    values.flags = a.short_notice ? one(rows, "flag_short", {}) : "";
    return one(rows, "cal_item", values);
  };
  const entries = people.map((person) => {
    const mine = leaders.filter((a) => a.people.some((p) => p.name === person.name));
    const later = mine.filter((a) => a.week > focus.index);
    return {
      person: person, now: mine.filter((a) => a.week === focus.index),
      later: sortedOrder(later.map((a) => ([a.day] as Key[]).concat(importance(a)))).map((i) => later[i])
    };
  });
  const order = sortedOrder(entries.map((e) => {
    const rank = TABLES.levelOrder.indexOf(e.person.level);
    return [rank < 0 ? TABLES.levelOrder.length : rank, -e.now.length, -e.later.length, e.person.name];
  }));
  const out: string[] = [];
  let group = "";
  for (const index of order) {
    const entry = entries[index];
    const label = esc(has(TABLES.levelNames, entry.person.level) ? TABLES.levelNames[entry.person.level]
      : entry.person.level);
    if (out.length === 0 || group !== label) {
      out.push(one(rows, "cal_group", { span: String(days.length + 2), label: label }));
      group = label;
    }
    const cells = days.map((day) => {
      const items = entry.now.filter((a) => a.day === iso(day));
      return one(rows, "cal_cell", {
        day: iso(day),
        items: sortedOrder(items.map((a) => importance(a))).map((i) => itemHtml(items[i], entry.person.name)).join("")
      });
    });
    out.push(one(rows, "cal_exec", {
      exec: escAttr(entry.person.name), name: esc(entry.person.name), cells: cells.join(""),
      later: entry.later.map((a) => {
        const values = attributes(a);
        values.when = esc(weekdayDayMonth(dayFromIso(a.day)));
        values.title = esc(a.title);
        return one(rows, "cal_later", values);
      }).join(""),
      empty_hidden: entry.later.length ? " hidden" : ""
    }));
  }
  return {
    cal_cols: days.map((_day) => one(rows, "cal_col", {})).join(""),
    cal_heads: days.map((day) => one(rows, "cal_head", {
      day: iso(day), weekday: WEEKDAYS[weekday(day)], date: dayMonth(day),
      count: esc(plural(current.filter((a) => a.day === iso(day)).length, "activity", "activities"))
    })).join(""),
    cal_rows: out.join("\n"),
    cal_until: esc(dayMonth(data.horizon.end)),
    cal_question: esc("Who is on when? Each executive with a planned activity " + phrase +
      ", and what is entered after it. Click an activity for its detail.")
  };
}

function stripHtmlWeeks(rows: Rows, data: PageData, leaders: Activity[], phrase: string): string {
  const perDay = (day: number): number => leaders.filter((a) => a.day === iso(day)).length;
  let peak = 0;
  for (let day = data.horizon.start; day <= data.horizon.end; day++) peak = Math.max(peak, perDay(day));
  return data.horizon.weeks.map((week) => {
    const days: string[] = [];
    const dates: string[] = [];
    for (let offset = 0; offset < 7; offset++) {
      const day = week.last - 6 + offset;
      const n = perDay(day);
      days.push(one(rows, "strip_day", {
        day: iso(day), count: n ? String(n) : "",
        aria: escAttr(weekdayDayMonth(day) + ": " + plural(n, "activity", "activities")),
        disabled: n ? "" : " disabled",
        dot: leaders.some((a) => a.day === iso(day) && a.priority === 1) ? "" : " off",
        height: String(n ? Math.max(TABLES.stripMinPx, roundHalfEven(TABLES.stripMaxPx * n / peak)) : 0)
      }));
      dates.push(one(rows, "strip_date", {
        weekend: offset >= 5 ? "we" : "", initial: WEEKDAYS[offset].charAt(0), number: String(dateNumber(day))
      }));
    }
    return one(rows, "strip_week", {
      focus: week.focus ? " focus" : "", iso_week: String(week.isoWeek),
      count: esc(plural(leaders.filter((a) => a.week === week.index).length, "activity", "activities")),
      phrase: week.focus ? esc(" · " + phrase) : "", days: days.join("\n"), dates: dates.join("")
    });
  }).join("\n");
}

function weekHtml(rows: Rows, data: PageData, week: Week, phrase: string): string {
  const all = data.activities.filter((a) => a.week === week.index);
  const mine = all.filter((a) => !a.support);
  const ledEvents = mine.map((a) => a.event).filter((key) => key !== "");
  const items = all.filter((a) => a.event === "" || ledEvents.indexOf(a.event) >= 0);
  const external = mine.filter((a) => a.type === "External").length;
  const sensitive = mine.filter((a) => a.priority === 1).length;

  interface Entry { day: string; rank: Key[]; label: string; html: string; }
  const entries: Entry[] = [];
  for (const a of items) {
    if (a.event !== "") continue;
    const day = dayFromIso(a.day);
    entries.push({
      day: a.day, rank: importance(a), html: rowHtml(rows, a, data.levelsAvailable, false),
      label: WEEKDAYS[weekday(day)] + " " + dateNumber(day) + " · " +
        (a.people.length ? a.people[0].name : "") + " · " + a.title + (a.priority === 1 ? " (P1)" : "")
    });
  }
  const eventKeys = items.map((a) => a.event).filter((key, i, keys) => key !== "" && keys.indexOf(key) === i);
  const firstDayOf = (key: string): string =>
    items.filter((a) => a.event === key).map((a) => a.day).sort((a, b) => compareText(a, b))[0];
  const eventOf = (key: string): EventInfo => data.events.filter((event) => event.key === key)[0];
  for (const key of eventKeys) {
    const members = items.filter((a) => a.event === key);
    const best = members[smallest(members.map((a) => importance(a)))];
    const earlier = data.horizon.weeks.filter((w) => w.index < week.index &&
      data.activities.some((a) => !a.support && a.event === key && a.week === w.index));
    const event = eventOf(key);
    const day = dayFromIso(firstDayOf(key));
    entries.push({
      day: firstDayOf(key), rank: importance(best),
      html: eventHtml(rows, event, members, week, earlier.length ? earlier[earlier.length - 1] : null,
        data.levelsAvailable),
      label: WEEKDAYS[weekday(day)] + " " + dateNumber(day) + " · " + event.title +
        " (pack" + (best.priority === 1 ? ", P1" : "") + ")"
    });
  }
  const days: string[] = [];
  for (let day = week.first; day <= week.last; day++) {
    const today = entries.filter((entry) => entry.day === iso(day));
    const lines = sortedOrder(today.map((entry) => entry.rank)).map((i) => today[i].html);
    if (lines.length === 0) {
      for (const key of eventKeys) {
        if (!items.some((a) => a.event === key && a.day === iso(day))) continue;
        const placed = dayFromIso(firstDayOf(key));
        lines.push(one(rows, "day_note", {
          text: esc("Part of " + eventOf(key).title + ", shown on " +
            WEEKDAYS[weekday(placed)] + " " + dateNumber(placed))
        }));
      }
    }
    if (lines.length === 0 && !(week.focus && weekday(day) < 5)) continue;
    days.push(one(rows, "day", {
      day: iso(day), weekday: WEEKDAYS[weekday(day)], date: dayMonth(day),
      rows: lines.join("\n") || one(rows, "day_none", {})
    }));
  }
  const top = sortedOrder(entries.map((entry) => entry.rank))
    .slice(0, TABLES.topItems).map((i) => esc(entries[i].label));
  return one(rows, "week", {
    index: String(week.index), iso_week: String(week.isoWeek), iso_year: String(week.isoYear),
    focus: week.focus ? " focus" : "",
    tag: week.focus ? one(rows, "week_tag", { text: esc(capital(phrase)) }) : "",
    dates: esc(weekdayDayMonth(week.first) + " – " + weekdayDayMonth(week.last)),
    summary: items.length === 0 ? "Nothing entered yet" : esc(
      plural(mine.length, "activity", "activities") + " · " + (mine.length - external) + " internal · " +
      external + " external" + (eventKeys.length ? " · " + plural(eventKeys.length, "pack", "packs") : "")),
    p1_text: sensitive ? esc(" · " + sensitive + " share price sensitive") : "",
    top: top.length ? one(rows, "week_top", { items: top.join(" · ") }) : "",
    days: items.length === 0 ? one(rows, "week_empty", {}) : days.join("\n")
  });
}

function footerLines(data: PageData, leaders: Activity[]): string[][] {
  const lines: string[][] = [];
  const n = data.hiddenLed;
  if (n) {
    lines.push(["Non-public", plural(n, "GEB/GEB-1 activity", "GEB/GEB-1 activities") + " in these weeks " +
      (n === 1 ? "is" : "are") + " excluded due to confidentiality."]);
  } else if (data.hidden) {
    lines.push(["Non-public", "Non-public activities are excluded due to confidentiality."]);
  }
  const gaps = leaders.filter((a) => a.completeness < 100).length;
  if (gaps) {
    lines.push(["Incomplete", plural(gaps, "activity", "activities") + " " + (gaps === 1 ? "has" : "have") +
      " incomplete planning data, marked “Data %”."]);
  }
  if (!data.levelsAvailable) {
    lines.push(["Levels", "GEB and GEB-1 cannot be told apart without the member list."]);
  }
  return lines;
}

/** What the page says under Pack: how many activities are grouped. */
function packCoverage(data: PageData): string {
  const n = data.inEvents;
  if (!n) return "Activities that belong together, shown as one row.";
  return n + " of the " + data.leaders + " GEB/GEB-1 activities on this page " +
    (n === 1 ? "is grouped into a pack, shown as one row." : "are grouped into packs, each shown as one row.");
}

function detailJson(data: PageData): string {
  const activities: { [key: string]: Json } = {};
  for (const a of data.activities) {
    activities[a.key] = {
      tracking_id: a.tracking_id, title: a.title, description: a.description, day: a.day, start: a.start,
      end: a.end, since: a.since, until: a.until, time: a.time, week: a.week,
      people: a.people.map((p) => ({ name: p.name, level: p.level })),
      type: a.type, channel: a.channel, priority: a.priority, priority_label: a.priority_label, band: a.band,
      target_audience: a.target_audience, lead: a.lead, lead_team: a.lead_team, divisions: a.divisions,
      region: a.region, country: a.country, campaign: a.campaign, pack: a.pack,
      lead_time_days: a.lead_time_days, short_notice: a.short_notice, completeness: a.completeness,
      missing: a.missing, support: a.support, event: a.event, pack_count: a.pack_count, series: a.series
    };
  }
  const events: { [key: string]: Json } = {};
  for (const e of data.events) {
    events[e.key] = {
      title: e.title, lead: e.lead, lead_team: e.lead_team, description: e.description,
      first_day: e.first_day, last_day: e.last_day, activity_keys: e.activity_keys
    };
  }
  return dump({ activities: activities, events: events });
}

function pageHtml(data: PageData, template: string): string {
  const split = splitTemplate(template);
  const rows = split.rows;
  const weeks = data.horizon.weeks;
  const focus = weeks[0];
  const phrase = focus.first > data.generatedDay ? "next week" : "this week";
  const leaders = data.activities.filter((a) => !a.support);
  const current = leaders.filter((a) => a.week === focus.index);
  const internal = current.filter((a) => a.type === "Internal").length;
  const sensitive = current.filter((a) => a.priority === 1).length;
  const tiles = [
    one(rows, "tile_count", {
      label: esc("Activities " + phrase),
      value: String(current.length),
      sub: esc(plural(leaders.length, "activity", "activities") + " across all four weeks")
    }),
    one(rows, "tile_split", { internal: String(internal), external: String(current.length - internal) }),
    one(rows, "tile_p1", { value: String(sensitive), zero: sensitive ? "" : " zero" }),
    one(rows, "tile_short", {
      value: String(current.filter((a) => a.short_notice).length), days: String(TABLES.shortNoticeDays)
    })
  ];
  const ranks: { [key: string]: Json } = {};
  TABLES.bands.forEach((band, index) => { ranks[band] = index + 1; });
  const age = Math.max(0, data.generatedDay - data.exportDay);
  const stale = age > TABLES.staleExportDays;
  const values = calendarHtml(rows, data, leaders, phrase);
  values.horizon_label = esc(dayMonth(data.horizon.start) + " – " + dayMonth(data.horizon.end) + " " +
    yearOf(data.horizon.end));
  values.asof_label = esc(weekdayDayMonth(data.exportDay) + " " + yearOf(data.exportDay));
  values.asof_class = stale ? "stale" : "";
  values.asof_note = stale ? esc(" (export " + age + " days old)") : "";
  values.generated_label = esc(weekdayDayMonth(data.generatedDay) + " " + yearOf(data.generatedDay) + ", " +
    data.generatedTime);
  values.tiles_caption = esc("Focus: " + phrase + ", " + weekdayDayMonth(focus.first) + " – " +
    weekdayDayMonth(focus.last) + ".");
  values.detail_json = esc(detailJson(data));
  values.meta_json = esc(dump({ band_rank: ranks, field_labels: TABLES.fieldLabels }));
  values.short_notice_days = String(TABLES.shortNoticeDays);
  values.series_weeks = String(Math.floor(TABLES.seriesAfterDays / 7));
  values.focus_phrase = esc(phrase);
  values.focus_option = esc(capital(phrase));
  values.tiles = tiles.join("\n");
  values.strip = stripHtmlWeeks(rows, data, leaders, phrase);
  values.level_group = data.levels.length ? one(rows, "level_group", {
    chips: data.levels.map((level) => one(rows, "level_chip", { value: escAttr(level), label: esc(level) })).join("")
  }) : "";
  values.exec_group = data.executives.length ? one(rows, "exec_group", {
    options: data.executives.map((e) => one(rows, "exec_option", {
      value: escAttr(e.name),
      label: esc(e.level ? e.name + " · " + e.level + " (" + e.count + ")" : e.name + " (" + e.count + ")")
    })).join("")
  }) : "";
  values.weeks = weeks.map((week) => weekHtml(rows, data, week, phrase)).join("\n");
  const footer = footerLines(data, leaders);
  values.footer_lines = footer.map((line) =>
    one(rows, "footer_line", { term: esc(line[0]), text: esc(line[1]) })).join("\n");
  values.left_out_hidden = footer.length ? "" : " hidden";
  values.event_coverage = esc(packCoverage(data));
  return fill(split.page, values, "page");
}

// ------------------------------------------------------------------ render
function renderPage(members: Member[] | null, now: string, parts: string, packs: string,
                    template: string): RunResult {
  const read: Part[] = JSON.parse(parts);
  const missing: string[] = [];
  for (const source of Object.keys(SOURCES)) {
    const mine = read.filter((part) => part.source === source);
    if (mine.length > 0 && !mine.some((part) => part.last)) {
      throw new Error(source + ": the export was not read to its end. The page was not rebuilt.");
    }
    if (mine.length > 0) continue;
    if (source === SOURCES[source]) throw new Error(source + ": no export found. The page was not rebuilt.");
    missing.push(source);
  }
  const rowsRead = read.reduce((sum, part) => sum + part.read, 0);
  if (rowsRead === 0) throw new Error("The exports hold no activities. The page was not rebuilt.");
  const packList: PackInfo[] = packs === "" ? [] : JSON.parse(packs);
  const data = buildData(read, packList, members, requireTime(now, "now"),
    read.reduce((newest, part) => Math.max(newest, part.exportedAt), 0));
  const unreadable = read.reduce((sum, part) => sum + part.unreadable, 0);
  const out = result("Week " + data.horizon.weeks[0].isoWeek + ": " + data.leaders + " GEB/GEB-1 activities, " +
    data.inEvents + " in " + plural(data.events.length, "pack row", "pack rows") + ". " + rowsRead + " rows read, " +
    data.hidden + " hidden, " + packList.length + " packs." +
    (missing.length ? " WARNING: no export for " + missing.join(", ") + "." : "") +
    (members ? "" : " WARNING: no member list, GEB and GEB-1 are not split.") +
    (packList.length ? "" : " WARNING: no pack list, packs cannot be recognised.") +
    (unreadable ? " WARNING: " + unreadable + " rows with a date that cannot be read." : ""));
  out.html = pageHtml(data, template);
  return out;
}

// ------------------------------------------------------------------ self-check
/** Reduce, packs and render over made-up rows: seconds instead of a whole run. */
function selfCheck(members: Member[] | null): void {
  const now = "2026-03-11T06:30:00.1234567Z";
  const people = '"[{""Claims"":""i:0#.f|membership|a@example.invalid"",""DisplayName"":""Placeholder, Anna""}]"';
  const head = "Tracking ID,Title,Activity,Start date,End date,Created,Modified,BOD GEB,Region,Channel,Priority," +
    "Estimated audience size,Time zone,Communication pack:C,Hide from public\r\n";
  const row = (id: string, day: string, who: string, hidden: string): string =>
    "CP-1-" + id + ",Check " + id + ",<p>Text &amp; more</p>," + day + "T08:00:00Z," + day + "T09:00:00Z," +
    "2026-03-01T08:00:00Z,2026-03-02T08:00:00Z," + who + ",Global,Intranet,1 - High,500,,CP-1," + hidden + "\r\n";
  const exports: string[][] = [
    ["internal", head + row("A", "2026-03-12", people, "FALSE") + row("B", "2026-03-13", "", "FALSE")],
    ["external", head + row("C", "2026-03-19", people, "FALSE") + row("D", "2026-03-19", people, "TRUE")]
  ];
  const parts: string[] = [];
  for (const entry of exports) {
    let position = 0;
    let state = "";
    while (position < entry[1].length) {
      const size = 450;
      const slice = reduceSlice(now, entry[0], entry[1].substring(position, position + size),
        position + size >= entry[1].length, state, now);
      parts.push(slice.rows);
      state = slice.state;
      position += slice.consumed;
    }
  }
  const packs = JSON.stringify(readPacks("LTID,Title,Start date,End date\r\nCP-1,Check pack,2026-03-12,2026-03-19\r\n"));
  const template = "{{ weeks }}{{ cal_rows }}{{ detail_json }}\n<!--ROWS\n" +
    TABLES.rowNames.map((name) => "[" + name + "]\n" + name).join("\n") + "\n-->\n";
  const page = renderPage(members, now, "[" + parts.join(",") + "]", packs, template);
  const expected = "Week 11: 2 GEB/GEB-1 activities, 2 in 1 pack row. 4 rows read, 1 hidden, 1 packs.";
  if (page.message.indexOf(expected) !== 0) throw new Error("Self-check: unexpected result: " + page.message);
  for (const text of ["Check A", "Check B", "Check C", "Check pack", "Anna Placeholder", "Text &amp; more",
    '"priority_label": "High"', '"channel": "Intranet"', '"region": "Global"', '"lead_time_days": 11']) {
    if (page.html.indexOf(text) < 0) throw new Error("Self-check: the page lacks " + text);
  }
  if (page.html.indexOf("[object") >= 0 || page.html.indexOf("Check D") >= 0) {
    throw new Error("Self-check: the page holds something it must not.");
  }
  // A converted callback can also answer wrongly without an error; every row here lacks only its time zone.
  if (page.html.split('"missing": ["time_zone"]').length !== 4) {
    throw new Error("Self-check: the missing fields are counted wrongly.");
  }
}
