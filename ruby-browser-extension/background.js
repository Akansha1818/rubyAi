
const RUBY_ENDPOINT = "http://127.0.0.1:48833/elements";
const HEALTH_CHECK_INTERVAL_MS = 5000;

let connectionStatus = "unknown";
let lastSendTime = 0;
let lastElementCount = 0;
let lastError = null;

function setBadge(status) {
  if (status === "connected") {
    chrome.action.setBadgeText({ text: "ON" }).catch(() => {});
    chrome.action.setBadgeBackgroundColor({ color: "#F56A3C" }).catch(() => {});
    chrome.action.setTitle({ title: "Ruby: connected" }).catch(() => {});
  } else if (status === "disconnected") {
    chrome.action.setBadgeText({ text: "OFF" }).catch(() => {});
    chrome.action.setBadgeBackgroundColor({ color: "#888888" }).catch(() => {});
    chrome.action.setTitle({ title: "Ruby: desktop app not running" }).catch(() => {});
  } else {
    chrome.action.setBadgeText({ text: "" }).catch(() => {});
    chrome.action.setTitle({ title: "Ruby" }).catch(() => {});
  }
}

function updateStatus(newStatus, error) {
  if (newStatus !== connectionStatus) {
    connectionStatus = newStatus;
    setBadge(newStatus);
  }
  lastError = error || null;
}

async function forwardToRuby(payload) {
  try {
    const resp = await fetch(RUBY_ENDPOINT, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify(payload),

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

chrome.runtime.onMessage.addListener((msg, sender, sendResponse) => {

  if (msg && msg.type === "RUBY_ELEMENTS") {
    forwardToRuby({
      elements: msg.elements || [],
      url: msg.url || "",
      title: msg.pageTitle || "",
      timestamp: Date.now(),
    }).then(() => sendResponse({ ok: true }));
    return true;
  }

  if (msg && msg.type === "RUBY_GET_STATUS") {
    sendResponse({
      status: connectionStatus,
      lastSendTime,
      lastElementCount,
      lastError,
      endpoint: RUBY_ENDPOINT,
    });
    return true;
  }

  if (msg && msg.type === "RUBY_FORCE_SCAN") {
    forceScanActiveTab().then((count) => {
      sendResponse({ ok: true, elementCount: count });
    });
    return true;
  }
});

async function forceScanActiveTab() {
  try {
    const tabs = await chrome.tabs.query({ active: true, currentWindow: true });
    if (!tabs[0] || !tabs[0].id) return 0;
    const response = await chrome.tabs.sendMessage(tabs[0].id, { type: "RUBY_SCAN_NOW" });
    return (response && response.elements && response.elements.length) || 0;
  } catch (e) {
    return 0;
  }
}

async function healthCheck() {
  try {
    const resp = await fetch(RUBY_ENDPOINT.replace("/elements", "/elements"), {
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

chrome.alarms.onAlarm.addListener((alarm) => {
  if (alarm.name === "ruby_health") {
    healthCheck();
  }
});

try {
  chrome.alarms.create("ruby_health", {
    delayInMinutes: 0.1,
    periodInMinutes: 0.5,
  });
} catch (e) {

  setInterval(healthCheck, HEALTH_CHECK_INTERVAL_MS);
}

chrome.runtime.onInstalled.addListener(() => {
  setBadge("unknown");
  healthCheck();
});

chrome.runtime.onStartup.addListener(() => {
  setBadge("unknown");
  healthCheck();
});

chrome.tabs.onActivated.addListener(async (info) => {
  try {
    await chrome.tabs.sendMessage(info.tabId, { type: "RUBY_SCAN_NOW" });
  } catch (e) {

  }
});
