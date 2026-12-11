/* Админ табло — управление на събития и потребители */

const el = (id) => document.getElementById(id);

const state = {
  me: null,
  events: [],
  users: [],
  editingId: null,
  search: "",
};

const MONTHS = ["яну", "фев", "мар", "апр", "май", "юни", "юли", "авг", "сеп", "окт", "ное", "дек"];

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

function toLocalInput(iso) {
  if (!iso) return "";
  const d = new Date(iso);
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}`;
}

async function api(path, options = {}) {
  const res = await fetch(path, {
    headers: { "Content-Type": "application/json" },
    ...options,
  });
  if (res.status === 401) {
    location.href = "/login?next=/admin";
    throw new Error("unauthorized");
  }
  if (res.status === 403) {
    document.body.innerHTML =
      '<div style="display:grid;place-items:center;min-height:100vh;font-family:Manrope,sans-serif;color:#eef2ff;text-align:center;padding:2rem">' +
      '<div><h1 style="font-size:1.5rem;margin-bottom:.6rem">Няма достъп</h1>' +
      '<p style="color:#a5b0c9;margin-bottom:1.2rem">Този акаунт не е администратор.</p>' +
      '<a href="/" style="color:#22d3ee;font-weight:700">← Обратно към сайта</a></div></div>';
    throw new Error("forbidden");
  }
  const data = await res.json().catch(() => ({}));
  if (!res.ok) throw new Error(data.detail || "Грешка");
  return data;
}

/* ------------------------------ Данни ------------------------------ */

async function loadMe() {
  state.me = await api("/api/auth/me");
  el("userBadge").textContent = state.me.user.email;
}

async function loadEvents() {
  state.events = await api("/api/admin/events");
  renderEvents();
  renderStats();
}

async function loadUsers() {
  state.users = await api("/api/admin/users");
  renderUsers();
}

/* ------------------------------ Рендер ------------------------------ */

function renderStats() {
  const now = new Date();
  const upcoming = state.events.filter((e) => new Date(e.end || e.start) >= now);
  const placeholders = state.events.filter((e) => e.is_placeholder);
  const admins = state.users.filter((u) => u.is_admin);

  el("adminStats").innerHTML = `
    <div class="admin-stat"><span class="v">${state.events.length}</span><span class="l">общо събития</span></div>
    <div class="admin-stat"><span class="v">${upcoming.length}</span><span class="l">предстоящи</span></div>
    <div class="admin-stat"><span class="v">${placeholders.length}</span><span class="l">плейсхолдър</span></div>
    <div class="admin-stat"><span class="v">${state.users.length}</span><span class="l">потребители</span></div>
    <div class="admin-stat"><span class="v">${admins.length}</span><span class="l">администратори</span></div>
  `;
}

function renderEvents() {
  const body = el("eventsBody");
  const q = state.search.toLowerCase();
  const items = q
    ? state.events.filter((e) => e.title.toLowerCase().includes(q))
    : state.events;

  el("eventsCount").textContent = `${items.length} от ${state.events.length}`;

  if (!items.length) {
    body.innerHTML = '<tr><td colspan="6" class="admin-empty">Няма събития.</td></tr>';
    return;
  }

  body.innerHTML = items
    .map(
      (e) => `
      <tr>
        <td class="t-title">${escapeHtml(e.title)}
          <span>${escapeHtml(e.organizer || "—")}</span>
        </td>
        <td>${escapeHtml(e.category)}</td>
        <td>${fmtDateTime(e.start)}</td>
        <td>${escapeHtml(e.venue || "—")}</td>
        <td><span class="pill ${e.is_placeholder ? "placeholder" : "real"}">${
          e.is_placeholder ? "плейсхолдър" : "реално"
        }</span></td>
        <td>
          <div class="row-actions">
            <button class="icon-btn" data-edit="${e.id}" type="button">Редакция</button>
            <button class="icon-btn danger" data-delete="${e.id}" type="button">Изтрий</button>
          </div>
        </td>
      </tr>`
    )
    .join("");

  body.querySelectorAll("[data-edit]").forEach((btn) =>
    btn.addEventListener("click", () => openEventModal(btn.dataset.edit))
  );
  body.querySelectorAll("[data-delete]").forEach((btn) =>
    btn.addEventListener("click", () => deleteEvent(btn.dataset.delete))
  );
}

function renderUsers() {
  const body = el("usersBody");
  if (!state.users.length) {
    body.innerHTML = '<tr><td colspan="5" class="admin-empty">Няма потребители.</td></tr>';
    return;
  }

  body.innerHTML = state.users
    .map((u) => {
      const isMe = state.me && u.id === state.me.user.id;
      return `
      <tr>
        <td class="t-title">${escapeHtml(u.email)}${isMe ? ' <span style="display:inline;color:#22d3ee">(ти)</span>' : ""}</td>
        <td>${u.provider === "google" ? "Google" : "Имейл + парола"}</td>
        <td><span class="pill ${u.is_admin ? "admin" : "user"}">${
          u.is_admin ? "администратор" : "потребител"
        }</span></td>
        <td>${fmtDateTime(u.created_at)}</td>
        <td>
          <div class="row-actions">
            ${
              u.is_admin
                ? `<button class="icon-btn danger" data-revoke="${u.id}" type="button" ${
                    isMe ? "disabled" : ""
                  }>Отнеми права</button>`
                : `<button class="icon-btn" data-grant="${u.id}" type="button">Направи админ</button>`
            }
          </div>
        </td>
      </tr>`;
    })
    .join("");

  body.querySelectorAll("[data-grant]").forEach((btn) =>
    btn.addEventListener("click", () => changeAdmin(btn.dataset.grant, true))
  );
  body.querySelectorAll("[data-revoke]").forEach((btn) =>
    btn.addEventListener("click", () => changeAdmin(btn.dataset.revoke, false))
  );
}

/* ------------------------------ Действия ------------------------------ */

async function changeAdmin(userId, grant) {
  try {
    if (grant) {
      await api(`/api/admin/users/${userId}/admin`, { method: "POST" });
    } else {
      await api(`/api/admin/users/${userId}/admin`, { method: "DELETE" });
    }
    await loadUsers();
    renderStats();
  } catch (err) {
    alert(err.message);
  }
}

async function deleteEvent(id) {
  const event = state.events.find((e) => e.id === id);
  if (!confirm(`Да изтрия ли „${event ? event.title : id}“?`)) return;
  try {
    await api(`/api/admin/events/${id}`, { method: "DELETE" });
    await loadEvents();
  } catch (err) {
    alert(err.message);
  }
}

function openEventModal(id = null) {
  state.editingId = id;
  el("formAlert").hidden = true;
  el("modalTitle").textContent = id ? "Редакция на събитие" : "Ново събитие";

  const e = id ? state.events.find((x) => x.id === id) : null;
  el("fTitle").value = e?.title ?? "";
  el("fDescription").value = e?.description ?? "";
  el("fCategory").value = e?.category ?? "Друго";
  el("fPrice").value = e?.price ?? "";
  el("fStart").value = e ? toLocalInput(e.start) : "";
  el("fEnd").value = e?.end ? toLocalInput(e.end) : "";
  el("fVenue").value = e?.venue ?? "";
  el("fAddress").value = e?.address ?? "";
  el("fOrganizer").value = e?.organizer ?? "";
  el("fSourceUrl").value = e?.source_url ?? "";
  el("fTags").value = (e?.tags ?? []).join(", ");

  el("eventModal").hidden = false;
  document.body.style.overflow = "hidden";
  el("fTitle").focus();
}

function closeEventModal() {
  el("eventModal").hidden = true;
  document.body.style.overflow = "";
}

async function saveEvent(event) {
  event.preventDefault();
  const alertBox = el("formAlert");
  alertBox.hidden = true;

  const title = el("fTitle").value.trim();
  const start = el("fStart").value;
  if (!title || !start) {
    alertBox.textContent = "Заглавието и началната дата са задължителни.";
    alertBox.hidden = false;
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

  const btn = el("saveEventBtn");
  btn.disabled = true;
  btn.textContent = "Запазва…";

  try {
    if (state.editingId) {
      await api(`/api/admin/events/${state.editingId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
    } else {
      await api("/api/admin/events", {
        method: "POST",
        body: JSON.stringify(payload),
      });
    }
    closeEventModal();
    await loadEvents();
  } catch (err) {
    alertBox.textContent = err.message;
    alertBox.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "Запази";
  }
}

/* ------------------------------ Init ------------------------------ */

function initTabs() {
  document.querySelectorAll(".admin-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".admin-tab").forEach((t) =>
        t.classList.toggle("active", t === tab)
      );
      const isEvents = tab.dataset.tab === "events";
      el("panelEvents").hidden = !isEvents;
      el("panelUsers").hidden = isEvents;
      el("newEventBtn").hidden = !isEvents;
    });
  });
}

async function init() {
  initTabs();

  el("newEventBtn").addEventListener("click", () => openEventModal(null));
  el("eventForm").addEventListener("submit", saveEvent);
  el("eventModal").addEventListener("click", (e) => {
    if (e.target.hasAttribute("data-close")) closeEventModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !el("eventModal").hidden) closeEventModal();
  });

  el("adminSearch").addEventListener("input", (e) => {
    state.search = e.target.value.trim();
    renderEvents();
  });

  el("logoutBtn").addEventListener("click", async () => {
    await fetch("/api/auth/logout", { method: "POST" });
    location.href = "/";
  });

  try {
    await loadMe();
    await Promise.all([loadEvents(), loadUsers()]);
    renderStats();
  } catch (err) {
    console.error(err);
  }
}

document.addEventListener("DOMContentLoaded", init);
