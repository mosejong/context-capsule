// 화면 코드(app.js)를 가짜 화면 위에서 그대로 실행해, 확인 표시가 실제로 서버에 어떻게 보내지는지 출력한다.
const fs = require("fs");
const vm = require("vm");

const elements = new Map();
function element(selector) {
  if (!elements.has(selector)) {
    const listeners = {};
    elements.set(selector, {
      value: "", checked: false, innerHTML: "", textContent: "", className: "", dataset: {},
      classList: { add() {}, remove() {}, toggle() {} },
      addEventListener: (type, handler) => (listeners[type] ||= []).push(handler),
      querySelector: (inner) => element(`${selector} ${inner}`),
      querySelectorAll: () => [],
      fire: (type) => Promise.all((listeners[type] || []).map((handler) => handler({}))),
    });
  }
  return elements.get(selector);
}

const requests = [];
let verdict = "WARN";
let waiting = null; // 있으면 응답을 붙잡아 둔다
// 결과 칸의 HTML이 새로 그려지면 그 안의 조각도 처음 상태로 돌아간다.
const card = {};
for (const id of ["#verdict-stale", "#verdict-card", "#verdict-title", "#verdict-metric"]) {
  card[id] = element(id);
  card[id].classList = { remove: (name) => name === "hidden" && (card[id].shown = true), add() {}, toggle() {} };
}
const resultBox = element("#result");
let html = "";
Object.defineProperty(resultBox, "innerHTML", {
  get: () => html,
  set: (next) => {
    html = next;
    card["#verdict-stale"].shown = false;
    card["#verdict-title"].textContent = (next.match(/id="verdict-title">([^<]*)</) || [])[1] || "";
    card["#verdict-metric"].textContent = (next.match(/id="verdict-metric">([^<]*)</) || [])[1] || "";
    card["#verdict-card"].className = (next.match(/id="verdict-card" class="([^"]*)"/) || [])[1] || "";
  },
});
const shown = () => [card["#verdict-title"].textContent, card["#verdict-metric"].textContent, card["#verdict-stale"].shown, card["#verdict-card"].className.split(" ").pop()];
const context = {
  console, setInterval: () => 0, clearInterval() {},
  document: { querySelector: (selector) => (selector.startsWith("#verdict-") && !html.includes(`id="${selector.slice(1)}"`) ? null : element(selector)), querySelectorAll: () => [], createElement: () => element("created") },
  fetch: async (url, options) => {
    requests.push(JSON.parse(options.body));
    const answer = verdict;
    if (waiting) await waiting.promise;
    return { ok: true, json: async () => ({ verdict: answer }) };
  },
};
context.window = context;
vm.runInNewContext(fs.readFileSync(process.argv[2], "utf-8"), context);

async function type(selector, text) {
  element(selector).value = text;
  await element(selector).fire("input");
  await element("#verify-panel").fire("input"); // 실제 화면에서는 입력 이벤트가 바깥 칸까지 올라간다
}
function tick() {
  element("#verify-scope-confirmed").checked = true;
  element("#verify-approval").checked = true;
}
async function submit() {
  await element("#verify-submit").fire("click");
  const sent = requests.at(-1);
  return [sent.scope_confirmed, sent.approval_granted];
}

(async () => {
  const out = {};
  await type("#verify-contract", '{"task": "a"}');
  await type("#verify-paths", "app/a.py");
  tick();
  out.checked = await submit();
  await type("#verify-paths", "app/b.py");
  out.file_list_edited = await submit();
  tick();
  out.confirmed_again = await submit();
  await type("#verify-contract", '{"task": "b"}');
  out.contract_edited = await submit();
  verdict = "PASS";
  await submit();
  out.fresh_pass = shown();
  await type("#verify-paths", "app/c.py");
  out.pass_then_edited = shown();
  await submit();
  out.verified_again = shown();
  waiting = {};
  waiting.promise = new Promise((resolve) => (waiting.release = resolve));
  const late = submit();
  await type("#verify-paths", "app/d.py");
  waiting.release();
  waiting = null;
  await late;
  out.edited_while_waiting = shown();
  await submit();
  out.verified_after_late_answer = shown();
  console.log(JSON.stringify(out));
})();
