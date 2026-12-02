"use strict";
const tg = window.Telegram?.WebApp;
const screen = document.querySelector("#screen");
const notice = document.querySelector("#notice");
const secret = document.querySelector("#secret");
let invited = (new URLSearchParams(location.search).get("room") || "").toUpperCase();
let room = null, topics = [], snapshot = "", working = false, polling = false, epoch = 0;
let draft = null, draftRoom = "", joinDraft = invited;

let panel = "", editedName = "", selected = [], editingVote = false, starting = false;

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
  if (!room || room.code !== data.room?.code || room.token !== data.room?.token) {
    hideSecret();
    selected = [];
    if (panel !== "home" || room?.code !== data.room?.code) panel = "";
  }
  if (draftRoom !== data.room?.code || data.room?.phase !== "waiting") draft = null;
  draftRoom = data.room?.code || "";
  const previous = room;
  room = data.room;
  if (previous?.token !== room?.token) editingVote = false;
  if (previous?.phase === "voting" && room?.phase === "result") {
    notice.textContent = "";
    window.scrollTo(0, 0);
  }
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
      if (["topic","spies","rename"].includes(action)) {
        draft = null; panel = ""; snapshot = "";
      }
      if (action === "vote") {
        selected = []; editingVote = false; snapshot = "";
      }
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
    el("p",invited ? "Подключись к друзьям, чтобы получить свою роль." : "От 3 до 20 игроков. Ведущий выбирает тему и количество шпионов. Каждый играет со своего телефона."));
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
function openPanel(next) {
  panel = next;
  draft = null;
  notice.textContent = "";
  render();
}
function back() {
  if (secret.open) { hideSecret(); return; }
  if (panel) {openPanel(""); return;}
  if (!room) {
    if (invited || joinDraft) {
      invited = joinDraft = ""; history.replaceState(null,"",location.pathname); render();
    } else tg.close();
    return;
  }
  if (room.phase === "voting" && editingVote) {
    selected = []; editingVote = false; render(); return;
  }
  if (room.phase === "voting" && room.voted) {editVote(); return;}
  if (selected.length) {selected.pop(); render(); return;}
  if (room.host && room.phase !== "waiting") {
    const msg = room.phase === "voting" ? "Вернуться к обсуждению и очистить голоса?" : "Вернуться к настройкам лобби? Текущий раунд завершится.";
    if (window.confirm(msg)) act("rewind");
    return;
  }
  openPanel("home");
}
function footer() {
  screen.append(box("back-row",btn("← Назад", back, "secondary")));
}
async function startRound() {
  if (starting) return;
  starting = true;
  notice.textContent = ""; render();
  try {
    await api("start",{code:room.code,token:room.token});
  } catch (e) {notice.textContent = e.message;}
  finally {starting = false; await sync(); render();}
}
function settingsPanel() {
  if (panel === "name") {
    const input = el("input"); input.value = editedName; input.maxLength = 36;
    input.oninput = () => {editedName = input.value;};
    screen.append(el("h1","Моё имя"),...field("playerName","Имя в этом лобби",input),
      box("actions",btn("Сохранить имя",() => act("rename",{name:input.value}))));
  } else if (panel === "topic") {
    screen.append(el("h1","Тема раунда"),editor());
  } else {
    screen.append(el("h1","Количество шпионов"),el("p","Оставь хотя бы одного мирного игрока."));
    const options = Array.from({length:room.maxSpies},(_,i) => {
      const k = i+1;
      return btn((k === room.spyCount ? "✓ " : "") + k,() => act("spies",{count:k}),k === room.spyCount ? "" : "secondary");
    });
    screen.append(box("numbers",...options));
  }
  footer();
}
function editVote() {
  selected = [...room.myVote];
  editingVote = true;
  render();
}
function ballot() {
  const progress = el("progress");
  progress.max = room.members.length;
  progress.value = room.votes;
  progress.setAttribute("aria-label", "Проголосовали");
  screen.append(box("vote-progress", el("span","Проголосовали"), el("b",room.votes + " / " + progress.max), progress));
  if (room.voted && !editingVote) {
    const names = room.members.filter(m => room.myVote.includes(m.id)).map(displayName).join(", ");
    screen.append(box("brief", el("h2","Голос принят"), el("p","Твой выбор — " + names + "."),
      el("p","Итоги откроются, когда проголосуют все.")),
      box("actions", btn("Изменить голос", editVote, "secondary")));
    return;
  }

  const list = box("vote-choices");
  list.setAttribute("role","group");
  list.setAttribute("aria-label","Подозреваемые");
  const count = el("p");
  count.setAttribute("role","status");
  const submit = btn(editingVote ? "Сохранить голос" : "Подтвердить голос",
    () => act("vote", {targets:selected, replace:editingVote}));
  const candidates = room.members.filter(m => !m.me).map(m => {
    const node = btn("", () => {
      selected = selected.includes(m.id) ? selected.filter(id => id !== m.id) : [...selected, m.id];
      refreshChoices();
    }, "secondary vote-choice");
    node.id = "vote-" + m.id;
    const mark = el("span","", "vote-mark");
    mark.setAttribute("aria-hidden","true");
    node.append(el("span",displayName(m)), mark);
    list.append(node);
    return {id:m.id, node, mark};
  });
  function refreshChoices() {
    count.textContent = "Выбрано " + selected.length + " из " + room.spyCount;
    submit.disabled = selected.length !== room.spyCount;
    for (const {id,node,mark} of candidates) {
      const checked = selected.includes(id);
      node.setAttribute("aria-pressed", String(checked));
      node.disabled = !checked && selected.length === room.spyCount;
      mark.textContent = checked ? "✓" : "";
    }
  }
  refreshChoices();
  screen.append(count,list,box("actions",submit));
}
function voteResults() {
  const ranked = [...room.members].sort((a,b) => room.result.counts[b.id] - room.result.counts[a.id]);
  const list = el("ul", null, "vote-tally");
  for (const m of ranked) {
    const n = room.result.counts[m.id];
    const meter = el("meter");
    meter.max = room.votes;
    meter.value = n;
    meter.setAttribute("aria-label","Голосов за " + displayName(m));
    const label = box("tally-name",el("b",displayName(m)));
    if (room.result.spyIds.includes(m.id)) label.append(el("span","Шпион","pill"));
    const row = el("li");
    row.append(label,el("strong",n),meter);
    list.append(row);
  }
  return box("sheet",el("h2","Голоса по игрокам"),list);
}
function render() {
  const focusedVote = document.activeElement?.id.startsWith("vote-") ? document.activeElement.id : "";
  screen.replaceChildren();
  if (!room) {home(); footer(); return;}
  if (panel === "home") {
    screen.append(box("hero"),el("h1","Игровое лобби"),box("actions",btn("Вернуться в " + room.code,() => openPanel("")),btn("Выйти из лобби",leave,"secondary")));
    footer(); return;
  }
  if (panel) {settingsPanel(); return;}
  const phase = room.phase;
  const title = {waiting:"Лобби",loading:"Подбираем слово…",playing:"Кто здесь шпион?",voting:"Голосование",result:"Итоги раунда"};
  screen.append(box("roomline",el("b","ЛОББИ / " + room.code),btn("Выйти",leave,"subtle")),el("h1",title[phase]));
  if (invited && invited !== room.code) screen.append(el("p","Приглашение в " + invited + " ждёт. Чтобы перейти, выйди из текущего лобби."));
  if (phase === "waiting") {
    screen.append(box("pair",btn("Пригласить друзей",share),btn("Скопировать",copy,"secondary")),
      el("p","Тема: " + room.topic + " · Шпионов: " + room.spyCount));
    screen.append(box("actions",btn("Исправить моё имя",() => {
      editedName = room.members.find(m => m.me).name; openPanel("name");
    },"secondary")));
    if (room.host) {
      screen.append(box("pair",btn("Тема раунда",()=>openPanel("topic"),"secondary"),
        btn("Шпионов: " + room.spyCount,()=>openPanel("spies"),"secondary")));
      const start = btn(starting ? "Подбираем слово…" : "Начать раунд",startRound);
      start.disabled = starting || room.members.length < 3;
      screen.append(box("actions",start));
      if (room.members.length < 3) screen.append(el("p","Для старта нужно ещё игроков: " + (3-room.members.length) + "."));
    } else screen.append(el("p","Ведущий выбирает тему и запускает раунд."));
  } else if (phase === "loading") {
    screen.append(el("p","DeepSeek выбирает слово по теме «" + room.topic + "»."));
  } else if (phase === "playing") {
    screen.append(box("brief",el("small","РАУНД " + room.round),el("h2",room.topic),el("p","По очереди дайте ассоциацию к слову. После обсуждения выберите подозреваемых.")),
      box("actions",btn("Открыть мою роль",() => act("role"))));
    if (room.host) screen.append(box("actions",btn("Начать голосование",() => act("voting"),"secondary")));
  } else if (phase === "voting") {
    ballot();
    if (focusedVote) document.getElementById(focusedVote)?.focus({preventScroll:true});
  } else if (phase === "result") {
    screen.append(box("result",el("small","РАУНД " + room.round),el("h2",room.result.outcome),
      el("p",(room.spyCount === 1 ? "Шпион — " : "Шпионы — ") + room.result.spyIds.map(id => displayName(room.members.find(m => m.id === id))).join(", ") + ". Общее слово — " + room.result.word + ".")));
    screen.append(voteResults());
    if (room.host) screen.append(box("actions",btn("Ещё один раунд",() => act("again"))));
  }
  if (phase !== "voting" && phase !== "result") screen.append(roster());
  footer();
}
if (tg?.initData) {
  tg.ready(); tg.expand(); sync(); setInterval(sync,2200);
  document.addEventListener("visibilitychange", () => {if (document.hidden) hideSecret(); else sync();});
} else {
  screen.replaceChildren(box("hero"),el("h1","Every shpion"),el("p","Открой личный чат с ботом в Telegram и отправь /lobby. По приглашению друга нажми «Открыть лобби»."));
}
