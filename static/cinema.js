/* Кино програма — филтри по ден и категория */

const el = (id) => document.getElementById(id);

const MONTHS = ["яну", "фев", "мар", "апр", "май", "юни", "юли", "авг", "сеп", "окт", "ное", "дек"];
const WEEKDAYS = ["нд", "пн", "вт", "ср", "чт", "пт", "сб"];

const state = {
  items: [],
  day: null,          // "2026-12-12" или null за всички
  category: null,
  showPast: false,
};

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

/** `YYYY-MM-DD` от локална дата (без timezone отместване). */
function dayKey(date) {
  const pad = (n) => String(n).padStart(2, "0");
  return `${date.getFullYear()}-${pad(date.getMonth() + 1)}-${pad(date.getDate())}`;
}

function fmtTime(date) {
  return `${String(date.getHours()).padStart(2, "0")}:${String(date.getMinutes()).padStart(2, "0")}`;
}

/** „12 дек“ — кратка дата за бутона на прожекцията. */
function fmtDayShort(date) {
  return `${date.getDate()} ${MONTHS[date.getMonth()]}`;
}

/** „събота, 12 декември“ — за заглавието на групата. */
function fmtDayLong(date) {
  const WEEKDAYS_FULL = [
    "неделя",
    "понеделник",
    "вторник",
    "сряда",
    "четвъртък",
    "петък",
    "събота",
  ];
  const MONTHS_FULL = [
    "януари",
    "февруари",
    "март",
    "април",
    "май",
    "юни",
    "юли",
    "август",
    "септември",
    "октомври",
    "ноември",
    "декември",
  ];
  return `${WEEKDAYS_FULL[date.getDay()]}, ${date.getDate()} ${MONTHS_FULL[date.getMonth()]}`;
}

/* ------------------------------ Зареждане ------------------------------ */

async function load() {
  try {
    const res = await fetch("/api/events?category=Кино&limit=200&sort=date");
    const data = await res.json();
    let items = data.items || [];

    // Взимаме и „Детски“ филми — те са от същия източник.
    const kidsRes = await fetch("/api/events?category=Детски&limit=200&sort=date");
    if (kidsRes.ok) {
      const kids = await kidsRes.json();
      items = items.concat(
        (kids.items || []).filter((e) => /kinoarena\.com/i.test(e.source_url || ""))
      );
    }

    // Само кино прожекции (не детските театри и т.н.).
    state.items = items
      .filter((e) => /kinoarena\.com/i.test(e.source_url || ""))
      .sort((a, b) => new Date(a.start) - new Date(b.start));

    render();
  } catch (err) {
    el("cinemaList").innerHTML =
      '<p class="cinema-empty">Не успях да заредя програмата. Опитай пак.</p>';
    console.error(err);
  }
}

/* ------------------------------ Дни ------------------------------ */

function renderDays() {
  const wrap = el("cinemaDays");
  const now = new Date();

  // Броим прожекциите по ден.
  const counts = new Map();
  for (const ev of state.items) {
    const key = dayKey(new Date(ev.start));
    counts.set(key, (counts.get(key) || 0) + 1);
  }

  const days = [...counts.keys()].sort();
  if (!days.length) {
    wrap.innerHTML = "";
    return;
  }

  const chips = days.map((key) => {
    const [y, m, d] = key.split("-").map(Number);
    const date = new Date(y, m - 1, d);
    const isToday = dayKey(now) === key;
    const label = isToday ? "днес" : WEEKDAYS[date.getDay()];
    return `
      <button class="cinema-day${state.day === key ? " active" : ""}" data-day="${key}" type="button">
        <span class="cinema-day-num">${d} ${MONTHS[m - 1]}</span>
        <span class="cinema-day-wd">${label}</span>
        <span class="cinema-day-count">${counts.get(key)}</span>
      </button>`;
  });

  // „Всички дни“
  chips.unshift(`
    <button class="cinema-day${state.day === null ? " active" : ""}" data-day="" type="button">
      <span class="cinema-day-num">Всички</span>
      <span class="cinema-day-wd">дни</span>
      <span class="cinema-day-count">${state.items.length}</span>
    </button>`);

  wrap.innerHTML = chips.join("");

  wrap.querySelectorAll("[data-day]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.day = btn.dataset.day || null;
      render();
    });
  });
}

/* ------------------------------ Категории ------------------------------ */

function renderChips() {
  const wrap = el("cinemaChips");
  const counts = new Map();
  for (const ev of state.items) {
    counts.set(ev.category, (counts.get(ev.category) || 0) + 1);
  }

  const all = `<button class="cat-chip${state.category === null ? " active" : ""}" data-cat="" type="button">
      Всички <span class="count">${state.items.length}</span>
    </button>`;

  const chips = [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(
      ([cat, n]) => `
      <button class="cat-chip${state.category === cat ? " active" : ""}" data-cat="${escapeHtml(cat)}" type="button">
        ${escapeHtml(cat)} <span class="count">${n}</span>
      </button>`
    )
    .join("");

  wrap.innerHTML = all + chips;

  wrap.querySelectorAll("[data-cat]").forEach((btn) => {
    btn.addEventListener("click", () => {
      state.category = btn.dataset.cat || null;
      render();
    });
  });
}

/* ------------------------------ Списък ------------------------------ */

function visibleItems() {
  const now = new Date();

  return state.items.filter((ev) => {
    const start = new Date(ev.start);

    if (!state.showPast && start < now) return false;
    if (state.day && dayKey(start) !== state.day) return false;
    if (state.category && ev.category !== state.category) return false;

    return true;
  });
}

/** Групира прожекциите по филм (заглавие + ден). */
function groupByFilm(items) {
  const groups = new Map();

  for (const ev of items) {
    const start = new Date(ev.start);
    const key = `${ev.title}|${dayKey(start)}`;

    if (!groups.has(key)) {
      groups.set(key, {
        title: ev.title,
        image: ev.image_url,
        category: ev.category,
        description: ev.description,
        day: dayKey(start),
        times: [],
      });
    }

    groups.get(key).times.push({
      start,
      url: ev.source_url,
      id: ev.id,
    });
  }

  for (const group of groups.values()) {
    group.times.sort((a, b) => a.start - b.start);
  }

  return [...groups.values()].sort((a, b) => {
    if (a.day !== b.day) return a.day.localeCompare(b.day);
    return a.times[0].start - b.times[0].start;
  });
}

function renderList() {
  const wrap = el("cinemaList");
  const items = visibleItems();

  if (!items.length) {
    wrap.innerHTML = `
      <div class="cinema-empty">
        <p>Няма прожекции за избраните филтри.</p>
      </div>`;
    return;
  }

  const now = new Date();
  const groups = groupByFilm(items);

  wrap.innerHTML = groups
    .map((g) => {
      const times = g.times
        .map((t) => {
          const past = t.start < now;
          return `<a class="cinema-time${past ? " is-past" : ""}"
                     href="${escapeHtml(t.url || "#")}"
                     ${t.url ? 'target="_blank" rel="noopener"' : ""}
                     title="${fmtDayLong(t.start)} · ${fmtTime(t.start)}">
                    <span class="cinema-time-day">${fmtDayShort(t.start)}</span>
                    <span class="cinema-time-hour">${fmtTime(t.start)}</span>
                    <span class="cinema-time-arrow">↗</span>
                  </a>`;
        })
        .join("");

      const tags = [];
      if (g.category === "Детски") {
        tags.push('<span class="cinema-tag is-kids">за деца</span>');
      }
      // Извличаме формата от описанието („Формат: LUXE, Digital.“).
      const fmt = (g.description || "").match(/Формат:\s*([^.]+)\./);
      if (fmt) {
        for (const tech of fmt[1].split(",").map((s) => s.trim()).filter(Boolean)) {
          tags.push(`<span class="cinema-tag">${escapeHtml(tech)}</span>`);
        }
      }
      const age = (g.description || "").match(/Не се препоръчва[^.]*\./);
      if (age) {
        tags.push(`<span class="cinema-tag is-age">${escapeHtml(age[0].replace(/\.$/, ""))}</span>`);
      }

      const poster = g.image
        ? `<img class="cinema-poster" src="${escapeHtml(g.image)}" alt="" loading="lazy" />`
        : `<div class="cinema-poster cinema-poster-empty">🎬</div>`;

      const dayDate = new Date(g.times[0].start);

      return `
        <article class="cinema-film">
          ${poster}
          <div class="cinema-info">
            <h2 class="cinema-title">${escapeHtml(g.title)}</h2>
            <p class="cinema-film-day">${fmtDayLong(dayDate)}</p>
            ${tags.length ? `<div class="cinema-meta">${tags.join("")}</div>` : ""}
            <div class="cinema-times">${times}</div>
          </div>
        </article>`;
    })
    .join("");
}

/* ------------------------------ Обобщение ------------------------------ */

function renderSub() {
  const items = visibleItems();
  const films = new Set(items.map((e) => e.title)).size;

  const sub = el("cinemaSub");
  if (!items.length) {
    sub.textContent = "Няма прожекции за избраните филтри.";
    return;
  }

  const parts = [
    `${items.length} ${items.length === 1 ? "прожекция" : "прожекции"}`,
    `${films} ${films === 1 ? "филм" : "филма"}`,
  ];
  sub.textContent = parts.join(" · ") + " · Кино Арена DS Park Добрич";
}

/* ------------------------------ Init ------------------------------ */

function render() {
  renderDays();
  renderChips();
  renderList();
  renderSub();
}

function init() {
  el("cinemaPastToggle").addEventListener("change", (e) => {
    state.showPast = e.target.checked;
    render();
  });

  load();
}

document.addEventListener("DOMContentLoaded", init);
