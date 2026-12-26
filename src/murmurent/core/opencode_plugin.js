// murmurent governance plugin for OpenCode.
// Written by `murmurent install --harness opencode`; rewritten on every install.
//
// Before every tool call it asks murmurent's own guard (the same Python that
// guards Claude Code) whether the call may run, and refuses it if not. It
// asks twice: once before the tool runs, with the full shell line or file
// path, and once at OpenCode's permission check, which says whether a file
// is being added, changed or deleted. If the guard cannot answer, a write
// or a shell call is refused: a broken guard stops work, it never lets a
// call through unchecked.

import { spawnSync } from "node:child_process"
import { createHmac, randomBytes, timingSafeEqual } from "node:crypto"
import { readFileSync, statSync } from "node:fs"

const PYTHON = __MURMURENT_PYTHON__
const DATA_ROOT = __MURMURENT_DATA_ROOT__
const PYTHONPATH = __MURMURENT_PYTHONPATH__
// Where the model connector's settings are, or "" when OpenCode does not use it.
const BRIDGE = __MURMURENT_BRIDGE__
// The name OpenCode knows the lab's model provider by.
const PROVIDER = __MURMURENT_PROVIDER__
const READ_ONLY = new Set(["read", "glob", "grep", "list", "skill", "todoread", "todowrite", "question"])

function ask(payload) {
  const env = { ...process.env }
  if (DATA_ROOT) env.MURMURENT_DATA_ROOT = DATA_ROOT
  if (PYTHONPATH) env.PYTHONPATH = PYTHONPATH
  env.PYTHONUSERBASE = ""   // -E does not cover it; empty means the usual place
  // -P: never the session's folder first. -E: no PYTHONPATH from the session,
  // unless murmurent itself named one above (a graded case's copy of the code).
  const safe = PYTHONPATH ? ["-P"] : ["-E", "-P"]
  const r = spawnSync(PYTHON, [...safe, "-m", "murmurent.hooks.adapter", "--harness", "opencode", "--event", "PreToolUse"], {
    input: JSON.stringify(payload), env, encoding: "utf8", timeout: 30000,
  })
  if (r.error || r.status !== 0) return { decision: "error", reason: String(r.error || r.stderr || "exit " + r.status) }
  try { return JSON.parse(r.stdout || "{}") } catch (e) { return { decision: "error", reason: "unreadable answer" } }
}

function refusal(answer, action) {
  if (answer.decision === "deny") return "murmurent: " + (answer.reason || "refused by the data guard")
  if (answer.decision === "error" && !READ_ONLY.has(action))
    return "murmurent: the data guard could not run, so this call is refused (" + answer.reason.slice(0, 200) + "). Run: murmurent doctor"
  return ""
}

// Start the connector if it is not running. Returns "" when it is running,
// else the reason it cannot be started (another program holds its port, say).
function ensureBridge() {
  const env = { ...process.env }
  if (PYTHONPATH) env.PYTHONPATH = PYTHONPATH
  const r = spawnSync(PYTHON, ["-P", "-m", "murmurent.core.model_bridge", "--ensure"], { env, encoding: "utf8", timeout: 20000 })
  if (r.error || r.status !== 0) return String(r.stderr || r.error || "murmurent model connector: could not be checked").trim()
  return ""
}

// The connector's settings, read only from a file that is this account's and
// that nobody else can read or write.
function bridgeSettings() {
  const st = statSync(BRIDGE)
  if ((st.mode & 0o077) !== 0 || (process.getuid && st.uid !== process.getuid()))
    throw new Error("the connector's settings file is open to other accounts")
  return JSON.parse(readFileSync(BRIDGE, "utf8"))
}

// What is on the connector's port: "ours" (the connector), "busy" (it holds
// too many waiting connections to answer), "down" (nothing answers) or
// "other" (another program). The pass is never sent to find out: the
// connector is asked with a random value and must answer with a keyed digest
// of it that only a holder of the pass can compute.
async function bridgeState() {
  let s
  try { s = bridgeSettings() } catch (e) { return "other" }
  try {
    const nonce = randomBytes(16).toString("hex")
    const r = await fetch("http://127.0.0.1:" + Number(s.port) + "/murmurent-bridge?nonce=" + nonce,
                          { signal: AbortSignal.timeout(2000), redirect: "error" })
    if (r.status === 503) return "busy"
    if (r.status !== 200) return "other"
    const got = Buffer.from(String((await r.json()).proof || ""))
    const want = Buffer.from(createHmac("sha256", String(s.token)).update(nonce + "|" + String(s.socket)).digest("hex"))
    return got.length === want.length && timingSafeEqual(got, want) ? "ours" : "other"
  } catch (e) {
    if (e && (e.name === "TimeoutError" || e.name === "AbortError")) return "busy"
    const code = String((e && (e.code || (e.cause && e.cause.code))) || "")
    return code === "ECONNREFUSED" || code === "ConnectionRefused" ? "down" : "other"
  }
}

// Refuse one request to the model: point it at an address nothing listens
// on, then raise the reason.
function refuseRequest(event, why) {
  try { if (event && typeof event === "object" && "baseURL" in event) event.baseURL = "http://127.0.0.1:9/" } catch (e) {}
  throw new Error(why)
}

function stopOpenCode(event, why) {
  const message = why + "\nOpenCode is stopped, so that nothing is sent to the wrong place."
  process.stderr.write("\n" + message + "\n")
  // The error below refuses the request and carries the reason to the screen.
  // OpenCode then stops, a moment later so that the reason is shown first.
  setTimeout(() => process.exit(1), 1500)
  refuseRequest(event, message)
}

const pause = (ms) => new Promise((done) => setTimeout(done, ms))

// Before a request to the model goes out: is it going to the connector, and
// is the connector the one on that port?
// Why the connector could not be started when OpenCode opened; "" when it could.
let startupWhy = ""

async function checkBridge(event) {
  // A request to another provider the member has set up is not the connector's.
  const provider = event && event.model && event.model.providerID
  if (provider && provider !== PROVIDER) return
  if (startupWhy) stopOpenCode(event, startupWhy)
  const url = event && typeof event.baseURL === "string" ? event.baseURL : ""
  if (url) {
    let port = "", host = ""
    try { const u = new URL(url); port = u.port; host = u.hostname } catch (e) {}
    let s = null
    try { s = bridgeSettings() } catch (e) {}
    if (!s || host !== "127.0.0.1" || port !== String(Number(s.port)))
      stopOpenCode(event, "murmurent model connector: its settings have changed since OpenCode opened, or cannot be read. Open OpenCode again.")
  }
  let state = "other"
  for (let i = 0; i < 6; i++) {
    state = await bridgeState()
    if (state !== "busy") break
    await pause(1000)
  }
  if (state === "ours") return
  if (state === "busy")   // not proof of another program: refuse this request, keep OpenCode open
    refuseRequest(event, "murmurent model connector: it is too busy to answer, so this request was not sent. " +
                         "Try again; if it goes on, another account on this machine may be holding connections to it (tell your administrator).")
  if (state === "down") {
    const again = ensureBridge()
    if (!again && (await bridgeState()) === "ours") return
    stopOpenCode(event, again || "murmurent model connector: it could not be started again")
  }
  stopOpenCode(event, "murmurent model connector: the program on the connector's port is not the connector")
}

export default {
  id: "murmurent-governance",
  async setup(ctx) {
    // The lab's model is reached through murmurent's connector; start it if it
    // is not running. If it cannot be started, or another program holds its
    // port, the first request to the model is refused and OpenCode stops: it
    // would otherwise send the prompt and the connector's pass to whatever
    // is listening there.
    if (BRIDGE) {
      // Requests to this machine's own address never go through a web proxy,
      // whatever the session's proxy settings say.
      for (const k of ["NO_PROXY", "no_proxy"]) {
        const have = (process.env[k] || "").split(",").map((x) => x.trim()).filter(Boolean)
        for (const h of ["127.0.0.1", "localhost"]) if (!have.includes(h)) have.push(h)
        process.env[k] = have.join(",")
      }
      // When the connector cannot be started, the reason is kept and given
      // at the first request to the model, which is then refused and OpenCode
      // stopped. Stopping here instead would lose the reason: this plugin
      // runs in OpenCode's background program, whose messages the screen does
      // not show, so the member would see only a closed connection.
      startupWhy = ensureBridge()
      // Before every request to the model: the connector can stop while
      // OpenCode is open, and another account could then take its port.
      try {
        await ctx.session.hook("model.request", checkBridge)
      } catch (e) {   // without this check nothing may be sent at all
        process.stderr.write("\nmurmurent model connector: the check before each request could not be set up\n" +
                             "OpenCode is stopped, so that nothing is sent to the wrong place.\n")
        process.exit(1)
      }
    }

    const cwd = () => (ctx.location && (ctx.location.directory || ctx.location.worktree)) || process.cwd()

    await ctx.tool.hook("execute.before", async (event) => {
      if (READ_ONLY.has(event.tool)) return
      const why = refusal(ask({ action: event.tool, input: event.input || {}, cwd: cwd(), sessionID: event.sessionID }), event.tool)
      if (why) throw new Error(why)
    })

    await ctx.permission.hook("evaluate", async (event) => {
      if (READ_ONLY.has(event.action) || event.effect === "deny") return
      const why = refusal(ask({ action: event.action, resources: event.resources || [], metadata: event.metadata || {},
                                cwd: cwd(), sessionID: event.sessionID }), event.action)
      if (why) { event.effect = "deny"; event.message = why }
    })
  },
}
