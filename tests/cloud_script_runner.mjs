// Runs the generated Office Script outside Excel, for the Python tests.
// stdin: {"script": path, "calls": [{"workbook": [[...]] | null, "args": [...]}]}
// stdout: one {"result"} or {"error"} per call.
import { readFileSync } from "node:fs";
import { stripTypeScriptTypes } from "node:module";

const request = JSON.parse(readFileSync(0, "utf8"));
const code = stripTypeScriptTypes(readFileSync(request.script, "utf8"));
const main = new Function(code + "\nreturn main;")();
const workbook = (values) => ({
  getWorksheets: () => [{ getUsedRange: () => (values ? { getValues: () => values } : undefined) }],
});
const answers = request.calls.map((call) => {
  try {
    return { result: main(workbook(call.workbook), ...call.args.map((a) => (a === null ? undefined : a))) };
  } catch (error) {
    return { error: String(error.message || error) };
  }
});
process.stdout.write(JSON.stringify(answers));
