/* Страница за едно събитие — ползва се при споделяне във Facebook. */

const el = (id) => document.getElementById(id);

const MONTHS = ["яну", "фев", "мар", "апр", "май", "юни", "юли", "авг", "сеп", "окт", "ное", "дек"];
const WEEKDAYS = ["нд", "пн", "вт", "ср", "чт", "пт", "сб"];

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function fmtRange(startIso, endIso) {
  const s = new Date(startIso);
  const hh = String(s.getHours()).padStart(2, "0");
  const mm = String(s.getMinutes()).padStart(2, "0");
  let out = `${s.getDate()} ${MONTHS[s.getMonth()]} ${s.getFullYear()} (${WEEKDAYS[s.getDay()]}) · ${hh}:${mm}`;
  if (endIso) {
    const e = new Date(endIso);
    const sameDay = s.toDateString() === e.toDateString();
    const ehh = String(e.getHours()).padStart(2, "0");
    const emm = String(e.getMinutes()).padStart(2, "0");
    out += sameDay
      ? ` – ${ehh}:${emm}`
      : ` – ${e.getDate()} ${MONTHS[e.getMonth()]} ${ehh}:${emm}`;
  }
  return out;
}

function mapQuery(ev) {
  const parts = [ev.venue, ev.address].filter(Boolean);
  if (!parts.length) return "Добрич, България";
  const q = parts.join(", ");
  return /добрич/i.test(q) ? q : `${q}, Добрич`;
}

/** Идва ли събитието от eventim.bg? */
function isEventim(ev) {
  return /eventim\.bg/i.test(ev.source_url || "");
}

/** Цена за показване. Eventim събитията винаги са с билети. */
function priceLabel(ev) {
  if (ev.price) return ev.price;
  if (isEventim(ev)) return "Виж цената";
  return "Безплатно";
}

/** Текст на бутона към оригиналната публикация. */
function sourceLabel(ev) {
  const url = ev.source_url || "";
  if (isEventim(ev)) return "Купи билети";
  if (/visit\.dobrich\.bg/i.test(url)) return "Оригинална публикация";
  if (/ycd\.bg/i.test(url)) return "Оригинална публикация";
  if (/dramadobrich\.com/i.test(url)) return "Програма на театъра";
  if (/kinoarena\.com/i.test(url)) return "Купи билет";
  return "Отвори в Facebook";
}

function setMeta(ev) {
  const title = `${ev.title} · Dobrich Pulse`;
  document.title = title;
  el("ogTitle").setAttribute("content", title);

  const desc = (ev.description || "").replace(/\s+/g, " ").slice(0, 200);
  el("ogDesc").setAttribute("content", desc || "Събитие в Добрич.");
  document.querySelector('meta[name="description"]').setAttribute("content", desc);

  if (ev.image_url) {
    const abs = ev.image_url.startsWith("http")
      ? ev.image_url
      : location.origin + ev.image_url;
    el("ogImage").setAttribute("content", abs);
  }
  el("ogUrl").setAttribute("content", location.href);
}

function render(ev) {
  const q = mapQuery(ev);
  const mapsLink = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(q)}`;
  const embed = `https://maps.google.com/maps?q=${encodeURIComponent(q)}&z=16&output=embed`;

  el("eventWrap").innerHTML = `
    <article class="event-page">
      ${
        ev.image_url
          ? `<div class="event-page-img"><img src="${escapeHtml(ev.image_url)}" alt="" /></div>`
          : ""
      }

      <span class="modal-cat">${escapeHtml(ev.category)}</span>
      <h1 class="event-page-title">${escapeHtml(ev.title)}</h1>

      <div class="modal-facts">
        <div class="fact">
          <div class="fact-label">Кога</div>
          <div class="fact-value">${fmtRange(ev.start, ev.end)}</div>
        </div>
        <div class="fact">
          <div class="fact-label">Цена</div>
          <div class="fact-value">${escapeHtml(priceLabel(ev))}</div>
        </div>
        <div class="fact">
          <div class="fact-label">Място</div>
          <div class="fact-value">${escapeHtml(ev.venue || "—")}</div>
        </div>
        <div class="fact">
          <div class="fact-label">Адрес</div>
          <div class="fact-value">${escapeHtml(ev.address || "—")}</div>
        </div>
        <div class="fact">
          <div class="fact-label">Организатор</div>
          <div class="fact-value">${escapeHtml(ev.organizer || "—")}</div>
        </div>
        <div class="fact">
          <div class="fact-label">Тагове</div>
          <div class="fact-value">${(ev.tags || []).map((t) => "#" + escapeHtml(t)).join(" ") || "—"}</div>
        </div>
      </div>

      ${ev.description ? `<p class="event-page-desc">${escapeHtml(ev.description)}</p>` : ""}

      <div class="modal-map">
        <div class="modal-map-head">
          <span class="modal-map-title">📍 Как да стигна</span>
          <a class="modal-map-link" href="${mapsLink}" target="_blank" rel="noopener">
            Отвори в Google Maps ↗
          </a>
        </div>
        <div class="modal-map-frame">
          <iframe src="${embed}" title="Карта" loading="lazy"
                  referrerpolicy="no-referrer-when-downgrade" allowfullscreen></iframe>
        </div>
      </div>

      <div class="modal-actions">
        <a class="btn btn-primary" href="/">Виж всички събития</a>
        ${ev.source_url ? `<a class="btn btn-ghost" href="${escapeHtml(ev.source_url)}" target="_blank" rel="noopener">${escapeHtml(sourceLabel(ev))}</a>` : ""}
      </div>
    </article>
  `;

  initAttendance(ev.id);
}

/* ------------------------------ „Ще дойда“ ------------------------------ */

let currentUser = null;

async function loadUser() {
  try {
    const res = await fetch("/api/auth/me");
    if (res.ok) currentUser = (await res.json()).user;
  } catch {
    /* анонимен */
  }
}

function peopleText(data) {
  if (!data.count) return "";
  const names = (data.recent || []).slice(0, 3);
  const more = data.count - names.length;
  if (!names.length) {
    return data.count === 1 ? "1 човек ще дойде" : `${data.count} души ще дойдат`;
  }
  let text = names.join(", ");
  if (more > 0) text += ` и още ${more}`;
  text += data.count === 1 ? " ще дойде" : " ще дойдат";
  return text;
}

async function initAttendance(eventId) {
  const actions = document.querySelector(".event-page .modal-actions");
  if (!actions) return;

  const box = document.createElement("div");
  box.className = "attend-box";
  box.innerHTML = `
    <button class="attend-btn" data-attend-btn type="button" aria-pressed="false">
      <span class="attend-icon">🎟</span>
      <span class="attend-label">Ще дойда</span>
    </button>
    <p class="attend-people" data-attend-people hidden></p>
  `;
  actions.parentNode.insertBefore(box, actions);

  const btn = box.querySelector("[data-attend-btn]");
  const peopleEl = box.querySelector("[data-attend-people]");

  const paint = (data) => {
    btn.classList.toggle("is-going", data.going);
    btn.setAttribute("aria-pressed", String(data.going));
    btn.querySelector(".attend-icon").textContent = data.going ? "✓" : "🎟";

    let countEl = btn.querySelector(".attend-count");
    if (data.count > 0) {
      if (!countEl) {
        countEl = document.createElement("span");
        countEl.className = "attend-count";
        btn.appendChild(countEl);
      }
      countEl.textContent = data.count;
    } else if (countEl) {
      countEl.remove();
    }

    const text = peopleText(data);
    peopleEl.textContent = text;
    peopleEl.hidden = !text;
  };

  try {
    const res = await fetch(`/api/events/${encodeURIComponent(eventId)}/attendance`);
    if (res.ok) paint(await res.json());
  } catch {
    /* тихо */
  }

  btn.addEventListener("click", async () => {
    if (!currentUser) {
      openAuthPrompt(eventId);
      return;
    }

    btn.disabled = true;
    try {
      const res = await fetch(`/api/events/${encodeURIComponent(eventId)}/attendance`, {
        method: "POST",
        headers: { "Content-Type": "application/json" },
      });
      if (res.status === 401) {
        currentUser = null;
        openAuthPrompt(eventId);
        return;
      }
      if (!res.ok) throw new Error("Грешка при запис");
      paint(await res.json());
    } catch (err) {
      alert(err.message);
    } finally {
      btn.disabled = false;
    }
  });
}

function openAuthPrompt(eventId) {
  const next = encodeURIComponent(`/event/${eventId}`);
  el("authPrompt").hidden = false;
  document.body.style.overflow = "hidden";
  el("authPromptLogin").href = `/login?next=${next}`;
  el("authPromptRegister").href = `/login?mode=register&next=${next}`;
}

function closeAuthPrompt() {
  el("authPrompt").hidden = true;
  document.body.style.overflow = "";
}

async function init() {
  const id = location.pathname.split("/").filter(Boolean).pop();

  el("authPrompt").addEventListener("click", (e) => {
    if (e.target.hasAttribute("data-auth-close")) closeAuthPrompt();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !el("authPrompt").hidden) closeAuthPrompt();
  });

  await loadUser();

  try {
    const res = await fetch(`/api/events/${encodeURIComponent(id)}`);
    if (!res.ok) throw new Error("not found");
    const ev = await res.json();
    setMeta(ev);
    render(ev);
  } catch {
    el("eventWrap").innerHTML = `
      <div class="admin-empty">
        Събитието не е намерено. <a href="/">Виж всички събития</a>.
      </div>`;
  }
}

document.addEventListener("DOMContentLoaded", init);
