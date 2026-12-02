// Editor themes: one dark, one light. Each is chrome (EditorView.theme) plus a
// highlight style that colours the standard tags and the MCNP tags from
// highlight.js. `baseTheme` (icons, hover tooltips) is shared.
//
// Colour roles (see the tag list in highlight.js): every kind of number in a
// deck gets its own hue, so a glance at a cell card tells cell id (orange),
// material (green), density (yellow), and each surface's sense (red for -,
// violet for +) from the surface ids (blue) it refers to; ":" is pink. A parameter
// study's {placeholder} is magenta on a tinted ground, wherever it stands.
import {EditorView} from "@codemirror/view"
import {HighlightStyle, syntaxHighlighting} from "@codemirror/language"
import {tags as t} from "@lezer/highlight"
import {mcnpTags as m} from "./highlight.js"

// ---- palettes ------------------------------------------------------------------

const dark = {
  bg: "#282c34", fg: "#abb2bf", gutter: "#7d8799", line: "#2c313a", sel: "#3e4451", cursor: "#528bff",
  panel: "#21252b", tooltip: "#353a42", border: "#181a1f",
  // data card names, by category
  geometry: "#61afef", transform: "#2fd6c3", material: "#98c379", physics: "#c678dd", source: "#d19a66",
  tally: "#e06c75", perturb: "#56b6c2", mesh: "#4ec9b0", variance: "#e5c07b", control: "#c8ccd4", misc: "#7d8799",
  // numbers with a role
  cellId: "#ff9f43", surfaceId: "#48b9ff", materialId: "#7fe18b", voidMaterial: "#6f9f78", density: "#f6e27f",
  transformId: "#2fd6c3", tallyId: "#f28b95", distId: "#e0b080", cardId: "#9aa5b8",
  senseNeg: "#ff5c5c", sensePos: "#b48cff", union: "#ff7ad9", complement: "#d7dae0",
  zaid: "#a5d6a7", fraction: "#f2b48a",
  surface: "#e5c07b", macro: "#d19a66", number: "#d19a66", prop: "#61afef", enumv: "#56b6c2",
  lib: "#98c379", atom: "#e06c75", comment: "#7d8799", label: "#e5c07b", name: "#abb2bf", op: "#c8ccd4",
  heading: "#e5c07b", placeholder: "#f0a6ff", placeholderBg: "rgba(240, 166, 255, 0.14)",
}
const light = {
  bg: "#ffffff", fg: "#24292f", gutter: "#8c959f", line: "#f3f5f7", sel: "#d7e4f7", cursor: "#0969da",
  panel: "#f6f8fa", tooltip: "#ffffff", border: "#d0d7de",
  geometry: "#0b5cad", transform: "#0f766e", material: "#1a7f37", physics: "#8250df", source: "#b35900",
  tally: "#cf222e", perturb: "#0a7a8c", mesh: "#0f766e", variance: "#8a6500", control: "#4b535c", misc: "#8c959f",
  cellId: "#b85400", surfaceId: "#0369a1", materialId: "#15803d", voidMaterial: "#5d8a66", density: "#7d6b00",
  transformId: "#0f7a8a", tallyId: "#b4232b", distId: "#8a5a1a", cardId: "#5f6b7a",
  senseNeg: "#d12a4f", sensePos: "#6d3fd1", union: "#b6228f", complement: "#3d4650",
  zaid: "#2e7d32", fraction: "#9a5a24",
  surface: "#953800", macro: "#b35900", number: "#0550ae", prop: "#116329", enumv: "#6639ba",
  lib: "#0a3069", atom: "#bf3989", comment: "#6e7781", label: "#953800", name: "#24292f", op: "#57606a",
  heading: "#1f2328", placeholder: "#a1239b", placeholderBg: "rgba(161, 35, 155, 0.09)",
}

function highlight(p) {
  return HighlightStyle.define([
    // data card names
    {tag: m.geometryCard, color: p.geometry, fontWeight: "600"},
    {tag: m.transformCard, color: p.transform, fontWeight: "600"},
    {tag: m.materialCard, color: p.material, fontWeight: "600"},
    {tag: m.compositionCard, color: p.material, fontWeight: "700"},
    {tag: m.physicsCard, color: p.physics, fontWeight: "600"},
    {tag: m.sourceCard, color: p.source, fontWeight: "600"},
    {tag: m.tallyCard, color: p.tally, fontWeight: "600"},
    {tag: m.perturbCard, color: p.perturb, fontWeight: "600"},
    {tag: m.meshCard, color: p.mesh, fontWeight: "600"},
    {tag: m.varianceCard, color: p.variance, fontWeight: "600"},
    {tag: m.controlCard, color: p.control, fontWeight: "600"},
    {tag: m.miscCard, color: p.misc, fontWeight: "600"},
    {tag: m.labelCard, color: p.tally, fontWeight: "600", fontStyle: "italic"},
    {tag: m.verticalMark, color: p.physics, fontWeight: "700"},
    {tag: m.continueTitle, color: p.physics, fontWeight: "bold"},

    // surfaces
    {tag: m.surfaceType, color: p.surface},
    {tag: m.macrobody, color: p.macro, fontWeight: "600"},

    // numbers with a role
    {tag: m.cellDef, color: p.cellId, fontWeight: "700"},
    {tag: m.cellRef, color: p.cellId, textDecoration: "underline dotted"},
    {tag: m.surfaceDef, color: p.surfaceId, fontWeight: "700"},
    {tag: m.surfaceRef, color: p.surfaceId},
    {tag: m.materialId, color: p.materialId, fontWeight: "600"},
    {tag: m.voidMaterial, color: p.voidMaterial, fontStyle: "italic"},
    {tag: m.density, color: p.density},
    {tag: m.transformId, color: p.transformId},
    {tag: m.tallyId, color: p.tallyId},
    {tag: m.distId, color: p.distId},
    {tag: m.cardId, color: p.cardId},
    {tag: m.distRef, color: p.distId, fontStyle: "italic"},
    {tag: m.zaid, color: p.zaid, fontWeight: "600"},
    {tag: m.fraction, color: p.fraction},

    // geometry operators
    {tag: m.senseNeg, color: p.senseNeg, fontWeight: "700"},
    {tag: m.sensePos, color: p.sensePos, fontWeight: "700"},
    {tag: m.unionOp, color: p.union, fontWeight: "700"},
    {tag: m.complementOp, color: p.complement, fontWeight: "700"},

    {tag: m.placeholder, color: p.placeholder, backgroundColor: p.placeholderBg,
     borderRadius: "3px", fontWeight: "600"},
    {tag: m.cellKey, color: p.prop},
    {tag: t.propertyName, color: p.prop},
    {tag: m.particle, color: p.atom},
    {tag: m.shorthand, color: p.number, fontStyle: "italic"},
    {tag: m.libraryId, color: p.lib},
    {tag: m.filePath, color: p.lib, textDecoration: "underline"},
    {tag: t.number, color: p.number},
    {tag: t.atom, color: p.atom},
    {tag: t.className, color: p.material},
    {tag: t.labelName, color: p.label},
    {tag: t.keyword, color: p.physics},
    {tag: t.constant(t.name), color: p.enumv},
    {tag: t.variableName, color: p.name},
    {tag: [t.operator, t.definitionOperator, t.separator, t.punctuation, t.paren], color: p.op},
    {tag: t.string, color: p.lib, fontStyle: "italic"},
    {tag: [t.comment, t.lineComment], color: p.comment, fontStyle: "italic"},
    {tag: t.meta, color: p.comment},
    {tag: t.heading, color: p.heading, fontWeight: "bold"},
    {tag: t.invalid, color: "#ff5555"},
  ])
}

function chrome(p, isDark) {
  return EditorView.theme({
    "&": {color: p.fg, backgroundColor: p.bg},
    ".cm-content": {caretColor: p.cursor},
    ".cm-cursor, .cm-dropCursor": {borderLeftColor: p.cursor},
    "&.cm-focused > .cm-scroller > .cm-selectionLayer .cm-selectionBackground, .cm-selectionBackground, .cm-content ::selection": {backgroundColor: p.sel},
    ".cm-activeLine": {backgroundColor: p.line},
    ".cm-gutters": {backgroundColor: p.bg, color: p.gutter, border: "none"},
    ".cm-activeLineGutter": {backgroundColor: p.line},
    ".cm-foldPlaceholder": {backgroundColor: "transparent", border: "none", color: p.gutter},
    ".cm-mcnp-delimiter": {color: p.comment},
    ".cm-panels": {backgroundColor: p.panel, color: p.fg},
    ".cm-panels.cm-panels-top": {borderBottom: `1px solid ${p.border}`},
    ".cm-panels.cm-panels-bottom": {borderTop: `1px solid ${p.border}`},
    ".cm-searchMatch": {backgroundColor: isDark ? "#72a1ff59" : "#ffdf5d99", outline: `1px solid ${isDark ? "#457dff" : "#d4a72c"}`},
    ".cm-searchMatch.cm-searchMatch-selected": {backgroundColor: isDark ? "#6199ff2f" : "#ffbf0066"},
    ".cm-selectionMatch": {backgroundColor: isDark ? "#aafe661a" : "#e6f2d0"},
    "&.cm-focused .cm-matchingBracket, &.cm-focused .cm-nonmatchingBracket": {backgroundColor: isDark ? "#bad0f847" : "#cfe5ff"},
    ".cm-tooltip": {border: `1px solid ${p.border}`, backgroundColor: p.tooltip, color: p.fg},
    ".cm-tooltip .cm-tooltip-arrow:before": {borderTopColor: "transparent", borderBottomColor: "transparent"},
    ".cm-tooltip .cm-tooltip-arrow:after": {borderTopColor: p.tooltip, borderBottomColor: p.tooltip},
    ".cm-tooltip-autocomplete": {
      "& > ul > li[aria-selected]": {backgroundColor: p.sel, color: p.fg},
    },
    ".cm-completionDetail": {color: p.gutter, fontStyle: "normal", marginLeft: "0.8em"},
  }, {dark: isDark})
}

/** The highlight styles on their own (used by the tests, and reusable in your own theme). */
export const mcnpDarkStyle = highlight(dark)
export const mcnpLightStyle = highlight(light)

/** Dark theme (colours follow One Dark). */
export const mcnpDark = [chrome(dark, true), syntaxHighlighting(mcnpDarkStyle)]
/** Light theme. */
export const mcnpLight = [chrome(light, false), syntaxHighlighting(mcnpLightStyle)]

// ---- shared: completion icons, hover tooltips -----------------------------------------

const icon = (type, glyph) => ({[`.cm-completionIcon-${type}:after`]: {content: `'${glyph}'`}})

export const baseTheme = EditorView.baseTheme({
  ...icon("snippet", "⌗"),
  ...icon("card", "▪"),
  ...icon("property", "◇"),
  ...icon("flag", "⚑"),
  ...icon("enum", "≡"),
  ...icon("particle", "●"),
  ...icon("surface", "◯"),
  ...icon("macrobody", "▢"),
  ".cm-completionIcon": {fontSize: "90%", width: ".8em", display: "inline-block", textAlign: "center", paddingRight: ".6em", opacity: "0.7", boxSizing: "content-box"},
  ".cm-tooltip.cm-completionInfo": {whiteSpace: "pre-line"},

  ".cm-mcnp-hover": {padding: "6px 10px", maxWidth: "460px", fontSize: "90%", lineHeight: "1.4"},
  ".cm-mcnp-hover-heading": {fontWeight: "600", fontFamily: "monospace"},
  ".cm-mcnp-hover-sub": {opacity: "0.7", fontSize: "88%", marginBottom: "3px"},
  ".cm-mcnp-hover-line": {whiteSpace: "pre-wrap", wordBreak: "break-word"},
})
