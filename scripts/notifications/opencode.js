import { spawnSync } from "node:child_process"
import { cwd } from "node:process"
import { homedir } from "node:os"

function send(data) {
  const result = spawnSync("/usr/bin/python3", ["-I", homedir() + "/.local/share/markveil/notifications/notify.py", "OpenCode"],
    { input: JSON.stringify({ cwd: cwd(), ...data }), timeout: 5000 })
  if (result.status !== 0) console.error("Markveil notification enqueue failed")
}

// OpenCode v2. Only retain visible text from the latest assistant step.
export default {
  id: "markveil",
  setup(ctx) {
    const controller = new AbortController()
    const pending = new Map()
    async function observe() {
      for await (const { type, data } of ctx.event.subscribe({ signal: controller.signal })) {
        if (type === "form.created") {
          const form = data.form
          if (form.sessionID === "global") continue
          const questions = form.fields.filter(f => !f.hidden).map(f => f.title || f.description)
          send({ type: "question", question: questions.filter(Boolean).join("\n") || form.title,
            session_id: form.sessionID, turn_id: form.id })
          continue
        }
        const id = data?.sessionID
        if (!id) continue
        if (type === "session.step.started") pending.delete(id)
        if (type === "session.text.ended") pending.set(id, data)
        if (type.startsWith("session.execution.")) {
          const last = pending.get(id)
          pending.delete(id)
          if (type === "session.execution.succeeded" && last) {
            send({ type: "answer", session_id: id, turn_id: last.assistantMessageID,
              last_assistant_message: last.text })
          }
        }
      }
    }
    observe().catch(() => {
      if (!controller.signal.aborted) console.error("Markveil event subscription stopped")
    })
    return () => controller.abort()
  }
}
