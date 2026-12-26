/* Purpose: The dashboard's panel for the shared issue queue: a project
            selector, a play or pause button for each repository of the chosen
            project, and the queue itself as three lanes of cards.
   Author:  Timothy Wu (with Claude Code)
   Date:    2026-12-25
   Input:   GET /api/queue/panel (read only) and POST /api/queue/switch, both
            served by src/murmurent/dashboard/queue_panel.py.
   Output:  window.QueuePanel, which hifi-app.jsx places in the page.

   What the play button is: the queue's own switch for one repository, the
   change "murmurent queue on" makes to .murmurent.yaml. It starts no session,
   no agent and no job. The page never marks an issue ready, never takes one
   and never posts to GitHub: for those it shows the command to type.

   Every word that came from GitHub (a title, an account name) arrives already
   cleaned and is shown as text. Links are built here, from the owner and name
   the server checked and the issue's number, and from nothing else.

   The file is wrapped in one function so that none of its names can clash
   with a name in hifi-app.jsx, which is loaded after it. */

(function () {
  const useState = React.useState;
  const useEffect = React.useEffect;

  /* Motion is CSS only. It runs in the Ready lane while the queue may run,
     and is switched off for a reader whose system asks for reduced motion. */
  const CSS = `
    .mq-top { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 10px; }
    .mq-top select { font-family: var(--serif); font-size: 13px; padding: 3px 6px;
                     border: 1px solid var(--rule-strong); border-radius: 2px; background: var(--card); }
    .mq-muted { color: var(--muted); font-size: 12px; }
    .mq-repo { margin-bottom: 16px; padding-bottom: 12px; border-bottom: 1px solid var(--rule); }
    .mq-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; font-size: 13px; }
    .mq-chip { font-family: var(--mono); font-size: 10px; padding: 1px 6px; border: 1px solid; border-radius: 4px; }
    .mq-lanes { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
    .mq-lane { position: relative; overflow: hidden; min-height: 86px; padding: 10px 8px 4px;
               border: 1px solid var(--rule); border-radius: 3px; background: var(--paper); }
    .mq-lane h4 { margin: 0 0 6px; font-family: var(--mono); font-size: 10px; font-weight: 400;
                  letter-spacing: 1px; text-transform: uppercase; color: var(--muted); }
    .mq-empty { color: var(--muted-2); font-size: 12px; font-style: italic; padding-bottom: 6px; }
    .mq-card { margin-bottom: 6px; padding: 6px 8px; font-size: 13px; overflow-wrap: anywhere;
               background: var(--card); border: 1px solid var(--rule-strong);
               border-left: 3px solid var(--purple); border-radius: 2px; }
    .mq-claimed .mq-card { border-left-color: var(--tiger); }
    .mq-submitted .mq-card { border-left-color: var(--green); }
    .mq-sub { margin-top: 3px; color: var(--muted); font-size: 12px; }
    .mq-cmd { font-family: var(--mono); font-size: 11px; padding: 1px 4px; background: var(--paper-2);
              border-radius: 2px; user-select: all; }
    .mq-foot { margin-top: 8px; font-size: 12px; color: var(--muted); }
    .mq-still .mq-lanes { filter: grayscale(1); opacity: 0.6; }
    .mq-running .mq-ready::before {
      content: ""; position: absolute; left: -28px; right: 0; top: 0; height: 3px; opacity: 0.6;
      background: repeating-linear-gradient(90deg, var(--green) 0 14px, transparent 14px 28px);
      animation: mq-stripe 2.4s linear infinite;
    }
    .mq-running .mq-ready .mq-card { animation: mq-ease-in 0.5s ease-out both; }
    @keyframes mq-stripe { from { transform: translateX(0); } to { transform: translateX(28px); } }
    @keyframes mq-ease-in { from { opacity: 0; transform: translateX(-12px); } to { opacity: 1; transform: none; } }
    @media (prefers-reduced-motion: reduce) {
      .mq-running .mq-ready::before, .mq-running .mq-ready .mq-card { animation: none; }
    }
  `;

  /* The server's answer is treated as something that may lack any field. */
  const list = v => (Array.isArray(v) ? v : []);
  const text = v => (typeof v === "string" ? v : "");
  const SAFE_NAME = /^[A-Za-z0-9._-]+$/;

  function githubLink(gh, kind, number) {
    const n = Number(number);
    if (!gh || !SAFE_NAME.test(text(gh.owner)) || !SAFE_NAME.test(text(gh.name))) return "";
    if (!Number.isInteger(n) || n <= 0) return "";
    return "https://github.com/" + gh.owner + "/" + gh.name + "/" + kind + "/" + n;
  }

  function clockTime(iso) {
    const d = new Date(text(iso));
    if (!text(iso) || isNaN(d.getTime())) return "";
    return d.toLocaleTimeString([], { hour: "2-digit", minute: "2-digit" });
  }

  function QueueCard({ gh, card, lane, index }) {
    const c = card && typeof card === "object" ? card : {};
    const number = Number.isInteger(c.number) ? c.number : "?";
    const issue = githubLink(gh, "issues", c.number);
    const pull = githubLink(gh, "pull", c.pull);
    return (
      <div className="mq-card" style={{ animationDelay: (index * 90) + "ms" }}>
        <div>
          {issue
            ? <a href={issue} target="_blank" rel="noreferrer">#{number} ↗</a>
            : <span>#{number}</span>}
          {text(c.title) && <span style={{ marginLeft: 6 }}>{c.title}</span>}
        </div>
        {lane === "ready" && text(c.pick) && (
          <div className="mq-sub">
            To take it, in a session opened in this repository: <code className="mq-cmd">{c.pick}</code>
          </div>
        )}
        {lane === "ready" && text(c.note) && <div className="mq-sub">note: {c.note}</div>}
        {lane === "claimed" && (
          <div className="mq-sub">
            {text(c.holder) ? "held by " + c.holder : "held by an account"}
            {c.mine === true ? ", the account this computer is signed in as" : ""}
            {text(c.until) ? ", until " + c.until : ""}
            {text(c.reason).includes("changed") ? ". Its text changed after it was marked ready." : ""}
          </div>
        )}
        {lane === "submitted" && (
          <div className="mq-sub">
            {pull
              ? <a href={pull} target="_blank" rel="noreferrer">draft pull request #{c.pull} ↗</a>
              : <span>A draft pull request waits for review. The issue's page links to it.</span>}
          </div>
        )}
      </div>
    );
  }

  function QueueLane({ kind, heading, empty, cards, gh }) {
    const rows = list(cards);
    return (
      <div className={"mq-lane mq-" + kind}>
        <h4>{heading} · {rows.length}</h4>
        {rows.length === 0 && <div className="mq-empty">{empty}</div>}
        {rows.map((c, i) => (
          <QueueCard key={kind + "-" + i} gh={gh} card={c} lane={kind} index={i} />
        ))}
      </div>
    );
  }

  /* The state of the queue in one repository, in words and a colour. */
  function stateWords(e) {
    const first = text(list(e.stops)[0]);
    if (e.state === "run") return { words: "on", colour: "var(--green)" };
    if (e.state === "off") return { words: "off", colour: "var(--muted)" };
    if (e.state === "error") return { words: "could not be read", colour: "var(--red)" };
    return { words: "stopped: " + (first || "no reason was given"), colour: "var(--tiger-deep)" };
  }

  function QueueRepo({ e, busy, onSwitch }) {
    if (e.state === "protected") {
      return (
        <div className="mq-repo">
          <b>{text(e.repo)}</b>
          <div className="mq-muted">The queue does not run here: {text(e.reason)}</div>
        </div>
      );
    }
    const state = stateWords(e);
    const running = e.state === "run";
    const on = e.switch === true;
    const stops = list(e.stops).map(text).filter(Boolean);
    const others = e.state === "stopped" ? stops.slice(1) : stops;
    const more = others.concat(list(e.warnings).map(text).filter(Boolean).map(w => "warning: " + w));
    const notes = list(e.notes).map(text).filter(Boolean);
    const listed = typeof e.waiting === "number";
    const read = clockTime(e.read_at);
    const unread = running ? "" : " Not read: the queue is " + (e.state === "off" ? "off" : "stopped") + " here.";
    return (
      <div className={"mq-repo " + (running ? "mq-running" : "mq-still")}>
        <div className="mq-head">
          {text(e.path) && (
            <button className={"btn sm" + (on ? "" : " primary")} disabled={busy} aria-pressed={on}
                    title={"Writes one line in this repository's .murmurent.yaml. It starts no " +
                           "session, no agent and no job."}
                    onClick={() => onSwitch(e, !on)}>
              {on ? "⏸ pause" : "▶ play"}
            </button>
          )}
          <b>{text(e.repo)}</b>
          <span className="mq-chip" style={{ color: state.colour, borderColor: state.colour }}>
            {state.words}
          </span>
          {e.asked_github === true && read && (
            <span className="mq-muted">
              GitHub read at {read}{e.from_cache === true ? ", from the kept copy" : ""}
            </span>
          )}
        </div>
        {text(e.error) && (
          <div style={{ color: "var(--red)", fontSize: 12, marginBottom: 6 }}>{e.error}</div>
        )}
        {more.length > 0 && (
          <details style={{ marginBottom: 6 }}>
            <summary className="mq-muted" style={{ cursor: "pointer" }}>
              {e.state === "stopped" ? "the other reasons" : "why"} ({more.length})
            </summary>
            <ul className="mq-muted" style={{ margin: "4px 0 0", paddingLeft: 16 }}>
              {more.map((s, i) => <li key={i}>{s}</li>)}
            </ul>
          </details>
        )}
        <div className="mq-lanes">
          <QueueLane kind="ready" heading="Ready" gh={e.github} cards={e.ready}
                     empty={listed ? "No issue is marked ready." : "Nothing to show." + unread} />
          <QueueLane kind="claimed" heading="In a session" gh={e.github} cards={e.claimed}
                     empty={listed ? "No issue is being worked on." : "Nothing to show." + unread} />
          <QueueLane kind="submitted" heading="Submitted" gh={e.github} cards={e.submitted}
                     empty={listed ? "No draft pull request waits for review." : "Nothing to show." + unread} />
        </div>
        {list(e.needs_person).length > 0 && (
          <div className="mq-foot">
            Waiting for a person:
            {list(e.needs_person).map((c, i) => {
              const card = c && typeof c === "object" ? c : {};
              const href = githubLink(e.github, "issues", card.number);
              return (
                <span key={i} style={{ marginLeft: 8 }}>
                  {href ? <a href={href} target="_blank" rel="noreferrer">#{card.number} ↗</a>
                        : <span>#{Number.isInteger(card.number) ? card.number : "?"}</span>}
                  {text(card.reason) ? " " + card.reason : ""}
                </span>
              );
            })}
          </div>
        )}
        {listed && (
          <div className="mq-foot">
            {e.waiting} open {e.waiting === 1 ? "issue is" : "issues are"} not yet marked ready.
            A project member marks one ready in a terminal in this
            repository: <code className="mq-cmd">murmurent queue ready {"<n>"}</code>
            {Number(e.more) > 0 ? " " + e.more + " more cards are not shown; murmurent queue list shows them all." : ""}
          </div>
        )}
        {notes.map((n, i) => <div key={i} className="mq-foot">note: {n}</div>)}
      </div>
    );
  }

  function QueuePanel({ span = "c-12" }) {
    const [data, setData] = useState(null);
    const [busy, setBusy] = useState(false);
    const [err, setErr] = useState(null);
    const [note, setNote] = useState(null);
    const [chosen, setChosen] = useState("");

    const load = async (refresh) => {
      setBusy(true);
      try {
        const r = await fetch("/api/queue/panel" + (refresh ? "?refresh=true" : ""));
        if (!r.ok) throw new Error("HTTP " + r.status);
        const j = await r.json();
        setData(j && typeof j === "object" ? j : {});
        setErr(null);
      } catch (ex) {
        setErr(String((ex && ex.message) || ex));
      } finally {
        setBusy(false);
      }
    };
    useEffect(() => { load(false); }, []);

    const onSwitch = async (e, on) => {
      const ok = window.confirm(
        "Turn the shared issue queue " + (on ? "on" : "off") + " in " + text(e.repo) + "?\n\n" +
        "This writes one line in the repository's .murmurent.yaml. That file is committed, " +
        "so once you commit it and it is merged into the default branch the change applies " +
        "to everyone who works in this repository, not only to you.\n\n" +
        "It starts no work: no session, no agent and no job. Nothing is committed or " +
        "pushed from here.");
      if (!ok) return;
      setBusy(true);
      try {
        const r = await fetch("/api/queue/switch", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: text(e.path), on: on }),
        });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(text(j && j.detail) || ("HTTP " + r.status));
        setNote("Queue switched " + (on ? "on" : "off") + " in " + text(e.repo) + ". " + text(j && j.note));
        setErr(null);
      } catch (ex) {
        setErr(String((ex && ex.message) || ex));
      } finally {
        setBusy(false);
      }
      load(false);
    };

    const projects = list(data && data.projects).filter(p => p && typeof p === "object");
    // Hidden when this computer has no repository set up for murmurent.
    if (!err && projects.length === 0) return null;
    const firstOn = projects.find(p => list(p.repos).some(e => e && e.switch === true));
    const current = projects.some(p => text(p.project) === chosen)
      ? chosen : text((firstOn || projects[0] || {}).project);
    const project = projects.find(p => text(p.project) === current) || {};
    const repos = list(project.repos).filter(e => e && typeof e === "object");
    const read = clockTime(data && data.read_at);
    return (
      <div className={"panel " + span}>
        <style>{CSS}</style>
        <header>
          <h2>▶ The shared issue queue</h2>
          <button className="btn sm" disabled={busy} onClick={() => load(true)}
                  title="Read GitHub again, instead of the copy kept for 15 minutes">
            {busy ? "reading…" : "↻ refresh"}
          </button>
        </header>
        <div style={{ padding: "10px 14px" }}>
          <div className="mq-muted" style={{ marginBottom: 10 }}>
            Issues a project member marked ready, which a member's own Claude Code session
            takes one at a time and returns as a draft pull request for a different person
            to review. <b>Play and pause are the queue's switch for one repository. They
            start no session, no agent and no job.</b> The switch is one line
            in <code>.murmurent.yaml</code>, and it counts once that file is merged into the
            repository's default branch. To take an issue, type the command on its card in a
            session opened in that repository.
          </div>
          <div className="mq-top">
            <label className="mq-muted" htmlFor="mq-project">Project</label>
            <select id="mq-project" value={current} onChange={ev => setChosen(ev.target.value)}>
              {projects.map((p, i) => (
                <option key={i} value={text(p.project)}>
                  {text(p.project)}{p.listed === false ? " (in no project)" : ""}
                </option>
              ))}
            </select>
            {read && (
              <span className="mq-muted">
                read at {read}
                {data && data.from_cache === true
                  ? ", GitHub's answers from the kept copy (up to 15 minutes old)" : ""}
              </span>
            )}
          </div>
          {err && (
            <div style={{ color: "var(--red)", fontSize: 12, marginBottom: 8 }}>could not do that: {err}</div>
          )}
          {note && <div style={{ color: "var(--green)", fontSize: 12, marginBottom: 8 }}>{note}</div>}
          {repos.length === 0 && !err && (
            <div className="mq-muted">This project has no repository on this computer.</div>
          )}
          {repos.map((e, i) => (
            <QueueRepo key={text(e.path) || text(e.repo) || String(i)} e={e} busy={busy} onSwitch={onSwitch} />
          ))}
        </div>
      </div>
    );
  }

  window.QueuePanel = QueuePanel;
})();
