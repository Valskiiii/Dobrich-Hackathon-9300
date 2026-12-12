/* Админ табло — управление на събития и потребители */

const el = (id) => document.getElementById(id);

const state = {
  me: null,
  events: [],
  users: [],
  tickets: [],
  ticketStatus: "pending",
  ticketStats: { pending: 0, approved: 0, rejected: 0, total: 0 },
  editingId: null,
  editingTicketId: null,
  parsed: null,
  batch: null,
  search: "",
  fb: null,
  llm: null,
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

/* --------------------- Facebook настройки --------------------- */

async function loadFbSettings() {
  try {
    const s = await api("/api/admin/facebook/settings");
    state.fb = s;

    el("fbPageId").value = s.page_id || "";
    el("fbToken").value = "";
    el("fbToken").placeholder = s.has_token
      ? `Зададен (${s.token_hint}) — остави празно, за да го запазиш`
      : "EAAG…";
    el("fbAuto").checked = !!s.auto_publish;

    const badge = el("fbState");
    if (s.verified && s.has_token) {
      badge.textContent = `✓ ${s.page_name || "свързана"}`;
      badge.className = "fb-state is-ok";
    } else if (s.has_token) {
      badge.textContent = "токен зададен, непроверен";
      badge.className = "fb-state is-warn";
    } else {
      badge.textContent = "няма връзка";
      badge.className = "fb-state";
    }

    if (s.last_error) {
      showFbSettingsStatus("⚠ " + s.last_error, "warn");
    } else {
      el("fbSettingsStatus").hidden = true;
    }
  } catch (err) {
    showFbSettingsStatus(err.message, "warn");
  }
}

function showFbSettingsStatus(msg, kind) {
  const s = el("fbSettingsStatus");
  s.textContent = msg;
  s.className = "fb-status " + (kind === "ok" ? "is-ok" : "is-warn");
  s.hidden = false;
}

async function saveFbSettings(e) {
  e.preventDefault();
  const btn = el("fbSaveBtn");
  btn.disabled = true;
  try {
    await api("/api/admin/facebook/settings", {
      method: "PUT",
      body: JSON.stringify({
        page_id: el("fbPageId").value.trim(),
        access_token: el("fbToken").value.trim(),
        auto_publish: el("fbAuto").checked,
      }),
    });
    await loadFbSettings();
    showFbSettingsStatus("✓ Запазено.", "ok");
  } catch (err) {
    showFbSettingsStatus(err.message, "warn");
  } finally {
    btn.disabled = false;
  }
}

async function testFbConnection() {
  const btn = el("fbTestBtn");
  btn.disabled = true;
  showFbSettingsStatus("Проверявам…", "ok");
  try {
    const r = await api("/api/admin/facebook/test", { method: "POST" });
    if (r.ok) {
      showFbSettingsStatus(`✓ Свързано с „${r.page_name}“.`, "ok");
      await loadFbSettings();
    } else {
      showFbSettingsStatus("⚠ " + r.error, "warn");
    }
  } catch (err) {
    showFbSettingsStatus(err.message, "warn");
  } finally {
    btn.disabled = false;
  }
}

async function clearFbSettings() {
  if (!confirm("Да изтрия ли токена и да изключа автоматичното публикуване?")) return;
  try {
    await api("/api/admin/facebook/settings", { method: "DELETE" });
    showFbSettingsStatus("Токенът е изтрит.", "ok");
    await loadFbSettings();
  } catch (err) {
    showFbSettingsStatus(err.message, "warn");
  }
}

/* --------------------- LLM настройки (разчитане на снимки) --------------------- */

async function loadLlmSettings() {
  try {
    const s = await api("/api/admin/llm/settings");
    state.llm = s;

    el("llmBaseUrl").value = s.base_url || "";
    el("llmModel").value = s.model || "";
    el("llmKey").value = "";
    el("llmKey").placeholder = s.has_key
      ? `Зададен (${s.key_hint}) — остави празно, за да го запазиш`
      : "sk-…";
    el("llmEnabled").checked = !!s.enabled;

    const badge = el("llmState");
    if (s.enabled && s.has_key) {
      badge.textContent = "✓ включено";
      badge.className = "fb-state is-ok";
    } else if (s.has_key) {
      badge.textContent = "ключ зададен, изключено";
      badge.className = "fb-state is-warn";
    } else {
      badge.textContent = "не е настроено";
      badge.className = "fb-state";
    }

    if (s.last_error) {
      showLlmSettingsStatus("⚠ " + s.last_error, "warn");
    } else {
      el("llmSettingsStatus").hidden = true;
    }
  } catch (err) {
    showLlmSettingsStatus(err.message, "warn");
  }
}

function showLlmSettingsStatus(msg, kind) {
  const s = el("llmSettingsStatus");
  s.textContent = msg;
  s.className = "fb-status " + (kind === "ok" ? "is-ok" : "is-warn");
  s.hidden = false;
}

async function saveLlmSettings(e) {
  e.preventDefault();
  const btn = el("llmSaveBtn");
  btn.disabled = true;
  try {
    await api("/api/admin/llm/settings", {
      method: "PUT",
      body: JSON.stringify({
        base_url: el("llmBaseUrl").value.trim(),
        model: el("llmModel").value.trim(),
        api_key: el("llmKey").value.trim(),
        enabled: el("llmEnabled").checked,
      }),
    });
    await loadLlmSettings();
    showLlmSettingsStatus("✓ Запазено.", "ok");
  } catch (err) {
    showLlmSettingsStatus(err.message, "warn");
  } finally {
    btn.disabled = false;
  }
}

async function testLlmConnection() {
  const btn = el("llmTestBtn");
  btn.disabled = true;
  showLlmSettingsStatus("Проверявам…", "ok");
  try {
    const r = await api("/api/admin/llm/test", { method: "POST" });
    if (r.ok) {
      const count = (r.models || []).length;
      showLlmSettingsStatus(
        count ? `✓ Връзката работи (${count} модела налични).` : "✓ Връзката работи.",
        "ok"
      );
      await loadLlmSettings();
    } else {
      showLlmSettingsStatus("⚠ " + r.error, "warn");
    }
  } catch (err) {
    showLlmSettingsStatus(err.message, "warn");
  } finally {
    btn.disabled = false;
  }
}

async function clearLlmSettings() {
  if (!confirm("Да изтрия ли LLM ключа и да изключа разчитането на снимки?")) return;
  try {
    await api("/api/admin/llm/settings", { method: "DELETE" });
    showLlmSettingsStatus("Ключът е изтрит.", "ok");
    await loadLlmSettings();
  } catch (err) {
    showLlmSettingsStatus(err.message, "warn");
  }
}

/* ------------------------------ Тикети ------------------------------ */

const TICKET_STATUS_LABEL = {
  pending: "чака преглед",
  approved: "одобрена",
  rejected: "отказана",
};

async function loadTickets() {
  const query = state.ticketStatus ? `?status=${state.ticketStatus}` : "";
  const [tickets, stats] = await Promise.all([
    api(`/api/admin/tickets${query}`),
    api("/api/admin/tickets/stats"),
  ]);
  state.tickets = tickets;
  state.ticketStats = stats;
  renderTickets();
  renderTicketStats();
}

function renderTicketStats() {
  const s = state.ticketStats;
  el("countPending").textContent = s.pending;
  el("countApproved").textContent = s.approved;
  el("countRejected").textContent = s.rejected;
  el("countAll").textContent = s.total;

  const badge = el("pendingBadge");
  badge.textContent = s.pending;
  badge.hidden = s.pending === 0;
}

function renderTickets() {
  const wrap = el("ticketsList");

  if (!state.tickets.length) {
    wrap.innerHTML = `<div class="admin-empty">Няма заявки в тази категория.</div>`;
    return;
  }

  wrap.innerHTML = state.tickets
    .map((t) => {
      const isPending = t.status === "pending";
      return `
      <article class="ticket-admin-card">
        <div class="ticket-admin-head">
          <div>
            <h3 class="ticket-admin-title">${escapeHtml(t.title)}</h3>
            <div class="ticket-admin-sub">
              от <strong>${escapeHtml(t.user_email || "неизвестен")}</strong>
              · подадена ${fmtDateTime(t.created_at)}
            </div>
          </div>
          <span class="status-pill ${t.status}">${TICKET_STATUS_LABEL[t.status] || t.status}</span>
        </div>

        ${t.description ? `<p class="ticket-admin-desc">${escapeHtml(t.description)}</p>` : ""}

        ${
          t.image_url
            ? `<a class="ticket-admin-img" href="${escapeHtml(t.image_url)}" target="_blank" rel="noopener">
                 <img src="${escapeHtml(t.image_url)}" alt="Снимка към заявката" loading="lazy" />
               </a>`
            : ""
        }

        <div class="ticket-facts">
          <div class="ticket-fact"><div class="k">Категория</div><div class="v">${escapeHtml(t.category)}</div></div>
          <div class="ticket-fact"><div class="k">Начало</div><div class="v">${fmtDateTime(t.start)}</div></div>
          <div class="ticket-fact"><div class="k">Край</div><div class="v">${t.end ? fmtDateTime(t.end) : "—"}</div></div>
          <div class="ticket-fact"><div class="k">Място</div><div class="v">${escapeHtml(t.venue || "—")}</div></div>
          <div class="ticket-fact"><div class="k">Адрес</div><div class="v">${escapeHtml(t.address || "—")}</div></div>
          <div class="ticket-fact"><div class="k">Цена</div><div class="v">${escapeHtml(t.price || "Безплатно")}</div></div>
          <div class="ticket-fact"><div class="k">Организатор</div><div class="v">${escapeHtml(t.organizer || "—")}</div></div>
          <div class="ticket-fact"><div class="k">Тагове</div><div class="v">${(t.tags || []).map((x) => "#" + escapeHtml(x)).join(" ") || "—"}</div></div>
        </div>

        ${t.review_note ? `<div class="ticket-note">Бележка: ${escapeHtml(t.review_note)}</div>` : ""}

        <div class="ticket-admin-actions">
          ${
            isPending
              ? `
              <button class="btn btn-approve" data-approve="${t.id}" type="button">Одобри и публикувай</button>
              <button class="btn btn-ghost" data-edit-ticket="${t.id}" type="button">Редактирай</button>
              <button class="btn btn-reject" data-reject="${t.id}" type="button">Откажи</button>
            `
              : ""
          }
          ${
            t.status === "approved" && t.event_id
              ? `<button class="btn btn-primary" data-fb-post="${t.event_id}" type="button">
                   Публикувай във Facebook
                 </button>
                 <span class="ticket-admin-sub">Публикувано като събитие</span>`
              : ""
          }
          <button class="icon-btn danger" data-delete-ticket="${t.id}" type="button">Изтрий</button>
        </div>
      </article>`;
    })
    .join("");

  wrap.querySelectorAll("[data-approve]").forEach((b) =>
    b.addEventListener("click", () => approveTicket(b.dataset.approve))
  );
  wrap.querySelectorAll("[data-reject]").forEach((b) =>
    b.addEventListener("click", () => rejectTicket(b.dataset.reject))
  );
  wrap.querySelectorAll("[data-edit-ticket]").forEach((b) =>
    b.addEventListener("click", () => openTicketEdit(b.dataset.editTicket))
  );
  wrap.querySelectorAll("[data-delete-ticket]").forEach((b) =>
    b.addEventListener("click", () => deleteTicket(b.dataset.deleteTicket))
  );
  wrap.querySelectorAll("[data-fb-post]").forEach((b) =>
    b.addEventListener("click", () => facebookPost(b.dataset.fbPost))
  );
}

/* --------------------- Публикуване във Facebook --------------------- */

async function facebookPost(eventId) {
  try {
    const data = await api(`/api/admin/events/${eventId}/facebook-post`);

    // Ако страницата е свързана през Graph API — публикуваме директно.
    if (data.auto) {
      const btn = document.querySelector(`[data-fb-post="${eventId}"]`);
      if (btn) {
        btn.disabled = true;
        btn.textContent = "Публикувам…";
      }
      try {
        const r = await api(`/api/admin/events/${eventId}/facebook-publish`, {
          method: "POST",
        });
        if (r.ok) {
          alert("✓ Събитието е публикувано на страницата във Facebook.");
          if (btn) {
            btn.textContent = "Публикувано ✓";
            btn.disabled = true;
          }
          return;
        }
        alert("Facebook върна грешка:\n\n" + r.error);
      } catch (err) {
        alert(err.message);
      }
      if (btn) {
        btn.disabled = false;
        btn.textContent = "Публикувай във Facebook";
      }
      return;
    }

    // Иначе — ръчен режим с готов текст.
    el("fbText").value = data.text;
    el("fbPageLink").href = data.page;
    el("fbShareLink").href = data.share_url;
    el("fbStatus").hidden = true;
    el("fbModal").hidden = false;
    document.body.style.overflow = "hidden";

    try {
      await navigator.clipboard.writeText(data.text);
      showFbStatus("✓ Текстът е копиран в клипборда.", "ok");
    } catch {
      showFbStatus("Копирай текста ръчно с бутона по-долу.", "warn");
    }
  } catch (err) {
    alert(err.message);
  }
}

function showFbStatus(msg, kind) {
  const s = el("fbStatus");
  s.textContent = msg;
  s.className = "fb-status " + (kind === "ok" ? "is-ok" : "is-warn");
  s.hidden = false;
}

function closeFbModal() {
  el("fbModal").hidden = true;
  document.body.style.overflow = "";
}

function initFbModal() {
  el("fbModal").addEventListener("click", (e) => {
    if (e.target.closest("[data-fb-close]")) closeFbModal();
  });

  el("fbCopyBtn").addEventListener("click", async () => {
    const text = el("fbText").value;
    try {
      await navigator.clipboard.writeText(text);
      showFbStatus("✓ Копирано. Постави го във Facebook.", "ok");
    } catch {
      el("fbText").select();
      showFbStatus("Натисни Ctrl+C, за да копираш.", "warn");
    }
  });

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !el("fbModal").hidden) closeFbModal();
  });
}

async function approveTicket(id) {
  const ticket = state.tickets.find((t) => t.id === id);
  if (!confirm(`Да одобря ли „${ticket ? ticket.title : id}“ и да го публикувам?`)) return;
  try {
    await api(`/api/admin/tickets/${id}/approve`, { method: "POST", body: "{}" });
    await Promise.all([loadTickets(), loadEvents()]);
  } catch (err) {
    alert(err.message);
  }
}

async function rejectTicket(id) {
  const note = prompt("Причина за отказа (по избор):");
  if (note === null) return;
  try {
    await api(`/api/admin/tickets/${id}/reject`, {
      method: "POST",
      body: JSON.stringify({ note: note.trim() || null }),
    });
    await loadTickets();
  } catch (err) {
    alert(err.message);
  }
}

async function deleteTicket(id) {
  if (!confirm("Да изтрия ли заявката?")) return;
  try {
    await api(`/api/admin/tickets/${id}`, { method: "DELETE" });
    await loadTickets();
  } catch (err) {
    alert(err.message);
  }
}

function openTicketEdit(id) {
  const t = state.tickets.find((x) => x.id === id);
  if (!t) return;
  state.editingTicketId = id;
  state.editingId = null;
  el("formAlert").hidden = true;
  el("modalTitle").textContent = "Редакция на заявка";

  el("fTitle").value = t.title ?? "";
  el("fDescription").value = t.description ?? "";
  el("fCategory").value = t.category ?? "Друго";
  el("fPrice").value = t.price ?? "";
  el("fStart").value = toLocalInput(t.start);
  el("fEnd").value = t.end ? toLocalInput(t.end) : "";
  el("fVenue").value = t.venue ?? "";
  el("fAddress").value = t.address ?? "";
  el("fOrganizer").value = t.organizer ?? "";
  el("fSourceUrl").value = t.source_url ?? "";
  el("fTags").value = (t.tags ?? []).join(", ");

  el("saveEventBtn").textContent = "Запази и одобри";
  el("eventModal").hidden = false;
  document.body.style.overflow = "hidden";
  el("fTitle").focus();
}

/* ------------------------------ Рендер ------------------------------ */

function renderStats() {
  const now = new Date();
  const upcoming = state.events.filter((e) => new Date(e.end || e.start) >= now);
  const admins = state.users.filter((u) => u.is_admin);

  el("adminStats").innerHTML = `
    <div class="admin-stat"><span class="v">${state.events.length}</span><span class="l">общо събития</span></div>
    <div class="admin-stat"><span class="v">${upcoming.length}</span><span class="l">предстоящи</span></div>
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
    body.innerHTML = '<tr><td colspan="5" class="admin-empty">Няма събития.</td></tr>';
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
  state.editingTicketId = null;
  el("formAlert").hidden = true;
  el("modalTitle").textContent = id ? "Редакция на събитие" : "Ново събитие";
  el("saveEventBtn").textContent = "Запази";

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
  state.editingTicketId = null;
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
    if (state.editingTicketId) {
      // Редакция на заявка → запазваме и веднага одобряваме.
      await api(`/api/admin/tickets/${state.editingTicketId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      await api(`/api/admin/tickets/${state.editingTicketId}/approve`, {
        method: "POST",
        body: "{}",
      });
      closeEventModal();
      await Promise.all([loadTickets(), loadEvents()]);
    } else if (state.editingId) {
      await api(`/api/admin/events/${state.editingId}`, {
        method: "PUT",
        body: JSON.stringify(payload),
      });
      closeEventModal();
      await loadEvents();
    } else {
      await api("/api/admin/events", {
        method: "POST",
        body: JSON.stringify(payload),
      });
      closeEventModal();
      await loadEvents();
    }
  } catch (err) {
    alertBox.textContent = err.message;
    alertBox.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "Запази";
  }
}

/* ------------------------------ Импорт от Facebook ------------------------------ */

const CONF_LABEL = {
  "висока": "high",
  "средна (без час)": "mid",
  "ниска": "low",
  "няма": "low",
};

function renderParsed(parsed) {
  state.parsed = parsed;
  el("importResult").hidden = false;

  // сигурност
  const conf = el("importConfidence");
  const entries = Object.entries(parsed.confidence || {});
  conf.innerHTML = entries.length
    ? entries
        .map(
          ([key, value]) =>
            `<span class="conf-chip ${CONF_LABEL[value] || "low"}">${escapeHtml(key)}: ${escapeHtml(value)}</span>`
        )
        .join("")
    : "";

  // предупреждения
  const warn = el("importWarnings");
  if (parsed.warnings && parsed.warnings.length) {
    warn.innerHTML = `<ul>${parsed.warnings.map((w) => `<li>${escapeHtml(w)}</li>`).join("")}</ul>`;
    warn.hidden = false;
  } else {
    warn.hidden = true;
  }

  // преглед
  const rows = [
    ["Заглавие", parsed.title],
    ["Категория", parsed.category],
    ["Начало", parsed.start ? fmtDateTime(parsed.start) : ""],
    ["Край", parsed.end ? fmtDateTime(parsed.end) : ""],
    ["Място", parsed.venue],
    ["Адрес", parsed.address],
    ["Цена", parsed.price],
    ["Организатор", parsed.organizer],
    ["Линк", parsed.source_url],
    ["Тагове", (parsed.tags || []).map((t) => "#" + t).join(" ")],
  ];

  el("importPreview").innerHTML = rows
    .map(
      ([k, v]) => `
      <div class="preview-row">
        <span class="k">${escapeHtml(k)}</span>
        <span class="v ${v ? "" : "empty"}">${v ? escapeHtml(v) : "не е разпознато"}</span>
      </div>`
    )
    .join("");
}

async function parsePost() {
  const text = el("importText").value.trim();
  if (!text) {
    alert("Постави текст на публикация първи.");
    return;
  }
  const btn = el("parseBtn");
  btn.disabled = true;
  btn.textContent = "Разпознава…";

  try {
    // Ако има разделител на собствен ред → пакетен режим.
    const isBatch = /^\s*---\s*$/m.test(text);

    if (isBatch) {
      const result = await api("/api/admin/parse-batch", {
        method: "POST",
        body: JSON.stringify({ text, separator: "---" }),
      });
      renderBatch(result);
    } else {
      const parsed = await api("/api/admin/parse-post", {
        method: "POST",
        body: JSON.stringify({ text }),
      });
      el("batchResult").hidden = true;
      renderParsed(parsed);
    }
  } catch (err) {
    alert(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Разпознай";
  }
}

/* --------------------------- Пакетен импорт --------------------------- */

function renderBatch(result) {
  state.batch = result.items.map((item) => ({ ...item, selected: true }));

  el("importResult").hidden = true;
  el("batchResult").hidden = false;
  el("batchCount").textContent = String(result.total);

  el("batchList").innerHTML = state.batch
    .map((item, i) => {
      const p = item.parsed;
      const when = p.start ? fmtDateTime(p.start) : "без дата";
      const warn =
        p.warnings && p.warnings.length
          ? `<span class="warn">⚠ ${p.warnings.length}</span>`
          : "";
      return `
        <label class="batch-item ${item.selected ? "" : "is-off"}" data-batch="${i}">
          <input type="checkbox" ${item.selected ? "checked" : ""} data-batch-toggle="${i}" />
          <div class="batch-item-body">
            <p class="batch-item-title">${escapeHtml(p.title || "Без заглавие")}</p>
            <div class="batch-item-meta">
              <span>${escapeHtml(when)}</span>
              <span>${escapeHtml(p.category || "Друго")}</span>
              ${p.venue ? `<span>${escapeHtml(p.venue)}</span>` : ""}
              ${p.price ? `<span>${escapeHtml(p.price)}</span>` : ""}
              ${warn}
            </div>
          </div>
        </label>`;
    })
    .join("");

  el("batchList").querySelectorAll("[data-batch-toggle]").forEach((box) => {
    box.addEventListener("change", (e) => {
      const i = Number(e.target.dataset.batchToggle);
      state.batch[i].selected = e.target.checked;
      e.target.closest(".batch-item").classList.toggle("is-off", !e.target.checked);
    });
  });
}

function batchToPayload(item) {
  const p = item.parsed;
  return {
    title: p.title || "Без заглавие",
    description: p.description || "",
    category: p.category || "Друго",
    start: p.start || new Date().toISOString(),
    end: p.end || null,
    venue: p.venue || "",
    address: p.address || "",
    price: p.price || null,
    organizer: p.organizer || "",
    source_url: p.source_url || "",
    image_url: null,
    tags: p.tags || [],
  };
}

async function publishBatch() {
  const chosen = (state.batch || []).filter((i) => i.selected);
  if (!chosen.length) {
    alert("Избери поне един пост.");
    return;
  }
  if (!confirm(`Да публикувам ли ${chosen.length} събития?`)) return;

  const btn = el("batchPublishBtn");
  btn.disabled = true;
  btn.textContent = "Публикува…";

  try {
    const result = await api("/api/admin/publish-batch", {
      method: "POST",
      body: JSON.stringify({ events: chosen.map(batchToPayload) }),
    });

    const parts = [`Публикувани: ${result.created}`];
    if (result.skipped) parts.push(`пропуснати дубликати: ${result.skipped}`);
    parts.push(`общо в сайта: ${result.total_events}`);
    alert(parts.join(" · "));

    el("importText").value = "";
    el("batchResult").hidden = true;
    state.batch = null;
    await loadEvents();
    renderStats();
  } catch (err) {
    alert(err.message);
  } finally {
    btn.disabled = false;
    btn.textContent = "Публикувай избраните";
  }
}

/* ---------------------------- Bookmarklet ---------------------------- */

function buildBookmarklet() {
  // Изпълнява се в страницата на Facebook: взима най-дългия текст от
  // публикациите и го копира в клипборда, готов за поставяне в /admin.
  const code = `(function(){
  var arts=document.querySelectorAll('[role="article"]');
  var best="",bestLen=0;
  for(var i=0;i<arts.length;i++){
    var t=(arts[i].innerText||"").trim();
    if(t.length>bestLen){bestLen=t.length;best=t;}
  }
  if(!best){best=(document.body.innerText||"").trim();}
  if(!best){alert("Не намерих текст на публикация.");return;}
  var done=function(){alert("Копирано ("+best.length+" знака).\\nПостави го в /admin → Импорт.");};
  if(navigator.clipboard&&navigator.clipboard.writeText){
    navigator.clipboard.writeText(best).then(done).catch(function(){
      window.prompt("Копирай текста (Ctrl+C):",best);
    });
  }else{
    window.prompt("Копирай текста (Ctrl+C):",best);
  }
})();`;

  const href = "javascript:" + encodeURIComponent(code);
  const link = el("bookmarkletLink");
  if (link) link.setAttribute("href", href);
  return href;
}

function initBookmarklet() {
  const href = buildBookmarklet();

  el("copyBookmarkletBtn").addEventListener("click", async () => {
    try {
      await navigator.clipboard.writeText(href);
      el("bookmarkletHint").textContent =
        "Кодът е копиран. Създай отметка в браузъра и постави кода като адрес.";
    } catch {
      el("bookmarkletHint").textContent =
        "Неуспешно копиране — плъзни бутона „Вземи поста“ в лентата с отметки.";
    }
  });
}

function parsedToPayload(parsed) {
  return {
    title: parsed.title || "Без заглавие",
    description: parsed.description || "",
    category: parsed.category || "Друго",
    start: parsed.start || new Date().toISOString(),
    end: parsed.end || null,
    venue: parsed.venue || "",
    address: parsed.address || "",
    price: parsed.price || null,
    organizer: parsed.organizer || "",
    source_url: parsed.source_url || "",
    image_url: null,
    tags: parsed.tags || [],
  };
}

async function importPublish() {
  if (!state.parsed) return;
  if (!confirm("Да публикувам ли събитието директно?")) return;

  try {
    await api("/api/admin/events", {
      method: "POST",
      body: JSON.stringify(parsedToPayload(state.parsed)),
    });
    el("importText").value = "";
    el("importResult").hidden = true;
    state.parsed = null;
    await loadEvents();
    alert("Събитието е публикувано.");
  } catch (err) {
    alert(err.message);
  }
}

function importEdit() {
  if (!state.parsed) return;
  const p = state.parsed;

  state.editingId = null;
  state.editingTicketId = null;
  el("formAlert").hidden = true;
  el("modalTitle").textContent = "Преглед на импортирано събитие";
  el("saveEventBtn").textContent = "Публикувай";

  el("fTitle").value = p.title || "";
  el("fDescription").value = p.description || "";
  el("fCategory").value = p.category || "Друго";
  el("fPrice").value = p.price || "";
  el("fStart").value = p.start ? toLocalInput(p.start) : "";
  el("fEnd").value = p.end ? toLocalInput(p.end) : "";
  el("fVenue").value = p.venue || "";
  el("fAddress").value = p.address || "";
  el("fOrganizer").value = p.organizer || "";
  el("fSourceUrl").value = p.source_url || "";
  el("fTags").value = (p.tags || []).join(", ");

  el("eventModal").hidden = false;
  document.body.style.overflow = "hidden";
  el("fTitle").focus();
}

/* --------------------- Скрейп от visit.dobrich.bg --------------------- */

async function scrapeEvents() {
  const btn = el("scrapeBtn");
  const status = el("scrapeStatus");

  btn.disabled = true;
  btn.textContent = "Изтегля…";
  status.hidden = true;
  status.classList.remove("is-error");

  try {
    const result = await api("/api/admin/scrape", {
      method: "POST",
      body: JSON.stringify({ limit: 100 }),
    });

    const parts = [
      `Изтеглени: ${result.fetched}`,
      `нови: ${result.created}`,
      `обновени: ${result.updated}`,
    ];
    parts.push(`общо в сайта: ${result.total_events}`);

    status.textContent = parts.join(" · ");
    status.hidden = false;

    await loadEvents();
    renderStats();
  } catch (err) {
    status.textContent = err.message;
    status.classList.add("is-error");
    status.hidden = false;
  } finally {
    btn.disabled = false;
    btn.textContent = "Изтегли събития";
  }
}

/* ------------------------------ Init ------------------------------ */

function initTabs() {
  document.querySelectorAll(".admin-tab").forEach((tab) => {
    tab.addEventListener("click", () => {
      document.querySelectorAll(".admin-tab").forEach((t) =>
        t.classList.toggle("active", t === tab)
      );
      const name = tab.dataset.tab;
      el("panelEvents").hidden = name !== "events";
      el("panelImport").hidden = name !== "import";
      el("panelTickets").hidden = name !== "tickets";
      el("panelUsers").hidden = name !== "users";
      el("panelSettings").hidden = name !== "settings";
      el("newEventBtn").hidden = name !== "events";
      if (name === "tickets") loadTickets();
      if (name === "settings") {
        loadFbSettings();
        loadLlmSettings();
      }
    });
  });

  document.querySelectorAll("#ticketFilter .filter-chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      document.querySelectorAll("#ticketFilter .filter-chip").forEach((c) =>
        c.classList.toggle("active", c === chip)
      );
      state.ticketStatus = chip.dataset.status;
      loadTickets();
    });
  });
}

async function init() {
  initTabs();

  el("newEventBtn").addEventListener("click", () => openEventModal(null));
  el("eventForm").addEventListener("submit", saveEvent);

  el("parseBtn").addEventListener("click", parsePost);
  el("scrapeBtn").addEventListener("click", scrapeEvents);
  el("batchPublishBtn").addEventListener("click", publishBatch);
  el("batchClearBtn").addEventListener("click", () => {
    el("importText").value = "";
    el("batchResult").hidden = true;
    state.batch = null;
  });
  initBookmarklet();
  el("clearImportBtn").addEventListener("click", () => {
    el("importText").value = "";
    el("importResult").hidden = true;
    state.parsed = null;
  });
  el("importPublishBtn").addEventListener("click", importPublish);
  el("importEditBtn").addEventListener("click", importEdit);

  el("eventModal").addEventListener("click", (e) => {
    if (e.target.hasAttribute("data-close")) closeEventModal();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !el("eventModal").hidden) closeEventModal();
  });
  initFbModal();

  el("fbForm").addEventListener("submit", saveFbSettings);
  el("fbTestBtn").addEventListener("click", testFbConnection);
  el("fbClearBtn").addEventListener("click", clearFbSettings);

  el("llmForm").addEventListener("submit", saveLlmSettings);
  el("llmTestBtn").addEventListener("click", testLlmConnection);
  el("llmClearBtn").addEventListener("click", clearLlmSettings);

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
    await Promise.all([loadEvents(), loadUsers(), loadTickets()]);
    renderStats();
  } catch (err) {
    console.error(err);
  }
}

document.addEventListener("DOMContentLoaded", init);
