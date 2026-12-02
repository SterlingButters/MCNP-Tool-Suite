/* eslint no-magic-numbers: 0 */
// import React, { useState } from 'react';
// import { Dashequationeditor } from '../lib';

// const App = () => {

//     const [state, setState] = useState({value:'', label:'Type Here'});
//     const setProps = (newProps) => {
//             setState(newProps);
//         };

//     return (
//         <div>
//             <Dashequationeditor
//                 setProps={setProps}
//                 {...state}
//             />
//         </div>
//     )
// };


// export default App;


import React, {useState} from 'react';
import {Dashequationeditor} from '../lib';

const App = () => {
    const [value, setValue] = useState('y=x');
    return (
        <div>
            <Dashequationeditor
                value={value}
                setProps={(p) => 'value' in p && setValue(p.value)}
            />
            <pre>{value}</pre>
        </div>
    );
};

export default App;