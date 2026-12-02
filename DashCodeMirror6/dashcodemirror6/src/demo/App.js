/* eslint no-magic-numbers: 0 */
import React, { useState } from 'react';

import { Dashcodemirror6 } from '../lib';

const App = () => {

    // No `value` here: the editor starts with its starter deck and reports it back.
    const [state, setState] = useState({label: 'Type Here'});
    // Dash *merges* the props a component reports into the existing ones.
    // Replacing the state here would drop `value` whenever the component
    // reports another prop (such as `diagnostics`), and the editor would be
    // emptied.
    const setProps = (newProps) => {
        setState((prev) => ({...prev, ...newProps}));
    };

    return (
        <div>
            <Dashcodemirror6
                setProps={setProps}
                {...state}
            />
        </div>
    )
};


export default App;
