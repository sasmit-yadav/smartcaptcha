/**
 * Input Evidence — checks how clicks and key presses physically arrived.
 *
 * The behaviour model asks "does this movement look human?". This module asks
 * a simpler question that needs no model: "could a hand and a mouse have
 * produced this at all?"
 *
 * Only counters leave this file. No positions, no key names, no typed text.
 *
 * Known people who can trip a single check, which is why the server never
 * blocks on one alone: eye trackers and voice control (pointer jumps), text
 * expanders (instant keys) and password managers (fields filled by script).
 */

/** Two clicks closer than this need no visible movement between them. */
const JUMP_PX = 80;
/** Real movement over JUMP_PX yields far more samples than this. */
const JUMP_MAX_MOVES = 2;
/** Fingers hold a key for roughly 50-150 ms; drivers release it at once. */
const INSTANT_KEY_MS = 15;
/** Text this long arriving in one step was not typed on a physical keyboard. */
const BULK_TEXT_LENGTH = 3;
/** Nobody moves between two form fields and fills both within this time. */
const BURST_MS = 1000;
/** How far from a whole pixel a movement may be (floating-point noise). */
const PIXEL_TOLERANCE = 0.1;

export interface InputEvidence {
  /** Mouse clicks that landed away from the previous click. */
  travel_click_count: number;
  /** ...of those, how many had no movement in between. */
  travel_click_jumps: number;
  /** Key presses whose hold time could be measured. */
  key_dwell_count: number;
  /** ...of those, how many were released almost instantly. */
  key_dwell_instant: number;
  /** Form fields whose value was set by a script instead of being typed. */
  scripted_fields: number;
  /** The first mouse click came before the mouse had moved at all. */
  first_click_unmoved: boolean;
  /** Most form fields that received whole texts, without keys, within a second. */
  field_burst: number;
  /** Mouse moves checked against the pixel grid (Windows only). */
  grid_moves: number;
  /** ...of those, how many stopped between two pixels. */
  grid_moves_off: number;
}

let active = false;
let evidence: InputEvidence;
let pointerSamples = 0;
let injectedSamples = 0;
let scriptedFields = new WeakSet<EventTarget>();
let bulkText: { field: EventTarget; t: number }[] = [];
let lastKeyDownAt = -Infinity;
let lastMove: { x: number; y: number; scale: number } | null = null;
let movesSinceClick = 0;
let lastClick: { x: number; y: number } | null = null;
let keyDownAt = new Map<string, number>();

function reset(): void {
  evidence = {
    travel_click_count: 0, travel_click_jumps: 0, key_dwell_count: 0, key_dwell_instant: 0,
    scripted_fields: 0, first_click_unmoved: false, field_burst: 0, grid_moves: 0, grid_moves_off: 0,
  };
  pointerSamples = 0;
  injectedSamples = 0;
  scriptedFields = new WeakSet();
  bulkText = [];
  lastKeyDownAt = -Infinity;
  lastMove = null;
  movesSinceClick = 0;
  lastClick = null;
  keyDownAt = new Map();
}
reset();

/**
 * True when a pointer event cannot have come from a physical mouse.
 *
 * 1. The browser knows which device made a real event. An empty pointer type
 *    on a machine without a touch screen means no device did.
 * 2. An event's screen position includes the window's own position and the
 *    browser toolbar. Injected events (older Chromium DevTools protocol)
 *    forget to add them, so screen and page position come out identical.
 *    Skipped in frames, in fullscreen, and in Brave, which hides the real
 *    window position on purpose.
 */
function isInjected(e: PointerEvent): boolean {
  if (e.pointerType === '') return (navigator.maxTouchPoints || 0) === 0;
  if (e.screenX !== e.clientX || e.screenY !== e.clientY) return false;
  if (window.top !== window.self || 'brave' in navigator) return false;
  return window.screenX > 8 || window.screenY > 8 || window.outerHeight - window.innerHeight >= 30;
}

/**
 * Windows moves the mouse in whole screen pixels, so the distance between two
 * positions is a whole number once display scaling and page zoom are undone.
 * Generated paths are usually calculated curves that stop between pixels.
 * Other systems report fractions for real mice too, so they are not checked.
 */
function checkPixelGrid(e: PointerEvent): void {
  if (!/^Win/.test(navigator.platform || '')) return;
  if (window.visualViewport && window.visualViewport.scale !== 1) {
    lastMove = null; // pinch-zoomed: positions are no longer on the grid
    return;
  }
  const scale = window.devicePixelRatio || 1;
  if (lastMove && lastMove.scale === scale) {
    const off = (delta: number) => Math.abs(delta * scale - Math.round(delta * scale)) > PIXEL_TOLERANCE;
    evidence.grid_moves++;
    if (off(e.clientX - lastMove.x) || off(e.clientY - lastMove.y)) evidence.grid_moves_off++;
  }
  lastMove = { x: e.clientX, y: e.clientY, scale };
}

function onPointerMove(e: PointerEvent): void {
  if (!e.isTrusted || e.pointerType === 'touch' || e.pointerType === 'pen') return;
  const coalesced = typeof e.getCoalescedEvents === 'function' ? e.getCoalescedEvents().length : 0;
  movesSinceClick += Math.max(1, coalesced);
  pointerSamples++;
  if (isInjected(e)) injectedSamples++;
  checkPixelGrid(e);
}

function onPointerDown(e: PointerEvent): void {
  if (!e.isTrusted || e.pointerType === 'touch' || e.pointerType === 'pen') return;
  pointerSamples++;
  if (isInjected(e)) injectedSamples++;
  if (!lastClick) evidence.first_click_unmoved = movesSinceClick <= JUMP_MAX_MOVES;
  if (lastClick && Math.hypot(e.clientX - lastClick.x, e.clientY - lastClick.y) >= JUMP_PX) {
    evidence.travel_click_count++;
    if (movesSinceClick <= JUMP_MAX_MOVES) evidence.travel_click_jumps++;
  }
  lastClick = { x: e.clientX, y: e.clientY };
  movesSinceClick = 0;
}

/** On-screen keyboards and input methods do not report real key presses. */
function isPhysicalKey(e: KeyboardEvent): boolean {
  return e.isTrusted && !!e.code && !e.isComposing && e.keyCode !== 229;
}

function onKeyDown(e: KeyboardEvent): void {
  if (e.isTrusted) lastKeyDownAt = e.timeStamp;
  if (isPhysicalKey(e) && !e.repeat) keyDownAt.set(e.code, e.timeStamp);
}

function onKeyUp(e: KeyboardEvent): void {
  const started = keyDownAt.get(e.code);
  keyDownAt.delete(e.code);
  if (started === undefined || !isPhysicalKey(e)) return;
  evidence.key_dwell_count++;
  if (e.timeStamp - started < INSTANT_KEY_MS) evidence.key_dwell_instant++;
}

/** Typing and browser autofill are trusted; values set by a script are not. */
function onInput(e: Event): void {
  if (!e.target) return;
  if (e.isTrusted) {
    // Whole texts "typed" in one step. Pasting, spelling corrections and
    // browser autofill report a different inputType.
    const { inputType, data } = e as InputEvent;
    const bulk = inputType === 'insertText' && (data || '').length >= BULK_TEXT_LENGTH;
    if (!bulk || e.timeStamp - lastKeyDownAt < 50) return;
    const field = e.target;
    bulkText = bulkText.filter((b) => b.field !== field && e.timeStamp - b.t <= BURST_MS);
    bulkText.push({ field, t: e.timeStamp });
    evidence.field_burst = Math.max(evidence.field_burst, bulkText.length);
  }
  if (scriptedFields.has(e.target)) return;
  scriptedFields.add(e.target);
  evidence.scripted_fields++;
}

export function startInputEvidence(): void {
  if (active) return;
  active = true;
  reset();
  const options = { passive: true, capture: true };
  document.addEventListener('pointermove', onPointerMove, options);
  document.addEventListener('pointerdown', onPointerDown, options);
  document.addEventListener('keydown', onKeyDown, options);
  document.addEventListener('keyup', onKeyUp, options);
  document.addEventListener('input', onInput, options);
}

export function stopInputEvidence(): void {
  if (!active) return;
  active = false;
  document.removeEventListener('pointermove', onPointerMove, true);
  document.removeEventListener('pointerdown', onPointerDown, true);
  document.removeEventListener('keydown', onKeyDown, true);
  document.removeEventListener('keyup', onKeyUp, true);
  document.removeEventListener('input', onInput, true);
}

export function getInputEvidence(): InputEvidence {
  return { ...evidence };
}

/** Every mouse event so far was injected by software (needs at least two). */
export function pointerWasInjected(): boolean {
  return pointerSamples >= 2 && injectedSamples === pointerSamples;
}
