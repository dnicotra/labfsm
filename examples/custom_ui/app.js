/* A user interface from scratch: a card for every machine, with its state, its numbers and a
 * button for each event it allows. The only thing it takes from labfsm is the client. */
import { connect } from "/static/labfsm.js";

const lab = document.getElementById("lab");
const message = document.getElementById("message");
const cards = new Map(); // machine name -> its <article>
const fsm = connect();

function make(tag, text, className = "") {
  const node = document.createElement(tag);
  node.textContent = text;
  node.className = className;
  return node;
}

async function send(machine, event) {
  try {
    await fsm.send(machine, event);
    message.textContent = "";
  } catch (e) {
    message.textContent = `${machine}: ${e.message}`; // refused: wrong state, not the owner...
  }
}

function show(m) {
  if (!cards.has(m.machine)) {
    cards.set(m.machine, make("article", ""));
    lab.append(cards.get(m.machine));
  }
  const card = cards.get(m.machine);
  card.classList.toggle("lost", m.state === "DEAD" || m.state === "UNKNOWN");

  const numbers = document.createElement("dl");
  for (const p of m.meta?.params ?? []) {
    const { value, quality } = m.params[p.name] ?? {};
    if (typeof value !== "number") continue;
    const shown = quality === "ok" ? `${+value.toFixed(2)} ${p.unit ?? ""}` : quality;
    numbers.append(make("dt", p.name), make("dd", shown));
  }

  // rules fire the automatic events: they need no button
  const events = m.allowed_events.filter((e) => !m.meta?.automatic.includes(e));
  const wanted = events.join();
  if (card.dataset.events !== wanted || !card.children.length) {
    // new buttons only when they change, so that none vanishes under the pointer
    card.dataset.events = wanted;
    card.replaceChildren(make("h2", m.machine), make("div", "", "state"), numbers);
    for (const event of events) {
      const button = make("button", event.replaceAll("_", " "));
      button.onclick = () => send(m.machine, event);
      card.append(button);
    }
  }
  card.querySelector(".state").textContent = m.state;
  card.querySelector("dl").replaceWith(numbers);
}

fsm.watch("*", show); // machines that start later get a card too
fsm.on("close", () => { message.textContent = "Connection lost. Trying again..."; });
fsm.on("open", () => { message.textContent = ""; });
