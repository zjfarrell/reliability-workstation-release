import React from 'react';
import { createRoot } from 'react-dom/client';
// Legacy styles load first so the kit (web/ui) and shell (web/shell) styles imported by App sit on top of them.
import './fmea.css';
import './workstation.css';
import App from './App';
createRoot(document.getElementById('root')!).render(<React.StrictMode><App /></React.StrictMode>);
