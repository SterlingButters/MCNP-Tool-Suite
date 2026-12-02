# Dashcodemirror (CodeMirror 6)

A [CodeMirror 6](https://codemirror.net) editor for Plotly Dash with first-class
support for **MCNP input decks**:

- **Syntax highlighting** from a Lezer grammar (`src/lib/mcnp/mcnp.grammar`)
  that understands the structure of a deck, not just words: every kind of
  number has its own colour, so in a cell card the cell id, material, density,
  each surface and its sense (`-`/`+`), `:` and `#` are all different (see
  [Colours](#colours)). Cards are coloured by category (geometry, material,
  physics, source, tally, perturbation, mesh, variance reduction, control), plus
  surface types, macrobodies, cell keywords, particle designators, library ids
  (`1001.80c`), shorthand (`3i`, `5r`, `j`) and comments.
- **Snippets and autocompletion**: 71 card snippets with tab stops
  (`sdef`, `phys:n`, `fmesh`, `kcode`, `ptrac`, ...), card names, the keywords of
  the card you are in, enumerated values after `=`, particle lists after `:`,
  surface mnemonics and macrobodies, cell keywords and `like n but`.
- **Hover documentation** for cards, keywords, positional arguments
  (with `J`/`R`/`I`/`M` shorthand counting), nuclides (ZAID decoded, e.g.
  `1001.80c` is H-1, continuous-energy neutron library), surface types and
  parameters, and cell/surface/material cross-references.
- **Diagnostics**: lines over the column limit (128, errors), duplicate
  cell/surface/material numbers, references to undefined cells/surfaces/materials,
  unknown data cards, text after the data block. Also returned to Dash in the
  `diagnostics` prop. A ruler marks the column limit and typing past it is refused
  (see [Line width](#line-width)).
- **One prop per section of the deck**: `title`, `cells`, `surfaces`, `physics`,
  `materials`, `sdef`, `tallies`, `variance` and `termination` are each their own
  Dash prop, kept in step with the editor text (see [Sections](#sections)).
- **Block delimiters**: a comment-style line above the cell, surface and data blocks
  (`c ------ Cell cards ---`), drawn by the editor: not editable, never in the deck
  (see [Block delimiters](#block-delimiters)).
- **Folding** (see [Folding](#folding)): long cards, source distributions (SI/SP/SB/DS),
  responses (DE/DF), whole tallies, blocks (their delimiter stays in view), comment
  runs, message block, trailing text; folded text shows "⋯ n lines". Card-aware
  **indentation** (continuation lines get 8 spaces), bracket matching,
  search, history, themes (one-dark, one-light).

The deck is understood by the editor itself, not by a server: nothing leaves the
browser and there is no WASM file to host.

## Layout

```
src/lib/
  index.js                      exports the component
  components/
    Dashcodemirror6.react.js    the Dash component (props are generated from its propTypes)
  editor/
    setup.js                    CodeMirror assembly (extensions, compartments, themes wiring)
    sync.js                     keeps the editor text and the props value/title/cells/... in step
    columns.js                  the column ruler and the refusal of typing past the limit
  mcnp/                         the MCNP language package (usable without Dash too)
    mcnp.grammar                Lezer grammar
    parser.js, parser.terms.js  compiled grammar (committed; see "Changing the grammar")
    tokens.js                   external tokenizers: lines/cards/blocks, comments, words
    vocab.js                    word tables for the tokenizers (generated catalog + extras)
    catalog.generated.js        cards, keywords, enums, surface types  (generated)
    snippets.generated.js       snippet templates                      (generated)
    catalog.extra.js            hand-written data: surface parameters, elements, libraries
    scan.js context.js suggest.js describe.js diagnose.js   parser-free analysis
    sections.js                 the deck's sections: one table (SECTIONS) + read/write functions
    template.js                 the starter deck, built from SECTIONS
    completion.js hover.js lint.js indent.js language.js index.js
    highlight.js                Lezer node -> highlight tag (one tag per colour role)
    theme.js                    dark and light palettes
data/                           the TextMate files the generated catalog comes from
scripts/                        gen-catalog.mjs, build-grammar.mjs
test/                           grammar, engine, highlight, sections, sync, editor (.mjs), sample.inp
usage.py                        example Dash app
```

## Setup

This folder is a complete Dash component project, and the built files are in
`dashcodemirror6/` (`dashcodemirror6.min.js`, `Dashcodemirror6.py`, ...), so
`from dashcodemirror6 import Dashcodemirror6` works from here, after
`pip install -e .`, or from the MCNP suite GUI (which finds this folder by itself).
To rebuild after changing `src/`:

```bash
npm install
npm test             # grammar, highlighting, sections, sync, editor
npm run build        # webpack bundle + the Python class (dash-generate-components)
```

(`webpack.config.js` sets `devtool: false`: the source map comes from
`SourceMapDevToolPlugin`, and setting both made webpack 5 stop with "Multiple assets
emit different content to the same filename dashcodemirror6.min.js.map".)

To put the component into a different, fresh Dash component project instead:

Start from the [dash-component-boilerplate](https://github.com/plotly/dash-component-boilerplate)
(or any existing Dash component project), then:

1. **Copy `src/lib/`** from this folder over the boilerplate's `src/lib/`
   (delete the example component). Do **not** copy this folder's
   `package.json` over yours: it has `"type": "module"`, which Dash's
   `webpack.config.js` (CommonJS) cannot load. The `package.json` here is for
   running the scripts and tests.

2. **Install the JavaScript dependencies** in the Dash component project:

   ```bash
   npm install --save @codemirror/state @codemirror/view @codemirror/language \
       @codemirror/commands @codemirror/autocomplete @codemirror/search @codemirror/lint \
       @lezer/common @lezer/lr @lezer/highlight
   ```

   (`prop-types` and `react` are already part of the boilerplate.) Nothing else
   is needed at build time: the compiled parser is already in `src/lib/mcnp/`.

3. **Build and install**

   ```bash
   npm run build        # bundles the JS and generates the Python class
   pip install -e .
   python usage.py
   ```

## Props

| Prop | Default | Notes |
| --- | --- | --- |
| `id` | | Dash component id |
| `value` | | Editor text. Read it as a callback `Input`, set it from a callback `Output`. If you leave it out, the editor starts with `defaultValue` (see [Starter deck](#starter-deck)) and `value` is filled in with that text. `value=""` starts empty. An unset `value` never clears the editor |
| `defaultValue` | | Text a new editor starts with when `value` is not set. Default: the built-in starter deck for `language='mcnp'`, empty otherwise. Only read when the editor is created |
| `title`, `cells`, `surfaces`, `physics`, `materials`, `sdef`, `tallies`, `variance`, `termination` | | MCNP only. One prop per section of the deck: the text under one banner (`c ------ Cell Specification ---`), without the banner line. Typing updates the ones that changed; setting one from a callback rewrites just that part of the deck. See [Sections](#sections) |
| `language` | `'mcnp'` | `'mcnp'`, or anything else for plain text |
| `theme` | `'one-dark'` | `'one-dark'`/`'dark'` or `'one-light'`/`'light'` |
| `readOnly` | `false` | |
| `lineNumbers` | `true` | |
| `lineWrapping` | `false` | |
| `foldGutter` | `true` | fold markers in the gutter |
| `tabSize` | `4` | |
| `completion` | `true` | snippets and autocompletion (opens while typing, or Ctrl-Space) |
| `hover` | `true` | documentation tooltips |
| `lint` | `true` | deck checks; results appear as squiggles, in the gutter and in `diagnostics` |
| `maxColumns` | `128` | line width limit in columns (tabs count up to 8): longer lines are errors, a ruler marks the limit, typing past it is refused. 128 is what MCNP6 reads (manual 4.4.1); MCNP5 reads 80; use `120` if that is your house rule. `0` turns all of it off. See [Line width](#line-width) |
| `enforceColumns` | `true` | refuse typed characters that would go past `maxColumns` (deleting, Enter, paste and callbacks are never blocked; they are flagged in `diagnostics` instead) |
| `ruler` | `true` | draw a thin vertical line after the last allowed column |
| `diagnostics` | `[]` | **output**: `[{line, column, severity, message}]`, at most 200; `severity` is `"error"`, `"warning"` or `"info"` |
| `height` / `width` | `'400px'` / `'100%'` | any CSS size; `height='auto'` grows with the content |
| `debounce` | `300` | ms after the last keystroke before `value` updates; `0` = every keystroke. Pending edits are always sent on blur |
| `className`, `style` | | applied to the wrapper `div` |

`value` set from a callback is applied as a minimal edit, so the cursor, scroll
position and undo history survive, and it is not echoed back to Dash. A `value`
that is just the text the editor last sent to Dash is ignored, so a late echo
can never overwrite what has been typed since.

If you wire the component into your own React app (as `src/demo/App.js` does),
remember that Dash *merges* the props the component reports. Do
`setState(prev => ({...prev, ...newProps}))`; replacing the state with
`newProps` drops `value` whenever the component reports something else, such
as `diagnostics`.

## Starter deck

An MCNP editor created without a `value` starts with a title and one banner per
section, and reports that text through `value` like any other edit:

```
Untitled MCNP deck
c ------ Cell Specification ----------------------------------------------------

c ------ Surface Specification -------------------------------------------------

c ------ Physics Specification -------------------------------------------------
c ------ Material Specification ------------------------------------------------
c ------ SDEF Specification ----------------------------------------------------
c ------ Tally Specification ---------------------------------------------------
c ------ Variance Reduction Specification --------------------------------------
c ------ Termination Specification ---------------------------------------------
```

Three ways to change it:

- **For every editor**: edit `DEFAULT_TITLE` and `DEFAULT_SECTIONS` in
  `src/lib/mcnp/template.js` (banner names, their order, the width), then rebuild.
- **For one editor**: pass your own text, `Dashcodemirror6(id="deck", defaultValue=MY_TEXT)`.
  `deckTemplate({title, sections, width})` in `template.js` builds a deck from a
  list of banner names if you would rather generate the text.
- **No starter text**: `value=""` (or `defaultValue=""`).

Two rules the template follows, and yours should too:

- Banners are comment cards, so the `c` must be followed by a blank: `c ------ Cells`,
  not `c------ Cells`. MCNP does not read the second form as a comment (manual 4.4.3),
  and the editor flags it.
- A blank line ends a block. A deck is the title and then exactly three
  blank-line-separated blocks (cells, surfaces, data), so the banners for the
  data cards sit together in the third block with no blank lines between them.
  Type your cards under the banner they belong to (press Enter at the end of the
  banner line). Blocks that hold only banners are fine for the editor: cards you
  add to any block are highlighted as that block's kind of card.

## Sections

For an MCNP deck every section of the deck is a Dash prop of its own, so a
callback can read or write the cells without touching (or even knowing about)
the rest of the deck:

| Prop | Is the text of |
| --- | --- |
| `title` | the title card (first line of the deck, after an optional `message:` block) |
| `cells` | the cell block, minus its `c ------ Cell Specification` banner |
| `surfaces` | the surface block, minus its `Surface Specification` banner |
| `physics` | the data cards under the `Physics Specification` banner (up to the next banner) |
| `materials` | ... under `Material Specification` |
| `sdef` | ... under `SDEF Specification` |
| `tallies` | ... under `Tally Specification` |
| `variance` | ... under `Variance Reduction Specification` |
| `termination` | ... under `Termination Specification` |

```python
from dash import Dash, Input, Output, dcc, html
from dashcodemirror6 import Dashcodemirror6

MATERIALS = {
    "water": "m1 1001 2 8016 1\nmt1 lwtr.20t",
    "lead": "m1 82000 1",
}

app = Dash(__name__)
app.layout = html.Div([
    dcc.Dropdown(id="pick", options=list(MATERIALS), value="water"),
    Dashcodemirror6(id="deck", height="600px"),
    html.Pre(id="n"),
])

@app.callback(Output("n", "children"), Input("deck", "cells"), Input("deck", "tallies"))
def count(cells, tallies):             # runs when the user edits the cells or the tallies
    cells, tallies = cells or "", tallies or ""   # None until the editor has reported
    return f"{len(cells.splitlines())} cell lines, {len(tallies.splitlines())} tally lines"

@app.callback(Output("deck", "materials"), Input("pick", "value"))
def set_materials(choice):             # rewrites the material section only
    return MATERIALS[choice]
```

The section props are *views of `value`*, not separate documents. `value` is
still the whole deck and still works as before; typing in the editor updates
`value` and whichever section props changed, in one update, and setting a
section prop from a callback rewrites that part of the text and updates `value`
(and the other way round). Rules:

- **Only the section changes.** The rest of the deck (other sections, your
  comments, line endings) stays byte for byte as it was.
- **Banners are the markers.** A section starts after its banner, a comment
  card `c ------ <Name> ----...` (the dashes after the name are optional; case
  and spacing in the name do not matter). The banner itself is never part of the
  prop. Lines in the data block *above* the first banner belong to no section
  prop; they are only in `value`. If a banner appears twice, the first counts.
- **A blank line ends a block**, so blank lines are removed from what you set.
  Comment lines are kept.
- **A section the deck does not have yet is added**, with its banner (a missing
  data section goes at the end of the data block, missing blocks are created in
  the right order). A deck that is empty is first filled with the starter deck.
- **`''` empties a section** (its banner stays, so the block is never empty);
  `None`/unset leaves it alone. Setting a section on a `CONTINUE` deck is ignored
  for `cells` and `surfaces`, which a restart deck does not have.
- **Start-up.** Section props you pass in `Dashcodemirror6(...)` are put into
  the starting text (the starter deck unless you gave `value`/`defaultValue`),
  and the editor then reports the resulting deck back, so every prop is filled in.
- Section props are for `language='mcnp'`. Other languages only have `value`.

To add a section, add a row to `SECTIONS` in `src/lib/mcnp/sections.js` (prop
name, which block it lives in, banner text) and a matching `PropTypes.string`
in the component. The starter deck, the reading and the writing follow from that
one table; `npm run build` regenerates the Python class.

## Line width

MCNP reads at most **128 columns** of a line in MCNP6 (manual section 4.4.1;
MCNP5 reads 80) and ignores the rest, silently. The editor therefore:

- marks the limit with a thin **ruler** (`ruler`),
- **refuses typed characters** that would push a line past it
  (`enforceColumns`; deleting, pressing Enter, pasting and your own callbacks are
  never blocked, so no text is ever lost or rewritten),
- reports every longer line as an **error** in `diagnostics`, with the part that
  MCNP would ignore underlined. This also catches pasted text and text set from
  callbacks.

A tab counts as up to 8 columns (tab stops are every 8, as MCNP expands them
before it counts). The default is the manual's 128; set `maxColumns=120` (or `80`
for MCNP5) to use another limit, `enforceColumns=False` to flag without
refusing, or `maxColumns=0` for no limit at all.

## Colours

Each role gets its own colour in both themes (`theme.js`). In a cell card:

| Role | Dark | Style |
| --- | --- | --- |
| cell id (the one the card defines) | orange | bold |
| cell reference (`LIKE n`, `#n`) | orange | dotted underline |
| material number | green | semibold |
| void material (`0`) | muted green | italic |
| density | yellow | |
| surface id | blue | |
| `-` sense | red | bold |
| `+` sense | violet | bold |
| `:` union | pink | bold |
| `#` complement | light grey | bold |
| cell keywords (`imp`, `vol`, `fill`, ...), particles | blue, red | |

Elsewhere: the surface number a surface card defines is bold blue, its type
amber (macrobodies orange), the `TRn` number teal, tally ids rose, source
distribution ids (`SIn`, `SPn`, `d1`) sand, ZAIDs light green, `Mn` fractions
peach, library ids and file names green, shorthand (`3i`, `5r`, `j`) italic.
Card names are coloured by category. To change a colour edit the palettes at
the top of `theme.js`; to add a role add a tag in `highlight.js` and a rule in
`theme.js`. `npm test` checks that the roles above stay distinguishable.

## Folding

Click the arrow in the fold gutter (or `Ctrl-Shift-[` / macOS `Cmd-Alt-[` on the line). Each line offers the
largest thing that starts on it; what is inside still folds on its own:

| line | folds |
| --- | --- |
| a card over several lines (continuation lines or `&`) | the card, M cards included |
| `SIn` | the distribution: `SIn` and the `SPn` / `SBn` / `DSn` cards that follow it |
| `DEn` | the response: `DEn` + `DFn` |
| `Fn` (or `FCn`) | the tally with the cards of the same number that follow it (`En`, `Tn`, `Cn`, `FMn`, `DEn`/`DFn`, `EMn`, …) |
| the title / the blank line before a block | the cell, surface or data block; its delimiter stays in view, "⋯ n lines" under it |
| the first of 3+ comment cards in a row | the comment run |
| `message:` / the first line after the deck | the message block / trailing text |

The rules are in `src/lib/mcnp/fold.js` (a fold service over the Lezer tree; block
extents come from `delimiters.js`).

## Block delimiters

An MCNP deck separates its blocks with blank lines, which are easy to lose in a long
deck. The editor draws a line above each block:

```
Sphere
c ------ Cell cards ---------------------------------------------------------
1  1 -0.998  -1  imp:n=1
2  0          1  imp:n=0

c ------ Surface cards ------------------------------------------------------
1  so  10

c ------ Data cards ---------------------------------------------------------
mode n
```

It looks like a comment card (the comment colour), but it is drawn by the editor
(CodeMirror block widgets), not part of the text: it can't be edited, selected or
deleted, it isn't copied, and `value` (the deck file) never contains it. A block
holding only comment cards gets one too. It is drawn after the line that ends the
previous block (the title, or the blank separator), where the block's fold starts, so
folding a block leaves its delimiter in view with "⋯ n lines" under it. Where the
blocks are is read from the text the way MCNP reads it (blank-line separated, after an
optional `message:` block; a `continue` deck has a data block only); typing inside a
card only maps the positions, so it costs nothing on large decks.

`src/lib/mcnp/delimiters.js`; part of `mcnp()`.

## Keys

| | |
| --- | --- |
| `Ctrl-Space` | open completion (also opens while typing a card, keyword or after `=`/`:`) |
| `Tab` / `Shift-Tab` | next/previous snippet field while a snippet is active; indent otherwise |
| `Ctrl-F` | search (`Ctrl-G` next match) |
| `Ctrl-Shift-[` / `Ctrl-Shift-]` | fold / unfold at the cursor (macOS: `Cmd-Alt-[` / `Cmd-Alt-]`) |
| `Ctrl-Alt-[` / `Ctrl-Alt-]` | fold all / unfold all (same keys on macOS) |
| `F8` / `Shift-F8` | next / previous diagnostic |
| `Ctrl-Shift-M` | diagnostics panel |
| `Ctrl-Z` / `Ctrl-Y` | undo / redo |

(`Cmd` instead of `Ctrl` on macOS.)

## Using the MCNP language without Dash

```js
import {EditorView, keymap, lineNumbers} from "@codemirror/view"
import {EditorState} from "@codemirror/state"
import {defaultKeymap, history, historyKeymap} from "@codemirror/commands"
import {autocompletion, completionKeymap} from "@codemirror/autocomplete"
import {mcnp, mcnpDark} from "./src/lib/mcnp/index.js"

new EditorView({
  parent: document.body,
  state: EditorState.create({
    doc: "title\n1 0 -1\n\n1 so 5\n\nmode n\n",
    extensions: [
      lineNumbers(), history(), autocompletion({icons: true}),
      keymap.of([...defaultKeymap, ...historyKeymap, ...completionKeymap]),
      mcnp({completion: true, hover: true, lint: true}),
      mcnpDark,
    ],
  }),
})
```

`mcnp()` takes `{completion, hover, lint, indent}`; `lint` can be an object
`{maxColumns, references, duplicates, unknownCards, trailingText, gutter, delay, onDiagnostics}`.
`autocompletion()` must be present for the completion source to be shown (it is
part of `basicSetup` if you use that).

## Syntax coverage

Checked against the MCNP6.3 manual (`src/data/`). The grammar has a place for:

- the optional `message:` block, the title (which may be blank), the three
  blocks separated by blank lines, and the text after the last blank line;
  restart decks (title `CONTINUE`, then data cards only);
- comment cards (`c` in columns 1-5), `$` comments, `&` and 5-column-indent
  continuation, vertical (`#`) input format, `fc`/`sc` free text;
- cells: `j m d geometry params`, void cells, `LIKE n BUT`, signed surfaces,
  intersection (space), union (`:`), complement (`#n`, `#(...)`), parentheses,
  keywords with particle lists (`imp:n,p=`), `TMP`/`WWN` without `=`, `fill=n (transform)`;
- surfaces: transform number (negative = periodic) before the type, the `*`
  (reflecting) prefix and `+1` (white boundary; the `+` is coloured with its number),
  every quadric and macrobody in the manual, `X`/`Y`/`Z` by points;
- data cards: every card the TextMate grammar knows, by category, with their
  numbered forms (`Fn`, `SIn`, `TRn`, `Mn`, `MTn` ...), every particle
  designator in the manual (including the punctuation ones such as `#`, `*`, `+`, `|`, `/`), ZAID and library ids, `nR`/`nI`/`xM`/`nJ`/`nLOG`
  shorthand, Fortran `D` exponents.

Anything else is kept as it is typed: see below.

## Unrecognized syntax

Syntax the grammar does not know never removes or rewrites your text, and it
never switches the rest of the deck off. An unknown card becomes a `Stray` (or
`UnknownCard`) node: it is shown plainly, the cards above and below it are
highlighted as usual, and the linter reports it as an `info` diagnostic
("Unrecognized syntax ..."). Likewise completion, hover and the checker catch
their own errors, so a line they do not understand simply gets no tooltip or
suggestion.

## Where the language data comes from

| Data | Source |
| --- | --- |
| Card names by category, cell keywords, surface types, keywords and enumerated values per card | generated from `data/mcnp.tmLanguage.json` |
| Snippet templates, default values and per-argument documentation | generated from `data/mcnp.tmSnippets.json` |
| Surface parameter lists, periodic table, library classes, shorthand rules | written by hand in `catalog.extra.js` |

To pick up a new version of the TextMate files, replace the two files in `data/` and run

```bash
npm install
npm run gen
```

This rewrites `catalog.generated.js` and `snippets.generated.js` only. Everything
else (completion, hover, tokenizers) reads those tables, so new cards and keywords
work immediately. Hand-written additions go in `catalog.extra.js`, never in the
generated files.

## Changing the grammar

The Lezer grammar decides the *structure* (blocks, cards, cell geometry,
continuation lines). Word-level decisions (is this word a surface type, a card
of the tally category, a keyword?) are made in `tokens.js` from the generated
tables. Edit `mcnp.grammar` or add a term in `tokens.js`, then:

```bash
npm install            # needs @lezer/generator (dev dependency)
npm run build:grammar  # rewrites parser.js and parser.terms.js
npm test
```

`node test/grammar.mjs` also fails if `parser.js` is out of date with
`mcnp.grammar`.

## Tests

```bash
npm install
npm test
```

- `test/grammar.mjs`: the compiled parser on `test/sample.inp` (which node every
  kind of number gets), layout edge cases (more than three blocks, `CONTINUE`,
  blank title, CRLF, empty and comment-only blocks, the starter deck), unrecognized syntax, 400 random edits (never throws,
  incremental parse equals a fresh one), and, if `@lezer/generator` is
  installed, that `parser.js` matches `mcnp.grammar`.
- `test/engine.mjs`: scan, diagnostics, hover and completion on odd decks (none may throw).
- `test/highlight.mjs`: every role has a colour in both themes, the roles that sit
  side by side in a cell card differ, and no token in the sample is left unstyled.
- `test/sections.mjs`: reading and writing sections as strings: round trips on
  the starter deck, a filled deck, a deck without banners, CRLF, trailing text;
  missing sections and blocks, clearing, `CONTINUE` decks.
- `test/sync.mjs`: the Dash protocol behind the section props: starting text,
  echo suppression, an unset prop never clears anything, outside changes to
  `value` or to one section, and that the exchange settles (no loops).
- `test/editor.mjs`: the language on a live CodeMirror state: the starter deck,
  decks with more than three blocks, the notes for unrecognized syntax, and the
  column limit (typing refused past it; deleting, Enter, paste not blocked).
- `test/delimiters.mjs`: where the block delimiters go (message block, `continue`
  decks, repeated blank lines, comment-only blocks, trailing text), that each sits
  where its block's fold starts, and that the positions stay right through edits
  (typing in a card, in a separator line, 400 random edits).

The sources are ES modules and your `package.json` is not, so the tests run on a
temporary copy of `src/lib/mcnp` (see `test/_harness.mjs`); nothing in your tree is touched.

## Known limitations

- The deck layout rules follow the MCNP manual as understood from the
  TextMate grammar and the snippets; there is no MCNP executable behind them.
  Things the checker cannot know are not reported: it flags what is *absent* in
  this file only, so reference checks are skipped when the deck has a `read` card.
- Comment cards (`c` in columns 1-5) and `$` comments are never completed or
  hovered; the message block, title and the text after the data block are not
  parsed as cards.
- Number roles come from where a number sits in a card (first number of a cell
  card, number after a surface's sense, digits glued to a card name ...). The
  entries of data cards such as `Fn`, `En` or `SDEF` are coloured as plain
  numbers; their meaning is in the hover documentation.
- Keywords that are not in the TextMate grammar (and so not in the generated
  catalog) are shown as plain names; add them to `catalog.extra.js`.
- The snippet file contains a bare-string `"ARB"` entry (not a snippet); it is
  skipped, and the `ARB macrobody` snippet is used instead. A few other quirks of
  the snippet file are corrected when it is converted (see the header of
  `scripts/lib/snippets.mjs`).

## Troubleshooting

- **Editor is blank inside a `dcc.Tabs` panel:** the component re-measures itself
  when its container is resized; make sure you are on the latest build.
- **Webpack: `Can't resolve '@codemirror/...'`:** step 2 was skipped, or run
  `npm install` again in the component project.
- **Two copies of `@codemirror/state`/`@codemirror/view`:** CodeMirror breaks
  (`Unrecognized extension value`) if more than one copy is bundled. Run
  `npm ls @codemirror/state @codemirror/view` and dedupe.
