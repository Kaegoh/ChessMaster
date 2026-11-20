import { Component, type ReactNode } from 'react';

// Shows a message instead of a blank page when a component fails to render
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string; onError?: () => void }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch() {
    // The viewer boundary closes the game so the page underneath works again
    this.props.onError?.();
  }

  componentDidUpdate(prev: { resetKey?: string }) {
    // Navigating to another page clears the error
    if (this.state.error && prev.resetKey !== this.props.resetKey) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div className="wrap page">
        <div className="card blank">
          <h3>Something went wrong on this page</h3>
          {this.state.error.message}
          <br />
          <a className="btn" href="/">Back to the explorer</a>
        </div>
      </div>
    );
  }
}
