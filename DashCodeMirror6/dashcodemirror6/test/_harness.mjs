// Tiny test harness + loader shared by the test files.
//
// The project's package.json is a CommonJS one (Dash's webpack config needs
// that), but the MCNP sources are ES modules. So the tests copy src/lib/mcnp
// (and src/lib/editor) to a temporary folder next to a {"type":"module"} package.json, with
// node_modules linked in, and import from there. Nothing in your tree changes.
import {cpSync, existsSync, mkdtempSync, rmSync, symlinkSync, unlinkSync, writeFileSync} from "node:fs"
import {tmpdir} from "node:os"
import {dirname, join, resolve} from "node:path"
import {fileURLToPath, pathToFileURL} from "node:url"

export const root = resolve(dirname(fileURLToPath(import.meta.url)), "..")

let tmp = null
function stage() {
  if (tmp) return tmp
  tmp = mkdtempSync(join(tmpdir(), "mcnp-test-"))
  cpSync(join(root, "src/lib/mcnp"), join(tmp, "mcnp"), {recursive: true})
  cpSync(join(root, "src/lib/editor"), join(tmp, "editor"), {recursive: true})
  writeFileSync(join(tmp, "package.json"), '{"type":"module"}')
  const nm = join(root, "node_modules")
  if (existsSync(nm)) symlinkSync(nm, join(tmp, "node_modules"), "junction")
  process.on("exit", () => {
    try { unlinkSync(join(tmp, "node_modules")) } catch (e) { /* not linked */ }
    try { rmSync(tmp, {recursive: true, force: true}) } catch (e) { /* best effort */ }
  })
  return tmp
}

/** Import a module from (a copy of) src/lib/mcnp, e.g. `await load("parser.js")`. */
export const load = name => import(pathToFileURL(join(stage(), "mcnp", name)).href)
/** The same for src/lib/editor, e.g. `await loadEditor("sync.js")`. */
export const loadEditor = name => import(pathToFileURL(join(stage(), "editor", name)).href)

let passed = 0
const failed = []
export function check(name, ok, detail) {
  if (ok) passed++
  else { failed.push(name); console.log(`  FAIL ${name}${detail === undefined ? "" : "\n       " + detail}`) }
}
export const same = (name, got, want) =>
  check(name, JSON.stringify(got) === JSON.stringify(want), `got  ${JSON.stringify(got)}\n       want ${JSON.stringify(want)}`)

export function section(title) { console.log(title) }
export function finish(label) {
  console.log(`${label}: ${passed} passed, ${failed.length} failed`)
  if (failed.length) process.exitCode = 1
}
