import React, {useCallback, useRef} from 'react';
import PropTypes from 'prop-types';
import MathEditor from 'equation-editor-react';

const DEFAULT_AUTO_COMMANDS = 'pi theta sqrt sum prod alpha beta gamma rho';
const DEFAULT_AUTO_OPERATOR_NAMES = 'sin cos tan';

// MathQuill expects a space-delimited list of names (letters only, at least
// two characters each). `defaultProps` only covers `undefined`, so a null or
// empty string sent from Python would otherwise reach MathQuill unchanged.
const nameList = (list, fallback) =>
    typeof list === 'string' && list.trim() ? list.trim() : fallback;

/**
 * EquationEditor is a LaTeX equation editor (based on MathQuill) for Dash.
 * It wraps the `equation-editor-react` package. Type an equation and the
 * LaTeX source is available in the `value` prop; set `value` from a callback
 * to load an equation into the editor.
 */
const EquationEditor = ({
    id,
    className,
    style,
    value,
    autoCommands,
    autoOperatorNames,
    spaceBehavesLikeTab,
    n_submit,
    setProps,
}) => {
    // The underlying editor registers its handlers once, when it mounts, so
    // they would keep seeing the props from that first render. Keep the
    // latest n_submit/setProps in a ref and read them at call time instead.
    const latest = useRef({});
    latest.current = {n_submit, setProps};

    // The underlying editor also reads `value` only on mount, so a `value`
    // set from a Dash callback would be ignored. Remember the last LaTeX the
    // editor emitted itself; if the incoming `value` differs, it came from
    // outside, so remount the editor with it. Edits typed by the user echo
    // back equal to the last emitted value and never trigger a remount
    // (which would reset the cursor).
    const lastEmitted = useRef(value);
    const remounts = useRef(0);
    if (value !== lastEmitted.current) {
        lastEmitted.current = value;
        remounts.current += 1;
    }

    const handleChange = useCallback((latex) => {
        lastEmitted.current = latex;
        const {setProps: update} = latest.current;
        if (update) {
            update({value: latex});
        }
    }, []);

    const handleEnter = useCallback(() => {
        const {n_submit: count, setProps: update} = latest.current;
        if (update) {
            update({n_submit: (count || 0) + 1});
        }
    }, []);

    // autoCommands, autoOperatorNames and spaceBehavesLikeTab are also read
    // only on mount, so changing any of them remounts the editor too.
    const commands = nameList(autoCommands, DEFAULT_AUTO_COMMANDS);
    const operatorNames = nameList(
        autoOperatorNames,
        DEFAULT_AUTO_OPERATOR_NAMES
    );
    const editorKey = [
        remounts.current,
        commands,
        operatorNames,
        !!spaceBehavesLikeTab,
    ].join('|');

    return (
        <div id={id} className={className} style={style}>
            <MathEditor
                key={editorKey}
                value={value || ''}
                onChange={handleChange}
                onEnter={handleEnter}
                autoCommands={commands}
                autoOperatorNames={operatorNames}
                spaceBehavesLikeTab={!!spaceBehavesLikeTab}
            />
        </div>
    );
};

EquationEditor.defaultProps = {
    value: '',
    autoCommands: DEFAULT_AUTO_COMMANDS,
    autoOperatorNames: DEFAULT_AUTO_OPERATOR_NAMES,
    spaceBehavesLikeTab: false,
    n_submit: 0,
};

EquationEditor.propTypes = {
    /**
     * The ID used to identify this component in Dash callbacks.
     */
    id: PropTypes.string,

    /**
     * CSS class name applied to the wrapping div.
     */
    className: PropTypes.string,

    /**
     * Inline styles applied to the wrapping div.
     */
    style: PropTypes.object,

    /**
     * The content of the editor as a LaTeX string. Updated as the user types.
     * Setting it from a callback replaces the editor's content.
     */
    value: PropTypes.string,

    /**
     * Space-separated list of commands that only need to be typed with a
     * backslash in front of them to be converted, e.g. "pi theta sqrt sum".
     * Each name must be letters only and at least two characters long. An
     * empty value falls back to the default list.
     */
    autoCommands: PropTypes.string,

    /**
     * Space-separated list of operator names that are rendered upright when
     * typed, e.g. "sin cos tan". Same format as `autoCommands`. An empty
     * value falls back to the default list.
     */
    autoOperatorNames: PropTypes.string,

    /**
     * If true, the space bar moves the cursor out of the current block
     * (like Tab) instead of inserting a space.
     */
    spaceBehavesLikeTab: PropTypes.bool,

    /**
     * Number of times Enter has been pressed inside the editor.
     */
    n_submit: PropTypes.number,

    /**
     * Dash-assigned callback that should be called to report property changes
     * to Dash, to make them available for callbacks.
     */
    setProps: PropTypes.func,
};

export default EquationEditor;