
(function () {
  "use strict";

  if (window.__ruby_content_installed) return;
  window.__ruby_content_installed = true;

  const SELECTORS = [

    "a", "button",
    "input:not([type=hidden])",
    "select", "textarea", "summary", "details",

    "[role='button']", "[role='link']", "[role='tab']",
    "[role='menuitem']", "[role='option']", "[role='checkbox']",
    "[role='radio']", "[role='switch']", "[role='combobox']",
    "[role='searchbox']", "[role='textbox']", "[role='listbox']",
    "[role='menu']", "[role='menubar']",

    "[onclick]", "[tabindex]",
    "[data-testid]", "[data-test]", "[data-test-id]",
    "[data-action]", "[data-click]",

    "[aria-label]", "[aria-labelledby]",

    "[class*='button' i]", "[class*='btn' i]",
    "[class*='link' i]", "[class*='clickable' i]",
    "[class*='cta' i]", "[class*='nav-item' i]",
    "[class*='menu-item' i]", "[class*='tab-item' i]",

    "h1", "h2", "h3", "h4",
    "img[alt]:not([alt=''])",
    "video", "label",

    "[contenteditable='true']",
    "form",
  ].join(",");

  const MAX_ELEMENTS_PER_FRAME = 600;

  function* walkMatches(root, selector) {

    for (const el of root.querySelectorAll(selector)) {
      yield el;
    }

    const all = root.querySelectorAll("*");
    for (const el of all) {
      if (el.shadowRoot && el.shadowRoot.mode === "open") {
        yield* walkMatches(el.shadowRoot, selector);
      }
    }
  }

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

  function isVisible(rect, el) {
    if (rect.width < 4 || rect.height < 4) return false;
    if (rect.top > window.innerHeight || rect.bottom < 0) return false;
    if (rect.left > window.innerWidth || rect.right < 0) return false;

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

  function extractFieldLabel(el) {

    try {
      const id = el.id;
      if (id) {
        const byFor = document.querySelector(`label[for="${CSS.escape(id)}"]`);
        if (byFor && byFor.innerText) {
          return byFor.innerText.trim().slice(0, 120);
        }
      }
    } catch (e) {}

    try {
      const ids = (el.getAttribute("aria-labelledby") || "").split(/\s+/).filter(Boolean);
      if (ids.length) {
        const parts = [];
        for (const id of ids) {
          const ref = document.getElementById(id);
          if (ref && ref.innerText) parts.push(ref.innerText.trim());
        }
        if (parts.length) return parts.join(" ").slice(0, 120);
      }
    } catch (e) {}

    const direct = el.getAttribute("aria-label") ||
                   el.getAttribute("title") ||
                   el.getAttribute("placeholder") ||
                   "";
    if (direct.trim()) return direct.trim().slice(0, 120);

    try {
      let node = el;
      for (let depth = 0; depth < 10 && node && node.parentElement; depth++) {
        node = node.parentElement;

        const heading = node.querySelector(
          'div[role="heading"], h1, h2, h3, h4, [aria-level]'
        );
        if (heading && heading.innerText) {
          const t = heading.innerText.trim();
          if (t && t.length >= 2) return t.slice(0, 120);
        }

        const children = Array.from(node.childNodes);
        const firstText = children
          .filter((n) => n.nodeType === 1 || n.nodeType === 3)
          .map((n) => (n.innerText || n.textContent || "").trim())
          .find((t) => t && t.length >= 2 && t.length <= 160);
        if (firstText && !firstText.includes(el.textContent || "")) {
          return firstText.slice(0, 120);
        }
      }
    } catch (e) {}

    const fallback = (el.innerText || el.value || "").trim();
    return fallback.slice(0, 120);
  }

  function classifyFieldKind(el) {
    const tag = el.tagName.toLowerCase();
    const role = (el.getAttribute("role") || "").toLowerCase();
    const inputType = (el.getAttribute("type") || "").toLowerCase();

    if (tag === "textarea") return "textarea";
    if (tag === "select" || role === "combobox" || role === "listbox") return "dropdown";
    if (tag === "input") {
      if (inputType === "checkbox") return "checkbox";
      if (inputType === "radio") return "radio";
      if (inputType === "file") return "file";
      if (inputType === "date") return "date";
      if (inputType === "email") return "email";
      if (inputType === "tel") return "tel";
      if (inputType === "number") return "number";
      if (inputType === "url") return "url";
      return "text";
    }
    if (role === "checkbox") return "checkbox";
    if (role === "radio") return "radio";
    if (role === "textbox" || role === "searchbox" || role === "spinbutton") return "text";
    if (el.getAttribute("contenteditable") === "true") return "text";
    return "";
  }

  function isFormField(el) {
    const kind = classifyFieldKind(el);
    return Boolean(kind);
  }

  function addElement(elements, seen, el, count) {
    const rect = el.getBoundingClientRect();
    if (!isVisible(rect, el)) return count;

    const fieldKind = classifyFieldKind(el);
    const isField = Boolean(fieldKind);

    let label;
    if (isField) {
      label = extractFieldLabel(el);
    } else {
      label = extractLabel(el);
    }
    if (!label) return count;

    const key = `${label}|${Math.round(rect.left)}|${Math.round(rect.top)}`;
    if (seen.has(key)) return count;
    seen.add(key);

    const coords = rectToScreen(rect);
    const payload = {
      label,
      x: coords.x,
      y: coords.y,
      width: coords.width,
      height: coords.height,
      tag: el.tagName.toLowerCase(),
      role: el.getAttribute("role") || el.tagName.toLowerCase(),
      frame: window.self === window.top ? "top" : "iframe",
    };
    if (isField) {
      payload.form_field = true;
      payload.field_kind = fieldKind;
      const inputType = (el.getAttribute("type") || "").toLowerCase();
      if (inputType) payload.input_type = inputType;

      if (fieldKind === "dropdown") {
        payload.options = extractDropdownOptions(el);
      }

      const groupName = el.getAttribute("name") || "";
      if (groupName && (fieldKind === "radio" || fieldKind === "checkbox")) {
        payload.group = groupName;
      }

      if (fieldKind === "file") {
        payload.accept = el.getAttribute("accept") || "";
      }

      if (el.required || el.getAttribute("aria-required") === "true" ||
          el.hasAttribute("required")) {
        payload.required = true;
      }
    }
    elements.push(payload);
    return count + 1;
  }

  function extractDropdownOptions(el) {
    const options = [];
    try {

      if (el.tagName.toLowerCase() === "select") {
        for (const opt of el.querySelectorAll("option")) {
          const v = (opt.innerText || opt.value || "").trim();
          if (v) options.push(v);
        }
        return options.slice(0, 30);
      }

      const ariaControls = el.getAttribute("aria-controls");
      let listbox = null;
      if (ariaControls) {
        listbox = document.getElementById(ariaControls);
      }
      if (!listbox) {
        listbox = el.querySelector("[role='listbox']");
      }
      if (listbox) {
        for (const opt of listbox.querySelectorAll("[role='option']")) {
          const v = (opt.innerText || "").trim();
          if (v) options.push(v);
        }
      }
    } catch (e) {}
    return options.slice(0, 30);
  }

  function scan() {
    const elements = [];
    const seen = new Set();
    let count = 0;

    try {

      for (const el of walkMatches(document, SELECTORS)) {
        if (count >= MAX_ELEMENTS_PER_FRAME) break;
        count = addElement(elements, seen, el, count);
      }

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
      console.debug("[Ruby content] scan partial:", e && e.message);
    }

    return elements;
  }

  function sendToWorker(elements) {
    try {
      const msg = {
        type: "RUBY_ELEMENTS",
        elements,
        url: location.href,
        pageTitle: document.title,
      };
      const p = chrome.runtime.sendMessage(msg);

      if (p && typeof p.catch === "function") p.catch(() => {});
    } catch (e) {

    }
  }

  const IS_TOP = window.self === window.top;

  let lastScanTime = 0;
  let lastElementCount = 0;
  const MIN_SCAN_INTERVAL_MS = 1500;

  function maybeScan(force) {
    const now = Date.now();
    if (!force && now - lastScanTime < MIN_SCAN_INTERVAL_MS) return;

    if (!force && document.hidden) return;

    lastScanTime = now;
    const elements = scan();
    lastElementCount = elements.length;
    sendToWorker(elements);
  }

  if (IS_TOP) {

    setTimeout(function () { maybeScan(true); }, 500);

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

    setInterval(function () { maybeScan(); }, 3000);
  }

  chrome.runtime.onMessage.addListener(function (msg, sender, sendResponse) {
    if (msg && msg.type === "RUBY_SCAN_NOW") {
      const elements = scan();
      try { sendResponse({ elements, frame: IS_TOP ? "top" : "iframe" }); } catch (e) {}

      sendToWorker(elements);
    }
    return true;
  });

  window.__ruby_debug = {
    lastScan: function () { return scan(); },
    lastCount: function () { return lastElementCount; },
  };
})();
