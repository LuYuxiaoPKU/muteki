"use client";

import { createContext, useContext, useSyncExternalStore, type ReactNode } from "react";

import { isDesktopRemote, isDesktopWorkspaceActive, subscribeDesktopWorkspaceActive } from "@/lib/desktopEnvironment";

// Foreground signal for expensive canvases: a hidden document, a background
// tab or an inactive desktop workspace keeps its tree mounted, so renderers
// stop their tickers and animations explicitly. A visible window that merely
// lost focus (split screen) stays active: `document.hasFocus()` would wrongly
// pause a graph the user is still looking at. A window that is fully covered
// by another window still counts as visible; browsers do not expose occlusion,
// so minimizing or switching the tab is what pauses the page.
function subscribe(listener: () => void): () => void {
  if (typeof window === "undefined") return () => {};
  const windowEvents = ["pageshow", "pagehide"] as const;
  for (const event of windowEvents) window.addEventListener(event, listener);
  document.addEventListener("visibilitychange", listener);
  const offWorkspace = subscribeDesktopWorkspaceActive(listener);
  return () => {
    for (const event of windowEvents) window.removeEventListener(event, listener);
    document.removeEventListener("visibilitychange", listener);
    offWorkspace();
  };
}

function snapshot(): boolean {
  if (typeof document === "undefined") return true;
  if (document.visibilityState !== "visible") return false;
  if (isDesktopRemote() && !isDesktopWorkspaceActive()) return false;
  return true;
}

export function usePageActiveStore(): boolean {
  return useSyncExternalStore(subscribe, snapshot, () => true);
}

const PageActiveContext = createContext(true);

export function PageActiveProvider({ active, children }: { active: boolean; children: ReactNode }) {
  return <PageActiveContext.Provider value={active}>{children}</PageActiveContext.Provider>;
}

export function usePageActive(): boolean {
  return useContext(PageActiveContext);
}
