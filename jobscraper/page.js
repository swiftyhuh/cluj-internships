// The page, as this app and the web app both show it. Each adds its own part in the script after this one: where the jobs and settings come
// from, where what you do is kept, and what else is on its page. That part has to define:
//   settings            your answers
//   canSave, store      if a job may be changed; keeps the change
//   saveTabs, nameTab   keep and name your own filters
//   drawTabs, openSetup, drawFacts, drawAlerts, drawTracking, openText, drawEnd, fill, noJobs, NOTHING   what it shows in its own way

const $ = s => document.querySelector(s);
function el(tag, props = {}, ...kids) {
  const e = Object.assign(document.createElement(tag), props);
  e.append(...kids.filter(k => k != null));
  return e;
}
const STATUS = {saved:"Saved", applied:"Applied", screen:"Recruiter screen", interview:"Interview", offer:"Offer",
                rejected:"Rejected", ghosted:"Ghosted", dropped:"Dropped"};
const ACTIVE = ["offer", "interview", "screen", "applied", "ghosted", "rejected", "dropped"];

const WAITING = ["applied", "screen", "interview"];  // you're waiting for their answer
const FOLLOW_UP = 10, GHOSTED = 45;  // days without an answer

const DAY = 864e5, HOUR = 36e5;
let today;
const days = d => Math.max(0, Math.round((today - new Date(d + "T00:00")) / DAY));
const date = (t = Date.now()) => new Date(t).toLocaleDateString("sv");  // YYYY-MM-DD
const stamp = (t = Date.now()) => new Date(t).toLocaleString("sv").replace(" ", "T");

// "New" = found since your last visit. Coming back after 4 hours starts a new visit; a reload doesn't.
// On the very first visit nothing is new yet, or New and For me would be the same list.
const visit = JSON.parse(localStorage.getItem("visit")) || {since: stamp(), last: Date.now(), first: true};
const VIEWS = [  // name, test, and how its count reads
  ["New", j => mine(j) && j.first_seen > visit.since, "new"],
  ["For me", mine, "for me"],
  ["Everything", j => !j.status && !never(j), "in all"],
  ["Saved", j => j.status === "saved", "saved"],
  ["Applications", j => ACTIVE.includes(j.status), "applied to"],
  ["Left out", j => !j.status && (never(j) || j.eligible !== "restricted" && why(j)), "left out"],
].map(([name, test, count]) => [name, j => !j.deleted && test(j), count]);
VIEWS.push(["Deleted", j => j.deleted > cleared, "deleted"]);
const tab = name => VIEWS.findIndex(v => v[0] === name);
// Clearing the trash only hides what was in it: a job we forgot would come back with the next scan.
let cleared = localStorage.getItem("cleared") || "";
// Section titles in the order they are shown. After the ones that ask for your skills, part-time: it has to fit next to university.
const MATCH = "Uses your skills", PAGES = "Pages to check", PART = "Part-time", NO_HOURS = "Hours not stated", FULL = "Full-time", LANGUAGE = "Needs another language", UNSURE = "Not clear if you can apply", MANY = "In several cities, check for Cluj",
      OLD = "Posted over a month ago", ELSEWHERE = "Only for people in other countries", NUDGE = "Time to follow up", SILENT = `No answer in ${GHOSTED} days, probably ghosted`, DELETED = "Latest deleted";
// Headings of the "Left out" tab, by why a job is there.
const LEFT = {"it's closed": "Closed", "its last day to apply has passed": "The last day to apply has passed", "it doesn't look like CS": "Doesn't look like computer science", "it's not in Cluj or remote": "On-site in another city or country", "it asks you to pay a fee": "Asks you to pay a fee"}, LEFT_OTHER = "Left out for another reason";
const RULED = Object.fromEntries(RULES.map(([, text, heading]) => [text, heading]));  // removed by an answer of yours
const SECTIONS = [MATCH, PART, NO_HOURS, FULL, PAGES, UNSURE, MANY, OLD, ...Object.values(RULED), ...Object.values(LEFT), LEFT_OTHER, ELSEWHERE, NUDGE, SILENT, ...ACTIVE.map(s => STATUS[s]), DELETED];
// New and For me count only the jobs you can surely apply to. The rest waits behind a button: it is never dropped.
const TO_CHECK = [PAGES, UNSURE, MANY, OLD], sure = j => !TO_CHECK.includes(j.section);
// Some companies post nearly the same job many times. Alike: same company, and one title says no more than the other
// ("Web Developer Intern", "Full Stack Web Development Trainee"). They share one row; key X shows them all.
const EMPTY_WORDS = new Set("intern interns internship internships trainee traineeship apprentice apprenticeship student working i ii iii iv m f d w x h for and the of in at a to with remote paid unpaid program programme summer winter spring fall autumn months month junior".split(" "));
function titleWords(title) {
  const words = title.toLowerCase().replace(/\([^)]*\)?/g, " ").match(/[\p{L}+#]+/gu) || [];
  return new Set(words.filter(w => !EMPTY_WORDS.has(w)).map(w => { for (let was; was !== w && w.length > 5;) { was = w; w = w.replace(/(?:ment|ing|ers?|s)$/, ""); } return w; }));
}
function alike(a, b) {
  const [few, many] = a.words.size < b.words.size ? [a.words, b.words] : [b.words, a.words];
  return few.size > 0 && (few.size > 1 || many.size === 1) && [...few].every(w => many.has(w));
}
function group(list) {  // first job of each group -> the others
  const groups = new Map(), firsts = Object.create(null);  // no names of its own: a company can be called Constructor
  for (const j of list) {
    const same = firsts[j.company.toLowerCase()] ??= [], first = j.company && !j.page && same.find(f => alike(f, j));
    if (first) groups.get(first).push(j);
    else { same.push(j); groups.set(j, []); }
  }
  return groups;
}
const lastWord = j => j.contact_on > j.applied_on ? j.contact_on : j.applied_on;  // applied, followed up or heard back
const waited = j => WAITING.includes(j.status) && lastWord(j) ? days(lastWord(j)) : 0;
const due = j => !j.deleted && waited(j) >= FOLLOW_UP;
function section(j) {
  if (j.deleted) return DELETED;
  if (due(j)) return waited(j) >= GHOSTED ? SILENT : NUDGE;
  if (ACTIVE.includes(j.status)) return STATUS[j.status];
  if (never(j) && !j.status) return LEFT[never(j)] || LEFT_OTHER;
  if (j.eligible === "restricted") return ELSEWHERE;
  if (!j.status && why(j)) return RULED[why(j)];
  if (j.langs.length) return LANGUAGE;
  if (!j.status && j.page) return PAGES;
  if (!j.status && j.posted && days(j.posted) > 30) return OLD;
  if (j.eligible === "unclear" || j.doubt) return UNSURE;
  if (j.many_cities) return MANY;
  if (j.asks.length) return MATCH;
  return j.time.includes("part") ? PART : j.time === "full-time" ? FULL : NO_HOURS;
}
// Only "what fits me best" has section titles; the others are one plain list. Jobs without the value go last.
const newest = k => (a, b) => (b[k] > a[k]) - (b[k] < a[k]);
const SORTS = {
  best: ["what fits me best", (a, b) => a.order - b.order || (when(b) > when(a)) - (when(b) < when(a))],
  posted: ["newest posted", newest("posted")],
  found: ["latest found", newest("first_seen")],
  company: ["company, A to Z", (a, b) => !texts(a, "company") - !texts(b, "company") || texts(a, "company").localeCompare(texts(b, "company"))],
};
let sort = SORTS[localStorage.getItem("sort")] ? localStorage.getItem("sort") : "best";
// The filters, in the order the sentence says them: words before the box, the box when nothing is picked, its values, and if it always shows.
const FILTERS = {
  mode: ["Work mode", "working", "on-site, hybrid or remote", {unknown: "in a way not stated"}],
  place: ["Location", "in", "any place", {"Not stated": "a place not stated", Anywhere: "a place marked Anywhere"}, true],
  time: ["Hours", "with", "any hours", {"part-time": "part-time hours", "full-time": "full-time hours", unknown: "hours not stated"}, true],
  areas: ["Area", "in", "any field", {}, true],
  tech: ["Technology", "using", "any technology"],
  langs: ["Other language", "speaking", "any language"],
  sources: ["Site", "found on", "any site"],
  posted: ["Posted", "posted", "at any time", {1: "in the last 24 hours", 3: "in the last 3 days", 7: "in the last week", 30: "in the last month"}, true],
};

let jobs = [], view = 0, shown = [], current = null, undos = [], picked = {}, more = false, unfolded = false, spread = new Set(), last = "", kept = [picked, {}], spot = {};  // last: the own filter pressed last; kept: the filters of the lists where you look for jobs, and of your own jobs; spot: the open job of each list

const TRACKED = ["status", "notes", "applied_on", "contact_on", "edits", "deleted"];
const snap = j => Object.fromEntries(TRACKED.map(k => [k, j[k]]));
const age = d => !d ? "" : days(d) === 0 ? "today" : days(d) < 60 ? days(d) + "d" : Math.round(days(d) / 30) + "mo";
const when = j => j.deleted ? j.deleted : ACTIVE.includes(j.status) ? lastWord(j) : j.posted;  // applications: how long you've been waiting
const names = new Intl.DisplayNames(["en"], {type:"region"});
const named = s => s.split(", ").map(c => /^[A-Z]{2}$/.test(c) ? names.of(c) : c).join(", ");  // DE -> Germany
// Double-click to rewrite: only for jobs you saved or applied to. The original stays, and comes back if you clear the text.
const canEdit = j => j.status === "saved" || ACTIVE.includes(j.status);
const original = {title: j => j.title, company: j => j.company || "Company not stated", where: j => where(j), description: j => j.description || ""};
const texts = (j, k, v) => j.edits[k] || v || original[k]?.(j) || "";
function field(tag, j, k, v) {
  const node = el(tag);
  node.dataset.k = k;
  fill(node, j, k, v);
  if (canEdit(j)) { node.classList.add("can"); node.title = "Double-click to change"; }
  node.ondblclick = e => canEdit(j) && !node.isContentEditable && edit(node, j, k, v, e);
  return node;
}
function edit(node, j, k, v, e) {
  if (k === "description") node.textContent = texts(j, k);  // without the highlighting
  const before = node.innerText.trim();
  node.contentEditable = "plaintext-only";
  node.focus({preventScroll: true});
  if (k === "description") {  // keep the cursor where you clicked
    const at = document.caretPositionFromPoint?.(e.clientX, e.clientY);
    if (at && node.contains(at.offsetNode)) getSelection().collapse(at.offsetNode, at.offset);
  }
  const done = keep => {
    node.onblur = node.onkeydown = null;
    const now = node.innerText.trim();
    node.removeAttribute("contenteditable");
    if (keep && now !== before) {
      const edits = {...j.edits, [k]: now};
      if (!now) delete edits[k];
      undos.push({j, before: {edits: j.edits}});
      store(j, {edits});
      toast(now ? "Changed" : "Back to the original", true);
    }
    // only the texts are redrawn, so a click that ended the edit still lands where you aimed
    const same = [node, ...j.row.querySelectorAll("[data-k]"), ...(current === j ? document.querySelectorAll("main [data-k]") : [])];
    for (const n of same) if (n.dataset.k === k) fill(n, j, k, v);
  };
  node.onblur = () => done(true);
  node.onkeydown = ev => {
    ev.stopPropagation();  // letters are text here, not shortcuts
    const enter = ev.key === "Enter" && (k !== "description" || ev.ctrlKey);
    if (!enter && ev.key !== "Escape") return;
    ev.preventDefault();
    done(enter);
    $("#list").focus({preventScroll: true});
  };
}

const TRASH_ICON = `<svg viewBox="0 0 24 24" width="17" height="17" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M4 7h16M9 7V4h6v3M6 7l1 13h10l1-13M10 11v5M14 11v5"/></svg>`;
const upper = s => s.replace(/^./, c => c.toUpperCase());
const where = j => upper([j.place !== "Not stated" && j.place, j.mode !== "unknown" && !(j.mode === "remote" && j.place === "Anywhere") && j.mode].filter(Boolean).join(", "));

function passes(j) {
  const words = $("#q").value.toLowerCase().split(/\s+/);
  return fits(j, picked) && words.every(w => j.search.includes(w));
}

const base = () => jobs.filter(VIEWS[view][1]);
function empty() {
  if (![0, tab("For me")].includes(view)) return EMPTY[VIEWS[view][0]];
  const open = jobs.filter(j => !j.status && !j.deleted && !never(j) && j.eligible !== "restricted");
  if (view === 0 && open.some(mine)) return visit.first ? "This is your first visit. Jobs found from now on show up here; the ones found so far are in For me." : EMPTY.New;
  const [n, text] = RULES.map(([ok, text]) => [open.filter(j => !ok(j)).length, text]).sort((a, b) => b[0] - a[0])[0];
  if (n) return `Nothing here now. Of your answers in Settings, this one removes the most jobs (${n}): ${text}.`;
}
// A row says in words why the job fits, or what to check first.
const and = list => list.join(", ").replace(/, ([^,]*)$/, " and $1");
function rowOf(j) {
  const age_ = age((sort === "found" ? j.first_seen : sort === "posted" ? j.posted : when(j)).slice(0, 10));
  const title = field("b", j, "title");
  if (pick(j)) title.classList.add("star");  // drawn by the style: the title can be edited
  if (j.page) return [title, el("div", {textContent: j.page.replace(", check if it's open", "")}), el("span", {className: "age", textContent: age_})];
  const place = texts(j, "where"), hours = j.time !== "unknown" && j.time;
  return [title, el("span", {className: "age", textContent: age_}),
    el("div", {}, field("span", j, "company"), place ? ", " : null, place ? field("span", j, "where") : null, hours ? ", " + hours : null),
    j.asks.length ? el("div", {className: "fits", textContent: `Asks for ${and(j.asks)}`})
      : null];
}
// A row is made again only when its job or the order changed.
function rowFor(j) {
  if (j.drawn === sort) return j.row;
  j.drawn = sort;
  j.row = el("div", {className: j.page ? "job page" : "job", id: "job-" + j.n, role: "option", onclick: () => { const other = j !== current; select(j, true); if (other) fadeIn(); }}, ...rowOf(j));
  j.row.ariaLabel = [pick(j) && "Worth applying", texts(j, "title"), texts(j, "company"), texts(j, "where"), j.asks.length && `asks for ${and(j.asks)}`, j.section].filter(Boolean).join(", ");  // Chrome gives rows out of view no name of their own
  return j.row;
}
// Press a heading and its jobs fold away, in this list, until you press it again. Kept in this browser.
const folded = new Set(JSON.parse(localStorage.getItem("folded")));
const foldName = part => `${VIEWS[view][0]}: ${part}`;
const isFolded = part => sort === "best" && folded.has(foldName(part));
const heading = (part, size) => el("h2", {role: "presentation", className: part === NUDGE ? "act" : ""},
  el("button", {ariaExpanded: !isFolded(part), title: isFolded(part) ? "Show these jobs" : "Fold these jobs away", onclick: e => fold(part, e.currentTarget)}, part, el("span", {textContent: size})));
function fold(part, button) {
  const name = foldName(part), top = button.getBoundingClientRect().top, at = shown.findIndex(j => j.section === part);
  if (current?.section === part) current = shown.slice(at).find(j => j.section !== part) || shown[at - 1] || null;  // its job goes too: on to the next one
  folded.delete(name) || folded.add(name);
  localStorage.setItem("folded", JSON.stringify([...folded]));
  render();
  const order = SECTIONS.indexOf(part), next = shown.findIndex(j => j.order > order);
  drawTo((next < 0 ? shown.length : next) + 20);
  const now = [...document.querySelectorAll("#list h2 button")].find(b => b.firstChild.textContent === part);
  $("#list").scrollTop += now.getBoundingClientRect().top - top;  // what you pressed stays under the mouse
  now.focus({preventScroll: true});
}
// "Everything" has 1700 rows and you see 8: only the first ones are in the page, and more come before you reach the end.
const FIRST = 20;
let drawTo = () => {};
function moreRows(room, count) {  // when less than this many pixels are left below
  const list = $("#list");
  if (list.clientHeight && list.scrollHeight - list.scrollTop - list.clientHeight < room) drawTo(list.querySelectorAll(".job").length + count);
}
$("#list").addEventListener("scroll", () => moreRows(1500, 100), {passive: true});
addEventListener("resize", () => moreRows(100, 40));
function render() {
  const inView = base();
  const finding = view <= tab("For me"), all = inView.filter(passes).sort(SORTS[sort][1]);
  const fit = finding ? all.filter(sure) : all, rest = finding ? all.filter(j => !sure(j)) : [];
  const groups = new Map(view <= tab("Everything") ? [...group(fit), ...(unfolded ? group(rest) : [])] : all.map(j => [j, []]));
  const firstOf = new Map([...groups].flatMap(([first, others]) => others.map(j => [j, first])));
  shown = [...groups].flatMap(([first, others]) => isFolded(first.section) ? [] : spread.has(first.key) ? [first, ...others] : [first]);
  const total = finding ? inView.filter(sure).length : inView.length;
  const counts = VIEWS.map(([, test], i) => jobs.filter(j => test(j) && (i > tab("For me") || sure(j))).length);
  localStorage.setItem("counts", JSON.stringify(counts));
  drawTabs(counts);

  $("#count").replaceChildren(el("span", {textContent: fit.length}), (fit.length < total ? ` of ${total} ` : " ") + VIEWS[view][2]);
  $("#rest").hidden = !rest.length;
  $("#rest").ariaExpanded = unfolded;
  $("#rest").firstChild.textContent = unfolded ? `Hide the ${rest.length} to check first` : `${rest.length} more to check first`;
  $("#list [aria-selected=true]")?.setAttribute("aria-selected", "false");  // the rows are used again
  drawOwn();
  const list = [], sizes = Object.groupBy([...groups.keys()], j => j.section);
  const parts = sort === "best" ? Object.keys(sizes) : [];  // the headings still to draw; a folded one has no rows, only its heading
  let drawn = 0;
  const headsTo = part => { while (parts.length) { const next = parts.shift(); list.push(heading(next, sizes[next].length)); if (next === part) break; } };
  const rowsTo = end => {  // the rows from the last drawn one to this one
    for (const j of shown.slice(drawn, end)) {
      const others = groups.get(j);
      if (others && parts.includes(j.section)) headsTo(j.section);
      const row = rowFor(j);
      row.querySelector(".like")?.remove();
      row.classList.toggle("other", !others);
      if (others?.length) row.append(el("div", {className: "like", onclick: e => { e.stopPropagation(); select(j); spreadOut(); }}, spread.has(j.key) ? `hide the ${others.length} like it` : `and ${others.length} more like it`, el("kbd", {ariaHidden: "true", textContent: "X"})));
      row.ariaPosInSet = ++drawn;
      row.ariaSetSize = shown.length;
      list.push(row);
    }
    if (drawn === shown.length) headsTo();
    return list.splice(0);
  };
  drawTo = end => { if (drawn < Math.min(end, shown.length)) $("#list").append(...rowsTo(end)); };
  list.push(...rowsTo(Math.max(FIRST, shown.indexOf(current) + 20)));
  if (!list.length) list.push(!jobs.length ? noJobs() : rest.length ? el("p", {className: "empty", textContent: "No job here is sure to fit. The ones below may, if you check them first."}) : el("p", {className: "empty"}, inView.length ? "Nothing matches your search and filters. " : empty() || NOTHING,
                                 inView.length ? el("button", {textContent: "Clear them", onclick: () => { for (const k in picked) delete picked[k]; $("#q").value = ""; renderFilters(); render(); toList(); }}) : null));
  const from = byMouse && places();
  $("#list").replaceChildren(...list);
  select(shown.includes(current) ? current : firstOf.get(current) || shown[0] || null);
  moreRows(100, 40);  // a very tall screen
  if (from) glide(from);
}

// After a click that takes a job out of the list, the others slide into the gap instead of jumping.
let byMouse = false;
// A filter box opened with the mouse: once it closes, the keys work on the jobs again. From the keyboard you stay, to pick the next one.
let clicked = null;
addEventListener("pointerdown", e => {
  const box = e.target.closest?.("#say select");
  if (clicked && !box) setTimeout(() => document.activeElement.matches("body, #say select") && toList());
  clicked = box;
}, true);
addEventListener("click", e => e.detail > 0 && e.target.closest?.("#say option") && setTimeout(toList), true);
addEventListener("click", e => byMouse = e.detail > 0 && !!e.target.closest(".actions, #ask, #toast"), true);
addEventListener("keydown", () => byMouse = false, true);
const noMotion = matchMedia("(prefers-reduced-motion: reduce)");
const still = () => noMotion.matches || settings.motion === false;
// A clicked job's text rises into place (a fade alone was too quick to see); moving with the arrow keys stays instant.
function fadeIn() {
  if (!still()) for (const part of $("main").children) part.animate({opacity: [0, 1], transform: ["translateY(14px)", "none"]}, {duration: 300, easing: "cubic-bezier(.23, 1, .32, 1)"});
}

// A new list slides in from its side, blurred and a little stretched along its path, and sharpens as it slows down.
// Only transform, filter and opacity change, so the graphics card does it: redrawing the text in every frame was slow.
// Scrolling never blurs: you read while you scroll.
function slideIn(side) {  // side: 1 = from the right, -1 = from the left
  if (!still()) for (const box of document.querySelectorAll("#list, main, .slides")) {
    box.style.willChange = "transform, filter, opacity";  // so it is drawn once and then only moved
    const move = box.animate({transform: [`translateX(${side * 110}px) scaleX(1.08)`, "none"], filter: ["blur(7px)", "blur(0)"], opacity: [.2, 1]}, {duration: 320, easing: "cubic-bezier(.23, 1, .32, 1)"});
    move.onfinish = move.oncancel = () => { if (!box.getAnimations().length) box.style.willChange = ""; };
  }
}

const nameOf = row => row.id || row.textContent;
const places = () => new Map([...$("#list").children].map(row => [nameOf(row), row.getBoundingClientRect().top]));
function glide(from) {
  byMouse = false;
  if (still()) return;
  const {top, bottom} = $("#list").getBoundingClientRect();
  const moves = [...$("#list").children].map(row => [row, from.get(nameOf(row)), row.getBoundingClientRect().top])
    .filter(([, was, now]) => was != null && was !== now && now < bottom && now > top - 100 && Math.abs(was - now) < 300);
  for (const [row, was, now] of moves) {
    row.animate([{transform: `translateY(${was - now}px)`}, {transform: "none"}], {duration: 300, easing: "cubic-bezier(.23, 1, .32, 1)"});
  }
}
const EMPTY = {New: "Nothing new since your last visit.", Saved: "Press S on an internship to save it here.", Applications: "Press A on an internship once you've applied.", "Left out": "Nothing was left out.", Deleted: "Jobs you delete end up here."};

// "Cluj or remote": what your answer in Settings already leaves in New and For me. Not next to "working remote".
function myPlaces() {
  const places = settings.places || [], away = places.includes("anywhere");
  return view <= tab("For me") && !picked.mode && places.length - away ? (away ? "Cluj or remote" : "Cluj") : "any place";
}
function renderFilters() {
  const inView = base();
  $("#filters").replaceChildren(...Object.entries(FILTERS).map(([k, [label, lead, any, says = {}, always]]) => {
    const n = {};
    if (k === "posted") for (const d in says) n[d] = "";
    else for (const j of inView) for (const v of values(j, k)) n[v] = (n[v] || 0) + 1;
    if (picked[k]) n[picked[k]] ??= 0;  // a picked filter stays, even when no job has it here
    const options = Object.entries(n).sort((a, b) => b[1] - a[1]);
    const s = el("select", {ariaLabel: label, className: picked[k] ? "on" : ""}, el("button", {}, el("selectedcontent")), new Option(k === "place" ? myPlaces() : any, ""),
                 ...options.map(([v, c]) => { const o = el("option", {value: v, selected: v === picked[k]}, says[v] || v, c ? el("span", {textContent: ` (${c})`}) : null); return o; }));
    s.onchange = () => { s.value ? picked[k] = s.value : delete picked[k]; s.className = s.value ? "on" : ""; $("#filters select[aria-label=Location]").options[0].text = myPlaces(); render(); };
    return el("span", {hidden: !(always || more || picked[k])}, lead + " ", s, ", ");
  }));
  $("#more").replaceChildren(more ? "Fewer filters" : "More filters", el("kbd", {ariaHidden: "true", textContent: "F"}));
  $("#more").ariaExpanded = more;
}

// Many sites fill in a date a year away when there is no real deadline: only a near one means something.
const soon = d => d && new Date(d + "T00:00") - today < 60 * DAY;
const deadline = d => new Date(d + "T00:00").toLocaleDateString("en-GB", {day: "numeric", month: "long"}) + (new Date(d + "T00:00") < today ? ", already passed" : "");

// Your own filters (settings.tabs): one press puts all of its filters on in the open list, another takes them off.
const isOn = t => Object.entries(t.filters).every(([k, v]) => picked[k] === v);
const same = (a, b) => Object.keys(a).length === Object.keys(b).length && Object.entries(a).every(([k, v]) => b[k] === v);
function pressOwn(t) {
  if (!t) return;
  if (isOn(t)) for (const k in t.filters) delete picked[k];
  else Object.assign(picked, t.filters);
  last = t.name;
  renderFilters();
  render();
  toList();
}
function drawOwn() {
  $("#ownh").hidden = !settings.tabs.length;
  const button = (text, onclick) => el("button", {onclick}, text);
  $("#own").replaceChildren(...settings.tabs.map((t, i) => {
    const b = el("button", {title: i < 4 ? `Key ${(i + 7) % 10}` : "", onclick: () => pressOwn(t)}, t.name);
    b.setAttribute("aria-pressed", isOn(t));
    return b;
  }));
  const now = {...picked}, own = settings.tabs.find(t => t.name === last) || settings.tabs.find(isOn), some = Object.keys(now).length;
  const known = same(now, Object.assign({}, ...settings.tabs.filter(isOn).map(t => t.filters)));  // only own filters are on: nothing to save
  const others = change => tabs => tabs.flatMap(t => t.name === own.name ? change(t) : [t]);
  $("#tabkeys").replaceChildren(...[
    some && !known && button("Save these filters", () => nameTab("Save these filters", "", name => tabs => [...tabs, {name, filters: now}])),
    ...(more && own ? [some && !same(now, own.filters) && button(`Change ${own.name} to these`, () => saveTabs(others(t => [{...t, filters: now}]), `${own.name} changed`)),
      button(`Rename ${own.name}`, () => nameTab(`Rename ${own.name}`, own.name, name => others(t => [{...t, name}]))),
      button(`Delete ${own.name}`, () => saveTabs(others(() => []), `Filter deleted: ${own.name}`))] : [])].filter(Boolean));
}
// Takes back only the filter that changed: another window may have saved others since.
function backFrom(before, tabs) {
  const not = list => t => !list.some(x => JSON.stringify(x) === JSON.stringify(t));
  const old = before.find(not(tabs)), now = tabs.find(not(before)), at = before.indexOf(old);
  if (!old && !now) return list => list;
  return list => now ? list.flatMap(t => t.name !== now.name ? [t] : old ? [old] : [])
    : list.some(t => t.name === old.name) ? list : [...list.slice(0, at), old, ...list.slice(at)];
}
// The Settings tab.
const PLACES = {"on-site": "Cluj, on-site", hybrid: "Cluj, hybrid", remote: "Cluj, remote", anywhere: "Remote, from anywhere open to people in Romania"};
const HOURS_ASKED = {"": "Part-time and full-time", "part-time": "Part-time only", "full-time": "Full-time only"};
function closeSetup() { $("#setup").hidden = true; document.body.classList.remove("setup"); $("#gear")?.removeAttribute("aria-current"); }
function select(j, open) {
  if (j !== asking) closeAsk();
  visit.last = Date.now();  // you're here, so the visit goes on
  current?.row?.setAttribute("aria-selected", "false");
  current = j;
  if (open) reading(true);
  $("#panel").hidden = !j;
  if (!j) { reading(false); return $("main").replaceChildren(); }
  drawTo(shown.indexOf(j) + 20);
  j.row.setAttribute("aria-selected", "true");
  j.row.scrollIntoView({block: "nearest"});
  $("#list").setAttribute("aria-activedescendant", j.row.id);

  $("main").replaceChildren(...[
    el("button", {id: "back", onclick: closeJob}, "Back to list"),
    field("h1", j, "title"), j.page ? el("p", {id: "company", textContent: upper(j.page)}) : Object.assign(field("p", j, "company"), {id: "company"}),
    drawFacts(j), ...drawAlerts(j), drawActions(j), drawTracking(j), drawEnd(j)].filter(Boolean));
  $("main").scrollTop = 0;
}
// The parts of an open job, from top to bottom.
const ago = d => days(d) === 0 ? "today" : days(d) === 1 ? "yesterday" : days(d) + " days ago";
const awaiting = j => WAITING.includes(j.status) && lastWord(j);
function drawActions(j) {
  const link = el("a", {target: "_blank", rel: "noopener noreferrer"}, openText(j), el("kbd", {ariaHidden: "true", textContent: "O"}));
  if (/^https?:/.test(j.url)) link.href = j.url;
  link.onclick = () => opened = {j, at: Date.now()};
  link.onauxclick = e => { if (e.button === 1) link.onclick(); };  // middle click opens it too
  const act = (status, text, key) => {
    const b = keyButton(text, key, () => mark(status));
    b.setAttribute("aria-pressed", j.status === status);
    return b;
  };
  return el("div", {className: "actions"}, link.href ? link : null,
      ...(j.deleted ? [keyButton("Restore", "D", bin), keyButton("Clear all", "C", clearTrash)] : [...(awaiting(j) ? [keyButton("Followed up", "C", followUp), act("ghosted", "Ghosted", "G"), act("rejected", "Rejected", "R")]
                  : [act("saved", "Save", "S"), act("applied", "Applied", "A")]), keyButton("Delete", "D", bin)]));
}
function toast(text, canUndo) {
  $("#toast span").textContent = text;
  $("#toast button").hidden = !canUndo;
  $("#toast").hidden = false;
  clearTimeout(toast.t);
  toast.t = setTimeout(() => $("#toast").hidden = true, 6000);
}
function mark(status, exact) {
  const j = current;
  if (!j || !canSave(status)) return;
  if (!exact && j.status === status) status = "";  // pressing the same key again takes it back
  const change = {status};
  if (status === "applied" && !j.applied_on) change.applied_on = date();
  if (["", "saved"].includes(status)) change.applied_on = change.contact_on = "";  // or applying later would start with the old date
  if (["screen", "interview"].includes(status) && status !== j.status) change.contact_on = date();  // they answered: wait anew
  apply(change, status ? STATUS[status] : "Not tracked", exact);
}
const bin = () => current && apply({deleted: current.deleted ? "" : stamp()}, current.deleted ? "Restored" : "Deleted");
function clearTrash() {
  const n = jobs.filter(VIEWS[tab("Deleted")][1]).length;
  undos.push({cleared});
  localStorage.setItem("cleared", cleared = stamp());
  render();
  toList();
  toast(`Trash cleared: ${n} job${n === 1 ? "" : "s"}`, true);
}
const followUp = () => apply({contact_on: date()}, "Followed up");
// Save a change to the current job and move on to the next one if this one left its group.
function apply(change, what, stay) {
  if (!canSave()) return;
  const j = current, was = j.section, next = shown[shown.indexOf(j) + 1] || shown[shown.indexOf(j) - 1];
  undos.push({j, before: Object.fromEntries(Object.keys(change).map(k => [k, j[k]]))});  // only this: a note written since stays
  store(j, change);
  if (next && (!VIEWS[view][1](j) || (!stay && j.section !== was))) current = next;
  render();
  toList();  // the pressed button is gone
  toast(`${what}: ${texts(j, "title")}`, true);
}

// You opened a posting and came back: ask what you did, so the list never goes out of date.
let opened = null, asking = null;
const keyButton = (text, key, onclick) => el("button", {onclick}, text, el("kbd", {ariaHidden: "true", textContent: key}));
function closeAsk() { if (asking) toList(); asking = null; $("#ask").hidden = true; }
function askAbout() {
  const j = jobs.find(x => x.key === opened.j.key) || opened.j;  // the list may have been loaded again since
  opened = null;
  if (!shown.includes(j) || j.deleted || ACTIVE.includes(j.status)) return;
  asking = j;
  select(j);
  $("#toast").hidden = true;
  $("#askq").textContent = `Did you apply to ${texts(j, "company")}?`;
  $("#ask .keys").replaceChildren(...[keyButton("Applied", "A", () => mark("applied")), j.status !== "saved" && keyButton("Save for later", "S", () => mark("saved")),
                                      keyButton("Delete", "D", bin), keyButton("Not yet", "Esc", closeAsk)].filter(Boolean));
  $("#ask").hidden = false;
  $("#ask").focus();  // so it is read out; the keys work from anywhere
}
// U again takes back the step before, as far as the page has been open.
function takeBack() {
  if (!canSave()) return;
  const step = undos.pop();
  if (!step) return toast("Nothing more to take back");
  if (step.tabs) return saveTabs(step.tabs, "Taken back", true);
  let what = "trash cleared";
  if (step.j) {
    const j = jobs.find(x => x.key === step.j.key) || step.j;  // the list may have been loaded again since
    store(j, step.before);
    current = j;
    what = texts(j, "title");
  } else localStorage.setItem("cleared", cleared = step.cleared);
  render();
  toList();
  toast(`Taken back: ${what}`, undos.length);
}
function go(i, atOnce) {
  const side = Math.sign(i - view);
  closeSetup();
  $("#list").scrollTop = 0;  // now, while nothing has changed: later the browser would have to lay out everything once more
  spot[view] = current;
  view = i;
  picked = kept[+["Saved", "Applications", "Deleted"].includes(VIEWS[i][0])];
  current = spot[i];
  reading(false);
  if (inAddress() !== i) history.pushState(null, "", `#${i + 1}`);
  renderFilters();
  render();
  $("#list").focus({preventScroll: true});
  if (side && !atOnce) slideIn(side);
}
function tidy(j) {
  j.drawn = null;
  j.asks = match(j);  // your skills it asks for
  j.doubt = mine(j) && j.eligible === "yes" && !j.many_cities && !canApply(j);  // something in the text may rule you out
  j.section = section(j);
  j.order = SECTIONS.indexOf(j.section);
  j.words = titleWords(j.title);
  j.search = [j.title, j.page, j.company, j.location, j.place, j.region, ...j.tech, ...j.areas, ...Object.values(j.edits)].join(" ").toLowerCase();
}
// A job as the page uses it, with what you did with it.
function prepare(job, n) {
  const j = {status: "", notes: "", applied_on: "", contact_on: "", edits: {}, deleted: "", ...job, n, place: named(job.place), region: named(job.region)};
  // A company's own internship page, watched by the scan (companies.py): it isn't a job, so the company is its title.
  const [, page] = j.title.match(/^Software internship page, (.+)/) || [];
  if (page) { j.page = page.startsWith("new text") ? `internship page, ${page}` : "internship page, check if it's open"; j.title = j.company || "Company not stated"; }
  j.langs = j.langs.filter(l => !settings.langs.includes(l));
  j.title = j.title.replace(/\p{Extended_Pictographic}\uFE0F?\s*/gu, "");
  tidy(j);
  return j;
}

$("#q").oninput = render;
$("#sort").append(el("button", {}, el("selectedcontent")), ...Object.entries(SORTS).map(([k, [name]]) => new Option(name, k, false, k === sort)));
$("#sort").onchange = e => {
  localStorage.setItem("sort", sort = e.target.value);
  current = null;
  render();
  $("#list").scrollTop = 0;
  $("#list").focus({preventScroll: true});  // so the arrow keys move through jobs again
};
$("#toast button").onclick = takeBack;
function spreadOut() {
  const row = current?.row.querySelector(".like") ? current : shown.slice(0, shown.indexOf(current)).findLast(j => j.row.querySelector(".like"));
  if (!row || row !== current && !current.row.classList.contains("other")) return;
  spread.has(row.key) ? spread.delete(row.key) : spread.add(row.key);
  current = row;
  render();
  toList();
}
// Open: go to the first job to check. Closed: render() goes back to a sure one.
function toggleRest() {
  if ($("#rest").hidden) return;
  unfolded = !unfolded;
  if (unfolded) reading(false);
  render();
  const first = unfolded && shown.find(j => !sure(j));
  if (first) { select(first); (first.row.previousElementSibling || first.row).scrollIntoView({block: "start"}); }
  else if (unfolded) { drawTo(shown.length); $("#list").scrollTop = $("#list").scrollHeight; }  // all folded: their headings
  toList();
}
$("#rest").onclick = toggleRest;
const toList = () => $(document.body.classList.contains("reading") && innerWidth <= 1080 ? "main" : "#list").focus({preventScroll: true});  // in half a window the open job covers the list
// Enter and Escape: into the job's text (where Space and Page Down scroll) and back. In a half-screen window only one of the two is in view.
function openJob() {
  if (!current) return;
  reading(true);
  $("main").focus({preventScroll: true});
}
function closeJob() {
  if (history.state === "reading") return history.back();
  reading(false);
  current?.row.scrollIntoView({block: "nearest"});
  toList();
}
// On a phone and in half a window the open job covers the list, so there Back closes it. Otherwise Back goes to the list you had open before.
function reading(on) {
  if (on === document.body.classList.contains("reading")) return;
  document.body.classList.toggle("reading", on);
  if (on && innerWidth <= 1080) history.pushState("reading", "");
  else if (!on && history.state === "reading") history.replaceState(null, "");
}
const inAddress = () => VIEWS[location.hash.slice(1) - 1] ? location.hash.slice(1) - 1 : null;
addEventListener("popstate", () => {
  const i = inAddress();
  if (i === null) return;
  if (i !== view || !$("#setup").hidden) go(i, true);
  else if (history.state !== "reading") closeJob();
  else if (current) document.body.classList.add("reading");  // Forward
});
function showMore(on) {
  more = on;
  renderFilters();
  drawOwn();
}
function openFilters() {
  reading(false);
  showMore(true);
  $("#filters select").focus();
}
$("#more").onclick = () => showMore(!more);
function openSort() {
  reading(false);
  $("#sort").focus();
  $("#sort").showPicker();
}
// The boxes in the sentence: arrows move between them, Enter opens one. Inside an open box the browser handles arrows, Enter and Escape.
function boxKeys(box, e) {
  const all = [...document.querySelectorAll("#filters span:not([hidden]) > select, #sort")], isSort = box.id === "sort";
  if (box.matches(":open")) {
    if (e.key === "Backspace") {
      e.preventDefault();
      box.replaceWith(box);  // the only way to close it without choosing
      box.focus();
    }
    if ((isSort || box === clicked) && ["Backspace", "Enter", "Escape"].includes(e.key)) setTimeout(toList);  // once the browser has closed it
    return true;
  }
  const step = {ArrowLeft: -1, ArrowRight: 1, ArrowUp: -1, ArrowDown: 1}[e.key];
  if (step) all[all.indexOf(box) + step]?.focus();
  else if (e.key === "Enter") { clicked = null; box.showPicker(); }
  else if (["Backspace", "Escape", "f"].includes(e.key)) { showMore(false); toList(); }
  else return false;  // any other key does what it always does
  e.preventDefault();
  return true;
}
const KEYS = {"Up, Down": "previous and next job", "Left, Right": "previous and next list", "1 to 6": "a list of the top row", "7 to 0": "your own filters", "Enter, Esc": "read the job, back to the list",
              O: "open the posting", S: "save", A: "applied", D: "delete", U: "take back", "C, G, R": "in Applications: followed up, ghosted, rejected", Z: "search", F: "filters", M: "in New and For me: the jobs to check first", X: "the jobs like this one", B: "sort", ",": "settings"};
$("#help dl").append(...Object.entries(KEYS).map(([k, text]) => el("div", {}, el("dt", {textContent: k}), el("dd", {textContent: text}))));
const openHelp = () => $("#help").showModal();
document.onkeydown = e => {
  if (e.ctrlKey || e.metaKey || e.altKey || $("dialog[open]")) return;
  if (!$("#setup").hidden) { if (e.key === "Escape") go(view, true); return; }
  const box = e.target.closest("#say select");
  if (box && boxKeys(box, e)) return;
  if (!box && e.target.matches("input, textarea, select")) {
    if (e.key === "Escape" || (e.key === "Enter" && e.target.id === "q")) { e.target.blur(); $("#list").focus({preventScroll: true}); }
    return;
  }
  const step = {ArrowDown: 1, j: 1, ArrowUp: -1, k: -1}[e.key];
  const marks = current?.deleted ? {c: clearTrash} : WAITING.includes(current?.status) ? {c: followUp, g: () => mark("ghosted"), r: () => mark("rejected")}
                                                  : {s: () => mark("saved"), a: () => mark("applied")};
  const key = {...marks, d: bin, Delete: bin, u: takeBack, z: () => $("#q").focus(), "/": () => $("#q").focus(), f: openFilters, b: openSort, ",": openSetup, "?": openHelp, m: toggleRest, x: spreadOut,
               ArrowRight: () => go((view + 1) % VIEWS.length), ArrowLeft: () => go((view + VIEWS.length - 1) % VIEWS.length),
               o: () => $(".actions a")?.click(), Escape: () => asking ? closeAsk() : closeJob(), Enter: e.target.closest("button, a, summary") ? null : openJob}[e.key];
  if (step) { const j = shown[shown.indexOf(current) + step]; if (j) select(j); }
  else if (key) key();
  else if (/^[1-6]$/.test(e.key)) go(e.key - 1);
  else if (/^[7-90]$/.test(e.key)) pressOwn(settings.tabs[(+e.key + 3) % 10]);  // 7, 8, 9, 0
  else return;
  e.preventDefault();
};

const start = () => jobs.some(j => VIEWS[0][1](j) && sure(j)) ? 0 : 1;  // New, or For me when there's nothing new
