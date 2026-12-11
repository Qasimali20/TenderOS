import { Component, type ErrorInfo, type ReactNode } from "react";

/** Keeps a rendering fault on one page from blanking the whole workspace. */
export class ErrorBoundary extends Component<{ children: ReactNode; resetKey?: string }, { error: Error | null }> {
  state = { error: null as Error | null };

  static getDerivedStateFromError(error: Error) {
    return { error };
  }

  componentDidCatch(error: Error, info: ErrorInfo) {
    console.error("Page failed to render", error, info.componentStack);
  }

  componentDidUpdate(previous: { resetKey?: string }) {
    if (previous.resetKey !== this.props.resetKey && this.state.error) this.setState({ error: null });
  }

  render() {
    if (!this.state.error) return this.props.children;
    return (
      <div role="alert" className="mx-auto mt-16 max-w-lg rounded-xl border border-line bg-white p-8 text-center shadow-card">
        <h1 className="text-[20px]">This page could not be displayed</h1>
        <p className="mt-2 text-ink-soft">Your data is safe. Reload the page, or go back to the overview. If it keeps happening, tell your administrator what you were doing.</p>
        <p className="mt-3 rounded bg-slate-50 px-3 py-2 font-mono text-xs text-ink-faint">{this.state.error.message}</p>
        <div className="mt-5 flex justify-center gap-2">
          <button type="button" onClick={() => window.location.reload()} className="h-9 rounded-lg bg-brand-500 px-4 text-[13px] font-semibold text-white hover:bg-brand-600">Reload</button>
          <a href="/app" className="grid h-9 place-items-center rounded-lg border border-line px-4 text-[13px] font-semibold hover:bg-slate-50">Overview</a>
        </div>
      </div>
    );
  }
}
