/**
 * SDK Session Manager — generates and persists session ID.
 * Stored in sessionStorage (clears on tab close).
 */

import type { SessionMeta } from '../types.js';
import { detectAutomation } from './automation.js';

const SESSION_KEY = 'sc_session_id';
const START_KEY = 'sc_session_start';
const SOURCE_KEY = 'sc_session_source';

// Visitors who block cookies/storage get an exception from sessionStorage.
// They still deserve a check, so fall back to memory for this page.
const memory = new Map<string, string>();
const store = {
  get(key: string): string | null {
    try {
      return sessionStorage.getItem(key) ?? memory.get(key) ?? null;
    } catch {
      return memory.get(key) ?? null;
    }
  },
  set(key: string, value: string): void {
    memory.set(key, value);
    try {
      sessionStorage.setItem(key, value);
    } catch {
      /* memory copy is enough */
    }
  },
};

/** crypto.randomUUID only exists on https pages and localhost. */
function newSessionId(): string {
  if (typeof crypto.randomUUID === 'function') return crypto.randomUUID();
  const b = crypto.getRandomValues(new Uint8Array(16));
  b[6] = (b[6] & 0x0f) | 0x40;
  b[8] = (b[8] & 0x3f) | 0x80;
  const hex = Array.from(b, (x) => x.toString(16).padStart(2, '0')).join('');
  return `${hex.slice(0, 8)}-${hex.slice(8, 12)}-${hex.slice(12, 16)}-${hex.slice(16, 20)}-${hex.slice(20)}`;
}

let sessionId: string | null = null;
let startTime: number | null = null;
let automationCache: ReturnType<typeof detectAutomation> | null = null;

export function initSession(source: 'demo' | 'client' | 'script-tag' = 'demo'): void {
  sessionId = store.get(SESSION_KEY);
  if (!sessionId) {
    sessionId = newSessionId();
    store.set(SESSION_KEY, sessionId);
  }
  const startTimeStr = store.get(START_KEY);
  if (!startTimeStr) {
    startTime = Date.now();
    store.set(START_KEY, startTime.toString());
  } else {
    startTime = parseInt(startTimeStr, 10);
  }
  store.set(SOURCE_KEY, source);
}

export function getSessionId(): string {
  if (!sessionId) initSession();
  return sessionId!;
}

export function getSessionMeta(): SessionMeta {
  const ua = navigator.userAgent;

  // Stealth kits redefine navigator.webdriver to undefined. detectAutomation()
  // catches that spoof plus Playwright/Selenium globals and CDP leaks.
  if (!automationCache) automationCache = detectAutomation();
  const webdriverFlag =
    Boolean(navigator.webdriver) || automationCache.webdriverFlag;

  // Get source from sessionStorage or use default
  const sourceStr = store.get(SOURCE_KEY);
  const source = (sourceStr === 'client' || sourceStr === 'demo' || sourceStr === 'script-tag') ? sourceStr : 'demo';

  return {
    sessionId: getSessionId(),
    startTime: startTime || Date.now(),
    userAgent: ua,
    platform: navigator.platform || 'unknown',
    webdriverFlag,
    hasTouch: 'ontouchstart' in window,
    source,
    automationScore: automationCache.automationScore,
    automationSignals: automationCache.signals,
  };
}

export function getSessionDuration(): number {
  return startTime ? Date.now() - startTime : 0;
}
