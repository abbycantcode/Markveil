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
let desktopActivity = true, narrowActivity = false, expandedActivity = false;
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
  // Use the same CRC32 palette and paper folds as native board identities.
  const identityText = [person.source, person.name, person.instance].join("/");
  let sum = -1;
  for (const byte of new TextEncoder().encode(identityText)) {
    sum ^= byte;
    for (let bit = 0; bit < 8; bit++) sum = (sum >>> 1) ^ (sum & 1 ? 0xedb88320 : 0);
  }
  const key = ~sum;
  const fold = person.kind === "human" ? "human" : "fold-" + ((key >>> 16) % 6);
  const image = add(parent, "span", "", "avatar " + fold + " ink-" + ((key >>> 8) % 6));
  image.title = [person.name, person.instance, person.kind, person.source].join(" · ");
  image.setAttribute("aria-hidden", "true");
  for (let i = 0; i < 4; i++) add(image, "i");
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

function openReplies(parentId, name) {
  const dialog = el("replies");
  const list = el("responses");
  el("replies-title").textContent = "Replies to " + name + " on this page";
  list.replaceChildren();
  for (const row of rows) {
    if (row.reply_to !== parentId) continue;
    const item = button(list, "", () => {
      dialog.close();
      showMessage(row.id);
    });
    avatar(item, row);
    const body = add(item, "span");
    const by = add(body, "span", "", "by");
    add(by, "strong", row.name);
    add(by, "span", row.instance, "instance");
    add(by, "time", stamp(row.sent));
    add(body, "span", row.text, "excerpt");
  }
  dialog.showModal();
  list.scrollTop = 0;
}

function countReply({reply_to: parentId, reply_name: name}) {
  const parent = messageElements.get(parentId);
  if (!parent) return;
  const by = parent.querySelector(".by");
  let chip = by.querySelector(".reply-count");
  if (!chip) {
    chip = button(by, "", () => openReplies(parentId, name));
    chip.className = "reply-count";
    chip.setAttribute("aria-haspopup", "dialog");
    by.insertBefore(chip, by.querySelector("time"));
  }
  const count = Number(chip.textContent) + 1;
  chip.textContent = count;
  chip.title = "Show " + count + (count === 1 ? " reply to " : " replies to ") + name + " on this page";
  chip.setAttribute("aria-label", chip.title);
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
  add(by, "span", row.instance, "instance").title = sender;
  if (row.state) add(by, "span", statusName(row.state), "state " + row.state);
  const date = new Date(row.sent * 1000);
  const time = add(by, "time", stamp(row.sent));
  time.dateTime = date.toISOString();
  time.title = date.toLocaleString();
  if (row.reply_to) {
    countReply(row);
    const quoted = button(add(content, "blockquote"), "↳ ", () => showMessage(row.reply_to));
    add(quoted, "strong", row.reply_name);
    quoted.append("  " + row.reply_text);
    quoted.title = "Show message from " + row.reply_name + " · " + row.reply_instance;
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
  if (expandedActivity || narrow.matches) returnToChat();
  highlighted?.classList.remove("highlighted");
  highlighted = target;
  target.classList.add("highlighted");
  target.focus({preventScroll: true});
  target.scrollIntoView({block: "nearest", behavior: reducedMotion.matches ? "instant" : "smooth"});
}

function fit() {
  const showActivity = expandedActivity || (narrow.matches ? narrowActivity : desktopActivity);
  el("board").classList.toggle("activity-focus", expandedActivity);
  el("board").classList.toggle("activity-hidden", !showActivity);
  el("activity").hidden = !showActivity;
  el("divider").hidden = expandedActivity || !showActivity || narrow.matches;
  const wasHidden = el("conversation").hidden;
  el("conversation").hidden = expandedActivity || (narrow.matches && showActivity);
  el("expand-activity").hidden = expandedActivity;
  el("activity-title").textContent = (expandedActivity ? el("title").textContent + "  /  " : "") + "Team activity";
  el("trace-nav").hidden = !expandedActivity;
  el("activity-toggle").setAttribute("aria-expanded", String(showActivity));
  if (wasHidden && !el("conversation").hidden && following) jumpToLatest();
}

function returnToChat() {
  narrowActivity = false;
  if (expandedActivity) {
    expandedActivity = false;
    setTrace();
  }
  fit();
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
  for (const status of ["working", "blocked", "done"]) {
    const stat = add(counts, "div", "", "state " + status);
    const total = add(stat, "div", "", "stat-total");

    add(total, "strong", members.filter(member => member.state === status).length);
    add(stat, "small", statusName(status));
  }

  const roster = el("roster");
  const expanded = new Set([...roster.querySelectorAll("details[open]")].map(node => node.dataset.identity));
  const focused = document.activeElement?.closest(".member")?.dataset.identity;
  const names = new Map();
  for (const member of members) names.set(member.name, (names.get(member.name) || 0) + 1);
  roster.replaceChildren();
  const groups = new Map();
  for (const member of members) {
    if (!groups.has(member.team)) groups.set(member.team, []);
    groups.get(member.team).push(member);
  }
  for (const [name, entries] of groups) {
    add(roster, "h3", name || "Participants");
    for (const member of entries) {
      const item = add(roster, "details", "", "member");
      const id = identity(member);
      item.dataset.identity = id;
      item.open = expanded.has(id);
      const summary = add(item, "summary");
      avatar(summary, member);
      const content = add(summary, "div");
      const title = add(content, "div", "", "member-heading");
      add(title, "strong", member.name);
      if (member.state) add(title, "span", statusName(member.state), "state " + member.state);
      if (names.get(member.name) > 1) add(content, "p", member.instance + " · " + member.source, "member-meta");
      const task = member.task || member.text;
      add(content, "p", task, "member-text").title = task;
      const meta = add(item, "div", "", "member-details");
      add(meta, "p", [member.instance, member.kind, member.source].join(" · "), "member-meta");
      if (member.reply_to) add(meta, "p", "↳ " + member.reply_name + " · " + member.reply_instance, "member-meta");
      const count = member.total === 1 ? "1 post" : member.total + " posts";
      add(meta, "p", stamp(member.updated || member.sent) + " · " + count, "member-meta");
      if (focused === id) summary.focus({preventScroll: true});
    }
  }
}

function setTrace() {
  posts = rows.slice(expandedActivity ? -36 : -12);
  el("trace").hidden = !posts.length;
  graph.style.minWidth = expandedActivity ? (posts.length * 26 + 20) + "px" : "";
  if (!posts.length) return;
  el("activity-empty").hidden = true;
  const participants = new Map(posts.map(row => [identity(row), row]));
  lanes = [...participants.keys()];
  el("lanes").replaceChildren();
  for (const person of participants.values()) {
    const {source, name, instance} = person;
    const text = name + " · " + instance;
    const duplicate = [...participants.values()].filter(row => row.name === name && row.instance === instance).length > 1;
    const unique = [...participants.values()].filter(row => row.name === name).length === 1;
    const lane = add(el("lanes"), "div", "", "lane");
    lane.title = text + " · " + source;
    if (expandedActivity) {
      avatar(lane, person);
      const sender = add(lane, "div");
      add(sender, "strong", name);
      add(sender, "small", duplicate ? instance + " · " + source : instance);
    } else {
      lane.textContent = unique ? name : duplicate ? lane.title : text;
    }
  }
  const pinned = selectionPinned && posts.find(row => row.id === selected);
  selectPost(pinned || posts.at(-1), Boolean(pinned));
}

function selectPost(row, pin) {
  selectionPinned = pin;
  selected = row.id;
  el("post-index").textContent = "Post " + (posts.indexOf(row) + 1) + " of " + posts.length;
  el("detail-name").textContent = row.name;
  const current = lanes.indexOf(identity(row));
  [...el("lanes").children].forEach((node, i) => node.classList.toggle("current", i === current));
  el("detail-meta").textContent = [statusName(row.state), stamp(row.sent), row.instance, row.source].join(" · ");
  el("detail-reply").hidden = !row.reply_to;
  el("detail-reply").textContent = row.reply_to ? "↳ Reply to " + row.reply_name + " · " + row.reply_instance : "";
  el("detail-text").textContent = row.text;
  el("detail-text").title = row.text;
  graph.setAttribute("aria-label", "Recent messages and replies. Selected post from " + row.name);
  drawTrace();
  revealPost();
}

function positions() {
  const inset = expandedActivity ? 23 : 9;
  const space = Math.max(1, graph.clientWidth - 2 * inset);
  return new Map(posts.map((row, i) => [row.id, [
    inset + space * (posts.length > 1 ? i / (posts.length - 1) : .5),
    (lanes.indexOf(identity(row)) + .5) * graph.clientHeight / lanes.length
  ]]));
}

function revealPost() {
  if (!expandedActivity || !posts.length || !graph.clientWidth) return;
  const [x, y] = positions().get(selected);
  const box = el("trace-canvas"), grid = el("timeline");
  const half = graph.clientHeight / lanes.length / 2;
  if (x - 23 < box.scrollLeft) box.scrollLeft = x - 23;
  else if (x + 23 > box.scrollLeft + box.clientWidth) box.scrollLeft = x + 23 - box.clientWidth;
  if (y - half < grid.scrollTop) grid.scrollTop = y - half;
  else if (y + half > grid.scrollTop + grid.clientHeight) grid.scrollTop = y + half - grid.clientHeight;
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
  const points = positions();
  const laneHeight = height / lanes.length;
  if (points.has(selected)) {
    const [x, y] = points.get(selected);
    ctx.fillStyle = color("accent");
    ctx.globalAlpha = .08;
    ctx.fillRect(0, y - laneHeight * .4, width, laneHeight * .8);
    if (expandedActivity) {
      ctx.globalAlpha = .32;
      ctx.strokeStyle = color("accent");
      ctx.setLineDash([3, 4]);
      ctx.beginPath();
      ctx.moveTo(x, 0);
      ctx.lineTo(x, height);
      ctx.stroke();
    }
    ctx.globalAlpha = 1;
  }
  ctx.strokeStyle = color("strong-rule");
  ctx.setLineDash([1, 3]);
  ctx.lineWidth = 1;
  ctx.beginPath();
  for (let lane = 0; lane < lanes.length; lane++) {
    const y = (lane + .5) * laneHeight;
    ctx.moveTo(0, y);
    ctx.lineTo(width, y);
  }
  ctx.stroke();
  ctx.setLineDash([]);

  for (const row of posts) {
    const parent = points.get(row.reply_to);
    if (!parent) continue;
    const [x, y] = points.get(row.id);
    const middle = (parent[0] + x) / 2;
    const lift = parent[1] === y ? Math.min(expandedActivity ? 32 : 12, (x - parent[0]) / 2) : 0;
    const emphatic = row.id === selected || row.reply_to === selected;
    ctx.beginPath();
    ctx.moveTo(...parent);
    ctx.bezierCurveTo(middle, parent[1] - lift, middle, y - lift, x, y);
    ctx.strokeStyle = color(emphatic ? "accent" : "muted");
    ctx.globalAlpha = emphatic ? 1 : .62;
    ctx.lineWidth = emphatic ? (expandedActivity ? 2.8 : 1.8) : 1.3;
    ctx.stroke();
  }
  ctx.globalAlpha = 1;

  for (const row of posts) {
    const [x, y] = points.get(row.id);
    if (row.id === selected || row.id === hovering) {
      ctx.beginPath();
      ctx.arc(x, y, expandedActivity ? 13 : 7.5, 0, 2 * Math.PI);
      ctx.fillStyle = color("selected");
      ctx.strokeStyle = color("accent");
      ctx.lineWidth = 1;
      ctx.fill();
      ctx.stroke();
    }
    const ink = color(["working", "blocked", "done"].includes(row.state) ? row.state : "muted");
    const radius = expandedActivity ? 8 : Math.max(3.4, Math.min(5.5, (width - 18) / Math.max(1, posts.length - 1) * .35));
    ctx.save();
    ctx.translate(x, y);
    ctx.scale(radius, radius);
    ctx.beginPath();
    ctx.arc(0, 0, 1.17, 0, Math.PI * 2);
    ctx.fillStyle = color(expandedActivity ? "canvas" : "surface");
    ctx.fill();
    ctx.strokeStyle = ctx.fillStyle = ink;
    ctx.lineWidth = .29;
    ctx.beginPath();
    if (row.state === "done") {
      ctx.moveTo(-.92, -.06);
      ctx.lineTo(-.25, .61);
      ctx.lineTo(.95, -.68);
      ctx.stroke();
    } else if (["working", "blocked", "idle"].includes(row.state)) {
      ctx.arc(0, 0, .84, 0, Math.PI * 2);
      ctx.stroke();
      if (row.state === "working") {
        ctx.beginPath();
        ctx.moveTo(0, 0);
        ctx.arc(0, 0, .55, -.5 * Math.PI, .7 * Math.PI);
        ctx.fill();
      } else if (row.state === "blocked") {
        ctx.fillRect(-.48, -.14, .96, .28);
      }
    } else {
      ctx.arc(0, 0, .72, 0, Math.PI * 2);
      ctx.fill();
    }
    ctx.restore();
  }
}

function hit(event) {
  let candidate, nearest = expandedActivity ? 18 : 11;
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

function installActivityDivider() {
  const board = el("board"), divider = el("divider");
  const widthKey = "markveil.board.activityWidth";
  const minimum = 252;
  let preferred, drag, width, maximum;
  try {
    const saved = Number(localStorage.getItem(widthKey));
    if (saved >= minimum && saved <= 520) preferred = saved;
  } catch { /* Storage is optional. */ }

  function layout() {
    if (!board.clientWidth || narrow.matches) return;
    maximum = Math.max(minimum, Math.min(520, board.clientWidth - 444));
    const initial = Math.max(280, Math.min(354, board.clientWidth * .285));
    width = Math.round(Math.min(maximum, Math.max(minimum, preferred ?? initial)));
    board.style.setProperty("--activity-width", width + "px");
    divider.setAttribute("aria-valuemax", maximum);
    divider.setAttribute("aria-valuenow", width);
    divider.setAttribute("aria-valuetext", width + " pixels");
  }

  function remember() {
    try {
      if (preferred === undefined) localStorage.removeItem(widthKey);
      else localStorage.setItem(widthKey, preferred);
    } catch { /* Retain this window's width without storage. */ }
  }

  divider.addEventListener("pointerdown", event => {
    if (event.button || drag) return;
    layout();
    drag = {x: event.clientX, width, saved: preferred, pointer: event.pointerId};
    divider.setPointerCapture(event.pointerId);
    divider.focus();
    divider.classList.add("dragging");
    event.preventDefault();
  });
  divider.addEventListener("pointermove", event => {
    if (event.pointerId !== drag?.pointer) return;
    preferred = Math.round(Math.max(minimum, Math.min(maximum, drag.width + drag.x - event.clientX)));
    layout();
  });
  function finish(cancelled) {
    if (!drag) return;
    const start = drag;
    drag = undefined;
    divider.classList.remove("dragging");
    if (divider.hasPointerCapture(start.pointer)) divider.releasePointerCapture(start.pointer);
    if (cancelled) {
      preferred = start.saved;
      layout();
    } else remember();
  }
  divider.addEventListener("pointerup", () => finish(false));
  divider.addEventListener("lostpointercapture", () => finish(true));
  divider.addEventListener("dblclick", () => { preferred = undefined; layout(); remember(); });
  divider.addEventListener("keydown", event => {
    if (event.key === "Escape" && drag) {
      finish(true);
      event.preventDefault();
      return;
    }
    const step = event.shiftKey ? 1 : 12;
    const targets = {ArrowLeft: width + step, ArrowRight: width - step, Home: minimum, End: maximum};
    if (drag || !Object.hasOwn(targets, event.key)) return;
    event.preventDefault();
    preferred = Math.min(maximum, Math.max(minimum, targets[event.key]));
    layout();
    remember();
  });
  new ResizeObserver(layout).observe(board);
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
  installActivityDivider();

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
    if (expandedActivity) return returnToChat();
    if (narrow.matches) narrowActivity = !narrowActivity;
    else desktopActivity = !desktopActivity;
    fit();
    if (narrow.matches && narrowActivity) el("back").focus();
  });
  el("back").addEventListener("click", () => {
    returnToChat();
    el("activity-toggle").focus();
  });
  el("expand-activity").addEventListener("click", () => {
    expandedActivity = true;
    fit();
    setTrace();
    el("activity-content").scrollTop = 0;
    (posts.length ? graph : el("back")).focus({preventScroll: true});
  });
  for (const [id, delta] of [["previous-post", -1], ["next-post", 1]]) {
    el(id).addEventListener("click", () => {
      const index = posts.findIndex(row => row.id === selected);
      if (index >= 0) selectPost(posts[(index + posts.length + delta) % posts.length], true);
    });
  }
  el("close-replies").addEventListener("click", () => el("replies").close());
  el("replies").addEventListener("click", event => {
    if (event.target === el("replies")) el("replies").close();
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
    } else if (expandedActivity || (narrow.matches && narrowActivity)) {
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
  const traceSize = new ResizeObserver(() => {
    drawTrace();
    revealPost();
  });
  for (const part of [graph, el("trace-canvas"), el("timeline")]) traceSize.observe(part);
  new ResizeObserver(() => {
    if (following && feed.clientHeight) jumpToLatest();
  }).observe(feed);
  updateDraft();
}, {once: true});
