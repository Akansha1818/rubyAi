// Halo Browser Extension — Popup UI

const dot = document.getElementById("dot");
const statusLabel = document.getElementById("statusLabel");
const elementCount = document.getElementById("elementCount");
const lastUpdate = document.getElementById("lastUpdate");
const endpoint = document.getElementById("endpoint");
const hint = document.getElementById("hint");
const scanBtn = document.getElementById("scanBtn");
const refreshBtn = document.getElementById("refreshBtn");

function formatRelative(ms) {
  if (!ms) return "never";
  const diff = Date.now() - ms;
  if (diff < 2000) return "just now";
  if (diff < 60 * 1000) return `${Math.floor(diff / 1000)}s ago`;
  if (diff < 60 * 60 * 1000) return `${Math.floor(diff / 60000)}m ago`;
  return `${Math.floor(diff / 3600000)}h ago`;
}

async function refreshStatus() {
  try {
    const resp = await chrome.runtime.sendMessage({ type: "HALO_GET_STATUS" });
    if (!resp) return;

    const { status, lastSendTime, lastElementCount, lastError, endpoint: ep } = resp;

    dot.className = "dot " + status;
    statusLabel.textContent = status;
    elementCount.textContent = lastElementCount || 0;
    lastUpdate.textContent = formatRelative(lastSendTime);
    endpoint.textContent = ep || "";

    if (status === "connected") {
      hint.textContent = "Halo desktop app is running. You can now give voice commands that target webpages.";
    } else if (status === "disconnected") {
      hint.textContent = "Halo desktop app not running. Start it and click Refresh.";
      if (lastError) {
        hint.textContent += ` (${lastError.slice(0, 80)})`;
      }
    } else {
      hint.textContent = "Checking...";
    }
  } catch (e) {
    statusLabel.textContent = "error";
    hint.textContent = "Extension background worker didn't respond.";
  }
}

scanBtn.addEventListener("click", async () => {
  scanBtn.textContent = "Scanning...";
  scanBtn.disabled = true;
  try {
    const resp = await chrome.runtime.sendMessage({ type: "HALO_FORCE_SCAN" });
    if (resp && resp.ok) {
      scanBtn.textContent = `Scanned — ${resp.elementCount} elements`;
      setTimeout(() => {
        scanBtn.textContent = "Scan this page now";
        scanBtn.disabled = false;
      }, 1500);
      refreshStatus();
    } else {
      scanBtn.textContent = "Scan failed";
      setTimeout(() => {
        scanBtn.textContent = "Scan this page now";
        scanBtn.disabled = false;
      }, 1500);
    }
  } catch (e) {
    scanBtn.textContent = "Error";
    setTimeout(() => {
      scanBtn.textContent = "Scan this page now";
      scanBtn.disabled = false;
    }, 1500);
  }
});

refreshBtn.addEventListener("click", refreshStatus);

// Refresh on popup open + every 2s while it's open
refreshStatus();
const tick = setInterval(refreshStatus, 2000);
window.addEventListener("beforeunload", () => clearInterval(tick));
