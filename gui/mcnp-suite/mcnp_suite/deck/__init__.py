"""The MCNP deck: what the tabs read from it and the edits they make to it.

    deck.parse(text)         the deck as the tabs see it (materials, tallies, cells …)
    deck.add_tally(...) …    edits: each takes the deck text and returns the new text
    deck.syntax              the deck as text: blocks, cards, cell / surface records, and
                             the primitives edits are made of (wrap, splice …)

Modules: ``syntax`` (text), ``model`` (reading), ``edit`` (edits) — re-exported here — and
``cardio`` (any data card or cell parameter, generically), ``cardspec`` (the catalogue of
cards the Source, Physics and Variance Reduction tabs edit), ``refs`` (what uses a cell or
surface; renumbering), ``reports`` (the PRINT card), ``study`` (parameter studies).
"""
from . import syntax
from .edit import (MAX_COLUMNS, add_fmesh, add_material, add_tally, clear_response, drop_cards,
                   material_card, next_material_number, next_tally_number, reassign_strays,
                   set_card_comment, set_cell_material, set_fmesh_bins, set_fmesh_keyword,
                   set_material_keyword, set_prefix, set_response, set_tally_card,
                   set_tally_entities, set_zaid_suffix, stash_tallies, unstash_tallies)
from .model import (FMESH_AXIS, FMESH_KEYWORDS, M_KEYWORDS, MESH_TAGS, MODIFIER_CARDS, TALLY_FAMILY,
                    TALLY_KINDS, bin_count, entity_names, fmesh_keywords, library_ref, live_cards,
                    material_cards, material_record, mesh_tag, parse, stash_cards, stray_modifiers,
                    tally_lines, tally_records, tally_sequence, tally_targets)
from .syntax import CONT, MACROBODY_FACETS, STASH, WIDTH, Blocks, Card

__all__ = ["syntax", "drop_cards", "CONT", "MACROBODY_FACETS", "STASH", "WIDTH", "Blocks", "Card",
           "TALLY_KINDS", "TALLY_FAMILY", "FMESH_KEYWORDS", "FMESH_AXIS", "M_KEYWORDS",
           "material_record", "material_cards", "bin_count", "parse", "fmesh_keywords",
           "mesh_tag", "tally_records", "stash_cards", "library_ref", "tally_targets",
           "tally_lines", "entity_names", "MODIFIER_CARDS", "live_cards", "stray_modifiers",
           "tally_sequence", "MESH_TAGS", "set_zaid_suffix", "set_material_keyword",
           "set_card_comment", "MAX_COLUMNS", "reassign_strays", "next_tally_number",
           "add_tally", "stash_tallies", "unstash_tallies", "set_tally_entities", "add_fmesh",
           "set_fmesh_bins", "set_fmesh_keyword", "set_tally_card", "set_prefix",
           "set_response", "clear_response", "material_card", "next_material_number",
           "add_material", "set_cell_material"]
