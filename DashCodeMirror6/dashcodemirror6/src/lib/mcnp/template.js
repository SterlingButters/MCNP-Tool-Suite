// The starter deck: what a new editor contains when no `value` is given.
//
// The sections (and their banners) come from SECTIONS in sections.js, the same
// table the section props of the Dash component are built on. To change what
// a new deck starts with, edit DEFAULT_TITLE here or the banner names there.
// (To change it for one editor only, pass the `defaultValue` prop; to start
// with an empty editor pass `value=""`.)
//
// An MCNP deck is a title card followed by three blocks - cells, surfaces,
// data - separated by single blank lines, so a blank line can only go between
// those blocks. Every banner is a comment card: a "c" in columns 1-5 followed
// by a blank (MCNP6.3 manual, section 4.4.3), which is why it reads "c ---"
// and not "c---". The data block has several banners in a row, one per kind of
// data card; add your cards under the banner they belong to.

import {SECTIONS, banner, BANNER_WIDTH} from "./sections.js"

export {banner, BANNER_WIDTH}

export const DEFAULT_TITLE = "Untitled MCNP deck"

const names = block => SECTIONS.filter(s => s.block === block).map(s => s.banner)

export const DEFAULT_SECTIONS = {cells: names("cell"), surfaces: names("surface"), data: names("data")}

/**
 * Build a starter deck. Each block needs at least one banner.
 * @param {{title?: string, sections?: {cells?: string[], surfaces?: string[], data?: string[]}, width?: number}} [options]
 */
export function deckTemplate({title = DEFAULT_TITLE, sections = {}, width = BANNER_WIDTH} = {}) {
  // A block cannot be empty (two blank lines in a row are one separator), so a
  // block given no banners gets the default ones.
  const block = key => (sections[key]?.length ? sections[key] : DEFAULT_SECTIONS[key]).map(n => banner(n, width)).join("\n")
  return `${title}\n${["cells", "surfaces", "data"].map(block).join("\n\n")}\n`
}

export const DEFAULT_DECK = deckTemplate()
