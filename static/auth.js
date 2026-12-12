/* Логика за вход / регистрация */

const el = (id) => document.getElementById(id);

let mode = "login";

const COPY = {
  login: {
    title: "Добре дошъл отново",
    sub: "Влез с потребителско име или имейл.",
    submit: "Влез",
    endpoint: "/api/auth/login",
    label: "Потребителско име или имейл",
    placeholder: "admin",
    type: "text",
  },
  register: {
    title: "Създай акаунт",
    sub: "Само имейл и парола — без име, без излишни данни.",
    submit: "Регистрирай се",
    endpoint: "/api/auth/register",
    label: "Имейл",
    placeholder: "ime@primer.bg",
    type: "email",
  },
};

function setMode(next) {
  mode = next;
  const copy = COPY[mode];
  el("tabLogin").classList.toggle("active", mode === "login");
  el("tabRegister").classList.toggle("active", mode === "register");
  el("authTitle").textContent = copy.title;
  el("authSub").textContent = copy.sub;
  el("submitBtn").textContent = copy.submit;
  el("identifierLabel").textContent = copy.label;
  el("email").type = copy.type;
  el("email").placeholder = copy.placeholder;
  el("confirmWrap").hidden = mode === "login";
  el("password").setAttribute(
    "autocomplete",
    mode === "login" ? "current-password" : "new-password"
  );
  hideAlert();
}

function showAlert(message, ok = false) {
  const box = el("authAlert");
  box.textContent = message;
  box.classList.toggle("ok", ok);
  box.hidden = false;
}

function hideAlert() {
  el("authAlert").hidden = true;
}

function nextUrl() {
  const params = new URLSearchParams(location.search);
  const next = params.get("next");
  // Разрешаваме само вътрешни пътища.
  return next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
}

async function submit(event) {
  event.preventDefault();
  hideAlert();

  const email = el("email").value.trim();
  const password = el("password").value;
  const password2 = el("password2").value;

  if (!email || !password) {
    showAlert("Попълни потребителско име и парола.");
    return;
  }
  if (mode === "register") {
    if (password.length < 8) {
      showAlert("Паролата трябва да е поне 8 символа.");
      return;
    }
    if (password !== password2) {
      showAlert("Паролите не съвпадат.");
      return;
    }
  }

  const btn = el("submitBtn");
  btn.disabled = true;
  const original = btn.textContent;
  btn.textContent = "Момент…";

  try {
    const res = await fetch(COPY[mode].endpoint, {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email, password }),
    });
    const data = await res.json().catch(() => ({}));

    if (!res.ok) {
      showAlert(data.detail || "Нещо се обърка. Опитай отново.");
      return;
    }

    showAlert("Успешен вход. Пренасочване…", true);
    location.href = nextUrl();
  } catch (err) {
    showAlert("Няма връзка със сървъра.");
  } finally {
    btn.disabled = false;
    btn.textContent = original;
  }
}

async function init() {
  el("tabLogin").addEventListener("click", () => setMode("login"));
  el("tabRegister").addEventListener("click", () => setMode("register"));
  el("authForm").addEventListener("submit", submit);
  el("adminQuickBtn").addEventListener("click", adminQuickLogin);

  const params = new URLSearchParams(location.search);
  if (params.get("mode") === "register") setMode("register");

  // Ако вече има сесия — направо към сайта.
  try {
    const res = await fetch("/api/auth/me");
    if (res.ok) {
      location.href = nextUrl();
      return;
    }
  } catch {
    /* офлайн — оставяме формата */
  }
}

/** Влиза директно с демо админ акаунта и отваря админ таблото. */
async function adminQuickLogin() {
  const btn = el("adminQuickBtn");
  btn.disabled = true;
  hideAlert();

  try {
    const res = await fetch("/api/auth/login", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ email: "admin", password: "admin@123" }),
    });
    const data = await res.json().catch(() => ({}));

    if (!res.ok) {
      showAlert(data.detail || "Демо админът не е достъпен.");
      return;
    }

    showAlert("Влязъл си като администратор. Пренасочване…", true);

    // Ако има ?next=, отиваме там; иначе — в админ таблото.
    const params = new URLSearchParams(location.search);
    const next = params.get("next");
    const target =
      next && next.startsWith("/") && !next.startsWith("//") ? next : "/admin";
    location.href = target;
  } catch {
    showAlert("Няма връзка със сървъра.");
  } finally {
    btn.disabled = false;
  }
}

document.addEventListener("DOMContentLoaded", init);
