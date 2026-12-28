/* What the built-in pages add to the elements: the operator's name, the marks for a lost
 * connection and a read-only server, and reloading a panel when its file changes. */
import { fsm } from "./elements.js";

const body = document.body.classList;

fsm.on("open", () => {
  body.remove("sm-offline");
  body.toggle("sm-read-only", fsm.readOnly);
  const input = document.getElementById("fsm-user");
  if (!input) return;
  input.value = fsm.user;
  input.onchange = async () => {
    localStorage.setItem("fsm-user", input.value);
    try { input.value = await fsm.setUser(input.value); } catch (e) { console.error(e); }
  };
});

fsm.on("close", () => body.add("sm-offline"));

fsm.on("reload", (panels) => {
  const used = new Set([...document.querySelectorAll("[data-panel]")].map((n) => n.dataset.panel));
  for (const inc of document.querySelectorAll("sm-include")) used.add((inc.getAttribute("src") || "").replace(/\.html$/, ""));
  if (location.pathname === "/") used.add("overview");
  if (panels.some((p) => used.has(p)) || document.querySelector("sm-machine")) location.reload();
});
