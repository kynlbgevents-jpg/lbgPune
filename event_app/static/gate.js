(() => {
  const csrf = document.querySelector('meta[name="csrf-token"]').content;
  const card = document.getElementById("guest-sheet");
  const search = document.getElementById("guest-search");
  const results = document.getElementById("search-results");
  const startButton = document.getElementById("start-scan");
  const stopButton = document.getElementById("stop-scan");
  const scannerElement = document.getElementById("qr-reader");
  let scanner = null;
  let currentGuest = null;
  let scanBusy = false;
  let debounceTimer = null;

  function showToast(message) {
    document.getElementById("gate-toast-message").textContent = message;
    bootstrap.Toast.getOrCreateInstance(document.getElementById("gate-toast")).show();
  }

  function safeText(value) {
    const node = document.createElement("span");
    node.textContent = value || "—";
    return node.innerHTML;
  }

  const modalEl = document.getElementById("guest-modal");
  const modal = bootstrap.Modal.getOrCreateInstance(modalEl);

  modalEl.addEventListener("hidden.bs.modal", () => {
    currentGuest = null;
    window.setTimeout(() => { scanBusy = false; }, 600);
  });

  function render(theme, html) {
    scanBusy = true;
    card.className = `entry-sheet theme-${theme}`;
    card.innerHTML = html;
    if (navigator.vibrate) navigator.vibrate(theme === "alert" ? [80, 60, 80] : 120);
    modal.show();
  }

  const closeButton = '<button class="sheet-secondary" type="button" data-bs-dismiss="modal">Close</button>';

  function showGuest(guest, status = "ready", justCheckedIn = false) {
    currentGuest = guest;
    const drinking = guest.drinking_preference === "DRINKING";
    const theme = drinking ? "drinking" : "non-drinking";
    const label = drinking ? "DRINKING" : "NON-DRINKING";
    const band = guest.wristband_status === "ISSUED"
      ? (guest.wristband_type || "").replace("_", "-") : "";
    const when = guest.checkin_at ? new Date(guest.checkin_at).toLocaleString() : "";
    const already = status === "already_checked_in" && !justCheckedIn;
    const head = justCheckedIn
      ? `<div class="sheet-status success"><span>✓</span> CHECKED IN</div>`
      : already
        ? `<div class="sheet-status warn"><span>!</span> ALREADY CHECKED IN</div>`
        : `<div class="sheet-status"><span>●</span> GUEST VERIFIED</div>`;
    const bandLine = justCheckedIn || already
      ? `<div class="sheet-note">Entry: ${safeText(when)}${band ? ` · ${safeText(band)} band issued` : ""}</div>`
      : "";
    const action = justCheckedIn
      ? `<button class="sheet-primary" type="button" data-bs-dismiss="modal">Next guest →</button>`
      : already
        ? `<button class="sheet-secondary danger" id="override-checkin" type="button">Admin override check-in</button>${closeButton}`
        : `<button class="sheet-primary" id="confirm-checkin" type="button">CONFIRM CHECK-IN &amp; BAND ISSUED</button>${closeButton}`;
    render(theme, `
      ${head}
      <div class="sheet-band"><small>${justCheckedIn ? "BAND ISSUED" : "ISSUE"}</small><strong>${label}</strong><small>${justCheckedIn ? "Hand over confirmed" : "BAND"}</small></div>
      <h2 class="sheet-name">${safeText(guest.name)}</h2>
      <div class="sheet-details">
        <div><span>Mobile</span><strong>${safeText(guest.mobile)}</strong></div>
        <div><span>Email</span><strong>${safeText(guest.email)}</strong></div>
      </div>
      ${bandLine}
      <div class="sheet-actions">${action}</div>`);
    document.getElementById("confirm-checkin")?.addEventListener("click", () => submitCheckin(false));
    document.getElementById("override-checkin")?.addEventListener("click", () => {
      if (window.confirm("Override the previous check-in and record this action in the audit log?")) {
        submitCheckin(true);
      }
    });
  }

  function showInvalid(message = "INVALID QR CODE – GUEST NOT FOUND") {
    currentGuest = null;
    render("alert", `
      <div class="sheet-status warn"><span>✕</span> NOT ALLOWED</div>
      <div class="sheet-band"><strong class="sheet-error">${safeText(message)}</strong></div>
      <div class="sheet-actions">${closeButton}</div>`);
  }

  async function lookupToken(token) {
    if (scanBusy) return;
    scanBusy = true;
    try {
      const response = await fetch(`/api/guest/token/${encodeURIComponent(token)}`, { credentials: "same-origin" });
      if (!(response.headers.get("content-type") || "").includes("json")) {
        showInvalid("Session expired. Reload the page and sign in again.");
        return;
      }
      const data = await response.json();
      if (response.status === 409 && data.guest) showGuest(data.guest, "already_checked_in");
      else if (response.ok) showGuest(data.guest);
      else showInvalid(data.error);
    } catch (error) {
      showInvalid("Could not verify this pass. Check the network and try again.");
    }
  }

  async function submitCheckin(override) {
    if (!currentGuest) return;
    const buttons = card.querySelectorAll("button");
    buttons.forEach(button => { button.disabled = true; });
    try {
      const response = await fetch(`/api/guest/${currentGuest.id}/checkin`, {
        method: "POST",
        headers: { "Content-Type": "application/json", "X-CSRFToken": csrf },
        body: JSON.stringify({ override })
      });
      const data = await response.json();
      if (response.status === 409 && data.guest) {
        showGuest(data.guest, "already_checked_in");
      } else if (response.ok) {
        showGuest(data.guest, "already_checked_in", true);
      } else {
        showInvalid(data.error || "Check-in failed. Please try again.");
      }
    } catch (error) {
      showToast("Could not save check-in. Check the network and try again.");
      buttons.forEach(button => { button.disabled = false; });
    }
  }

  async function startScanner() {
    if (typeof Html5Qrcode === "undefined") {
      showToast("The camera scanner library could not be loaded.");
      return;
    }
    if (!scanner) scanner = new Html5Qrcode("qr-reader");
    try {
      await scanner.start(
        { facingMode: "environment" },
        { fps: 10, qrbox: { width: 240, height: 240 }, aspectRatio: 1 },
        decodedText => lookupToken(decodedText.trim()),
        () => {}
      );
      startButton.classList.add("d-none");
      stopButton.classList.remove("d-none");
    } catch (error) {
      showToast("Camera unavailable. Allow camera access or use manual guest search.");
    }
  }

  async function stopScanner() {
    if (!scanner || !scanner.isScanning) return;
    await scanner.stop();
    startButton.classList.remove("d-none");
    stopButton.classList.add("d-none");
  }

  async function searchGuests(query) {
    if (query.trim().length < 2) {
      results.replaceChildren();
      return;
    }
    try {
      const response = await fetch(`/api/guests/search?q=${encodeURIComponent(query.trim())}`);
      const data = await response.json();
      results.replaceChildren();
      if (!data.guests.length) {
        results.innerHTML = '<div class="small text-secondary p-2">No matching confirmed guests.</div>';
        return;
      }
      data.guests.forEach(guest => {
        const button = document.createElement("button");
        button.type = "button";
        button.className = "search-result";
        const info = document.createElement("span");
        const name = document.createElement("strong");
        name.textContent = guest.name;
        const details = document.createElement("span");
        details.className = "small text-secondary d-block";
        details.textContent = `${guest.mobile} · ${guest.drinking_preference.replace("_", " ")}`;
        info.append(name, details);
        const action = document.createElement("span");
        action.className = "small fw-semibold";
        action.textContent = guest.checkin_status === "CHECKED_IN" ? "Already in" : "Verify →";
        button.append(info, action);
        button.addEventListener("click", () => showGuest(guest, guest.checkin_status === "CHECKED_IN" ? "already_checked_in" : "ready"));
        results.append(button);
      });
    } catch (error) {
      showToast("Guest search failed. Check the network and try again.");
    }
  }

  startButton.addEventListener("click", startScanner);
  stopButton.addEventListener("click", stopScanner);
  search.addEventListener("input", () => {
    window.clearTimeout(debounceTimer);
    debounceTimer = window.setTimeout(() => searchGuests(search.value), 250);
  });
  window.addEventListener("pagehide", () => {
    if (scanner && scanner.isScanning) scanner.stop().catch(() => {});
  });
})();
