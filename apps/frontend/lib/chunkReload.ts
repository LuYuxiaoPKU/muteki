/**
 * Rebuilds replace every hashed chunk, so a tab that was opened before the
 * rebuild fails the next lazy route import ("error loading dynamically imported
 * module"). Reload once automatically instead of leaving the user on a dead
 * route; the sessionStorage guard keeps a genuinely missing chunk from looping.
 */
const RELOAD_KEY = "muteki.chunkReloadAt";
const RELOAD_WINDOW_MS = 60_000;

function reloadOnce() {
  try {
    const last = Number(sessionStorage.getItem(RELOAD_KEY) || 0);
    if (Date.now() - last < RELOAD_WINDOW_MS) return;
    sessionStorage.setItem(RELOAD_KEY, String(Date.now()));
  } catch {
    return;
  }
  window.location.reload();
}

function isChunkLoadFailure(reason: unknown): boolean {
  const text = reason instanceof Error ? `${reason.name}: ${reason.message}` : String(reason ?? "");
  return /dynamically imported module|Importing a module script failed|Loading chunk \d+ failed/i.test(text);
}

export function installChunkReload() {
  if (typeof window === "undefined") return;
  window.addEventListener("vite:preloadError", (event) => {
    event.preventDefault();
    reloadOnce();
  });
  window.addEventListener("unhandledrejection", (event) => {
    if (isChunkLoadFailure(event.reason)) reloadOnce();
  });
}
