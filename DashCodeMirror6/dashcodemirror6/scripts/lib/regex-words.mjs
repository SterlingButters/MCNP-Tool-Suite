// Helpers for reading plain vocabulary out of TextMate regexes.
//
//   captureGroups("(?i)(geom)[\\s\\=]*(xyz|rzt)?")  ->  [null, "geom", "xyz|rzt"]
//   wordsOf("d[ng]eb|pecut")                          ->  ["dneb", "dgeb", "pecut"]
//
// Anything that is real regex syntax (quantifiers, \d, nested groups ...) is
// not guessed at: the alternative is skipped.

/** Source text of every capturing group in `re`, indexed from 1. */
export function captureGroups(re) {
  const groups = [null], stack = []
  let inClass = false
  for (let i = 0; i < re.length; i++) {
    const c = re[i]
    if (c === "\\") { i++; continue }
    if (inClass) { if (c === "]") inClass = false; continue }
    if (c === "[") { inClass = true; continue }
    if (c === "(") {
      const capturing = re[i + 1] !== "?"
      stack.push({start: i + 1, index: capturing ? groups.length : -1})
      if (capturing) groups.push(null)
    } else if (c === ")") {
      const entry = stack.pop()
      if (entry && entry.index > 0) groups[entry.index] = re.slice(entry.start, i)
    }
  }
  return groups
}

/** Split on top-level `|`. */
export function alternatives(src) {
  const out = []
  let depth = 0, inClass = false, cur = ""
  for (let i = 0; i < src.length; i++) {
    const c = src[i]
    if (c === "\\") { cur += c + (src[++i] ?? ""); continue }
    if (inClass) { if (c === "]") inClass = false; cur += c; continue }
    if (c === "[") inClass = true
    else if (c === "(") depth++
    else if (c === ")") depth--
    else if (c === "|" && depth === 0) { out.push(cur); cur = ""; continue }
    cur += c
  }
  out.push(cur)
  return out
}

/**
 * Enumerate a pattern made only of literals, `[abc]` classes (with simple
 * ranges) and `?`-optional atoms. Returns null for anything else.
 */
export function expand(src, limit = 200) {
  const atoms = []
  for (let i = 0; i < src.length; i++) {
    const c = src[i]
    let chars
    if (c === "\\") {
      const n = src[++i]
      if (n === undefined || /[sSdDwWbBnrt]/.test(n)) return null
      chars = [n]
    } else if (c === "[") {
      const end = src.indexOf("]", i)
      if (end < 0) return null
      const body = src.slice(i + 1, end)
      if (body.includes("\\") || body.startsWith("^")) return null
      chars = []
      for (let j = 0; j < body.length; j++) {
        if (body[j + 1] === "-" && j + 2 < body.length) {
          for (let k = body.charCodeAt(j); k <= body.charCodeAt(j + 2); k++) chars.push(String.fromCharCode(k))
          j += 2
        } else chars.push(body[j])
      }
      i = end
    } else if ("()|*+{}.^$?".includes(c)) {
      return null
    } else chars = [c]
    if (src[i + 1] === "?") { chars = ["", ...chars]; i++ }
    atoms.push(chars)
  }
  let out = [""]
  for (const chars of atoms) {
    const next = []
    for (const p of out) for (const ch of chars) next.push(p + ch)
    out = next
    if (out.length > limit) return null
  }
  return out
}

/** Remove regex scaffolding that sits around vocabulary words. */
export function stripScaffold(src) {
  return src
    .replace(/\(\?[<]?[=!][^)]*\)/g, "")                // lookarounds
    .replace(/\[[\\s\\=n]+\]\*?\+?/g, "")                // [\s\n] [\=\s\n] [\s\=]* ...
    .replace(/\\s[*+]?|\\n|\\=\{0,1\}|\\=/g, "")         // \s \s* \n \=
    .replace(/\\\*\{0,1\}|\\\*\*|\\\*\?|\[\\?\+\\?\*\]\*|\[\\\*\]\*/g, "") // optional '*'/'+' prefixes
    .replace(/[$^]/g, "")
}

/** Plain lower-case words from a (group of a) regex. */
export function wordsOf(src, {minLength = 1, slash = false} = {}) {
  const words = new Set()
  const ok = slash ? /^[a-z][a-z0-9_]*(?:\/[a-z])?$/ : /^[a-z][a-z0-9_]*$/
  for (const alt of alternatives(stripScaffold(src))) {
    const expanded = expand(alt.trim())
    if (!expanded) continue
    for (const w of expanded) {
      const word = w.trim().toLowerCase()
      if (word.length >= minLength && ok.test(word)) words.add(word)
    }
  }
  return [...words]
}
