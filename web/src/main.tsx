import '@fontsource-variable/instrument-sans';
import '@fontsource-variable/lexend';
import '@fontsource-variable/jetbrains-mono';
import '@livekit/components-styles';
import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import './styles.css';

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <App />
  </StrictMode>,
);
