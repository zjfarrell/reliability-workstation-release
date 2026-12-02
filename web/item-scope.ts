import {createContext, useContext} from 'react';

/** The Part or System selected in the product tree. Empty at project level. */
export const ItemScope = createContext('');
export const useItemScope = () => useContext(ItemScope);
