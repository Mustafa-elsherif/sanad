const $ = (q, at = document) => at.querySelector(q);
const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) {
    if (k.startsWith("on")) n.addEventListener(k.slice(2), v);
    else if (v !== null && v !== undefined && v !== false) n.setAttribute(k, v === true ? "" : v);
  }
  n.append(...kids.flat().filter((k) => k !== null && k !== undefined && k !== false));
  return n;
};
const WORD = { pay: "Paid", hold: "Held", reject: "Refused", approved: "Approved" };
const ARABIC = { pay: "يُصرف", hold: "يُراجَع", reject: "مرفوض" };
const WHO = { reader: "Reader", matcher: "Matcher", watcher: "Watcher", decider: "Decider", checker: "Checker", person: "Person" };
const ASKS = {
  reader: "What do the documents say?", matcher: "Does it match the order and the delivery?",
  watcher: "Is it really from them?", decider: "Pay, hold or refuse?", checker: "Does the record lead to the same decision?",
  person: "What did the person in charge say?",
};
let current = null;

const FILES = document.documentElement.dataset.files;
async function api(path, body) {
  // A page exported as files has no server: /api/case/V012 becomes data/case-V012.json.
  if (FILES) return (await fetch(`data/${path.slice(5).replace("/", "-")}.json`)).json();
  const r = await fetch(path, body === undefined ? {} : {
    method: "POST", headers: { "content-type": "application/json", "x-sanad": "1" }, body: JSON.stringify(body) });
  const data = await r.json();
  if (!r.ok) throw new Error(data.error || "Something went wrong");
  return data;
}

async function list() {
  const { rows } = await api("/api/cases");
  $("#rows").replaceChildren(...rows.map((r) => el("tr", { "aria-current": r.id === current ? "true" : null },
    el("td", {}, el("button", { onclick: () => open(r.id) }, r.supplier, el("small", {}, `${r.id}, ${r.date}`))),
    el("td", { class: "n" }, r.total.replace(" EGP", "")),
    el("td", {}, el("div", { class: `word ${r.decision || "none"}` }, WORD[r.decision] || "Waiting")))));
  return rows;
}

const KIND = { invoice: "From the invoice", email: "From the email", books: "From our books", memory: "From Meko's memory", sum: "Worked out" };
const proof = (evidence, title = "Where this comes from") => evidence.length ? el("details", {}, el("summary", {}, title),
  ...evidence.map((e) => el("p", {}, `${KIND[e.kind]}: ${e.value}`))) : title;

function step(s, broken) {
  const kids = [el("h4", {}, `${WHO[s.agent]} `, el("span", {}, s.agent === "person" ? s.by : ASKS[s.agent]))];
  if (s.agent === "decider") kids.push(el("p", {}, el("b", { class: s.decision }, WORD[s.decision]), `. ${s.why}`));
  else if (s.agent === "checker" || s.agent === "person") kids.push(el("p", {}, s.why));
  if (s.findings.length && s.agent !== "decider") kids.push(el("ul", {}, ...s.findings.map((f) =>
    el("li", { class: f.effect }, proof(f.evidence, f.text)))));
  if ((s.looked || []).length) kids.push(el("details", {}, el("summary", {}, `Asked Meko ${["", "once", "twice"][s.looked.length] || `${s.looked.length} times`}`),
    ...s.looked.map((q) => el("p", {}, `“${q.query}” (${q.found.length} found)`))));
  return el("li", { class: broken ? "broken" : null }, ...kids);
}

function ask(v) {
  const kind = v.questions.map((q) => q.kind);
  const price = kind.includes("price") && !kind.includes("account");
  const teaches = price ? "Say yes and the new price is accepted for this supplier until the date you give."
    : kind.includes("account") ? "Say yes only after calling the number on file. The new account is then known to every agent."
      : "Your answer is added to this record.";
  const form = el("form", { class: "answer noprint" },
    el("h3", {}, v.decision === "hold" ? "This one is waiting for you" : "Do you know more about this one?"), el("p", {}, v.decision === "hold" ? teaches : "Confirm the fraud and every agent will refuse this account and domain from now on."),
    el("label", {}, "Your name and role", el("input", { name: "by", required: true, maxlength: 80 })),
    el("label", {}, "What did you find out?", el("textarea", { name: "text", rows: 2, required: true, maxlength: 400 })),
    price ? el("label", {}, "Accept this price until", el("input", { name: "until", type: "date", value: v.date })) : null,
    el("label", {}, el("input", { name: "fraud", type: "checkbox" }), " It was fraud. Warn every agent about it."),
    el("div", { class: "row" }, v.decision === "hold" ? el("button", { class: "do", value: "approve" }, "Approve it") : null,
      el("button", { class: "do quiet", value: "refuse" }, v.decision === "hold" ? "Refuse it" : "Confirm the refusal")),
    el("p", { class: "bad said", role: "alert" }));
  form.addEventListener("submit", async (e) => {
    e.preventDefault();
    const d = new FormData(form);
    try {
      show(await api(`/api/answer/${v.case}`, { answer: e.submitter.value, by: d.get("by"), text: d.get("text"), until: d.get("until"), fraud: !!d.get("fraud") }));
      list();
    } catch (err) { $(".said", form).textContent = err.message; }
  });
  return form;
}

function show(v) {
  const at = $("#voucher");
  if (!v.decision) {
    at.replaceChildren(el("p", { class: "ref" }, v.case), el("h2", {}, "Not decided yet"),
      el("h3", {}, "The invoice"), el("pre", {}, v.text), el("h3", {}, "The email"), el("pre", {}, v.email),
      el("p", {}, el("button", { class: "do", onclick: async (e) => {
        e.target.disabled = true; e.target.textContent = "The agents are looking at it";
        try { show(await api(`/api/decide/${v.case}`, {})); list(); } catch (err) { e.target.disabled = false; e.target.textContent = err.message; }
      } }, "Let the agents decide")));
    return;
  }
  const seal = el("div", { class: "said", role: "status" });
  const chain = el("ol", { class: "chain" }, ...v.steps.map((s) => step(s, false)));
  at.replaceChildren(...[
    el("header", {}, el("div", {}, el("p", { class: "ref" }, `${v.case}, ${v.date}. About ${v.seconds} seconds to read.`), el("h2", {}, v.headline),
      ...v.answers.map((a) => el("p", { class: "ref" }, `Then ${a.answer === "approve" ? "approved" : "refused"} by ${a.by}.`))),
      el("div", { class: `stamp ${v.decision}` }, WORD[v.decision], el("small", { lang: "ar" }, ARABIC[v.decision]))),
    el("h3", {}, "Why"),
    v.reasons.length ? el("ul", { class: "why" }, ...v.reasons.map((r) => el("li", {}, el("b", {}, r.text), proof(r.evidence),
      r.clause ? el("p", { class: "clause" }, el("cite", {}, `The policy, ${r.rule}: `), r.clause.text) : null)))
      : el("ul", { class: "why" }, el("li", {}, el("b", {}, "Every check came back in order."))),
    v.helped.length ? el("h3", {}, "What the agents already knew") : null,
    v.helped.length ? el("ul", { class: "plain" }, ...v.helped.map((h) => el("li", {}, h.text, proof(h.evidence)))) : null,
    v.what_if.length ? el("h3", {}, "What would have changed it") : null,
    v.what_if.length ? el("ul", { class: "plain" }, ...v.what_if.map((w) => el("li", {}, w))) : null,
    v.noted.length ? el("h3", {}, "What the email claimed") : null,
    v.noted.length ? el("ul", { class: "plain" }, ...v.noted.map((n) => el("li", {}, n.text, " ", el("q", {}, n.quote)))) : null,
    el("h3", {}, "How it was decided"), chain,
    el("div", { class: "row noprint" }, el("button", { class: "do quiet", onclick: async () => {
      const s = await api(`/api/seal/${v.case}`, {});
      chain.children[1].classList.add("broken");
      seal.replaceChildren(el("p", {}, "In a copy of the record, step 2 was edited to say: ", el("q", {}, s.edited)),
        el("p", { class: "bad" }, `Noticed: ${s.after.join("; ")}.`), el("p", { class: "good" }, "The real record is untouched and intact."));
    } }, "Try to change the record"), el("span", { class: v.intact ? "good" : "bad" }, v.intact ? "The record is intact" : v.problems.join("; "))),
    seal,
    v.ask ? ask(v) : null,
    el("h3", {}, "The documents"), el("div", { class: "two" }, el("pre", {}, v.text), el("pre", {}, v.email)),
  ].filter(Boolean));
}

async function open(id) {
  current = id;
  location.hash = id;
  show(await api(`/api/case/${id}`));
  await list();
}

window.addEventListener("hashchange", () => { const id = location.hash.slice(1); if (id && id !== current) open(id); });
list().then((rows) => open(location.hash.slice(1) || (rows.find((r) => r.decision === "reject") || rows[0]).id))
  .catch((e) => { $("#voucher").replaceChildren(el("h2", {}, "The page can't reach its server"), el("p", {}, e.message)); });
