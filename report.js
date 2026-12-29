const el = (tag, attrs = {}, ...kids) => {
  const n = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs)) if (v !== null && v !== undefined) n.setAttribute(k, v);
  n.append(...kids.flat().filter((k) => k !== null && k !== undefined));
  return n;
};
const WORD = { pay: "Paid", hold: "Held", reject: "Refused" };
const egp = (n) => n.toLocaleString("en", { minimumFractionDigits: 2, maximumFractionDigits: 2 });
const FILES = document.documentElement.dataset.files;
fetch(FILES ? "data/report.json" : "/api/report").then((r) => r.json()).then((d) => {
  if (d.error) throw new Error(d.error);
  const dates = d.rows.map((r) => r.date).sort();
  document.querySelector("#report").replaceChildren(
    el("p", { class: "ref" }, d.count ? `${d.count} invoices dated ${dates[0]} to ${dates.at(-1)}. Built only from the records in Meko.` : "No decisions yet."),
    el("h2", {}, `${d.intact} of ${d.count} records are intact, and ${d.confirmed} lead to the same decision when read again.`),
    el("div", { class: "sum" }, ...["pay", "hold", "reject"].map((k) => el("div", { class: k }, el("b", {}, `${d.outcomes[k]} ${WORD[k].toLowerCase()}`), el("span", {}, `${egp(d.money[k])} EGP`)))),
    el("h3", {}, "How the agents worked"),
    el("ul", { class: "plain" }, el("li", {}, `People answered ${d.answers} times. Those answers were used in ${d.reused} later decisions.`),
      el("li", {}, `The agents asked Meko ${d.searches} questions.`),
      el("li", {}, `A decision took ${d.ms_median} ms in the middle case and ${d.ms_max} ms at most.`),
      el("li", {}, `An explanation takes ${d.read_median} seconds to read in the middle case and ${d.read_max} at most.`),
      el("li", {}, d.tokens ? `The reader's model used ${d.tokens.toLocaleString("en")} tokens.` : "The built-in reader was used, so no model tokens were spent.")),
    el("h3", {}, "Every decision"),
    el("div", { class: "wide" }, el("table", { class: "list" }, el("thead", {}, el("tr", {}, ...["Case", "Supplier", "Total, EGP", "Decision", "Reason", "Person"].map((t, i) => el("th", { class: i === 2 ? "n" : null }, t)))),
      el("tbody", {}, ...d.rows.map((r) => el("tr", {}, el("td", {}, el("a", { href: `${FILES ? "./" : "/"}#${r.case}` }, r.case)), el("td", {}, r.supplier), el("td", { class: "n" }, egp(r.total)),
        el("td", { class: r.decision }, WORD[r.decision]), el("td", {}, r.reasons.length ? r.reasons.map((x) => `${x.text} (${x.rule})`).join(" ") : r.helped.length ? r.helped.map((h) => h.text).join(" ") : "Every check came back in order."),
        el("td", {}, r.answers.map((a) => `${a.by}: ${a.answer}`).join(" "))))))));
}).catch((e) => { document.querySelector("#report").replaceChildren(el("h2", {}, "The report can't be read"), el("p", {}, e.message)); });
