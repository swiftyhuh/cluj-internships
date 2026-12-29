// What the page decides about a job: which of your answers in Settings it fails, if you can surely apply, and what it says about pay.
// Loaded before the script in web.html, which holds `settings` and `days`.

// The places a job counts for. Not saying where, or on-site, hybrid or remote, never removes it.
function spots(j) {
  const maybeCluj = j.place === "Cluj-Napoca" || j.no_city || j.many_cities || (j.place === "Not stated" && j.mode !== "remote");
  const modes = j.mode === "unknown" ? ["on-site", "hybrid", "remote"] : [j.mode];
  return [...(maybeCluj ? modes : []), ...(j.mode === "remote" ? ["anywhere"] : [])];
}
const values = (j, k) => k === "time" && j.time === "full/part-time" ? ["part-time", "full-time"] : [].concat(j[k]);
const GENERAL = "Software (general)";  // the title only says software, not which field
// Your answers on the Settings tab: a job must pass all of them to be "For me". What a job doesn't state never removes it.
// Each: the test, why a job that fails it is left out, and its heading in the Left out tab.
const UNPAID = "it's unpaid", JUNIOR = "it's a junior job, not an internship", RULES = [
  [j => settings.unpaid || j.left_out !== UNPAID, UNPAID, "Unpaid"],
  [j => settings.junior || j.left_out !== JUNIOR, JUNIOR, "Junior jobs"],
  [j => spots(j).some(p => settings.places.includes(p)), "it's not in a place you picked", "Not in a place you picked"],
  [j => !settings.areas.length || j.areas.every(a => a === GENERAL) || j.areas.some(a => settings.areas.includes(a)), "it's not in a field you picked", "Not in a field you picked"],
  [j => !j.langs.length, "it asks for a language you don't speak", "Needs another language"],
  [j => !settings.hours || j.time === "unknown" || values(j, "time").includes(settings.hours), "it doesn't have the hours you picked", "Not the hours you picked"],
];
// Why nobody here would want it, whatever the answers. The scan checks for pay before the field and the place.
const never = j => ![UNPAID, JUNIOR].includes(j.left_out) ? j.left_out || "" : !j.areas.length ? "it doesn't look like CS" : !spots(j).length ? "it's not in Cluj or remote" : "";
const why = j => never(j) || RULES.find(([ok]) => !ok(j))?.[1] || "";
const mine = j => !j.status && j.eligible !== "restricted" && !why(j);
const fits = (j, filters) => Object.entries(filters).every(([k, v]) => k === "posted" ? j.posted && days(j.posted) <= +v : values(j, k).includes(v));

const NOT_ME = /\bph\.?d\b|sweat equity/i;
// You must study, live or be allowed to work in another country. Not when the same sentence also names Romania or Europe.
const ABROAD = new RegExp(String.raw`\b(?:enrolled|studying|must (?:be )?(?:reside|live|based|located)|residing|residen(?:cy|ts?)|right to work|work permit|authori[sz]ed to work)\b`
  + String.raw`(?:(?!romania|europe|\beu\b|anywhere)[^.;•\n]){0,80}?\b(?:(?:in|at|of) (?:the |an? )?(?:u\.s\.|usa|united states|uk|united kingdom|netherlands|canada|india|germany|france|spain|italy|poland|portugal|ukraine|switzerland|austria|ireland`
  + String.raw`|american|british|canadian|indian|german|french|spanish|italian|polish|portuguese|ukrainian|swiss|austrian|irish|dutch)|(?:in|of) the us)\b(?![^.;•\n]{0,80}(?:romania|europe|\beu\b|anywhere))`, "i");
// You can apply: in Cluj, or remote and open to Romania, and nothing in the text rules you out. ruled_out: somebody read the text before, and it isn't here.
const canApply = j => mine(j) && j.eligible === "yes" && !j.many_cities && !(j.ruled_out ?? (NOT_ME.test(j.description) || ABROAD.test(j.description)));
// A star in your own notes marks a job you found worth applying to.
const pick = j => j.notes.startsWith("★") && ["", "saved"].includes(j.status);
// Best match: you can apply, and it asks for at least two of your skills (Settings).
function match(j) {
  const skills = settings.skills.filter(s => j.tech.includes(s));
  return canApply(j) && skills.length > 1 ? skills : [];
}

// Hours, pay and length, as a posting states them.
const RANGE = "\\d{1,2}(?:\\s?(?:-|–|to)\\s?\\d{1,2})?";
const MONEY = "(?:(?:(?:USD\\s?|R)?\\$|[€£₹]|\\b(?:EUR|USD|GBP|RON|INR))\\s?\\d[\\d.,]*k?(?:\\s(?:USD|CAD|AUD|COP)\\b)?|\\d[\\d.,]*k?\\s?(?:€|(?:de )?(?:EUR|euro|RON|lei|USD|GBP|INR)\\b))(?![\\d.,]*\\s?(?:m|b|bn|mil|million|billion|trillion)\\b)";
const HOURS = `${RANGE}\\+?\\s?(?:hours?|hrs?|h|ore)\\s?(?:\\/|per|a|pe)\\s?(?:week|day|zi|săptămână)`;
const SPAN = `(?:\\d[\\d.,]*k?\\s?(?:-|–|—|to)\\s?)?${MONEY}(?:\\s?(?:-|–|—|to|and)\\s?(?:${MONEY}|\\d[\\d.,]*k?))?`;
const PER = "(?:\\s(?:gross|net|brut))?\\s?(?:(?:\\/|per|pro|an?|p\\.)\\s?(?:hour|hr|h|week|month|mo|year|yr|annum|a\\.|Stunde|Monat)(?![a-z])|(?:hourly|weekly|monthly|monatlich|annually|yearly)\\b)";
const PAY = `(?<!(?:budget|voucher|allowance|ticket|bonus|tichete)[^.\\n]{0,40})${SPAN}${PER}`;  // a learning budget isn't pay
const NAMED_PAY = `(?:\\b(?:salary|pay|stipend|compensation|wage)\\b|\\bsalari|\\bremunera)[^.\\n$€£₹\\d]{0,40}?(${SPAN}(?:${PER})?)|(${SPAN}) (?:stipend|salary)\\b`;
const PAID = "(?<!\\b(?:not|no|non|without)\\W(?:an? )?)\\b(?:paid (?:[\\w-]+ ){0,3}(?:intern(?:ship)?|position|role|trainee(?:ship)?|program(?:me)?)\\b|internship is paid|stipend\\b|(?:competitive|attractive) (?:\\w+ ){0,2}(?:salary|compensation|pay)\\b|(?:stagiu|internship|practică) (?:plătit|remunerat)|salariu)";
function payOf(j) {
  const find = r => (j.description || "").match(new RegExp(r, "i")), named = find(NAMED_PAY);
  const amount = named?.[1] || named?.[2] || find(PAY)?.[0];
  if (amount) return amount.replace(/\s+/g, " ").replace(/[.,]+$/, "");
  return j.left_out === "it's unpaid" ? "Unpaid" : j.page_pay || (find(PAID) ? "Paid, amount not stated" : "Not stated");
}
const LENGTH = `\\b${RANGE}[- ](?:months?|luni)\\b(?!(?: of)?[ -]experience)`;
