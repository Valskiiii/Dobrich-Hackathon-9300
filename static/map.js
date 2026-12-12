/* Карта на всички събития в Добрич — Leaflet + OpenStreetMap. */

const el = (id) => document.getElementById(id);

const MONTHS = ["яну", "фев", "мар", "апр", "май", "юни", "юли", "авг", "сеп", "окт", "ное", "дек"];
const WEEKDAYS = ["нд", "пн", "вт", "ср", "чт", "пт", "сб"];

/* Цветове по категория — ползват се и за пинчетата, и за легендата. */
const CATEGORY_COLORS = {
  Музика: "#7c5cff",
  Театър: "#f472b6",
  Изложба: "#22d3ee",
  Спорт: "#34d399",
  Храна: "#fbbf24",
  Образование: "#60a5fa",
  Кино: "#a78bfa",
  Детски: "#fb923c",
  Общност: "#94a3b8",
  Друго: "#64748b",
};

const state = {
  items: [],
  categories: [],
  activeCategory: "",
  showPast: false,
  map: null,
  markers: null,
  cluster: null,
};

/* ------------------------------ Помощни ------------------------------ */

function escapeHtml(str) {
  return String(str ?? "")
    .replace(/&/g, "&amp;")
    .replace(/</g, "&lt;")
    .replace(/>/g, "&gt;")
    .replace(/"/g, "&quot;");
}

function parseDate(iso) {
  return iso ? new Date(iso) : null;
}

function fmtRange(startIso, endIso) {
  const s = parseDate(startIso);
  if (!s) return "—";
  const hh = String(s.getHours()).padStart(2, "0");
  const mm = String(s.getMinutes()).padStart(2, "0");
  let out = `${s.getDate()} ${MONTHS[s.getMonth()]} ${s.getFullYear()} (${WEEKDAYS[s.getDay()]}) · ${hh}:${mm}`;

  const e = parseDate(endIso);
  if (e) {
    const sameDay = s.toDateString() === e.toDateString();
    const ehh = String(e.getHours()).padStart(2, "0");
    const emm = String(e.getMinutes()).padStart(2, "0");
    out += sameDay
      ? ` – ${ehh}:${emm}`
      : ` – ${e.getDate()} ${MONTHS[e.getMonth()]} ${ehh}:${emm}`;
  }
  return out;
}

function relativeDay(date) {
  if (!date) return "";
  const now = new Date();
  const today = new Date(now.getFullYear(), now.getMonth(), now.getDate());
  const target = new Date(date.getFullYear(), date.getMonth(), date.getDate());
  const diff = Math.round((target - today) / 86400000);
  if (diff === 0) return "днес";
  if (diff === 1) return "утре";
  if (diff === -1) return "вчера";
  if (diff > 1 && diff <= 7) return `след ${diff} дни`;
  return "";
}

function isEventim(ev) {
  return /eventim\.bg/i.test(ev.source_url || "");
}

function priceLabel(ev) {
  if (ev.price) return ev.price;
  if (isEventim(ev)) return "Виж цената";
  return "Безплатно";
}

function sourceLabel(ev) {
  if (isEventim(ev)) return "Купи билети";
  if (/visit\.dobrich\.bg/i.test(ev.source_url || "")) return "Оригинална публикация";
  return "Отвори в Facebook";
}

function categoryColor(cat) {
  return CATEGORY_COLORS[cat] || CATEGORY_COLORS["Друго"];
}

/* ------------------------------ Данни ------------------------------ */

async function loadEvents() {
  const params = new URLSearchParams();
  if (state.showPast) params.set("include_past", "true");
  if (state.activeCategory) params.set("category", state.activeCategory);

  const res = await fetch(`/api/map/events?${params}`);
  if (!res.ok) throw new Error("Неуспешно зареждане на събитията");
  return res.json();
}

/* ------------------------------ Карта ------------------------------ */

function pinIcon(ev, count = 1) {
  const color = categoryColor(ev.category);
  const approx = ev.approx ? " is-approx" : "";
  const badge =
    count > 1 ? `<span class="map-pin-count">${count > 99 ? "99+" : count}</span>` : "";
  return L.divIcon({
    className: "map-pin-wrap",
    html: `<span class="map-pin${approx}" style="--pin:${color}">
             <span class="map-pin-dot"></span>
             ${badge}
           </span>`,
    iconSize: [26, 34],
    iconAnchor: [13, 34],
    popupAnchor: [0, -32],
  });
}

function popupHtml(ev) {
  const rel = relativeDay(parseDate(ev.start));
  const mapsLink = `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(
    [ev.venue, ev.address].filter(Boolean).join(", ") || "Добрич"
  )}`;

  return `
    <div class="map-popup">
      ${
        ev.image_url
          ? `<div class="map-popup-img"><img src="${escapeHtml(ev.image_url)}" alt="" loading="lazy" /></div>`
          : ""
      }
      <div class="map-popup-body">
        <span class="map-popup-cat" style="--pin:${categoryColor(ev.category)}">
          ${escapeHtml(ev.category)}
        </span>
        <h3 class="map-popup-title">${escapeHtml(ev.title)}</h3>

        <div class="map-popup-facts">
          <div class="map-popup-fact">
            <span class="k">Кога</span>
            <span class="v">${rel ? rel + " · " : ""}${fmtRange(ev.start, ev.end)}</span>
          </div>
          <div class="map-popup-fact">
            <span class="k">Място</span>
            <span class="v">${escapeHtml(ev.venue || ev.place_label || "Добрич")}</span>
          </div>
          ${
            ev.address
              ? `<div class="map-popup-fact">
                   <span class="k">Адрес</span>
                   <span class="v">${escapeHtml(ev.address)}</span>
                 </div>`
              : ""
          }
          <div class="map-popup-fact">
            <span class="k">Цена</span>
            <span class="v">${escapeHtml(priceLabel(ev))}</span>
          </div>
          ${
            ev.organizer
              ? `<div class="map-popup-fact">
                   <span class="k">Организатор</span>
                   <span class="v">${escapeHtml(ev.organizer)}</span>
                 </div>`
              : ""
          }
        </div>

        ${
          ev.approx
            ? `<p class="map-popup-note">
                 Няма посочен точен адрес — пинчето е в центъра на Добрич.
               </p>`
            : ""
        }

        <div class="map-popup-actions">
          <a class="btn btn-primary" href="/event/${encodeURIComponent(ev.id)}">Подробности</a>
          <a class="btn btn-ghost" href="${mapsLink}" target="_blank" rel="noopener">Маршрут</a>
          ${
            ev.source_url
              ? `<a class="btn btn-ghost" href="${escapeHtml(ev.source_url)}" target="_blank" rel="noopener">${escapeHtml(sourceLabel(ev))}</a>`
              : ""
          }
        </div>
      </div>
    </div>
  `;
}

function renderMarkers() {
  if (!state.map) return;

  state.markers.clearLayers();

  // Групираме събитията по координати. Киното например има 100+ прожекции
  // на една точка — иначе картата се задръства с еднакви пинчета.
  const groups = new Map();
  for (const ev of state.items) {
    const key = `${ev.lat.toFixed(5)},${ev.lon.toFixed(5)}`;
    if (!groups.has(key)) groups.set(key, []);
    groups.get(key).push(ev);
  }

  for (const events of groups.values()) {
    const first = events[0];
    const marker = L.marker([first.lat, first.lon], {
      icon: pinIcon(first, events.length),
      title: events.length > 1 ? `${first.venue || first.title} (${events.length})` : first.title,
      riseOnHover: true,
    });
    marker.bindPopup(
      events.length > 1 ? groupPopupHtml(events) : popupHtml(first),
      {
        maxWidth: 380,
        minWidth: 320,
        className: "map-popup-shell",
        autoPanPadding: [24, 24],
      }
    );
    state.markers.addLayer(marker);
  }

  el("mapEmpty").hidden = state.items.length > 0;
}

/** Попъп за няколко събития на едно място (напр. всички прожекции). */
function groupPopupHtml(events) {
  const first = events[0];
  const place = first.venue || first.place_label || "Едно място";
  const sorted = [...events].sort((a, b) => new Date(a.start) - new Date(b.start));

  const rows = sorted
    .slice(0, 40)
    .map((ev) => {
      const d = new Date(ev.start);
      const when = `${d.getDate()} ${MONTHS[d.getMonth()]} · ${String(d.getHours()).padStart(2, "0")}:${String(
        d.getMinutes()
      ).padStart(2, "0")}`;
      return `<li class="map-group-row">
          <a href="/event/${encodeURIComponent(ev.id)}">
            <span class="map-group-when">${when}</span>
            <span class="map-group-title">${escapeHtml(ev.title)}</span>
          </a>
        </li>`;
    })
    .join("");

  const more =
    sorted.length > 40
      ? `<p class="map-group-more">… и още ${sorted.length - 40}</p>`
      : "";

  return `
    <div class="map-popup">
      <div class="map-popup-head">
        <span class="map-popup-cat">${escapeHtml(first.category)}</span>
        <span class="map-popup-count">${events.length} събития</span>
      </div>
      <h3 class="map-popup-title">${escapeHtml(place)}</h3>
      <p class="map-popup-addr">${escapeHtml(first.address || "")}</p>
      <ul class="map-group-list">${rows}</ul>
      ${more}
      <div class="map-popup-actions">
        <a class="btn btn-primary" href="${mapsLinkFor(first)}" target="_blank" rel="noopener">Маршрут</a>
      </div>
    </div>`;
}

/** Линк към Google Maps за дадено събитие. */
function mapsLinkFor(ev) {
  const query = [ev.venue, ev.address].filter(Boolean).join(", ") || "Добрич";
  return `https://www.google.com/maps/search/?api=1&query=${encodeURIComponent(query)}`;
}

function fitToMarkers() {
  if (!state.map || !state.items.length) return;

  const bounds = L.latLngBounds(state.items.map((e) => [e.lat, e.lon]));
  if (bounds.isValid()) {
    state.map.fitBounds(bounds, { padding: [48, 48], maxZoom: 16 });
  }
}

/* ------------------------------ Филтри ------------------------------ */

function renderChips() {
  const wrap = el("mapChips");
  const counts = new Map();
  for (const ev of state.items) {
    counts.set(ev.category, (counts.get(ev.category) || 0) + 1);
  }

  const cats = [...counts.entries()].sort((a, b) => b[1] - a[1]);

  wrap.innerHTML = `
    <button class="chip ${state.activeCategory === "" ? "active" : ""}" data-cat="" type="button">
      Всички <span class="chip-n">${state.items.length}</span>
    </button>
    ${cats
      .map(
        ([cat, n]) => `
      <button class="chip ${state.activeCategory === cat ? "active" : ""}"
              data-cat="${escapeHtml(cat)}" type="button"
              style="--pin:${categoryColor(cat)}">
        <span class="chip-dot"></span>${escapeHtml(cat)} <span class="chip-n">${n}</span>
      </button>`
      )
      .join("")}
  `;

  wrap.querySelectorAll("[data-cat]").forEach((btn) =>
    btn.addEventListener("click", () => {
      state.activeCategory = btn.dataset.cat;
      refresh();
    })
  );
}

function renderLegend() {
  const counts = new Map();
  for (const ev of state.items) {
    counts.set(ev.category, (counts.get(ev.category) || 0) + 1);
  }

  if (!counts.size) {
    el("mapLegend").hidden = true;
    return;
  }

  el("mapLegendItems").innerHTML = [...counts.entries()]
    .sort((a, b) => b[1] - a[1])
    .map(
      ([cat, n]) => `
      <span class="map-legend-item">
        <span class="map-legend-dot" style="--pin:${categoryColor(cat)}"></span>
        ${escapeHtml(cat)} <span class="map-legend-n">${n}</span>
      </span>`
    )
    .join("");

  el("mapLegend").hidden = false;
}

function renderSub(data) {
  const n = state.items.length;
  const approx = state.items.filter((e) => e.approx).length;

  let text = n === 1 ? "1 събитие на картата" : `${n} събития на картата`;
  if (approx) text += ` · ${approx} без точен адрес`;
  el("mapSub").textContent = text;
}

/* ------------------------------ Init ------------------------------ */

async function refresh() {
  try {
    const data = await loadEvents();
    state.items = data.items;
    renderChips();
    renderLegend();
    renderSub(data);
    renderMarkers();
    fitToMarkers();
  } catch (err) {
    el("mapSub").textContent = err.message;
    el("mapEmpty").hidden = false;
  }
}

function initMap() {
  state.map = L.map("map", {
    center: [43.5688, 27.8297],
    zoom: 14,
    zoomControl: true,
    scrollWheelZoom: true,
  });

  L.tileLayer("https://{s}.tile.openstreetmap.org/{z}/{x}/{y}.png", {
    maxZoom: 19,
    attribution:
      '&copy; <a href="https://www.openstreetmap.org/copyright" target="_blank" rel="noopener">OpenStreetMap</a>',
  }).addTo(state.map);

  state.markers = L.layerGroup().addTo(state.map);
}

async function init() {
  initMap();

  el("mapPastToggle").addEventListener("change", (e) => {
    state.showPast = e.target.checked;
    refresh();
  });

  await refresh();
}

document.addEventListener("DOMContentLoaded", init);
