'use client';
import { useEffect, useState } from 'react';

/**
 * Whether the viewer is on a TOUCH device, as opposed to a narrow window.
 *
 * Deliberately `(hover: none)` and `(pointer: coarse)` rather than a width breakpoint. The two
 * answer different questions: a narrow desktop window is a desktop with a small screen, where
 * a physical Enter key exists and sending on Enter is what people expect; a phone has no Enter
 * key at all, so Enter is only ever the on-screen return, and turning that into "send" makes a
 * multi-line prompt impossible to type — which is the whole bug this is for.
 *
 * The `none` on hover is the more reliable half: a desktop that happens to report a coarse
 * pointer (a touchscreen laptop, a tablet with a keyboard attached) still hovers, so it keeps
 * the desktop behaviour, and a phone never reports hover even with a paired keyboard.
 *
 * Reactive, because a tablet that attaches a keyboard should change behaviour without a
 * reload, and because the first render happens before any listener can exist — the initial
 * value therefore has to be the safe one, false, so a server render and a desktop-first paint
 * never briefly take the mobile path.
 */
export function useIsTouch(): boolean {
  const [touch, setTouch] = useState(false);

  useEffect(() => {
    if (typeof window.matchMedia !== 'function') return;   // older engines, jsdom: desktop behaviour
    const queries = ['(hover: none)', '(pointer: coarse)'].map((q) => window.matchMedia(q));
    const read = () => setTouch(queries.some((m) => m.matches));
    read();
    for (const m of queries) {
      // addEventListener with a listener for the legacy name as well: Safari below 14 only
      // supports addListener, and silently attaching nothing there would freeze the value.
      if (m.addEventListener) m.addEventListener('change', read);
      else if (m.addListener) m.addListener(read);
    }
    return () => {
      for (const m of queries) {
        if (m.removeEventListener) m.removeEventListener('change', read);
        else if (m.removeListener) m.removeListener(read);
      }
    };
  }, []);

  return touch;
}
