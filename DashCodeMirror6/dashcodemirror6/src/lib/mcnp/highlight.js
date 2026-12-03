import {styleTags, tags as t, Tag} from "@lezer/highlight"

/**
 * Custom tags. Each has a standard parent, so themes that don't know about
 * MCNP still colour them sensibly; theme.js styles them individually.
 *
 * Roles that can be told apart by colour:
 *   cellDef / cellRef        cell numbers: the one a cell card defines, and references (LIKE n, #n)
 *   surfaceDef / surfaceRef  surface numbers: the one a surface card defines, and those in a cell's geometry
 *   senseNeg / sensePos      the - and + in front of a surface in a cell's geometry
 *   unionOp / complementOp   ":" and "#" in a cell's geometry
 *   materialId / voidMaterial  the material of a cell (and the n in Mn, MTn, MXn), and the 0 of a void cell
 *   density                  the density of a cell
 *   transformId              TRn numbers (surface cards, TRn cards)
 *   tallyId / distId / cardId  the digits of Fn, SIn and every other numbered card
 *   zaid / fraction          the nuclides and the amounts on an Mn card
 */
export const mcnpTags = {
  // data card names, by category
  geometryCard: Tag.define(t.keyword),
  transformCard: Tag.define(t.keyword),
  materialCard: Tag.define(t.keyword),
  compositionCard: Tag.define(t.keyword),
  physicsCard: Tag.define(t.keyword),
  sourceCard: Tag.define(t.keyword),
  tallyCard: Tag.define(t.keyword),
  perturbCard: Tag.define(t.keyword),
  meshCard: Tag.define(t.keyword),
  varianceCard: Tag.define(t.keyword),
  controlCard: Tag.define(t.keyword),
  miscCard: Tag.define(t.keyword),
  labelCard: Tag.define(t.keyword),
  verticalMark: Tag.define(t.keyword),
  continueTitle: Tag.define(t.heading),

  // surfaces
  surfaceType: Tag.define(t.typeName),
  macrobody: Tag.define(t.typeName),

  // numbers with a role
  cellDef: Tag.define(t.labelName),
  cellRef: Tag.define(t.labelName),
  surfaceDef: Tag.define(t.labelName),
  surfaceRef: Tag.define(t.labelName),
  materialId: Tag.define(t.className),
  voidMaterial: Tag.define(t.atom),
  density: Tag.define(t.number),
  transformId: Tag.define(t.labelName),
  tallyId: Tag.define(t.labelName),
  distId: Tag.define(t.labelName),
  cardId: Tag.define(t.labelName),
  distRef: Tag.define(t.labelName),
  zaid: Tag.define(t.string),
  fraction: Tag.define(t.number),

  // geometry operators
  senseNeg: Tag.define(t.operator),
  sensePos: Tag.define(t.operator),
  unionOp: Tag.define(t.operator),
  complementOp: Tag.define(t.operator),

  shorthand: Tag.define(t.number),
  libraryId: Tag.define(t.string),
  filePath: Tag.define(t.string),
  particle: Tag.define(t.atom),
  cellKey: Tag.define(t.propertyName),
  placeholder: Tag.define(t.variableName),   // {name}: a parameter study's
}

const c = mcnpTags

// Node names come from mcnp.grammar.
export const mcnpHighlighting = styleTags({
  Title: t.heading,
  ContinueTitle: c.continueTitle,
  Message: t.meta,
  Comment: t.lineComment,
  Post: t.comment,
  FreeText: t.string,

  GeometryCard: c.geometryCard,
  TransformCard: c.transformCard,
  MaterialCard: c.materialCard,
  CompositionCard: c.compositionCard,
  PhysicsCard: c.physicsCard,
  SourceCard: c.sourceCard,
  TallyCard: c.tallyCard,
  PerturbCard: c.perturbCard,
  MeshCard: c.meshCard,
  VarianceCard: c.varianceCard,
  ControlCard: c.controlCard,
  MiscCard: c.miscCard,
  ReadName: c.miscCard,
  LabelCard: c.labelCard,
  VerticalMark: c.verticalMark,
  UnknownCard: t.variableName,

  // cell cards
  CellNumber: c.cellDef,
  CellRef: c.cellRef,
  MaterialNumber: c.materialId,
  VoidMaterial: c.voidMaterial,
  Density: c.density,
  "Like But": t.keyword,
  SurfaceId: c.surfaceRef,
  SenseNeg: c.senseNeg,
  SensePos: c.sensePos,
  UnionOp: c.unionOp,
  ComplementOp: c.complementOp,

  // surface cards
  SurfaceNumber: c.surfaceDef,
  TransformNumber: c.transformId,
  SurfaceType: c.surfaceType,
  MacrobodyType: c.macrobody,
  UnknownSurface: t.variableName,

  // numbered data cards
  MaterialId: c.materialId,
  TransformId: c.transformId,
  TallyId: c.tallyId,
  DistId: c.distId,
  CardId: c.cardId,
  DistRef: c.distRef,
  ZaidNumber: c.zaid,
  FractionNumber: c.fraction,

  CellKey: c.cellKey,
  ParamName: t.propertyName,
  "ParticleList ParticleName": c.particle,
  EnumValue: t.constant(t.name),
  Name: t.variableName,
  LibraryId: c.libraryId,
  FilePath: c.filePath,
  Shorthand: c.shorthand,
  Number: t.number,
  Placeholder: c.placeholder,
  Other: t.punctuation,

  Prefix: t.operator,
  "#": t.operator,
  "=": t.definitionOperator,
  ":": t.separator,
  "( )": t.paren,
  Continuation: t.punctuation,
})
