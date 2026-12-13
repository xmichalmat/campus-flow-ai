import { Component, type ErrorInfo, type ReactNode } from 'react';
import { t } from '../i18n';

interface Props {
  children: ReactNode;
  onRecover?: () => void;
}

interface State {
  error: Error | null;
}

export class ErrorBoundary extends Component<Props, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: Error): State {
    return { error };
  }

  componentDidCatch(_error: Error, _info: ErrorInfo) {
    // Error is displayed via controlled fallback UI; no external telemetry is sent.
  }

  recover = () => {
    this.setState({ error: null });
    this.props.onRecover?.();
  };

  goHome = () => {
    try {
      location.hash = '#/dashboard';
    } catch {
      // Ignore in non-browser environments.
    }
    this.recover();
  };

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="page" role="alert">
        <section className="panel">
          <h1>{t.app.errorBoundary.title}</h1>
          <p>{t.app.errorBoundary.description}</p>
          <p className="mono small muted">{this.state.error.message}</p>
          <div className="actions">
            <button type="button" className="btn primary" onClick={this.goHome}>
              {t.app.errorBoundary.goHome}
            </button>
            <button type="button" className="btn" onClick={this.recover}>
              {t.app.errorBoundary.retry}
            </button>
          </div>
        </section>
      </div>
    );
  }
}
