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
    image_url: null,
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
