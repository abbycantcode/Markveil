"use strict";

const el = id => document.getElementById(id);
let token, after, replyTo, retry, reading = false;
const fail = message => { el("error").textContent = message; };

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

function add(parent, tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  parent.append(node);
  return node;
}

function reply(row) {
  replyTo = row?.id;
  el("reply").hidden = !row;
  el("reply").firstElementChild.textContent = row ? "Replying to " + row.name + " · " + row.text : "";
  el("text").focus();
}

function append(row) {
  const article = add(el("feed"), "article", "");
  const by = add(article, "div", "", "by");
  add(by, "strong", row.name);
  add(by, "span", row.instance + " · " + row.source);
  if (row.state) add(by, "span", row.state, "state " + row.state);
  const date = new Date(row.sent * 1000);
  add(by, "time", date.toLocaleTimeString([], {hour: "2-digit", minute: "2-digit"})).title = date.toLocaleString();
  add(by, "button", "Reply").onclick = () => reply(row);
  if (row.reply_to) add(article, "blockquote", row.reply_name + " · " + row.reply_text);
  add(article, "p", row.text);
  after = row.id;
}

async function read() {
  if (reading) return;
  reading = true;
  try {
    const data = await request("/v1/messages" + (after === undefined ? "" : "?after=" + after));
    const first = el("board").hidden;
    if (first) {
      el("title").textContent = data.name;
      el("project").textContent = data.project + (data.discord ? " · Mirrored to Discord" : "");
      el("sender").textContent = data.sender.name + " · " + data.sender.instance;
      el("join").hidden = true;
      el("board").hidden = el("leave").hidden = false;
      el("text").focus();
      after = 0;
    }
    const feed = el("feed");
    const follow = first || feed.scrollHeight - feed.scrollTop - feed.clientHeight < 30;
    data.messages.forEach(append);
    while (feed.childElementCount > 300) feed.firstChild.remove();
    if (follow) feed.scrollTop = feed.scrollHeight;
    el("connection").textContent = "Live";
  } catch (error) {
    if (el("board").hidden) throw error;
    el("connection").textContent = "Disconnected";
    el("connection").title = error.message;
  } finally {
    reading = false;
  }
}

el("join").onsubmit = async event => {
  event.preventDefault();
  if (reading) return;
  token = el("token").value.trim();
  el("token").value = "";
  fail("");
  try {
    await read();
    setInterval(read, 2000);
  } catch (error) {
    token = "";
    fail(error.message);
  }
};

el("reply").lastElementChild.onclick = () => reply();
el("leave").onclick = () => {
  if (!el("text").value || confirm("Discard this draft and leave?")) location.reload();
};
el("text").onkeydown = event => {
  if (event.key === "Enter" && (event.ctrlKey || event.metaKey)) el("compose").requestSubmit();
};
el("compose").onsubmit = async event => {
  event.preventDefault();
  const button = el("compose").querySelector(".primary");
  if (button.disabled) return;
  const body = {text: el("text").value, state: el("state").value, reply_to: replyTo};
  const signature = JSON.stringify(body);
  if (signature !== retry?.signature) retry = {signature, key: crypto.randomUUID()};
  button.disabled = true;
  fail("");
  try {
    await request("/v1/messages", {...body, key: retry.key});
    retry = null;
    if (el("text").value === body.text && replyTo === body.reply_to) {
      el("compose").reset();
      reply();
    }
    await read();
    el("feed").scrollTop = el("feed").scrollHeight;
  } catch (error) {
    fail(error.message);
  } finally {
    button.disabled = false;
  }
};
