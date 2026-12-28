/* labfsm client for browsers and other JavaScript: the public API (/api/v1,
 * docs/reference/ui-api.md) without any user interface.
 *
 *   import { connect } from "/static/labfsm.js";
 *   const fsm = connect();
 *   fsm.watch("LAB::Heater", (m) => { title.textContent = m.state; });
 *   await fsm.send("LAB::Heater", "switch_on");
 *
 * An ES module without dependencies or build step. It touches no document and registers
 * nothing: the <sm-*> elements are in elements.js, which uses this file like anyone else.
 */

const RETRY_MS = 1000;

/** What the server answered to a refused request; `type` is e.g. "NotOwner". */
export class FsmError extends Error {
  constructor(type, message) {
    super(message);
    this.name = "FsmError";
    this.type = type;
  }
}

/** Connect to a UI server.
 *
 * url: its address, e.g. "http://labpc:8080" (default: where this file was loaded from);
 * user: name to act as (default: the server's choice, ui@<address>). */
export function connect({ url, user } = {}) {
  return new Fsm(new URL(url ?? new URL("..", import.meta.url)), user);
}

export class Fsm {
  constructor(url, user = null) {
    /** Address of the server, ending in "/". */
    this.url = url.href.endsWith("/") ? url.href : url.href + "/";
    /** Name this client acts as, once connected. */
    this.user = user;
    this.connected = false;
    this.local = false;
    this.readOnly = false;
    /** Every machine watched, by name: its latest "machine" message, kept up to date. */
    this.machines = new Map();
    this._wantedUser = user;
    this._watchers = new Map(); // name or "*" -> Set of functions
    this._handlers = new Map(); // event -> Set of functions
    this._pending = new Map(); // id -> {resolve, reject}
    this._early = []; // requests made before the first connection
    this._nextId = 1;
    this._everOpen = false;
    this._closed = false;
    this._open();
  }

  /* ---------------------------------------------------------- machines -- */

  /** Call fn(machine, message) now if the machine is known, and at every change of it.
   * `name` is a full machine name, or "*" for all, later ones included. Returns a
   * function that ends it. */
  watch(name, fn) {
    let set = this._watchers.get(name);
    if (!set) {
      set = new Set();
      this._watchers.set(name, set);
      if (this.connected) this._raw({ op: "watch", machines: name === "*" ? "*" : [name] });
    }
    set.add(fn);
    const known = name === "*" ? [...this.machines.values()] : [this.machines.get(name)];
    for (const m of known) if (m) this._call(fn, m, { type: "machine" });
    return () => {
      if (!set.delete(fn) || set.size || this._watchers.get(name) !== set) return;
      this._watchers.delete(name);
      if (this.connected) this._raw({ op: "unwatch", machines: name === "*" ? "*" : [name] });
      // what is no longer kept up to date is forgotten
      for (const m of this.machines.keys()) if (!this._watched(m)) this.machines.delete(m);
    };
  }

  /** Send an event; resolves to the new state. */
  send(machine, event, args = {}, options = {}) { return this.request("send", { machine, event, args, ...options }); }
  /** Write a setting; resolves to the accepted value. */
  set(machine, param, value, options = {}) { return this.request("set", { machine, param, value, ...options }); }
  /** One parameter, whole even if it is large: {value, quality, ts, error}. */
  get(machine, param) { return this.request("get", { machine, param }); }
  /** Run a control action, such as "abort". */
  control(machine, action, args = {}, options = {}) { return this.request("control", { machine, action, args, ...options }); }
  take(machine, options = {}) { return this.request("take", { machine, ...options }); }
  release(machine) { return this.request("release", { machine }); }
  /** Why an event happens or not. */
  why(machine, event = null) { return this.request("why", { machine, event }); }
  /** The last transitions. */
  log() { return this.request("log"); }
  /** Names of all known machines. */
  names() { return this.request("machines"); }

  /** Act as another user; resolves to the name the server uses. */
  async setUser(user) {
    this._wantedUser = user;
    this.user = await this.request("user", { user });
    return this.user;
  }

  /** Any operation of the API. Rejects with an FsmError if it is refused. Requests made
   * before the first connection wait for it; those made after it was lost are refused, so
   * that no command is carried out later than it was meant. */
  request(op, fields = {}) {
    const id = this._nextId++;
    return new Promise((resolve, reject) => {
      const msg = { op, id, ...fields };
      if (!this.connected && (this._everOpen || this._closed)) {
        reject(new FsmError("NotConnected", `not connected to ${this.url}`));
        return;
      }
      this._pending.set(id, { resolve, reject });
      if (this.connected) this._raw(msg);
      else this._early.push(msg);
    });
  }

  /* ------------------------------------------------------------ events -- */

  /** Call fn on an event; returns a function that ends it.
   *
   * open (), close (): the connection; change (machine, message): any change of any machine
   * watched; announced (name): a machine appeared; reload (names): panel files changed. */
  on(event, fn) {
    if (!this._handlers.has(event)) this._handlers.set(event, new Set());
    this._handlers.get(event).add(fn);
    return () => this._handlers.get(event).delete(fn);
  }

  /** Disconnect for good. */
  close() {
    this._closed = true;
    clearTimeout(this._retry);
    this._ws.close();
    this._lost();
  }

  /* ---------------------------------------------------------- internal -- */

  _emit(event, ...args) {
    for (const fn of [...(this._handlers.get(event) || [])]) this._call(fn, ...args);
  }

  _call(fn, ...args) {
    try { fn(...args); } catch (e) { console.error(e); }
  }

  _raw(msg) { this._ws.send(JSON.stringify(msg)); }

  _watched(name) { return this._watchers.has("*") || this._watchers.has(name); }

  _open() {
    const ws = new WebSocket(this.url.replace(/^http/, "ws") + "api/v1/ws");
    this._ws = ws;
    ws.onmessage = (e) => { if (ws === this._ws) this._receive(JSON.parse(e.data)); };
    ws.onclose = () => {
      if (this._closed) return;
      this._lost();
      this._retry = setTimeout(() => this._open(), RETRY_MS);
    };
  }

  _lost() {
    const was = this.connected;
    this.connected = false;
    if (this._everOpen || this._closed) {
      for (const p of this._pending.values()) p.reject(new FsmError("NotConnected", "connection lost"));
      this._pending.clear();
    }
    if (was) this._emit("close");
  }

  async _greet(hello) {
    this.local = hello.local;
    this.readOnly = hello.read_only;
    this.user = hello.user;
    this.connected = this._everOpen = true;
    // the user first: what follows is done under that name
    const user = this._wantedUser ? this.setUser(this._wantedUser) : null;
    const names = [...this._watchers.keys()].filter((n) => n !== "*");
    if (names.length) this._raw({ op: "watch", machines: names });
    if (this._watchers.has("*")) this._raw({ op: "watch", machines: "*" });
    for (const msg of this._early.splice(0)) this._raw(msg);
    try { await user; } catch { return; } // lost again
    this._emit("open");
  }

  _receive(m) {
    switch (m.type) {
      case "hello":
        this._greet(m);
        return;
      case "reply": {
        const p = this._pending.get(m.id);
        if (!p) return;
        this._pending.delete(m.id);
        if (m.ok) p.resolve(m.result);
        else p.reject(new FsmError(m.error_type, m.error));
        return;
      }
      case "announced":
        this._emit("announced", m.machine);
        return;
      case "reload":
        this._emit("reload", m.panels);
        return;
      case "machine":
      case "state":
      case "params": {
        if (!this._watched(m.machine)) return; // no longer
        const old = this.machines.get(m.machine) || { machine: m.machine, params: {} };
        let now;
        if (m.type === "machine") now = { ...old, ...m }; // without "meta" if that is known
        else if (m.type === "params") now = { ...old, params: { ...old.params, ...m.params } };
        else {
          const { state, owner, excluded, manual, allowed_events } = m;
          now = { ...old, state, owner, excluded, manual, allowed_events };
        }
        this.machines.set(m.machine, now);
        this._emit("change", now, m);
        for (const key of [m.machine, "*"]) {
          for (const fn of [...(this._watchers.get(key) || [])]) this._call(fn, now, m);
        }
      }
    }
  }
}
