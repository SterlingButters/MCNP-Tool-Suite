// Word tables for the tokenizers, derived from the generated catalog.
import {CARD_CATEGORY, CARDS, SURFACE_TYPES as GENERATED_SURFACE_TYPES, ENUM_VALUES} from "./catalog.generated.js"
import {PARTICLES, EXTRA_SURFACE_TYPES} from "./catalog.extra.js"

export {CARD_CATEGORY}

/**
 * Surface mnemonics -> "quadric" | "macrobody": the generated table (from the
 * TextMate grammar) plus the few the manual lists that it does not.
 */
export const SURFACE_TYPES = {...EXTRA_SURFACE_TYPES, ...GENERATED_SURFACE_TYPES}

/** Words highlighted as values: enum-like words from the grammar plus multi-letter card flags. */
export const ENUM_WORDS = new Set(ENUM_VALUES)
for (const c of Object.values(CARDS)) for (const f of c.flags ?? []) if (f.length > 1) ENUM_WORDS.add(f)

/** Card mnemonic -> set of flag words that card accepts (h a l s for SI, t nd for F ...). */
export const CARD_FLAGS = {}
for (const [id, c] of Object.entries(CARDS)) if (c.flags?.length) CARD_FLAGS[id] = new Set(c.flags.map(f => f.toLowerCase()))

/** Single-letter particle symbols. */
export const PARTICLE_SYMBOLS = new Set(PARTICLES.map(p => p.label))
