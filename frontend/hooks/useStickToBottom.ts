"use client";

import { useEffect, useLayoutEffect, useRef } from "react";

const BOTTOM_THRESHOLD_PX = 4;

function isAtBottom(): boolean {
  const doc = document.documentElement;
  return window.innerHeight + window.scrollY >= doc.scrollHeight - BOTTOM_THRESHOLD_PX;
}

/**
 * Re-pins window scroll to the bottom after `dep` changes, but only if the
 * user was already at the bottom beforehand. Without this, a live-updating
 * page (rows resorting/resizing on every snapshot) leaves the scroll offset
 * unchanged while the page height shifts, so "at the bottom" drifts upward.
 */
export function useStickToBottom(dep: unknown): void {
  const wasAtBottomRef = useRef(false);

  useEffect(() => {
    const onScroll = () => {
      wasAtBottomRef.current = isAtBottom();
    };
    window.addEventListener("scroll", onScroll, { passive: true });
    // Deliberately not seeded with an initial onScroll() call: right after
    // mount the page is still short (few rows loaded), so isAtBottom() would
    // trivially read true (nothing to scroll yet) and wrongly pin every
    // later update to the bottom as the page grows -- exactly the "always
    // land at the bottom after a refresh" bug. Only a real user scroll
    // should establish intent.
    return () => window.removeEventListener("scroll", onScroll);
  }, []);

  useLayoutEffect(() => {
    if (wasAtBottomRef.current) {
      window.scrollTo({ top: document.documentElement.scrollHeight });
    }
  }, [dep]);
}
