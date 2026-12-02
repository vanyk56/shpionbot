"use strict";
const tg = window.Telegram?.WebApp;
const screen = document.querySelector("#screen");
const notice = document.querySelector("#notice");
const secret = document.querySelector("#secret");
let invited = (new URLSearchParams(location.search).get("room") || "").toUpperCase();
let room = null, topics = [], snapshot = "", working = false, polling = false, epoch = 0;
let draft = null, draftRoom = "", joinDraft = invited;

function el(tag, text, cls) {
  const node = document.createElement(tag);
  if (text !== null && text !== undefined) node.textContent = text;
  if (cls) node.className = cls;
  return node;
}
function box(cls, ...children) {
  const node = el("div", null, cls);
  node.append(...children);
  return node;
}
function btn(label, click, cls) {
  const node = el("button", label, cls);
  node.type = "button";
  node.onclick = click;
  return node;
}
function field(id, label, input) {
  const title = el("label", label);
  title.htmlFor = id;
  input.id = id;
  return [title, input];
}
function hideSecret() {
  if (secret.open) secret.close();
  document.querySelector("#roleTitle").textContent = "";
  document.querySelector("#roleText").textContent = "";
}
document.querySelector("#hideRole").onclick = hideSecret;
secret.addEventListener("close", () => {
  document.querySelector("#roleTitle").textContent = "";
  document.querySelector("#roleText").textContent = "";
});
async function api(action, data = {}) {
  const res = await fetch("/api/" + action, {method:"POST", cache:"no-store",
    headers:{"Content-Type":"application/json","X-Telegram-Init-Data":tg.initData},
    body:JSON.stringify(data)});
  const json = await res.json();
  if (!res.ok) throw Error(json.error || "Не удалось обновить лобби.");
  return json;
}
function update(data) {
  const stamp = JSON.stringify(data);
  if (stamp === snapshot) return;
  if (!room || room.code !== data.room?.code || room.phase !== data.room?.phase || room.token !== data.room?.token) hideSecret();
  if (draftRoom !== data.room?.code || data.room?.phase !== "waiting") draft = null;
  draftRoom = data.room?.code || "";
  room = data.room;
  topics = data.topics;
  if (room?.code === invited) { invited = ""; history.replaceState(null, "", location.pathname + location.hash); }
  snapshot = stamp;
  render();
}
async function sync() {
  if (polling || working || document.hidden) return;
  polling = true;
  const started = epoch;
  try {
    const data = await api("state");
    if (started === epoch) update(data);
  } catch (e) { if (started === epoch) notice.textContent = e.message; }
  finally { polling = false; }
}
async function act(action, extra = {}) {
  if (working) return;
  working = true; epoch++;
  notice.textContent = "";
  screen.inert = true;
  let refresh = false;
  try {
    const data = await api(action, {code:room?.code, token:room?.token, ...extra});
    if (action === "role") {
      if (!document.hidden) {
        document.querySelector("#roleTitle").textContent = data.spy ? "Ты шпион" : data.word;
        document.querySelector("#roleText").textContent = data.spy ? "Слушай ассоциации и попробуй вычислить слово." : "Это общее слово мирных игроков. Дай ассоциацию, но не называй его.";
        secret.showModal();
      }
    } else {
      if (action === "topic") draft = null;
      update(data);
    }
  } catch (e) { notice.textContent = e.message; refresh = true; }
  finally { working = false; screen.inert = false; if (refresh) sync(); }
}
function home() {
  const input = el("input"); input.maxLength = 7; input.value = joinDraft;
  input.placeholder = "Код из 7 символов"; input.autocapitalize = "characters"; input.autocomplete = "off";
  input.oninput = () => {joinDraft = input.value;};
  const join = () => act("join", {code:input.value.trim()});
  input.onkeydown = e => {if (e.key === "Enter") join();};
  screen.append(box("hero"), el("h1",invited ? "Тебя пригласили" : "Игровое лобби"),
    el("p",invited ? "Подключись к друзьям, чтобы получить свою роль." : "Один шпион, одно слово и от 3 до 20 игроков. Каждый играет со своего телефона."));
  if (invited) screen.append(box("actions", btn("Войти в " + invited, () => act("join", {code:invited}))));
  screen.append(box("actions", btn("Создать лобби", () => act("create"), invited ? "secondary" : "")));
  const [label] = field("joinCode","Вход по коду",input);
  screen.append(box("sheet",label,box("join",input,btn("Войти",join,"secondary"))));
}
function editor() {
  const select = el("select");
  const custom = el("input"); custom.maxLength = 80; custom.placeholder = "Например, лут в Rust";
  const initial = draft || {choice:topics.includes(room.topic) ? room.topic : "#", text:room.topic};
  for (const name of [...topics, "#"]) {
    const opt = el("option", name === "#" ? "Своя тема…" : name); opt.value = name; select.append(opt);
  }
  select.value = initial.choice; custom.value = initial.text;
  const remember = () => { draft = {choice:select.value,text:custom.value}; custom.hidden = select.value !== "#"; };
  select.onchange = remember; custom.oninput = remember; custom.hidden = select.value !== "#";
  custom.setAttribute("aria-label","Своя тема");
  const save = btn("Сохранить тему",() => act("topic",{topic:select.value === "#" ? custom.value : select.value}),"secondary");
  const b = box("sheet", ...field("topic","Тема раунда",select),custom,save); b.id = "topicBox"; return b;
}
function displayName(m) {
  if (room.members.filter(p => p.name === m.name).length < 2) return m.name;
  return m.name + " · №" + (room.members.findIndex(p => p.id === m.id) + 1);
}
function roster() {
  const list = el("ul",null,"members");
  for (const m of room.members) {
    const li = el("li");
    const tag = [m.leader ? "Ведущий" : "",m.me ? "Ты" : ""].filter(Boolean).join(" · ");
    li.append(el("i",Array.from(m.name)[0]),el("b",displayName(m)),el("span",tag)); list.append(li);
  }
  return box("sheet",el("h2","Игроки · " + room.members.length + "/20"),list);
}
function share() {
  const url = "https://t.me/share/url?url=" + encodeURIComponent(room.invite) + "&text=" + encodeURIComponent("Сыграем в Every shpion? Вход в моё лобби.");
  tg.openTelegramLink(url);
}
async function copy() {
  try {await navigator.clipboard.writeText(room.invite); notice.textContent = "Приглашение скопировано.";}
  catch {window.prompt("Скопируй приглашение",room.invite);}
}
function leave() {
  const msg = room.phase === "waiting" ? "Выйти из лобби?" : "Выйти из лобби? Компания вернётся к выбору темы.";
  if (window.confirm(msg)) act("leave");
}
function render() {
  screen.replaceChildren();
  if (!room) {home(); return;}
  const phase = room.phase;
  const title = {waiting:"Лобби",loading:"Подбираем слово…",playing:"Кто здесь шпион?",voting:"Голосование",result:"Итоги раунда"};
  screen.append(box("roomline",el("b","ЛОББИ / " + room.code),btn("Выйти",leave,"subtle")),el("h1",title[phase]));
  if (invited && invited !== room.code) screen.append(el("p","Приглашение в " + invited + " ждёт. Чтобы перейти, выйди из текущего лобби."));
  if (phase === "waiting") {
    screen.append(box("pair",btn("Пригласить друзей",share),btn("Скопировать",copy,"secondary")),
      el("p","Выбранная тема: " + room.topic));
    if (room.host) {
      screen.append(editor());
      const start = btn("Начать раунд",() => {
        if (draft && (draft.choice === "#" ? draft.text : draft.choice) !== room.topic) {
          notice.textContent = "Сначала сохрани выбранную тему."; return;
        }
        screen.querySelector("h1").textContent = "Подбираем слово…"; snapshot = "";
        act("start");
      });
      start.disabled = room.members.length < 3;
      screen.append(box("actions",start));
      if (start.disabled) screen.append(el("p","Для старта нужно ещё игроков: " + (3-room.members.length) + "."));
    } else screen.append(el("p","Ведущий выбирает тему и запускает раунд."));
  } else if (phase === "loading") {
    screen.append(el("p","DeepSeek выбирает слово по теме «" + room.topic + "»."));
  } else if (phase === "playing") {
    screen.append(box("brief",el("small","РАУНД " + room.round),el("h2",room.topic),el("p","По очереди дайте ассоциацию к слову. После обсуждения выберите подозреваемого.")),
      box("actions",btn("Открыть мою роль",() => act("role"))));
    if (room.host) screen.append(box("actions",btn("Перейти к голосованию",() => act("voting"),"secondary")));
  } else if (phase === "voting") {
    screen.append(el("p",(room.voted ? "Голос принят. " : "Выбери, кого ты подозреваешь. ")+"Проголосовали: " + room.votes + " из " + room.members.length + "."));
    if (!room.voted) {
      const choices = room.members.filter(m => !m.me).map(m => btn(displayName(m),() => act("vote",{target:m.id}),"secondary candidate"));
      screen.append(box("actions",...choices));
    }
  } else if (phase === "result") {
    screen.append(box("result",el("small","РАУНД " + room.round),el("h2",room.result.outcome),
      el("p","Шпион — " + displayName(room.members.find(m => m.id === room.result.spyId)) + ". Общее слово — " + room.result.word + ".")));
    if (room.host) screen.append(box("actions",btn("Ещё один раунд",() => act("again"))));
  }
  screen.append(roster());
}
if (tg?.initData) {
  tg.ready(); tg.expand(); sync(); setInterval(sync,2200);
  document.addEventListener("visibilitychange", () => {if (document.hidden) hideSecret(); else sync();});
} else {
  screen.replaceChildren(box("hero"),el("h1","Every shpion"),el("p","Открой личный чат с ботом в Telegram и отправь /lobby. По приглашению друга нажми «Открыть лобби»."));
}
