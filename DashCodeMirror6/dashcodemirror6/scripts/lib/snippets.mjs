// Turn the VS Code style snippet file into
//   1. CodeMirror 6 snippet templates (normalised, quirks fixed), and
//   2. per-card documentation: keyword defaults/docs/enums and positional docs.
//
// Snippet quirks found in the source file and handled here:
//   - "ARB" is a bare string, not a snippet object              -> skipped
//   - DXTRAN TMESH reuses ${3} for the unrelated `trans =` field -> given its own field
//   - TRC macrobody skips tab-stop numbers (…7, then 10)         -> renumbered
//   - RMESH/CMESH/SMESH snippets link ${2} but give two defaults -> first default wins
//   - the RMESH/CMESH/SMESH prefix letter is not reflected in the inserted text

const FIELD = /\$\{(\d+)(?::([^}]*))?\}/g

/** Per-snippet text patches, keyed by the snippet's name in the source file. */
const PATCHES = {
  "DXTRAN TMESH Mesh Tally": body =>
    body.map(line => line.includes("trans = ${3:n}") ? line.replace("${3:n}", "${99:n}") : line),
}

/** Renumber fields 1..n by first appearance; the first default found for a number wins. */
export function normaliseFields(lines) {
  const order = [], defaults = new Map()
  for (const line of lines) {
    for (const m of line.matchAll(FIELD)) {
      if (!order.includes(m[1])) order.push(m[1])
      if (m[2] !== undefined && !defaults.has(m[1])) defaults.set(m[1], m[2])
    }
  }
  const seen = new Set()
  const renumber = line => line.replace(FIELD, (_, old) => {
    const n = order.indexOf(old) + 1
    if (seen.has(old)) return "${" + n + "}"
    seen.add(old)
    return defaults.has(old) ? "${" + n + ":" + defaults.get(old) + "}" : "${" + n + "}"
  })
  return lines.map(renumber)
}

/** `[A, B]`, `[A|B]`, `[ECHOMESH]` are enumerations; `[MeV]`, `[shakes]` are units. */
function enumFromDoc(doc) {
  const m = /\[([^\]]+)\]/.exec(doc)
  if (!m) return null
  const parts = m[1].split(/[,|]/).map(s => s.trim()).filter(Boolean)
  if (!parts.length || !parts.every(p => /^[A-Z0-9_]+$/.test(p))) return null
  if (parts.length === 1 && parts[0].length < 3) return null
  return parts.map(p => p.toLowerCase())
}

/** Split a snippet line into code and trailing `$ comment`. */
function splitLine(line) {
  const m = /\s\$\s(.*)$/.exec(line)
  return m ? {code: line.slice(0, m.index), doc: m[1].trim()} : {code: line, doc: ""}
}

/** Map a snippet prefix to the card id it documents. */
export function cardIdOf(prefix, known) {
  let id = prefix.toLowerCase().replace(/[:( ].*$/, "").replace(/\d+$/, "")
  if (!known.has(id) && id.endsWith("n") && known.has(id.slice(0, -1))) id = id.slice(0, -1)
  return id
}

/** Positional layout: `${n:x}` fields, `J` jumps and `4j` runs, in order. */
function positionalOf(codeParts) {
  const out = []
  for (const {code, doc} of codeParts) {
    // drop keyword pairs and glued card-id / particle fields
    const stripped = code
      .replace(/[A-Za-z_][A-Za-z0-9_]*\s*=\s*(?:\$\{\d+(?::[^}]*)?\}|\S+)/g, " ")
      .replace(/[A-Za-z:]\$\{\d+(?::[^}]*)?\}/g, " ")
    for (const m of stripped.matchAll(/\$\{(\d+)(?::([^}]*))?\}|\b(\d*)[jJ]\b/g)) {
      if (m[1] !== undefined) {
        const def = m[2] ?? ""
        const variable = /\.\.\.|\[/.test(def)
        out.push({default: def, doc, span: variable ? 1 : Math.max(1, def.trim().split(/\s+/).length), variable})
      } else {
        const n = m[3] ? Number(m[3]) : 1
        for (let i = 0; i < n; i++) out.push({default: "J", doc: doc || "Unused", span: 1, unused: true})
      }
    }
  }
  return out
}

/** Extract `key = value` pairs with their docs from the snippet lines. */
function keywordsOf(codeParts) {
  const keys = {}
  for (const {code, doc} of codeParts) {
    for (const m of code.matchAll(/([A-Za-z_][A-Za-z0-9_]*)\s*=\s*(?:\$\{(\d+)(?::([^}]*))?\}|(\S+))/g)) {
      const key = m[1].toLowerCase()
      const entry = {default: (m[3] ?? m[4] ?? "").trim()}
      if (doc) entry.doc = doc
      const en = enumFromDoc(doc)
      if (en) entry.enum = en
      keys[key] = entry
    }
  }
  return keys
}

/**
 * @param {Record<string, any>} raw  parsed snippet JSON
 * @param {Set<string>} known        card ids known from the TextMate grammar
 */
export function processSnippets(raw, known) {
  const snippets = [], skipped = []
  for (const [name, def] of Object.entries(raw)) {
    if (!def || typeof def !== "object" || !Array.isArray(def.body)) { skipped.push(name); continue }
    const patched = PATCHES[name] ? PATCHES[name](def.body) : def.body
    const body = normaliseFields(patched)
    const codeParts = def.body.map(splitLine)
    for (const prefix of def.prefix) {
      let template = body.join("\n")
      const rm = /^([RCS])MESH\d$/i.exec(prefix)
      if (rm) template = template.replace("${1:r}", "${1:" + rm[1].toLowerCase() + "}")
      snippets.push({
        label: prefix,
        name,
        detail: def.description,
        template,
        cardId: cardIdOf(prefix, known),
        particle: (/:([a-z])$/i.exec(prefix) || [])[1] || null,
        keys: keywordsOf(codeParts),
        positional: positionalOf(codeParts),
      })
    }
  }
  return {snippets, skipped}
}
