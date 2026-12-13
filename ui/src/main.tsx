import { StrictMode } from 'react';
import { createRoot } from 'react-dom/client';
import { App } from './App';
import { ErrorBoundary } from './components/ErrorBoundary';
import { init, retryInit } from './store';
import './styles.css';
import { applyThemeMode, loadThemeMode } from './theme';

applyThemeMode(loadThemeMode());
void init();

createRoot(document.getElementById('root')!).render(
  <StrictMode>
    <ErrorBoundary onRecover={() => void retryInit()}>
      <App />
    </ErrorBoundary>
  </StrictMode>,
);
