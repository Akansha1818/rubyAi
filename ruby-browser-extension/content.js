// Halo Browser Extension — Content Script
//
// Scans the current page (including shadow DOM + iframes) for visible
// interactive elements, converts their positions to PHYSICAL screen pixels
// (so Halo's cursor can target them accurately on Retina / high-DPI displays),
// and hands them off to the background service worker — which forwards
// everything to the Halo desktop app over http://127.0.0.1:48833.
//
// The content script does NOT fetch directly — all network goes through the
// service worker to avoid content-script CORS and keep network code in one
// place.

(function () {
  "use strict";

  // Don't double-register inside the same frame
  if (window.__halo_content_installed) return;
  window.__halo_content_installed = true;

  // ── Element scanning ─────────────────────────────────────────────

  const SELECTORS = [
    // Standard interactive
    "a", "button",
    "input:not([type=hidden])",
    "select", "textarea", "summary", "details",
    // ARIA roles
    "[role='button']", "[role='link']", "[role='tab']",
    "[role='menuitem']", "[role='option']", "[role='checkbox']",
    "[role='radio']", "[role='switch']", "[role='combobox']",
    "[role='searchbox']", "[role='textbox']", "[role='listbox']",
    "[role='menu']", "[role='menubar']",
    // Event handlers / test hooks
    "[onclick]", "[tabindex]",
    "[data-testid]", "[data-test]", "[data-test-id]",
    "[data-action]", "[data-click]",
    // Accessibility labels
    "[aria-label]", "[aria-labelledby]",
    // Class-based buttons (Webflow, Tailwind, Bootstrap, material, etc.)
    "[class*='button' i]", "[class*='btn' i]",
    "[class*='link' i]", "[class*='clickable' i]",
    "[class*='cta' i]", "[class*='nav-item' i]",
    "[class*='menu-item' i]", "[class*='tab-item' i]",
    // Text / media
    "h1", "h2", "h3", "h4",
    "img[alt]:not([alt=''])",
    "video", "label",
    // Form fields (broader)
    "[contenteditable='true']",
    "form",
  ].join(",");

  const MAX_ELEMENTS_PER_FRAME = 600;

  // ── Shadow DOM + iframe traversal ────────────────────────────────

  /**
   * Walk the real DOM plus every open shadow root, yielding every element
   * that matches the selector. Closed shadow roots are not traversable
   * from content scripts — nothing we can do about that.
   */
  function* walkMatches(root, selector) {
    // Match elements in the current root
    for (const el of root.querySelectorAll(selector)) {
      yield el;
    }
    // Descend into shadow roots
    const all = root.querySelectorAll("*");
    for (const el of all) {
      if (el.shadowRoot && el.shadowRoot.mode === "open") {
        yield* walkMatches(el.shadowRoot, selector);
      }
    }
  }

  // ── Coordinate conversion ────────────────────────────────────────

  /**
   * Convert a viewport-relative DOMRect to screen coordinates.
   *
   * IMPORTANT: we send coordinates in the SAME coordinate space that the
   * desktop app uses for `SetCursorPos`. On Windows, that's "logical"
   * CSS-style pixels when the app is DPI-aware (Halo is). Multiplying by
   * devicePixelRatio used to double the offset on high-DPI displays and
   * landed the cursor ~100-300px to the right of the real element.
   *
   * `window.screenX/screenY` gives the browser window's top-left in
   * logical screen pixels. `outerHeight - innerHeight` is the browser
   * chrome height (titlebar, tabs, address bar, bookmarks bar).
   *
   * If the Mac port needs DPR multiplication later, it can apply that
   * transformation on its side when reading our coordinates — keeping
   * this function simple and correct on Windows.
   */
  function rectToScreen(rect) {
    const chromeHeight = window.outerHeight - window.innerHeight;
    const chromeWidth = (window.outerWidth - window.innerWidth) / 2;

    const x = window.screenX + chromeWidth + rect.left + rect.width / 2;
    const y = window.screenY + chromeHeight + rect.top + rect.height / 2;

    return {
      x: Math.round(x),
      y: Math.round(y),
      width: Math.round(rect.width),
      height: Math.round(rect.height),
    };
  }

  // ── Visibility + label extraction ────────────────────────────────

  function isVisible(rect, el) {
    if (rect.width < 4 || rect.height < 4) return false;
    if (rect.top > window.innerHeight || rect.bottom < 0) return false;
    if (rect.left > window.innerWidth || rect.right < 0) return false;
    // Also reject CSS-hidden elements (display:none, visibility:hidden,
    // opacity:0, or pointer-events:none). LinkedIn keeps duplicate
    // "Settings & Privacy" nav items pre-rendered but hidden at page
    // top — without this check they get included in the scan and the
    // matcher picks them over the real visible dropdown item.
    if (el) {
      try {
        const cs = window.getComputedStyle(el);
        if (cs.display === "none" || cs.visibility === "hidden") return false;
        if (parseFloat(cs.opacity) === 0) return false;
        if (cs.pointerEvents === "none") return false;
      } catch (e) {}
    }
    return true;
  }

  function extractLabel(el) {
    let label =
      el.getAttribute("aria-label") ||
      el.getAttribute("alt") ||
      el.getAttribute("title") ||
      el.getAttribute("placeholder") ||
      el.getAttribute("data-testid") ||
      "";

    if (!label && el.innerText) {
      label = el.innerText.trim().slice(0, 80);
    } else if (!label && el.value) {
      label = String(el.value).slice(0, 80);
    }

    label = (label || "").replace(/\s+/g, " ").trim();
    if (label.length > 80) label = label.slice(0, 80);
    return label;
  }

  // ── Main scan ────────────────────────────────────────────────────

  function addElement(elements, seen, el, count) {
    const rect = el.getBoundingClientRect();
    if (!isVisible(rect, el)) return count;

    const label = extractLabel(el);
    if (!label) return count;

    const key = `${label}|${Math.round(rect.left)}|${Math.round(rect.top)}`;
    if (seen.has(key)) return count;
    seen.add(key);

    const coords = rectToScreen(rect);
    elements.push({
      label,
      x: coords.x,
      y: coords.y,
      width: coords.width,
      height: coords.height,
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute("role") || el.tagName.toLowerCase(),
      frame: window.self === window.top ? "top" : "iframe",
    });
    return count + 1;
  }

  function scan() {
    const elements = [];
    const seen = new Set();
    let count = 0;

    try {
      // ── Pass 1: standard selectors ───────────────────────────
      for (const el of walkMatches(document, SELECTORS)) {
        if (count >= MAX_ELEMENTS_PER_FRAME) break;
        count = addElement(elements, seen, el, count);
      }

      // ── Pass 2: fallback — anything with cursor:pointer ──────
      // Catches JS-bound click handlers on plain <div>s (Webflow,
      // React apps, custom component libraries) that don't use
      // semantic HTML or ARIA roles.
      if (count < 50 && document.body) {
        const allDivs = document.querySelectorAll("div, span, li");
        for (const el of allDivs) {
          if (count >= MAX_ELEMENTS_PER_FRAME) break;
          try {
            const cs = window.getComputedStyle(el);
            if (cs.cursor !== "pointer") continue;
          } catch (e) {
            continue;
          }
          count = addElement(elements, seen, el, count);
        }
      }
    } catch (e) {
      console.debug("[Halo content] scan partial:", e && e.message);
    }

    return elements;
  }

  // ── Background-worker messaging ─────────────────────────────────

  /**
   * Forward elements to the background service worker. The SW handles
   * the actual fetch to localhost:48833 — content scripts can't reliably
   * hit localhost without CORS/host_permissions gymnastics.
   */
  function sendToWorker(elements) {
    try {
      const msg = {
        type: "HALO_ELEMENTS",
        elements,
        url: location.href,
        pageTitle: document.title,
      };
      const p = chrome.runtime.sendMessage(msg);
      // sendMessage returns a Promise in MV3 — swallow rejections
      if (p && typeof p.catch === "function") p.catch(() => {});
    } catch (e) {
      // Extension context invalidated (e.g., reload) — just stop
    }
  }

  // ── Heartbeat ────────────────────────────────────────────────────

  // Only top frame drives the heartbeat. Iframes respond to on-demand
  // requests from the SW — they don't send on a timer (would duplicate).
  const IS_TOP = window.self === window.top;

  let lastScanTime = 0;
  let lastElementCount = 0;
  const MIN_SCAN_INTERVAL_MS = 1500;

  function maybeScan(force) {
    const now = Date.now();
    if (!force && now - lastScanTime < MIN_SCAN_INTERVAL_MS) return;
    // Skip hidden tabs — no point scanning a background tab
    if (!force && document.hidden) return;

    lastScanTime = now;
    const elements = scan();
    lastElementCount = elements.length;
    sendToWorker(elements);
  }

  if (IS_TOP) {
    // Initial scan after DOM settles
    setTimeout(function () { maybeScan(true); }, 500);

    // Re-scan when the user scrolls, resizes, or focus changes
    let scrollTimer = null;
    function debouncedScan() {
      clearTimeout(scrollTimer);
      scrollTimer = setTimeout(function () { maybeScan(); }, 300);
    }
    window.addEventListener("scroll", debouncedScan, { passive: true });
    window.addEventListener("resize", debouncedScan);
    document.addEventListener("visibilitychange", function () {
      if (!document.hidden) maybeScan(true);
    });

    // Lightweight heartbeat — only fires when the tab is visible.
    // Keeps Halo's view fresh without hammering background tabs.
    setInterval(function () { maybeScan(); }, 3000);
  }

  // ── On-demand scan from the SW (includes iframes) ───────────────

  chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
    if (msg && msg.type === "HALO_SCAN_NOW") {
      const elements = scan();
      try { sendResponse({ elements, frame: IS_TOP ? "top" : "iframe" }); } catch (e) {}
      // Also forward fresh results for the cache
      sendToWorker(elements);
    }
    return true; // async-safe
  });

  // Expose a tiny debug API on the page console
  window.__halo_debug = {
    lastScan: function () { return scan(); },
    lastCount: function () { return lastElementCount; },
  };
})();
