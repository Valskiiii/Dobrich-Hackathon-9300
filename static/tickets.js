/* Страница „Предложи събитие“ — подаване и преглед на собствени заявки */

const el = (id) => document.getElementById(id);

const MONTHS = ["яну", "фев", "мар", "апр", "май", "юни", "юли", "авг", "сеп", "окт", "ное", "дек"];

const STATUS_LABEL = {
  pending: "чака преглед",
  approved: "одобрена",
  rejected: "отказана",
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtDateTime(iso) {
  if (!iso) return "—";
  const d = new Date(iso);
  const hh = String(d.getHours()).padStart(2, "0");
  const mm = String(d.getMinutes()).padStart(2, "0");
  return `${d.getDate()} ${MONTHS[d.getMonth()]} ${d.getFullYear()}, ${hh}:${mm}`;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (res.status === 401) {
    location.href = "/login?next=/submit";
    throw new Error("unauthorized");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Грешка");
  return data;
}

/* ------------------------------ Моите заявки ------------------------------ */

function renderMyTickets(tickets) {
  const wrap = el("myTickets");
  if (!tickets.length) {
    wrap.innerHTML = '<p class="ticket-empty">Още не си подавал заявки.</p>';
    return;
  }

  wrap.innerHTML = tickets
    .map(
      (t) => `
      <div class="ticket-item">
        <div class="ticket-item-top">
          <span class="ticket-item-title">${escapeHtml(t.title)}</span>
          <span class="status-pill ${t.status}">${STATUS_LABEL[t.status] || t.status}</span>
        </div>
        ${
          t.image_url
            ? `<img class="ticket-item-img" src="${escapeHtml(t.image_url)}" alt="" loading="lazy" />`
            : ""
        }
        <div class="ticket-item-meta">
          ${fmtDateTime(t.start)}${t.venue ? " · " + escapeHtml(t.venue) : ""}
        </div>
        ${
          t.review_note
            ? `<div class="ticket-note">${escapeHtml(t.review_note)}</div>`
            : ""
        }
      </div>`
    )
    .join("");
}

async function loadMyTickets() {
  try {
    const tickets = await api("/api/tickets/mine");
    renderMyTickets(tickets);
  } catch (err) {
    console.error(err);
  }
}

/* ------------------------------ Снимка ------------------------------ */

const MAX_IMAGE_BYTES = 5 * 1024 * 1024;
const ALLOWED_TYPES = ["image/jpeg", "image/png", "image/webp", "image/gif"];

// URL на качената снимка (или null).
let uploadedImageUrl = null;

function showUploadError(message) {
  const box = el("uploadError");
  box.textContent = message;
  box.hidden = !message;
}

function setUploadBusy(busy) {
  el("uploadProgress").hidden = !busy;
  el("uploadZone").classList.toggle("is-busy", busy);
}

function resetUpload() {
  uploadedImageUrl = null;
  el("fImage").value = "";
  el("uploadPreview").hidden = true;
  el("uploadEmpty").hidden = false;
  el("uploadImg").removeAttribute("src");
  showUploadError("");
  setUploadBusy(false);
}

function showPreview(url) {
  el("uploadImg").src = url;
  el("uploadPreview").hidden = false;
  el("uploadEmpty").hidden = true;
}

async function uploadFile(file) {
  showUploadError("");

  if (!file) return;
  if (!ALLOWED_TYPES.includes(file.type)) {
    showUploadError("Позволени формати: JPEG, PNG, WebP или GIF.");
    return;
  }
  if (file.size > MAX_IMAGE_BYTES) {
    showUploadError("Снимката е твърде голяма (макс. 5 MB).");
    return;
  }

  // Показваме локален преглед веднага, преди качването.
  const localUrl = URL.createObjectURL(file);
  showPreview(localUrl);
  setUploadBusy(true);

  try {
    const form = new FormData();
    form.append("file", file);

    const res = await fetch("/api/uploads/image", { method: "POST", body: form });
    if (res.status === 401) {
      location.href = "/login?next=/submit";
      throw new Error("unauthorized");
    }
    const data = await res.json().catch(() => ({}));
    if (!res.ok) throw new Error(data.detail || "Качването се провали.");

    uploadedImageUrl = data.url;
    showPreview(data.url);
  } catch (err) {
    resetUpload();
    showUploadError(err.message);
  } finally {
    URL.revokeObjectURL(localUrl);
    setUploadBusy(false);
  }
}

function initUpload() {
  const zone = el("uploadZone");
  const input = el("fImage");

  zone.addEventListener("click", (e) => {
    if (e.target.closest(".upload-remove")) return;
    input.click();
  });

  input.addEventListener("change", () => {
    if (input.files && input.files[0]) uploadFile(input.files[0]);
  });

  el("uploadRemove").addEventListener("click", (e) => {
    e.stopPropagation();
    resetUpload();
  });

  // Плъзгане и пускане
  ["dragenter", "dragover"].forEach((evt) =>
    zone.addEventListener(evt, (e) => {
      e.preventDefault();
      zone.classList.add("is-drag");
    })
  );
  ["dragleave", "drop"].forEach((evt) =>
    zone.addEventListener(evt, (e) => {
      e.preventDefault();
      zone.classList.remove("is-drag");
    })
  );
  zone.addEventListener("drop", (e) => {
    const file = e.dataTransfer?.files?.[0];
    if (file) uploadFile(file);
  });
}

/* ------------------------------ Форма ------------------------------ */

function showAlert(message, ok = false) {
  const box = ok ? el("successAlert") : el("formAlert");
  const other = ok ? el("formAlert") : el("successAlert");
  other.hidden = true;
  box.textContent = message;
  box.hidden = false;
}

function hideAlerts() {
  el("formAlert").hidden = true;
  el("successAlert").hidden = true;
}

async function submitTicket(event) {
  event.preventDefault();
  hideAlerts();

  const title = el("fTitle").value.trim();
  const start = el("fStart").value;
  if (!title || !start) {
    showAlert("Заглавието и началната дата са задължителни.");
    return;
  }

  const payload = {
    title,
    description: el("fDescription").value.trim(),
    category: el("fCategory").value,
    start: new Date(start).toISOString(),
    end: el("fEnd").value ? new Date(el("fEnd").value).toISOString() : null,
    venue: el("fVenue").value.trim(),
    address: el("fAddress").value.trim(),
    price: el("fPrice").value.trim() || null,
    organizer: el("fOrganizer").value.trim(),
    source_url: el("fSourceUrl").value.trim(),
    image_url: uploadedImageUrl,
    tags: el("fTags")
      .value.split(",")
      .map((t) => t.trim())
      .filter(Boolean),
  };

  const btn = el("submitBtn");
  btn.disabled = true;
  btn.textContent = "Изпраща…";

  try {
    await api("/api/tickets", { method: "POST", body: JSON.stringify(payload) });
    el("ticketForm").reset();
    resetUpload();
    showAlert("Заявката е изпратена! Администратор ще я прегледа.", true);
    await loadMyTickets();
  } catch (err) {
    showAlert(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Изпрати заявка";
  }
}

/* ------------------------------ Init ------------------------------ */

async function init() {
  el("ticketForm").addEventListener("submit", submitTicket);
  initUpload();

  el("logoutBtn").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    location.href = "/";
  });

  try {
    const me = await api("/api/auth/me");
    el("userBadge").textContent = me.user.email;
  } catch {
    return;
  }

  await loadMyTickets();
}

document.addEventListener("DOMContentLoaded", init);
