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

const PYTHON = __MURMURENT_PYTHON__
const DATA_ROOT = __MURMURENT_DATA_ROOT__
const PYTHONPATH = __MURMURENT_PYTHONPATH__
const BRIDGE = __MURMURENT_BRIDGE__
const READ_ONLY = new Set(["read", "glob", "grep", "list", "skill", "todoread", "todowrite", "question"])

function ask(payload) {
  const env = { ...process.env }
  if (DATA_ROOT) env.MURMURENT_DATA_ROOT = DATA_ROOT
  if (PYTHONPATH) env.PYTHONPATH = PYTHONPATH
  const r = spawnSync(PYTHON, ["-m", "murmurent.hooks.adapter", "--harness", "opencode", "--event", "PreToolUse"], {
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

export default {
  id: "murmurent-governance",
  async setup(ctx) {
    // The lab's model is reached through murmurent's connector; start it if it
    // is not running. If it cannot be started, or another program holds its
    // port, OpenCode stops here: it would otherwise send the prompt and the
    // connector's pass to whatever is listening there.
    if (BRIDGE) {
      const env = { ...process.env }
      if (PYTHONPATH) env.PYTHONPATH = PYTHONPATH
      const r = spawnSync(PYTHON, ["-m", "murmurent.core.model_bridge", "--ensure"], { env, encoding: "utf8", timeout: 20000 })
      if (r.error || r.status !== 0) {
        process.stderr.write("\n" + String(r.stderr || r.error || "murmurent model connector: could not be checked").trim()
          + "\nOpenCode is stopped, so that nothing is sent to the wrong place.\n")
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
