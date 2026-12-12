/* Dobrich Pulse — frontend логика */

const API = {
  events: "/api/events",
  categories: "/api/categories",
  stats: "/api/stats",
  me: "/api/auth/me",
  logout: "/api/auth/logout",
};

const PAGE_SIZE = 12;

const state = {
  query: "",
  category: null,
  quick: null,
  sort: "date",
  offset: 0,
  total: 0,
  items: [],
  categories: [],
};

const MONTHS = ["яну", "фев", "мар", "апр", "май", "юни", "юли", "авг", "сеп", "окт", "ное", "дек"];
const WEEKDAYS = ["нд", "пн", "вт", "ср", "чт", "пт", "сб"];

const el = (id) => document.getElementById(id);

/* ------------------------------ Helpers ------------------------------ */

function parseDate(value) {
  return value ? new Date(value) : null;
}

function fmtTime(date) {
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

function fmtDateLong(date) {
  return `${date.getDate()} ${MONTHS[date.getMonth()]} ${date.getFullYear()}, ${WEEKDAYS[date.getDay()]} · ${fmtTime(date)}`;
}

function fmtRange(start, end) {
  const s = fmtDateLong(start);
  if (!end) return s;
  const sameDay = start.toDateString() === end.toDateString();
  return sameDay ? `${s} – ${fmtTime(end)}` : `${s} – ${fmtDateLong(end)}`;
}

function relativeDay(date) {
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diff = Math.round((target - today) / 86400000);
  if (diff === 0) return "днес";
  if (diff === 1) return "утре";
  if (diff === 2) return "вдругиден";
  if (diff > 0 && diff < 7) return `след ${diff} дни`;
  return null;
}

function isFree(price) {
  if (!price) return true;
  const p = price.toLowerCase();
  return p.includes("безплат") || p === "free" || p === "0";
}

/** Безплатно ли е събитието (като отчита, че eventim винаги е с билети)? */
function isFreeEvent(ev) {
  if (isEventim(ev) && !ev.price) return false;
  return isFree(ev.price);
}

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function isoDate(d) {
  // Локално ISO без timezone, за да не измества сървъра датите.
  const pad = (n) => String(n).padStart(2, "0");
  return `${d.getFullYear()}-${pad(d.getMonth() + 1)}-${pad(d.getDate())}T${pad(d.getHours())}:${pad(d.getMinutes())}:${pad(d.getSeconds())}`;
}

/* ------------------------------ Quick filters ------------------------------ */

function quickRange(quick) {
  const now = new Date();
  const startOfDay = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const endOfDay = new Date(startOfDay.getTime() + 86400000 - 1);

  if (quick === "today") {
    return { date_from: isoDate(startOfDay), date_to: isoDate(endOfDay) };
  }
  if (quick === "week") {
    return { date_from: isoDate(now), date_to: isoDate(new Date(now.getTime() + 7 * 86400000)) };
  }
  if (quick === "weekend") {
    // текущият или следващият уикенд (събота–неделя)
    const day = now.getDay(); // 0 = нд, 6 = сб
    let sat;
    if (day === 6) sat = startOfDay;
    else if (day === 0) sat = new Date(startOfDay.getTime() - 86400000);
    else sat = new Date(startOfDay.getTime() + (6 - day) * 86400000);
    const sunEnd = new Date(sat.getTime() + 2 * 86400000 - 1);
    return { date_from: isoDate(sat), date_to: isoDate(sunEnd) };
  }
  return {};
}

/* ------------------------------ Data loading ------------------------------ */

async function loadStats() {
  try {
    const res = await fetch(API.stats);
    const data = await res.json();
    el("statUpcoming").textContent = data.upcoming;
    el("statWeek").textContent = data.this_week;
    el("statCategories").textContent = data.categories;

    if (data.next_event) {
      const d = parseDate(data.next_event.start);
      el("statNext").textContent = data.next_event.title;
      el("statNextWhen").textContent = `${relativeDay(d) ?? ""} · ${fmtDateLong(d)}`.replace(/^ · /, "");
    } else {
      el("statNext").textContent = "Няма предстоящи";
      el("statNextWhen").textContent = "";
    }

    if (data.last_indexed) {
      const d = parseDate(data.last_indexed);
      el("footerMeta").textContent = `Индексът е обновен: ${fmtDateLong(d)}`;
    }
  } catch (err) {
    console.error("stats", err);
  }
}

async function loadCategories() {
  try {
    const res = await fetch(API.categories);
    state.categories = await res.json();
    renderCategories();
  } catch (err) {
    console.error("categories", err);
  }
}

async function loadEvents({ append = false } = {}) {
  const params = new URLSearchParams();
  if (state.query) params.set("q", state.query);
  if (state.category) params.set("category", state.category);
  if (state.quick === "free") params.set("free_only", "true");
  else if (state.quick) {
    const range = quickRange(state.quick);
    if (range.date_from) params.set("date_from", range.date_from);
    if (range.date_to) params.set("date_to", range.date_to);
  }
  params.set("sort", state.sort);
  params.set("limit", PAGE_SIZE);
  params.set("offset", append ? state.offset : 0);

  try {
    const res = await fetch(`${API.events}?${params}`);
    const data = await res.json();

    state.total = data.total;
    if (append) {
      state.items = state.items.concat(data.items);
      state.offset += data.items.length;
    } else {
      state.items = data.items;
      state.offset = data.items.length;
    }

    renderEvents({ append, newItems: data.items });
    renderMeta();
  } catch (err) {
    console.error("events", err);
  }
}

/* ------------------------------ Rendering ------------------------------ */

function renderCategories() {
  const wrap = el("categoryChips");
  const all = document.createElement("button");
  all.className = "cat-chip" + (state.category === null ? " active" : "");
  all.type = "button";
  all.innerHTML = `Всички <span class="count">${state.categories.reduce((s, c) => s + c.count, 0)}</span>`;
  all.addEventListener("click", () => {
    state.category = null;
    renderCategories();
    loadEvents();
  });

  wrap.replaceChildren(all);

  for (const cat of state.categories) {
    const btn = document.createElement("button");
    btn.type = "button";
    btn.className = "cat-chip" + (state.category === cat.name ? " active" : "");
    btn.innerHTML = `${cat.icon} ${escapeHtml(cat.name)} <span class="count">${cat.count}</span>`;
    btn.addEventListener("click", () => {
      state.category = state.category === cat.name ? null : cat.name;
      renderCategories();
      loadEvents();
    });
    wrap.appendChild(btn);
  }
}

function iconSvg(name) {
  const icons = {
    pin: '<path d="M12 21s7-5.5 7-11a7 7 0 10-14 0c0 5.5 7 11 7 11z" fill="none" stroke="currentColor" stroke-width="1.8"/><circle cx="12" cy="10" r="2.5" fill="none" stroke="currentColor" stroke-width="1.8"/>',
    clock: '<circle cx="12" cy="12" r="9" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M12 7v5l3 2" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
    user: '<circle cx="12" cy="8" r="3.5" fill="none" stroke="currentColor" stroke-width="1.8"/><path d="M5 20c0-3.5 3-6 7-6s7 2.5 7 6" fill="none" stroke="currentColor" stroke-width="1.8" stroke-linecap="round"/>',
  };
  return `<svg viewBox="0 0 24 24" aria-hidden="true">${icons[name] ?? ""}</svg>`;
}

function eventCard(ev) {
  const start = parseDate(ev.start);
  const rel = relativeDay(start);
  const free = isFreeEvent(ev);

  const card = document.createElement("article");
  card.className = "card";
  card.tabIndex = 0;
  card.setAttribute("role", "button");
  card.setAttribute("aria-label", ev.title);

  card.innerHTML = `
    ${
      ev.image_url
        ? `<div class="card-img"><img src="${escapeHtml(ev.image_url)}" alt="" loading="lazy" /></div>`
        : ""
    }
    <div class="card-top">
      <div class="date-badge">
        <span class="d">${start.getDate()}</span>
        <span class="m">${MONTHS[start.getMonth()]}</span>
      </div>
      <span class="card-cat">${escapeHtml(ev.category)}</span>
    </div>
    <h3>${escapeHtml(ev.title)}</h3>
    <p class="card-desc">${escapeHtml(ev.description)}</p>
    <div class="card-meta">
      <div class="meta-row">${iconSvg("clock")}<span>${rel ? rel + " · " : ""}${fmtTime(start)}</span></div>
      <div class="meta-row">${iconSvg("pin")}<span>${escapeHtml(ev.venue || ev.address || "Добрич")}</span></div>
    </div>
    <div class="card-foot">
      <span class="price ${free ? "" : "paid"}">${escapeHtml(priceLabel(ev))}</span>
      <div class="tags">${(ev.tags || []).slice(0, 2).map((t) => `<span class="tag">#${escapeHtml(t)}</span>`).join("")}</div>
    </div>
    <div class="card-attend" data-card-attend="${escapeHtml(ev.id)}" hidden>
      <span class="card-attend-icon">🎟</span>
      <span class="card-attend-n" data-card-attend-n></span>
      <span class="card-attend-label">ще дойдат</span>
    </div>
  `;

  const open = () => openModal(ev);
  card.addEventListener("click", open);
  card.addEventListener("keydown", (e) => {
    if (e.key === "Enter" || e.key === " ") {
      e.preventDefault();
      open();
    }
  });

  return card;
}

function renderEvents({ append = false, newItems = [] } = {}) {
  const grid = el("eventGrid");
  if (!append) grid.replaceChildren();

  const frag = document.createDocumentFragment();
  for (const ev of newItems) {
    frag.appendChild(eventCard(ev));
  }
  grid.appendChild(frag);

  el("emptyState").hidden = state.items.length > 0;
  el("loadMoreBtn").hidden = state.items.length >= state.total;

  loadAttendanceCounts(newItems.map((e) => e.id));
}

/** Показва „N ще дойдат“ на картите (един бърз запрос за всички). */
async function loadAttendanceCounts(ids) {
  const wanted = (ids || []).filter(Boolean);
  if (!wanted.length) return;

  try {
    const res = await fetch(`/api/attendance/counts?ids=${encodeURIComponent(wanted.join(","))}`);
    if (!res.ok) return;
    const { counts } = await res.json();

    for (const [eventId, n] of Object.entries(counts || {})) {
      if (!n) continue;
      const box = document.querySelector(`[data-card-attend="${CSS.escape(eventId)}"]`);
      if (!box) continue;
      box.querySelector("[data-card-attend-n]").textContent = n;
      box.hidden = false;
    }
  } catch {
    /* тихо — броят не е критичен */
  }
}

function renderMeta() {
  const meta = el("resultsMeta");
  const title = el("resultsTitle");

  if (state.query) title.textContent = `Резултати за „${state.query}“`;
  else if (state.category) title.textContent = state.category;
  else if (state.quick === "free") title.textContent = "Безплатни събития";
  else if (state.quick === "today") title.textContent = "Събития днес";
  else if (state.quick === "weekend") title.textContent = "Този уикенд";
  else if (state.quick === "week") title.textContent = "Следващите 7 дни";
  else title.textContent = "Предстоящи събития";

  meta.textContent = state.total === 0
    ? "няма намерени"
    : `${state.items.length} от ${state.total} ${state.total === 1 ? "събитие" : "събития"}`;
}

/* ------------------------------ Modal ------------------------------ */

/** Адрес за търсене в Google Maps: място + адрес + град.
 *
 *  Ако събитието няма нито място, нито адрес, връщаме града — така всяко
 *  събитие има карта (поне центъра на Добрич), вместо празно място.
 */
function mapQuery(ev) {
  const parts = [ev.venue, ev.address].filter(Boolean);
  if (!parts.length) return "Добрич, България";
  const q = parts.join(", ");
  // Ако адресът вече съдържа града, не го дублираме.
  return /добрич/i.test(q) ? q : `${q}, Добрич`;
}

/** Има ли събитието конкретно място (а не само града)? */
function hasExactPlace(ev) {
  return Boolean((ev.venue || "").trim() || (ev.address || "").trim());
}

/** Цена за показване. Eventim събитията винаги са с билети. */
function priceLabel(ev) {
  if (ev.price) return ev.price;
  if (isEventim(ev)) return "Виж цената";
  return "Безплатно";
}

/** Идва ли събитието от eventim.bg? */
function isEventim(ev) {
  return /eventim\.bg/i.test(ev.source_url || "");
}

/** Ключ на източника: `visit`, `eventim`, `ycd`, `drama`, `kino` или `other`. */
function sourceKey(ev) {
  const url = ev.source_url || "";
  if (/eventim\.bg/i.test(url)) return "eventim";
  if (/visit\.dobrich\.bg/i.test(url)) return "visit";
  if (/ycd\.bg/i.test(url)) return "ycd";
  if (/dramadobrich\.com/i.test(url)) return "drama";
  if (/kinoarena\.com/i.test(url)) return "kino";
  return "other";
}

/** Текст на бутона към оригиналната публикация. */
function sourceLabel(ev) {
  const key = sourceKey(ev);
  if (key === "eventim") return "Купи билети";
  if (key === "visit") return "Оригинална публикация";
  if (key === "ycd") return "Оригинална публикация";
  if (key === "drama") return "Програма на театъра";
  if (key === "kino") return "Купи билет";
  return "Отвори в Facebook";
}

/** Линк към Google Maps (търсене по име на място). */
function mapLink(ev) {
  const q = mapQuery(ev);
  return q ? `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(q)}` : "";
}

/** Embed URL за карта без API ключ. */
function mapEmbed(ev) {
  const q = mapQuery(ev);
  return q ? `https://maps.google.com/maps?q=${encodeURIComponent(q)}&z=16&output=embed` : "";
}

function openModal(ev) {
  const start = parseDate(ev.start);
  const end = parseDate(ev.end);
  const free = isFreeEvent(ev);
  const embed = mapEmbed(ev);
  const link = mapLink(ev);

  el("modalBody").innerHTML = `
    ${
      ev.image_url
        ? `<div class="modal-img"><img src="${escapeHtml(ev.image_url)}" alt="" /></div>`
        : ""
    }
    <div class="modal-hero">
      <div class="date-badge">
        <span class="d">${start.getDate()}</span>
        <span class="m">${MONTHS[start.getMonth()]}</span>
      </div>
      <div>
        <span class="modal-cat">${escapeHtml(ev.category)}</span>
        <h2 id="modalTitle">${escapeHtml(ev.title)}</h2>
      </div>
    </div>

    <p class="modal-desc">${escapeHtml(ev.description)}</p>

    <div class="modal-facts">
      <div class="fact">
        <div class="fact-label">Кога</div>
        <div class="fact-value">${fmtRange(start, end)}</div>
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

    ${
      embed
        ? `<div class="modal-map">
             <div class="modal-map-head">
               <span class="modal-map-title">📍 Как да стигна</span>
               <a class="modal-map-link" href="${escapeHtml(link)}" target="_blank" rel="noopener">
                 Отвори в Google Maps ↗
               </a>
             </div>
             ${
               hasExactPlace(ev)
                 ? ""
                 : `<p class="modal-map-note">
                      За това събитие няма посочен точен адрес — картата показва центъра на Добрич.
                    </p>`
             }
             <div class="modal-map-frame">
               <iframe
                 src="${escapeHtml(embed)}"
                 title="Карта: ${escapeHtml(ev.venue || ev.address || "Добрич")}"
                 loading="lazy"
                 referrerpolicy="no-referrer-when-downgrade"
                 allowfullscreen></iframe>
             </div>
           </div>`
        : ""
    }

    <div class="modal-actions">
      ${ev.source_url ? `<a class="btn btn-primary" href="${escapeHtml(ev.source_url)}" target="_blank" rel="noopener">${escapeHtml(sourceLabel(ev))}</a>` : ""}
      ${link ? `<a class="btn btn-ghost" href="${escapeHtml(link)}" target="_blank" rel="noopener">Маршрут</a>` : ""}
      <button class="btn btn-ghost" data-close type="button">Затвори</button>
    </div>
  `;

  el("eventModal").hidden = false;
  document.body.style.overflow = "hidden";
  el("modalBody").querySelectorAll("[data-close]").forEach((b) =>
    b.addEventListener("click", closeModal)
  );

  // „Ще дойда“ — зареждаме състоянието и закачаме бутона.
  initAttendance(ev.id);
}

/* ------------------------------ „Ще дойда“ ------------------------------ */

/** Рендира бутона „Ще дойда“ с броя и имената на потвърдилите. */
function attendanceHtml(data) {
  const n = data.count;
  const going = data.going;

  let people = "";
  if (n > 0) {
    const names = (data.recent || []).slice(0, 3);
    const more = n - names.length;
    if (names.length) {
      people = names.join(", ");
      if (more > 0) people += ` и още ${more}`;
      people += n === 1 ? " ще дойде" : " ще дойдат";
    } else {
      people = n === 1 ? "1 човек ще дойде" : `${n} души ще дойдат`;
    }
  }

  return `
    <div class="attend-box" data-attend-box>
      <button class="attend-btn ${going ? "is-going" : ""}" data-attend-btn type="button"
              aria-pressed="${going}">
        <span class="attend-icon">${going ? "✓" : "🎟"}</span>
        <span class="attend-label">${going ? "Ще дойда" : "Ще дойда"}</span>
        ${n > 0 ? `<span class="attend-count">${n}</span>` : ""}
      </button>
      <p class="attend-people" data-attend-people ${people ? "" : "hidden"}>${escapeHtml(people)}</p>
    </div>
  `;
}

/** Вмъква бутона в модала и закача събитията. */
async function initAttendance(eventId) {
  const actions = el("modalBody").querySelector(".modal-actions");
  if (!actions) return;

  // Поставяме блока преди действията.
  const holder = document.createElement("div");
  holder.innerHTML = attendanceHtml({ count: 0, going: false, recent: [] });
  const box = holder.firstElementChild;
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

    const names = (data.recent || []).slice(0, 3);
    const more = data.count - names.length;
    let text = "";
    if (data.count > 0) {
      if (names.length) {
        text = names.join(", ");
        if (more > 0) text += ` и още ${more}`;
        text += data.count === 1 ? " ще дойде" : " ще дойдат";
      } else {
        text = data.count === 1 ? "1 човек ще дойде" : `${data.count} души ще дойдат`;
      }
    }
    peopleEl.textContent = text;
    peopleEl.hidden = !text;
  };

  // Първоначално зареждане (публично — работи и без вход).
  try {
    const res = await fetch(`/api/events/${encodeURIComponent(eventId)}/attendance`);
    if (res.ok) paint(await res.json());
  } catch {
    /* тихо — бутонът пак работи */
  }

  btn.addEventListener("click", async () => {
    // Без вход → показваме прозореца за регистрация/вход.
    if (!state.me) {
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
        state.me = null;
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

/** Прозорец „Влез, за да потвърдиш“ — с бутони за вход и регистрация. */
function openAuthPrompt(eventId) {
  const next = encodeURIComponent(`/?attend=${eventId}`);
  el("authPrompt").hidden = false;
  document.body.style.overflow = "hidden";

  el("authPromptLogin").href = `/login?next=${next}`;
  el("authPromptRegister").href = `/login?mode=register&next=${next}`;
}

function closeAuthPrompt() {
  el("authPrompt").hidden = true;
  document.body.style.overflow = el("eventModal").hidden ? "" : "hidden";
}

function closeModal() {
  el("eventModal").hidden = true;
  document.body.style.overflow = "";
}

/* ------------------------------ Events wiring ------------------------------ */

function resetFilters() {
  state.query = "";
  state.category = null;
  state.quick = null;
  state.sort = "date";
  el("searchInput").value = "";
  el("sortSelect").value = "date";
  document.querySelectorAll("#quickFilters .chip").forEach((c) => c.classList.remove("active"));
  renderCategories();
  loadEvents();
}

function init() {
  el("searchForm").addEventListener("submit", (e) => {
    e.preventDefault();
    state.query = el("searchInput").value.trim();
    loadEvents();
  });

  let debounce;
  el("searchInput").addEventListener("input", (e) => {
    clearTimeout(debounce);
    debounce = setTimeout(() => {
      state.query = e.target.value.trim();
      loadEvents();
    }, 320);
  });

  el("sortSelect").addEventListener("change", (e) => {
    state.sort = e.target.value;
    loadEvents();
  });

  document.querySelectorAll("#quickFilters .chip").forEach((chip) => {
    chip.addEventListener("click", () => {
      const quick = chip.dataset.quick;
      state.quick = state.quick === quick ? null : quick;
      document.querySelectorAll("#quickFilters .chip").forEach((c) =>
        c.classList.toggle("active", c === chip && state.quick !== null)
      );
      loadEvents();
    });
  });

  el("loadMoreBtn").addEventListener("click", () => loadEvents({ append: true }));
  el("resetBtn").addEventListener("click", resetFilters);

  el("eventModal").addEventListener("click", (e) => {
    if (e.target.hasAttribute("data-close")) closeModal();
  });
  el("authPrompt").addEventListener("click", (e) => {
    if (e.target.hasAttribute("data-auth-close")) closeAuthPrompt();
  });
  document.addEventListener("keydown", (e) => {
    if (e.key !== "Escape") return;
    if (!el("authPrompt").hidden) closeAuthPrompt();
    else if (!el("eventModal").hidden) closeModal();
  });

  initAuth();
  initSourceMenu();

  loadStats();
  loadCategories();
  loadEvents();
}

/* --------------------------- Source menu --------------------------- */

/** Брои събитията по източник и ги показва в падащото меню. */
function updateSourceCounts(items) {
  const counts = { visit: 0, eventim: 0, ycd: 0, drama: 0, kino: 0, other: 0 };
  for (const ev of items) counts[sourceKey(ev)] += 1;

  for (const node of document.querySelectorAll("[data-source-count]")) {
    const key = node.dataset.sourceCount;
    node.textContent = counts[key] ?? 0;
  }

  const total = items.length;
  const foot = el("sourceFoot");
  if (foot) {
    foot.textContent = total === 1 ? "Общо 1 събитие" : `Общо ${total} събития`;
  }
}

/** Зарежда всички събития (без филтри), за да преброи източниците. */
async function loadSourceCounts() {
  try {
    const res = await fetch(`${API.events}?limit=200&sort=date`);
    if (!res.ok) return;
    const data = await res.json();
    updateSourceCounts(data.items || []);
  } catch {
    /* офлайн — оставяме тиретата */
  }
}

/** Кликаем бадж „3 източника“ → падащо меню с източниците и броя. */
function initSourceMenu() {
  const badge = el("sourceBadge");
  const dropdown = el("sourceDropdown");
  if (!badge || !dropdown) return;

  badge.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = dropdown.hidden;
    dropdown.hidden = !open;
    badge.setAttribute("aria-expanded", String(open));
  });

  document.addEventListener("click", () => {
    dropdown.hidden = true;
    badge.setAttribute("aria-expanded", "false");
  });

  dropdown.addEventListener("click", (e) => e.stopPropagation());

  document.addEventListener("keydown", (e) => {
    if (e.key === "Escape" && !dropdown.hidden) {
      dropdown.hidden = true;
      badge.setAttribute("aria-expanded", "false");
    }
  });

  loadSourceCounts();
}

/* ------------------------------ Auth ------------------------------ */

async function initAuth() {
  const loginLink = el("loginLink");
  const userMenu = el("userMenu");
  const adminLink = el("adminLink");
  const chip = el("userChip");
  const dropdown = el("userDropdown");

  let me = null;
  try {
    const res = await fetch(API.me);
    if (res.ok) me = (await res.json()).user;
  } catch {
    /* офлайн */
  }

  // Пазим текущия потребител — ползва се от „Ще дойда“.
  state.me = me;

  if (!me) {
    loginLink.hidden = false;
    userMenu.hidden = true;
    adminLink.hidden = true;
    el("submitLink").hidden = true;
    return;
  }

  loginLink.hidden = true;
  userMenu.hidden = false;
  el("submitLink").hidden = false;
  el("userEmail").textContent = me.email;
  el("userAvatar").textContent = me.email.charAt(0);
  adminLink.hidden = !me.is_admin;
  el("dropdownAdmin").hidden = !me.is_admin;

  chip.addEventListener("click", (e) => {
    e.stopPropagation();
    const open = dropdown.hidden;
    dropdown.hidden = !open;
    chip.setAttribute("aria-expanded", String(open));
  });

  document.addEventListener("click", () => {
    dropdown.hidden = true;
    chip.setAttribute("aria-expanded", "false");
  });

  el("logoutBtn").addEventListener("click", async () => {
    await fetch(API.logout, { method: "POST" });
    location.reload();
  });
}

document.addEventListener("DOMContentLoaded", init);
