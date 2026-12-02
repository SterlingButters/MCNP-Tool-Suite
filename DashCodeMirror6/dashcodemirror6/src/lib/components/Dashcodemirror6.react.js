import React, {useEffect, useRef} from 'react';
import PropTypes from 'prop-types';
import {EditorState} from '@codemirror/state';
import {EditorView} from '@codemirror/view';

import {
    External,
    createExtensions,
    diffRange,
    foldGutterExtension,
    languageExtension,
    lineNumbersExtension,
    makeCompartments,
    readOnlyExtension,
    tabSizeExtension,
    themeExtension,
    wrappingExtension,
} from '../editor/setup';
import {DeckSync} from '../editor/sync';
import {SECTION_PROPS} from '../mcnp/sections';

/**
 * Dashcodemirror is a CodeMirror 6 editor for Dash with first-class support
 * for MCNP input decks: syntax highlighting (a Lezer grammar), snippets and
 * autocompletion for cards and keywords, hover documentation, diagnostics,
 * folding and card-aware indentation.
 *
 * The editor text is exposed as the `value` prop. Read it in a callback with
 * `Input('my-editor', 'value')`, or write to it from a callback with
 * `Output('my-editor', 'value')`. For MCNP decks each section of the deck is
 * also a prop of its own (`title`, `cells`, `surfaces`, `physics`,
 * `materials`, `sdef`, `tallies`, `variance`, `termination`): read or write
 * just that part. Problems found in the deck are exposed as `diagnostics`.
 */
const Dashcodemirror = (props) => {
    const {
        id,
        value,
        defaultValue,
        language,
        theme,
        readOnly,
        lineNumbers,
        lineWrapping,
        foldGutter,
        tabSize,
        completion,
        hover,
        lint,
        maxColumns,
        enforceColumns,
        ruler,
        height,
        width,
        debounce,
        className,
        style,
        setProps,
    } = props;
    // The section props, in the order of SECTION_PROPS.
    const sectionValues = SECTION_PROPS.map((name) => props[name]);

    const hostRef = useRef(null);
    const viewRef = useRef(null);
    const timerRef = useRef(null);
    const emitRef = useRef(() => {});
    const mounted = useRef(false);
    const compRef = useRef(null);
    if (compRef.current === null) {
        compRef.current = makeCompartments();
    }

    // Keep the latest callbacks/settings reachable from long-lived
    // CodeMirror handlers without re-creating the editor.
    const setPropsRef = useRef(setProps);
    const debounceRef = useRef(debounce);
    const lastDiagnostics = useRef('[]');
    const languageRef = useRef(language);
    languageRef.current = language;
    // Keeps the editor text and the props `value`, `title`, `cells` ... in
    // step (sync.js): what Dash has, what the editor starts with, what to send.
    const syncRef = useRef(null);
    if (syncRef.current === null) {
        syncRef.current = new DeckSync(props);
    }
    setPropsRef.current = setProps;
    debounceRef.current = debounce;

    const onDiagnostics = (list) => {
        // Only talk to Dash when something changed, and cap the payload.
        const next = list.slice(0, 200);
        const key = JSON.stringify(next);
        if (key !== lastDiagnostics.current) {
            lastDiagnostics.current = key;
            if (setPropsRef.current) {
                setPropsRef.current({diagnostics: next});
            }
        }
    };
    const onDiagnosticsRef = useRef(onDiagnostics);
    onDiagnosticsRef.current = onDiagnostics;

    const languageSettings = () => ({
        completion,
        hover,
        lint,
        maxColumns,
        enforceColumns,
        ruler,
        onDiagnostics: (list) => onDiagnosticsRef.current(list),
    });

    // ---- create the editor once ------------------------------------------
    useEffect(() => {
        const c = compRef.current;
        const initial = {
            theme: themeExtension(theme),
            language: languageExtension(language, languageSettings()),
            readOnly: readOnlyExtension(readOnly),
            lineNumbers: lineNumbersExtension(lineNumbers),
            foldGutter: foldGutterExtension(foldGutter),
            wrapping: wrappingExtension(lineWrapping),
            tabSize: tabSizeExtension(tabSize),
        };

        // Tell Dash what the text is now: `value`, and the section props
        // that changed, in a single setProps call.
        const emit = () => {
            timerRef.current = null;
            if (viewRef.current) {
                const changed = syncRef.current.report(viewRef.current.state.doc.toString(), languageRef.current);
                if (changed && setPropsRef.current) {
                    setPropsRef.current(changed);
                }
            }
        };
        emitRef.current = emit;
        const flush = () => {
            if (timerRef.current !== null) {
                clearTimeout(timerRef.current);
                emit();
            }
        };

        const view = new EditorView({
            parent: hostRef.current,
            state: EditorState.create({
                doc: syncRef.current.text,
                extensions: [
                    createExtensions(c, initial),
                    EditorView.updateListener.of((update) => {
                        if (!update.docChanged) {
                            return;
                        }
                        // Changes we made ourselves when applying a `value`
                        // prop must not be echoed back to Dash.
                        if (update.transactions.some((tr) => tr.annotation(External))) {
                            return;
                        }
                        if (debounceRef.current > 0) {
                            clearTimeout(timerRef.current);
                            timerRef.current = setTimeout(emit, debounceRef.current);
                        } else {
                            emit();
                        }
                    }),
                    // Never leave a pending edit behind when the user clicks away.
                    EditorView.domEventHandlers({blur: () => flush()}),
                ],
            }),
        });
        viewRef.current = view;

        // If the editor started with other text than Dash has (no `value`,
        // so the starter deck; or section props filled into it), tell Dash,
        // so callbacks see what the user sees.
        emit();

        // Tabs / collapsed panels: make CodeMirror re-measure when the host is resized.
        let observer = null;
        if (typeof ResizeObserver !== 'undefined') {
            observer = new ResizeObserver(() => view.requestMeasure());
            observer.observe(hostRef.current);
        }

        return () => {
            flush();
            if (observer) {
                observer.disconnect();
            }
            view.destroy();
            viewRef.current = null;
        };
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, []);

    // ---- apply changes coming from Dash callbacks -------------------------
    //
    // `value` replaces the whole deck; a section prop (`cells`, `materials` ...)
    // replaces just that part. Rules that keep the user's text safe:
    //  * an undefined prop (never set, or a parent replaced the props without
    //    it) is "no opinion", not "clear the editor";
    //  * a prop that is just what we last sent to Dash is our own echo, and a
    //    stale echo must not overwrite text typed since (debounce);
    //  * only null/"" from a callback deliberately empties the editor.
    // After an outside change the other props are updated too (a new `value`
    // changes `cells`, a new `cells` changes `value`), see emit().
    useEffect(() => {
        const view = viewRef.current;
        if (!view || !mounted.current) {
            return; // the first commit: the editor was just created from these props
        }
        const current = view.state.doc.toString();
        const next = syncRef.current.external(props, current);
        if (next !== null) {
            // A minimal change keeps the cursor, scroll position and undo
            // history sensible, and is not echoed back (External).
            view.dispatch({
                changes: diffRange(current, next),
                annotations: External.of(true),
            });
        }
        emitRef.current();
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [value, language, ...sectionValues]);

    // ---- reconfigurable options ------------------------------------------
    // Skipped on the first commit: the editor was just created with these values.
    const reconfigure = (compartment, extension) => {
        if (mounted.current && viewRef.current) {
            viewRef.current.dispatch({effects: compartment.reconfigure(extension)});
        }
    };

    useEffect(() => reconfigure(compRef.current.theme, themeExtension(theme)), [theme]);
    useEffect(() => reconfigure(compRef.current.readOnly, readOnlyExtension(readOnly)), [readOnly]);
    useEffect(() => reconfigure(compRef.current.lineNumbers, lineNumbersExtension(lineNumbers)), [lineNumbers]);
    useEffect(() => reconfigure(compRef.current.foldGutter, foldGutterExtension(foldGutter)), [foldGutter]);
    useEffect(() => reconfigure(compRef.current.wrapping, wrappingExtension(lineWrapping)), [lineWrapping]);
    useEffect(() => reconfigure(compRef.current.tabSize, tabSizeExtension(tabSize)), [tabSize]);
    useEffect(() => {
        if (!mounted.current) {
            return;
        }
        if (!lint) {
            lastDiagnostics.current = '[]';
            if (setPropsRef.current) {
                setPropsRef.current({diagnostics: []});
            }
        }
        reconfigure(compRef.current.language, languageExtension(language, languageSettings()));
        // eslint-disable-next-line react-hooks/exhaustive-deps
    }, [language, completion, hover, lint, maxColumns, enforceColumns, ruler]);
    // Must stay the last effect: from the next render on, option changes apply.
    useEffect(() => {
        mounted.current = true;
        return () => {
            mounted.current = false;
        };
    }, []);

    // ---- size ------------------------------------------------------------
    const sizeStyle = {
        height: height === 'auto' ? undefined : height,
        width,
        ...style,
    };

    return <div id={id} ref={hostRef} className={className} style={sizeStyle} />;
};

// `value` deliberately has no default: an unset value means "leave the text
// alone", and the editor starts empty anyway.
Dashcodemirror.defaultProps = {
    language: 'mcnp',
    theme: 'one-dark',
    readOnly: false,
    lineNumbers: true,
    lineWrapping: false,
    foldGutter: true,
    tabSize: 4,
    completion: true,
    hover: true,
    lint: true,
    maxColumns: 128,
    enforceColumns: true,
    ruler: true,
    height: '400px',
    width: '100%',
    debounce: 300,
    diagnostics: [],
};

Dashcodemirror.propTypes = {
    /**
     * The ID used to identify this component in Dash callbacks.
     */
    id: PropTypes.string,

    /**
     * The editor text. Updated as the user types (see `debounce`); set it
     * from a callback to replace the contents. If you do not set it, the
     * editor starts with `defaultValue` (for MCNP: a starter deck with a
     * title and section banners) and `value` is filled in with that text;
     * set `value=""` for an empty editor.
     */
    value: PropTypes.string,

    /**
     * The text a new editor starts with when `value` is not set. Leave it
     * out for the built-in starter deck (`language="mcnp"`) or an empty
     * editor (any other language). Only read when the editor is created.
     */
    defaultValue: PropTypes.string,

    /**
     * MCNP decks only. The title card (first line of the deck, after the
     * optional message block). Read it in a callback, or set it from one to
     * replace just the title.
     *
     * This and the section props below are views of `value`: each one is the
     * text under one banner comment (`c ------ Cell Specification -----`),
     * without the banner line. Typing in the editor updates the ones that
     * changed; setting one from a callback rewrites only that part of the
     * deck. Blank lines are removed from what you set (in a deck a blank line
     * ends a block), and a section the deck lacks is added with its banner.
     */
    title: PropTypes.string,

    /**
     * MCNP decks only. The cell cards: the whole cell block, minus the
     * `Cell Specification` banner.
     */
    cells: PropTypes.string,

    /**
     * MCNP decks only. The surface cards: the whole surface block, minus the
     * `Surface Specification` banner.
     */
    surfaces: PropTypes.string,

    /**
     * MCNP decks only. The data cards under the `Physics Specification`
     * banner (MODE, PHYS, CUT ...).
     */
    physics: PropTypes.string,

    /**
     * MCNP decks only. The data cards under the `Material Specification`
     * banner (M, MT, MX ...).
     */
    materials: PropTypes.string,

    /**
     * MCNP decks only. The data cards under the `SDEF Specification` banner
     * (SDEF, SI, SP, SB, DS ...).
     */
    sdef: PropTypes.string,

    /**
     * MCNP decks only. The data cards under the `Tally Specification` banner
     * (F, E, T, FM, FC, FMESH ...).
     */
    tallies: PropTypes.string,

    /**
     * MCNP decks only. The data cards under the `Variance Reduction
     * Specification` banner (IMP, WWE, WWN, EXT, ...).
     */
    variance: PropTypes.string,

    /**
     * MCNP decks only. The data cards under the `Termination Specification`
     * banner (NPS, CTME, ...).
     */
    termination: PropTypes.string,

    /**
     * Language support. "mcnp" enables the MCNP grammar, completion, hover
     * documentation and diagnostics. Any other value (e.g. "plaintext")
     * shows unhighlighted text.
     */
    language: PropTypes.string,

    /**
     * Colour theme: "one-dark" (or "dark") and "one-light" (or "light").
     */
    theme: PropTypes.string,

    /**
     * If true, the text can be selected and copied but not edited.
     */
    readOnly: PropTypes.bool,

    /**
     * Show line numbers in the gutter.
     */
    lineNumbers: PropTypes.bool,

    /**
     * Wrap long lines instead of scrolling horizontally.
     */
    lineWrapping: PropTypes.bool,

    /**
     * Show fold markers in the gutter. Cards, blocks, the message block and
     * trailing text can be folded.
     */
    foldGutter: PropTypes.bool,

    /**
     * Width of a tab character, in spaces.
     */
    tabSize: PropTypes.number,

    /**
     * Offer autocompletion: card names with snippets, keywords and values
     * for each card, particle designators, surface types and macrobodies,
     * cell keywords. Opens while typing, or with Ctrl-Space.
     */
    completion: PropTypes.bool,

    /**
     * Show documentation for the card, keyword, argument, surface or cell
     * under the mouse pointer.
     */
    hover: PropTypes.bool,

    /**
     * Check the deck as you type (over-long lines, duplicate or undefined
     * cells, surfaces and materials, unknown cards) and report the results
     * in `diagnostics`.
     */
    lint: PropTypes.bool,

    /**
     * The line width limit, in columns (a tab counts up to 8, as in MCNP).
     * Longer lines are reported as errors in `diagnostics`, a ruler marks the
     * limit, and typed characters that would go past it are refused (see
     * `enforceColumns`). MCNP6 reads 128 columns (manual section 4.4.1), the
     * default; MCNP5 only 80. 0 turns the check, the ruler and the limit off.
     */
    maxColumns: PropTypes.number,

    /**
     * Refuse typed characters that would push a line past `maxColumns`. Only
     * typing is refused: deleting, Enter, paste and your own callbacks always
     * go through, and whatever is too long is flagged in `diagnostics`.
     */
    enforceColumns: PropTypes.bool,

    /**
     * Draw a thin vertical line after the last allowed column (`maxColumns`).
     */
    ruler: PropTypes.bool,

    /**
     * CSS height of the editor, e.g. "400px" or "60vh". Use "auto" to grow
     * with the content.
     */
    height: PropTypes.string,

    /**
     * CSS width of the editor, e.g. "100%" or "640px".
     */
    width: PropTypes.string,

    /**
     * Milliseconds to wait after the last keystroke before updating `value`
     * (and so triggering callbacks). 0 updates on every keystroke. Pending
     * edits are always sent immediately when the editor loses focus.
     */
    debounce: PropTypes.number,

    /**
     * Read-only output: the problems found by the deck checker (when `lint`
     * is on), at most 200, as a list of
     * `{line, column, severity, message}` where severity is "error",
     * "warning" or "info".
     */
    diagnostics: PropTypes.arrayOf(
        PropTypes.shape({
            line: PropTypes.number,
            column: PropTypes.number,
            severity: PropTypes.string,
            message: PropTypes.string,
        })
    ),

    /**
     * CSS class name for the wrapper element.
     */
    className: PropTypes.string,

    /**
     * Inline style for the wrapper element.
     */
    style: PropTypes.object,

    /**
     * Dash-assigned callback that should be called to report property
     * changes to Dash, to make them available for callbacks.
     */
    setProps: PropTypes.func,
};

export default Dashcodemirror;
