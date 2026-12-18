// TokenWise console: talks to the gateway through the Istio entry point (/tokenwise/...).
// The API key is kept in sessionStorage: it is forgotten when the tab is closed.

const API = "/tokenwise";
const KEY_STORAGE = "tokenwise-key";

const $ = (id) => document.getElementById(id);
const numberFormat = new Intl.NumberFormat("fr-FR");
const percent = (rate) => `${Math.round(rate * 100)} %`;

function readKey() {
  try { return sessionStorage.getItem(KEY_STORAGE); } catch { return null; }
}
function saveKey(key) {
  try { sessionStorage.setItem(KEY_STORAGE, key); } catch { /* private mode: key lives in memory only */ }
}
function forgetKey() {
  try { sessionStorage.removeItem(KEY_STORAGE); } catch { /* storage unavailable */ }
}

let apiKey = readKey();

class ApiError extends Error {
  constructor(status, message) { super(message); this.status = status; }
}

const MESSAGES = {
  401: "Clé d'API inconnue.",
  402: "Crédits insuffisants pour aujourd'hui.",
  403: "Cette clé n'a pas accès à cette page.",
  502: "Un service interne ne répond pas. Réessayez dans un instant.",
  503: "Service momentanément indisponible.",
  504: "Le modèle a mis trop de temps à répondre.",
};

async function api(path, options = {}) {
  let response;
  try {
    response = await fetch(API + path, {
      ...options,
      headers: { "X-API-Key": apiKey, "Content-Type": "application/json", ...(options.headers || {}) },
    });
  } catch {
    throw new ApiError(0, "Impossible de joindre TokenWise.");
  }
  if (!response.ok) {
    throw new ApiError(response.status, MESSAGES[response.status] || `Erreur ${response.status}.`);
  }
  return response.json();
}

function show(view) {
  for (const id of ["login-view", "team-view", "admin-view"]) $(id).hidden = id !== view;
  $("session").hidden = view === "login-view";
}

function logout(message) {
  apiKey = null;
  forgetKey();
  $("api-key").value = "";
  $("login-error").hidden = !message;
  $("login-error").textContent = message || "";
  show("login-view");
  $("api-key").focus();
}

async function start() {
  if (!apiKey) return logout();
  try {
    const me = await api("/me");
    if (me.role === "admin") {
      $("session-label").textContent = "Administrateur";
      show("admin-view");
      loadAdmin();
      loadPending();
    } else {
      $("session-label").textContent = `Équipe ${me.team.name}`;
      $("u-quota").textContent = numberFormat.format(me.team.daily_token_quota);
      show("team-view");
      loadUsage();
      $("question").focus();
    }
  } catch (error) {
    logout(error.message);
  }
}

$("login-form").addEventListener("submit", (event) => {
  event.preventDefault();
  apiKey = $("api-key").value.trim();
  saveKey(apiKey);
  start();
});

$("logout").addEventListener("click", () => logout());

function addMessage(kind, text, meta) {
  $("messages-empty")?.remove();
  const item = document.createElement("li");
  item.className = `message ${kind}`;
  const body = document.createElement("p");
  body.textContent = text; // textContent, never innerHTML: the model's answer is not trusted HTML
  item.append(body);
  if (meta) {
    const badge = document.createElement("span");
    badge.className = `badge ${meta.kind}`;
    badge.textContent = meta.label;
    item.append(badge);
  }
  $("messages").append(item);
  item.scrollIntoView({ block: "end", behavior: "smooth" });
  return item;
}

function formatSeconds(ms) {
  return `${(ms / 1000).toLocaleString("fr-FR", { maximumFractionDigits: ms < 1000 ? 2 : 1 })} s`;
}

$("ask-form").addEventListener("submit", async (event) => {
  event.preventDefault();
  const question = $("question").value.trim();
  if (!question) return;
  $("question").value = "";
  $("ask-button").disabled = true;
  addMessage("question", question);
  const pending = addMessage("answer pending", "Recherche dans le cache…");
  const started = performance.now();
  try {
    const result = await api("/answer", { method: "POST", body: JSON.stringify({ question }) });
    pending.remove();
    const elapsed = performance.now() - started;
    const credits = result.credits_charged;
    const meta = result.cache_hit
      ? { kind: "hit", label: `Cache · ${formatSeconds(elapsed)} · 0 crédit · similarité ${result.similarity.toLocaleString("fr-FR", { minimumFractionDigits: 2, maximumFractionDigits: 2 })}` }
      : { kind: "miss", label: `Modèle · ${formatSeconds(elapsed)} · ${numberFormat.format(credits)} crédit${credits > 1 ? "s" : ""}${result.pending_validation ? " · en attente de validation" : ""}` };
    addMessage("answer", result.answer, meta);
    // The usage-service counts the event in the background: refresh a moment later
    setTimeout(loadUsage, 1500);
  } catch (error) {
    pending.remove();
    addMessage("answer failed", error.message);
    if (error.status === 401) logout(error.message);
  } finally {
    $("ask-button").disabled = false;
    $("question").focus();
  }
});

async function loadUsage() {
  try {
    const usage = await api("/usage?days=7");
    $("u-questions").textContent = numberFormat.format(usage.total.questions);
    $("u-hitrate").textContent = percent(usage.total.cache_hit_rate);
    $("u-credits").textContent = numberFormat.format(usage.total.credits);
    $("usage-note").textContent = "Les statistiques sont mises à jour en arrière-plan par l'usage-service.";
  } catch (error) {
    $("usage-note").textContent = `Statistiques indisponibles : ${error.message}`;
  }
}

function cell(text, className) {
  const td = document.createElement("td");
  if (className) td.className = className;
  td.textContent = text;
  return td;
}

async function loadAdmin() {
  $("admin-error").hidden = true;
  try {
    const data = await api(`/admin/usage?days=${$("days").value}`);
    $("t-questions").textContent = numberFormat.format(data.total.questions);
    $("t-hitrate").textContent = percent(data.total.cache_hit_rate);
    $("t-credits").textContent = numberFormat.format(data.total.credits);
    $("t-teams").textContent = data.teams.length;

    const rows = [...data.teams].sort((a, b) => b.questions - a.questions);
    $("teams-body").replaceChildren(...rows.map((team) => {
      const tr = document.createElement("tr");
      if (!team.questions) tr.className = "idle";
      tr.append(cell(team.name));
      tr.append(cell(numberFormat.format(team.daily_token_quota), "num"));
      tr.append(cell(numberFormat.format(team.questions), "num"));

      const share = document.createElement("td");
      const bar = document.createElement("div");
      bar.className = "bar";
      const fill = document.createElement("span");
      fill.style.width = `${Math.round(team.cache_hit_rate * 100)}%`;
      bar.append(fill);
      const label = document.createElement("span");
      label.className = "bar-label";
      label.textContent = team.questions ? percent(team.cache_hit_rate) : "–";
      share.append(bar, label);
      tr.append(share);

      tr.append(cell(numberFormat.format(team.credits), "num"));
      tr.append(cell(team.questions ? formatSeconds(team.avg_latency_ms) : "–", "num"));
      return tr;
    }));
  } catch (error) {
    $("admin-error").textContent = error.message;
    $("admin-error").hidden = false;
    if (error.status === 401 || error.status === 403) logout(error.message);
  }
}

async function loadPending() {
  $("pending-error").hidden = true;
  try {
    const entries = await api("/admin/pending");
    $("pending-count").textContent = entries.length ? `${entries.length} en attente` : "";
    if (!entries.length) {
      const empty = document.createElement("li");
      empty.className = "empty";
      empty.textContent = "Aucune réponse en attente.";
      $("pending-list").replaceChildren(empty);
      return;
    }
    $("pending-list").replaceChildren(...entries.map((entry) => {
      const item = document.createElement("li");
      item.className = "pending-item";
      const question = document.createElement("p");
      question.className = "q";
      question.textContent = entry.question;
      const answer = document.createElement("p");
      answer.className = "a";
      answer.textContent = entry.answer;
      const actions = document.createElement("div");
      actions.className = "pending-actions";
      const approve = document.createElement("button");
      approve.type = "button";
      approve.textContent = "Valider";
      approve.addEventListener("click", () => decide("POST", `/admin/answers/${entry.id}/approve`));
      const reject = document.createElement("button");
      reject.type = "button";
      reject.className = "reject";
      reject.textContent = "Rejeter";
      reject.addEventListener("click", () => decide("DELETE", `/admin/answers/${entry.id}`));
      actions.append(approve, reject);
      item.append(question, answer, actions);
      return item;
    }));
  } catch (error) {
    $("pending-error").textContent = error.message;
    $("pending-error").hidden = false;
  }
}

async function decide(method, path) {
  try {
    await api(path, { method });
  } catch (error) {
    $("pending-error").textContent = error.message;
    $("pending-error").hidden = false;
  }
  loadPending();
}

$("refresh").addEventListener("click", () => { loadAdmin(); loadPending(); });
$("days").addEventListener("change", loadAdmin);

start();
