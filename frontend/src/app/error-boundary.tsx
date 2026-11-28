import { Component, type ErrorInfo, type ReactNode } from "react";
import styles from "./error-boundary.module.css";

/** A lazy chunk failed to load: usually a new deploy replaced the files, or the network dropped. */
function isChunkLoadError(error: unknown): boolean {
  const text = error instanceof Error ? `${error.name} ${error.message}` : String(error);
  return /dynamically imported module|Importing a module script failed|ChunkLoadError|Loading chunk/i.test(text);
}

type State = { error: unknown };

/**
 * Last line of defence: if a screen crashes or its code can't be loaded, show a calm
 * page with a way forward instead of a blank window.
 */
export class ErrorBoundary extends Component<{ children: ReactNode }, State> {
  state: State = { error: null };

  static getDerivedStateFromError(error: unknown): State {
    return { error };
  }

  componentDidCatch(error: unknown, info: ErrorInfo) {
    console.error("TENET crashed", error, info.componentStack);
  }

  render() {
    const { error } = this.state;
    if (error === null) return this.props.children;

    const chunk = isChunkLoadError(error);
    const offline = navigator.onLine === false;
    const title = chunk ? (offline ? "You’re offline" : "TENET has been updated") : "Something went wrong";
    const message = chunk
      ? offline
        ? "This part of TENET couldn’t be downloaded. Check your internet connection, then reload."
        : "A newer version is available. Reload the page to get it — nothing you entered on the server is lost."
      : "This screen hit a problem it couldn’t recover from. Reloading usually fixes it.";
    const technical = error instanceof Error ? `${error.name}: ${error.message}` : String(error);

    return (
      <main className={styles.root}>
        <div role="alert" className={styles.card}>
          <h1 className={styles.title}>{title}</h1>
          <p className={styles.message}>{message}</p>
          <div className={styles.actions}>
            <button type="button" className={styles.primary} onClick={() => window.location.reload()}>
              Reload the page
            </button>
            <a
              href="#/"
              className={styles.secondary}
              onClick={() => {
                window.location.hash = "/";
                window.location.reload();
              }}
            >
              Back to the start
            </a>
          </div>
          <details className={styles.details}>
            <summary>Technical details</summary>
            <pre>{technical}</pre>
          </details>
        </div>
      </main>
    );
  }
}
