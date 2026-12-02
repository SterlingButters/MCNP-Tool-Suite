#!/usr/bin/env node
/**
 * Compile src/lib/mcnp/mcnp.grammar into parser.js + parser.terms.js.
 *
 *   npm run build:grammar
 *
 * The compiled files are committed, so you only need this after editing the
 * grammar (or tokens, if you add/rename a token term).
 */
import {readFileSync, writeFileSync} from "node:fs"
import {dirname, join, resolve} from "node:path"
import {fileURLToPath} from "node:url"
import {buildParserFile} from "@lezer/generator"

const dir = join(resolve(dirname(fileURLToPath(import.meta.url)), ".."), "src/lib/mcnp")
const file = join(dir, "mcnp.grammar")

try {
  const {parser, terms} = buildParserFile(readFileSync(file, "utf8"), {
    fileName: file,
    moduleStyle: "es",
    includeNames: true,
    warn: msg => console.warn("warning:", msg),
  })
  writeFileSync(join(dir, "parser.js"), parser)
  writeFileSync(join(dir, "parser.terms.js"), terms)
  console.log("wrote src/lib/mcnp/parser.js and parser.terms.js")
} catch (e) {
  console.error(e.message || e)
  process.exit(1)
}
