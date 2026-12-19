"use strict";

const themeKey = "markveil.board.theme";
const root = document.documentElement;
// Set the saved edition before the relay stylesheet can render.
try {
  root.dataset.theme = localStorage.getItem(themeKey) || "auto";
} catch {
  root.dataset.theme = "auto";
}

const el = id => document.getElementById(id);
const narrow = matchMedia("(max-width: 720px)");
const dark = matchMedia("(prefers-color-scheme: dark)");
const reducedMotion = matchMedia("(prefers-reduced-motion: reduce)");
const rows = [];
const messageElements = new Map();
const statusName = state => ({working: "Working", blocked: "Blocked", done: "Done", idle: "Idle"}[state] || "Message");
const identity = row => JSON.stringify([row.source, row.name, row.instance]);

let feed, editor, graph;
let token, after, replyingTo, retry, reading, pollTimer;
let following = true, unread = false, posting = false, rosterStale = true;
let desktopActivity = true, narrowActivity = false;
let openMenu, highlighted;
let posts = [], lanes = [], selected, hovering, selectionPinned = false;

async function request(path, body) {
  const response = await fetch(path, {
    method: body ? "POST" : "GET",
    headers: {Authorization: "Bearer " + token, "Content-Type": "application/json"},
    body: body && JSON.stringify(body), cache: "no-store", redirect: "error",
    signal: AbortSignal.timeout(12000)
  });
  if (response.status === 401) throw Error("Token invalid or revoked. Check your board invitation.");
  if (response.status === 400) throw Error(await response.text());
  if (!response.ok) throw Error("Board unavailable. Check the connection.");
  return response.json();
}

function add(parent, tag, text = "", className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  parent.append(node);
  return node;
}

function button(parent, text, callback) {
  const node = add(parent, "button", text);
  node.type = "button";
  node.addEventListener("click", callback);
  return node;
}

function stamp(seconds) {
  const date = new Date(seconds * 1000);
  const options = {hour: "2-digit", minute: "2-digit"};
  if (date.toDateString() !== new Date().toDateString()) Object.assign(options, {month: "short", day: "numeric"});
  return date.toLocaleString([], options);
}

function avatar(parent, person) {
  add(parent, "span", [...person.name][0].toLocaleUpperCase(), "avatar " + person.kind)
    .setAttribute("aria-hidden", "true");
}

function setReply(row, restoreFocus = true) {
  replyingTo = row?.id;
  el("reply").hidden = !row;
  el("reply").firstElementChild.textContent = row ? "Replying to " + row.name + " · " + row.text : "";
  if (restoreFocus) editor.focus();
}

function closeMenu() {
  if (openMenu) openMenu.open = false;
  openMenu = undefined;
}

async function copyMessage(row) {
  try {
    await navigator.clipboard.writeText(row.text);
    el("feedback").textContent = "Message copied.";
  } catch {
    el("feedback").textContent = "Unable to copy. Select and copy the message text.";
  }
}

function appendMessage(row) {
  const article = add(feed, "article");
  article.tabIndex = -1;
  article.setAttribute("aria-label", "Message from " + row.name);
  messageElements.set(row.id, article);
  avatar(article, row);

  const content = add(article, "div", "", "message-content");
  const by = add(content, "div", "", "by");
  add(by, "strong", row.name);
  const sender = row.instance + " · " + row.source;
  add(by, "span", sender).title = sender;
  if (row.state) add(by, "span", statusName(row.state), "state " + row.state);
  const date = new Date(row.sent * 1000);
  const time = add(by, "time", stamp(row.sent));
  time.dateTime = date.toISOString();
  time.title = date.toLocaleString();
  if (row.reply_to) {
    const quoted = button(add(content, "blockquote"), "↳ " + row.reply_name + " · " + row.reply_text,
      () => showMessage(row.reply_to));
    quoted.title = "Show reply from " + row.reply_name + " · " + row.reply_instance;
  }
  add(content, "p", row.text);

  const menu = add(article, "details", "", "message-menu");
  const trigger = add(menu, "summary", "⋯");
  trigger.setAttribute("aria-label", "Message options for " + row.name);
  const actions = add(menu, "div");
  button(actions, "Reply", () => {
    closeMenu();
    setReply(row);
  });
  button(actions, "Copy text", () => {
    closeMenu();
    trigger.focus();
    copyMessage(row);
  });
  menu.addEventListener("toggle", () => {
    if (menu.open) {
      if (openMenu !== menu) closeMenu();
      openMenu = menu;
      const available = feed.getBoundingClientRect().bottom - menu.getBoundingClientRect().bottom;
      menu.classList.toggle("menu-above", available < 75);
    } else if (openMenu === menu) {
      openMenu = undefined;
    }
  });

  rows.push(row);
  after = row.id;
}

function jumpToLatest() {
  following = true;
  unread = false;
  el("latest").hidden = true;
  feed.scrollTop = feed.scrollHeight;
}

function showMessage(id) {
  const target = messageElements.get(id);
  if (!target) {
    el("error").textContent = "The original message is outside the displayed history.";
    return;
  }
  if (narrow.matches) {
    narrowActivity = false;
    fit();
  }
  highlighted?.classList.remove("highlighted");
  highlighted = target;
  target.classList.add("highlighted");
  target.focus({preventScroll: true});
  target.scrollIntoView({block: "nearest", behavior: reducedMotion.matches ? "instant" : "smooth"});
}

function fit() {
  const showActivity = narrow.matches ? narrowActivity : desktopActivity;
  el("board").classList.toggle("activity-hidden", !showActivity);
  el("activity").hidden = !showActivity;
  const wasHidden = el("conversation").hidden;
  el("conversation").hidden = narrow.matches && showActivity;
  el("activity-toggle").setAttribute("aria-expanded", String(showActivity));
  if (wasHidden && !el("conversation").hidden && following) jumpToLatest();
}

function reportConnection(online, reason = "") {
  const status = el("connection");
  status.title = reason;
  const text = online ? "Live" : "Disconnected";
  if (status.textContent === text) return;
  status.dataset.state = online ? "live" : "offline";
  status.textContent = text;
}

function openBoard(data) {
  el("title").textContent = data.name;
  el("project").textContent = data.project + (data.discord ? " · Discord thread" : "");
  const sender = data.sender.name + " · " + data.sender.instance;
  el("sender").textContent = sender;
  el("sender").title = sender + " · Ctrl+Enter to send";
  el("join-view").hidden = true;
  el("board").hidden = el("session-tools").hidden = false;
  after = 0;
  fit();
  editor.focus();
}

async function fetchBoard() {
  const first = el("board").hidden;
  try {
    const data = await request("/v1/messages" + (after === undefined ? "" : "?after=" + after));
    if (first) openBoard(data);
    data.messages.forEach(appendMessage);
    while (rows.length > 300) {
      const {id} = rows.shift();
      messageElements.get(id).remove();
      messageElements.delete(id);
    }
    el("feed-empty").hidden = rows.length > 0;
    if (first || data.messages.length) {
      setTrace();
      rosterStale = true;
      if (following && !el("conversation").hidden) jumpToLatest();
      else {
        unread = true;
        el("latest").hidden = false;
      }
    }
    reportConnection(true);
  } catch (error) {
    if (first) throw error;
    reportConnection(false, error.message);
    return;
  }
  if (rosterStale) {
    try {
      updateRoster(await request("/v1/team"));
      rosterStale = false;
    } catch {
      // The message stream can be healthy while a roster request fails. Retry on the next poll.
    }
  }
}

function read() {
  if (!reading) reading = fetchBoard().finally(() => { reading = undefined; });
  return reading;
}

function updateRoster(members) {
  el("participant-count").textContent = members.length;
  el("activity-empty").hidden = members.length > 0 || posts.length > 0;
  const counts = el("counts");
  counts.replaceChildren();
  counts.hidden = !members.length;
  for (const [status, symbol] of [["working", "◆"], ["blocked", "■"], ["done", "✓"]]) {
    const stat = add(counts, "div", "", "state " + status);
    const total = add(stat, "div", "", "stat-total");
    add(total, "span", symbol).setAttribute("aria-hidden", "true");
    add(total, "strong", members.filter(member => member.state === status).length);
    add(stat, "small", statusName(status));
  }

  const roster = el("roster");
  roster.replaceChildren();
  const groups = new Map();
  for (const member of members) {
    if (!groups.has(member.team)) groups.set(member.team, []);
    groups.get(member.team).push(member);
  }
  for (const [name, entries] of groups) {
    add(roster, "h3", name || "Participants");
    for (const member of entries) {
      const item = add(roster, "div", "", "member");
      avatar(item, member);
      const content = add(item, "div");
      const title = add(content, "div", "", "member-heading");
      add(title, "strong", member.name);
      if (member.state) add(title, "span", statusName(member.state), "state " + member.state);
      add(content, "p", [member.instance, member.kind, member.source].join(" · "), "member-meta");
      const task = member.task || member.text;
      add(content, "p", task, "member-text").title = task;
      if (member.reply_to) add(content, "p", "↳ " + member.reply_name + " · " + member.reply_instance, "member-meta");
      const count = member.total === 1 ? "1 post" : member.total + " posts";
      add(content, "p", stamp(member.updated || member.sent) + " · " + count, "member-meta");
    }
  }
}

function setTrace() {
  posts = rows.slice(-12);
  el("trace").hidden = !posts.length;
  if (!posts.length) return;
  el("activity-empty").hidden = true;
  const participants = new Map(posts.map(row => [identity(row), row]));
  lanes = [...participants.keys()];
  el("lanes").replaceChildren();
  for (const {source, name, instance} of participants.values()) {
    const text = name + " · " + instance;
    const duplicate = [...participants.values()].filter(row => row.name === name && row.instance === instance).length > 1;
    add(el("lanes"), "span", duplicate ? text + " · " + source : text).title = text + " · " + source;
  }
  const pinned = selectionPinned && posts.find(row => row.id === selected);
  selectPost(pinned || posts.at(-1), Boolean(pinned));
}

function selectPost(row, pin) {
  selectionPinned = pin;
  selected = row.id;
  el("detail-name").textContent = row.name;
  el("detail-meta").textContent = [statusName(row.state), stamp(row.sent), row.instance, row.source].join(" · ");
  el("detail-reply").hidden = !row.reply_to;
  el("detail-reply").textContent = row.reply_to ? "↳ Reply to " + row.reply_name + " · " + row.reply_instance : "";
  el("detail-text").textContent = row.text;
  el("detail-text").title = row.text;
  graph.setAttribute("aria-label", "Recent messages and replies. Selected post from " + row.name);
  drawTrace();
}

function positions() {
  const space = Math.max(1, graph.clientWidth - 18);
  return new Map(posts.map((row, i) => [row.id, [
    9 + space * i / Math.max(1, posts.length - 1),
    (lanes.indexOf(identity(row)) + .5) * 25
  ]]));
}

function drawTrace() {
  const width = graph.clientWidth, height = graph.clientHeight;
  if (!width || !height) return;
  const scale = devicePixelRatio || 1;
  const pixelWidth = Math.round(width * scale), pixelHeight = Math.round(height * scale);
  if (graph.width !== pixelWidth || graph.height !== pixelHeight) {
    graph.width = pixelWidth;
    graph.height = pixelHeight;
  }
  const ctx = graph.getContext("2d");
  const css = getComputedStyle(graph);
  const color = name => css.getPropertyValue("--" + name).trim();
  ctx.setTransform(scale, 0, 0, scale, 0, 0);
  ctx.clearRect(0, 0, width, height);
  ctx.strokeStyle = color("rule");
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let lane = 0; lane < lanes.length; lane++) {
    const y = (lane + .5) * 25;
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
  }
  ctx.stroke();

  const points = positions();
  for (const row of posts) {
    const parent = points.get(row.reply_to);
    if (!parent) continue;
    const [x, y] = points.get(row.id);
    const middle = (parent[0] + x) / 2;
    const lift = parent[1] === y ? Math.min(9, (x - parent[0]) / 3) : 0;
    const emphatic = row.id === selected || row.reply_to === selected;
    ctx.beginPath();
    ctx.moveTo(...parent);
    ctx.bezierCurveTo(middle, parent[1] - lift, middle, y - lift, x, y);
    ctx.strokeStyle = color("accent");
    ctx.globalAlpha = emphatic ? .9 : .48;
    ctx.lineWidth = emphatic ? 1.8 : 1.2;
    ctx.stroke();
  }
  ctx.globalAlpha = 1;

  for (const row of posts) {
    const [x, y] = points.get(row.id);
    if (row.id === selected || row.id === hovering) {
      ctx.beginPath();
      ctx.arc(x, y, 7.5, 0, 2 * Math.PI);
      ctx.fillStyle = color("selected");
      ctx.strokeStyle = color("accent");
      ctx.lineWidth = 1;
      ctx.fill();
      ctx.stroke();
    }
    ctx.fillStyle = color(["working", "blocked", "done"].includes(row.state) ? row.state : "muted");
    ctx.beginPath();
    if (row.state === "working") {
      ctx.moveTo(x, y - 4.5);
      ctx.lineTo(x + 4.5, y);
      ctx.lineTo(x, y + 4.5);
      ctx.lineTo(x - 4.5, y);
      ctx.closePath();
    } else if (row.state === "blocked") {
      ctx.rect(x - 3.5, y - 3.5, 7, 7);
    } else if (row.state === "done") {
      ctx.moveTo(x - 3.4, y);
      ctx.lineTo(x - 1, y + 2.4);
      ctx.lineTo(x + 4, y - 3);
    } else {
      ctx.arc(x, y, 3.5, 0, 2 * Math.PI);
    }
    if (row.state === "idle" || row.state === "done") {
      ctx.strokeStyle = ctx.fillStyle;
      ctx.lineWidth = 1.7;
      ctx.stroke();
    } else {
      ctx.fill();
    }
  }
}

function hit(event) {
  let candidate, nearest = 11;
  const points = positions();
  for (const row of posts) {
    const [x, y] = points.get(row.id);
    const distance = Math.hypot(x - event.offsetX, y - event.offsetY);
    if (distance < nearest) {
      candidate = row;
      nearest = distance;
    }
  }
  return candidate;
}

function updateDraft() {
  editor.style.height = "0";
  editor.style.height = editor.scrollHeight + "px";
  el("send").disabled = posting || !editor.value.trim();
}

function initializeTheme() {
  const theme = el("theme");
  theme.value = root.dataset.theme;
  if (!theme.value) theme.value = "auto";
  root.dataset.theme = theme.value;
  theme.addEventListener("change", () => {
    root.dataset.theme = theme.value;
    try {
      localStorage.setItem(themeKey, theme.value);
    } catch {
      // The current tab can still use an edition when storage is unavailable.
    }
    drawTrace();
  });
}

document.addEventListener("DOMContentLoaded", () => {
  feed = el("feed");
  editor = el("text");
  graph = el("graph");
  initializeTheme();

  el("join").addEventListener("submit", async event => {
    event.preventDefault();
    if (reading) return;
    token = el("token").value.trim();
    el("token").value = "";
    el("join-error").textContent = "";
    el("join-button").disabled = true;
    try {
      await read();
      pollTimer = setInterval(read, 2000);
    } catch (error) {
      token = "";
      el("join-error").textContent = error.message;
      el("token").focus();
    } finally {
      el("join-button").disabled = false;
    }
  });

  el("compose").addEventListener("submit", async event => {
    event.preventDefault();
    if (posting || !editor.value.trim()) return;
    const body = {text: editor.value, state: el("state").value, reply_to: replyingTo};
    const signature = JSON.stringify(body);
    if (signature !== retry?.signature) retry = {signature, key: crypto.randomUUID()};
    posting = true;
    updateDraft();
    el("error").textContent = "";
    try {
      await request("/v1/messages", {...body, key: retry.key});
      retry = undefined;
      if (editor.value === body.text && replyingTo === body.reply_to && el("state").value === body.state) {
        el("compose").reset();
        setReply(undefined, document.activeElement === editor || document.activeElement === el("send"));
      }
      await reading;
      await read();
      jumpToLatest();
    } catch (error) {
      el("error").textContent = error.message;
    } finally {
      posting = false;
      updateDraft();
    }
  });

  editor.addEventListener("input", updateDraft);
  editor.addEventListener("keydown", event => {
    if (event.key === "Enter" && (event.ctrlKey || event.metaKey) && !event.isComposing) {
      event.preventDefault();
      el("compose").requestSubmit();
    } else if (event.key === "Escape" && replyingTo) {
      event.stopPropagation();
      setReply();
    }
  });
  el("reply").lastElementChild.addEventListener("click", () => setReply());
  el("leave").addEventListener("click", () => {
    if (!editor.value || confirm("Discard this draft and leave?")) {
      clearInterval(pollTimer);
      location.reload();
    }
  });
  el("activity-toggle").addEventListener("click", () => {
    if (narrow.matches) narrowActivity = !narrowActivity;
    else desktopActivity = !desktopActivity;
    fit();
    if (narrow.matches && narrowActivity) el("back").focus();
  });
  el("back").addEventListener("click", () => {
    narrowActivity = false;
    fit();
    el("activity-toggle").focus();
  });
  el("latest").addEventListener("click", () => {
    jumpToLatest();
    feed.focus({preventScroll: true});
  });
  feed.addEventListener("scroll", () => {
    if (el("conversation").hidden) return;
    following = feed.scrollHeight - feed.scrollTop - feed.clientHeight < 24;
    if (following && unread) jumpToLatest();
  });
  document.addEventListener("click", event => {
    if (openMenu && !openMenu.contains(event.target)) closeMenu();
  });
  document.addEventListener("keydown", event => {
    if (event.key !== "Escape") return;
    if (openMenu) {
      openMenu.firstElementChild.focus();
      closeMenu();
    } else if (narrow.matches && narrowActivity) {
      el("back").click();
    }
  });

  graph.addEventListener("click", event => {
    const row = hit(event);
    if (row) {
      graph.focus();
      selectPost(row, true);
    }
  });
  graph.addEventListener("dblclick", event => {
    const row = hit(event);
    if (row) showMessage(row.id);
  });
  graph.addEventListener("pointermove", event => {
    const row = hit(event);
    if (hovering === row?.id) return;
    hovering = row?.id;
    graph.title = row ? row.name + " · " + row.instance + " · " + statusName(row.state) + "\n" + row.text : "";
    drawTrace();
  });
  graph.addEventListener("pointerleave", () => {
    hovering = undefined;
    graph.title = "";
    drawTrace();
  });
  graph.addEventListener("keydown", event => {
    const index = posts.findIndex(row => row.id === selected);
    const targets = {ArrowLeft: Math.max(0, index - 1), ArrowRight: Math.min(posts.length - 1, index + 1),
      Home: 0, End: posts.length - 1};
    if (event.key in targets && posts[targets[event.key]]) {
      event.preventDefault();
      selectPost(posts[targets[event.key]], true);
    } else if (event.key === "Enter" || event.key === " ") {
      event.preventDefault();
      showMessage(selected);
    }
  });
  el("show-post").addEventListener("click", () => showMessage(selected));
  narrow.addEventListener("change", fit);
  dark.addEventListener("change", drawTrace);
  new ResizeObserver(drawTrace).observe(graph);
  new ResizeObserver(() => {
    if (following && feed.clientHeight) jumpToLatest();
  }).observe(feed);
  updateDraft();
}, {once: true});
