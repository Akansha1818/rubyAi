// Halo Browser Extension — Background Service Worker (MV3)
//
// Responsibilities:
//   1. Receive element lists from content scripts (via chrome.runtime.sendMessage)
//   2. Forward them to the Halo desktop app over http://127.0.0.1:48833/elements
//   3. Track connection status (green badge = connected, red = disconnected)
//   4. Respond to popup UI queries
//   5. On-demand scanning when Halo requests a fresh view
//
// All localhost traffic happens HERE, not in the content script. This keeps
// the network story simple and avoids content-script CORS issues.

const HALO_ENDPOINT = "http://127.0.0.1:48833/elements";
const HEALTH_CHECK_INTERVAL_MS = 5000;

// In-memory state
let connectionStatus = "unknown"; // "connected" | "disconnected" | "unknown"
let lastSendTime = 0;
let lastElementCount = 0;
let lastError = null;

// ── Badge helpers ──────────────────────────────────────────────────

function setBadge(status) {
  if (status === "connected") {
    chrome.action.setBadgeText({ text: "ON" }).catch(() => {});
    chrome.action.setBadgeBackgroundColor({ color: "#F56A3C" }).catch(() => {}); // Halo orange
    chrome.action.setTitle({ title: "Halo: connected" }).catch(() => {});
  } else if (status === "disconnected") {
    chrome.action.setBadgeText({ text: "OFF" }).catch(() => {});
    chrome.action.setBadgeBackgroundColor({ color: "#888888" }).catch(() => {});
    chrome.action.setTitle({ title: "Halo: desktop app not running" }).catch(() => {});
  } else {
    chrome.action.setBadgeText({ text: "" }).catch(() => {});
    chrome.action.setTitle({ title: "Halo" }).catch(() => {});
  }
}

function updateStatus(newStatus, error) {
  if (newStatus !== connectionStatus) {
    connectionStatus = newStatus;
    setBadge(newStatus);
  }
  lastError = error || null;
}

// ── Forward elements to Halo desktop ──────────────────────────────

async function forwardToHalo(payload) {
  try {
    const resp = await fetch(HALO_ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),
      // Short timeout — don't hang if Halo isn't running
      signal: AbortSignal.timeout ? AbortSignal.timeout(2000) : undefined,
    });
    if (resp.ok) {
      lastSendTime = Date.now();
      lastElementCount = (payload.elements || []).length;
      updateStatus("connected");
      return true;
    } else {
      updateStatus("disconnected", `HTTP ${resp.status}`);
      return false;
    }
  } catch (e) {
    updateStatus("disconnected", String(e && e.message || e));
    return false;
  }
}

// ── Message handlers ──────────────────────────────────────────────

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {
  // Content script sending a fresh scan
  if (msg && msg.type === "HALO_ELEMENTS") {
    forwardToHalo({
      elements: msg.elements || [],
      url: msg.url || "",
      title: msg.pageTitle || "",
      timestamp: Date.now(),
    }).then(() => sendResponse({ ok: true }));
    return true;
  }

  // Popup asking for current status
  if (msg && msg.type === "HALO_GET_STATUS") {
    sendResponse({
      status: connectionStatus,
      lastSendTime,
      lastElementCount,
      lastError,
      endpoint: HALO_ENDPOINT,
    });
    return true;
  }

  // Popup asking for an immediate scan of the active tab
  if (msg && msg.type === "HALO_FORCE_SCAN") {
    forceScanActiveTab().then((count) => {
      sendResponse({ ok: true, elementCount: count });
    });
    return true;
  }
});

// ── On-demand scanning ────────────────────────────────────────────

async function forceScanActiveTab() {
  try {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tabs[0] || !tabs[0].id) return 0;
    const response = await chrome.tabs.sendMessage(tabs[0].id, { type: "HALO_SCAN_NOW" });
    return (response && response.elements && response.elements.length) || 0;
  } catch (e) {
    return 0;
  }
}

// ── Health check ──────────────────────────────────────────────────

// Periodically probe the Halo desktop app even if no content script
// is currently sending. This keeps the badge accurate when tabs are idle.
async function healthCheck() {
  try {
    const resp = await fetch(HALO_ENDPOINT.replace("/elements", "/elements"), {
      method: "GET",
      signal: AbortSignal.timeout ? AbortSignal.timeout(1500) : undefined,
    });
    if (resp.ok) {
      updateStatus("connected");
    } else {
      updateStatus("disconnected", `HTTP ${resp.status}`);
    }
  } catch (e) {
    updateStatus("disconnected", String(e && e.message || e));
  }
}

// MV3 service workers don't persist setInterval reliably — use alarms
chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "halo_health") {
    healthCheck();
  }
});

try {
  chrome.alarms.create("halo_health", {
    delayInMinutes: 0.1,
    periodInMinutes: 0.5, // every 30s
  });
} catch (e) {
  // `alarms` permission may be missing; fall back to setInterval
  setInterval(healthCheck, HEALTH_CHECK_INTERVAL_MS);
}

// ── Lifecycle ────────────────────────────────────────────────────

chrome.runtime.onInstalled.addListener(() => {
  setBadge("unknown");
  healthCheck();
});

chrome.runtime.onStartup.addListener(() => {
  setBadge("unknown");
  healthCheck();
});

// Re-scan when user switches tabs so Halo always sees the current page
chrome.tabs.onActivated.addListener(async (info) => {
  try {
    await chrome.tabs.sendMessage(info.tabId, { type: "HALO_SCAN_NOW" });
  } catch (e) {
    // Tab may not have content script (chrome://, newtab, etc.)
  }
});
