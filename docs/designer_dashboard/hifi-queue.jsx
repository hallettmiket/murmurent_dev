/* Purpose: The dashboard's panel for the shared issue queue: a project
            selector, a turn on or turn off button for each repository of the chosen
            project, and the queue itself as three lanes of cards.
   Author:  Timothy Wu (with Claude Code)
   Date:    2026-12-25
   Input:   GET /api/queue/panel (read only) and POST /api/queue/switch, both
            served by src/murmurent/dashboard/queue_panel.py.
   Output:  window.QueuePanel, which hifi-app.jsx places in the page.

   What the turn on button is: the queue's own switch for one repository, the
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
    .mq-top select { font-family: var(--sans); font-size: 13px; padding: 3px 6px;
                     border: 1px solid var(--rule-strong); border-radius: 2px; background: var(--card); }
    .mq-muted { color: var(--muted); font-size: 13px; }
    .mq-intro { max-width: 900px; margin-bottom: 12px; font-size: 14px; line-height: 1.5; }
    .mq-intro p { margin: 0 0 6px; }
    .mq-why { margin: 0 0 8px; font-size: 14px; }
    .mq-repo { margin-bottom: 16px; padding-bottom: 12px; border-bottom: 1px solid var(--rule); }
    .mq-head { display: flex; align-items: center; gap: 10px; flex-wrap: wrap; margin-bottom: 8px; font-size: 13px; }
    .mq-chip { font-size: 13px; padding: 1px 6px; border: 1px solid; border-radius: 4px; }
    .mq-lanes { display: grid; grid-template-columns: repeat(3, minmax(0, 1fr)); gap: 12px; }
    .mq-lane { position: relative; overflow: hidden; min-height: 86px; padding: 10px 8px 4px;
               border: 1px solid var(--rule); border-radius: 3px; background: var(--paper); }
    .mq-lane h4 { margin: 0 0 6px; font-size: 14px; font-weight: 600; color: var(--ink); }
    .mq-empty { color: var(--muted-2); font-size: 13px; padding-bottom: 6px; }
    .mq-card { margin-bottom: 6px; padding: 6px 8px; font-size: 13px; overflow-wrap: anywhere;
               background: var(--card); border: 1px solid var(--rule-strong);
               border-left: 3px solid var(--purple); border-radius: 2px; }
    .mq-claimed .mq-card { border-left-color: var(--tiger); }
    .mq-submitted .mq-card { border-left-color: var(--green); }
    .mq-sub { margin-top: 3px; color: var(--muted); font-size: 13px; }
    .mq-cmd { font-family: var(--mono); font-size: 13px; padding: 1px 4px; background: var(--paper-2);
              border-radius: 2px; user-select: all; }
    .mq-foot { margin-top: 8px; font-size: 13px; color: var(--muted); }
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
            To work on it, open Claude Code in this repository and type: <code className="mq-cmd">{c.pick}</code>
          </div>
        )}
        {lane === "ready" && text(c.note) && <div className="mq-sub">note: {c.note}</div>}
        {lane === "claimed" && (
          <div className="mq-sub">
            {text(c.holder) ? "taken by " + c.holder : "taken by another account"}
            {c.mine === true ? " (you)" : ""}
            {text(c.until) ? ", until " + c.until : ""}
            {text(c.reason).includes("changed") ? ". Its text changed after it was marked ready." : ""}
          </div>
        )}
        {lane === "submitted" && (
          <div className="mq-sub">
            {pull
              ? <a href={pull} target="_blank" rel="noreferrer">proposed change #{c.pull} ↗</a>
              : <span>The proposed change waits for review. The issue's page links to it.</span>}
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

  /* The state of the queue in one repository, in a word and a colour. */
  function stateWords(e) {
    if (e.state === "run") return { words: "On", colour: "var(--green)" };
    if (e.state === "off") return { words: "Off", colour: "var(--muted)" };
    if (e.state === "error") return { words: "Could not be read", colour: "var(--red)" };
    return { words: "Not working yet", colour: "var(--tiger-deep)" };
  }

  /* The other folders on this computer that hold the same repository. */
  function OtherCopies({ copies }) {
    const rows = list(copies).filter(c => c && text(c.path));
    if (rows.length === 0) return null;
    return (
      <details className="mq-foot">
        <summary style={{ cursor: "pointer" }}>
          This computer has {rows.length} other {rows.length === 1 ? "copy" : "copies"} of this repository
        </summary>
        <div style={{ margin: "4px 0 0 16px" }}>
          {rows.map((c, i) => (
            <div key={i}>
              <code className="mq-cmd">{c.path}</code>{c.on === true ? " (the queue is turned on in this copy)" : ""}
            </div>
          ))}
        </div>
      </details>
    );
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
    const plain = list(e.plain).map(text).filter(Boolean);
    const details = list(e.stops).concat(list(e.warnings), list(e.notes)).map(text).filter(Boolean);
    const listed = typeof e.waiting === "number";
    const read = clockTime(e.read_at);
    return (
      <div className={"mq-repo" + (running ? " mq-running" : "")}>
        <div className="mq-head">
          {text(e.path) && (
            <button className={"btn sm" + (on ? "" : " primary")} disabled={busy}
                    title="Changes one line in this repository's settings file. It starts no work."
                    onClick={() => onSwitch(e, !on)}>
              {on ? "Turn off" : "Turn on"}
            </button>
          )}
          <b>{text(e.repo)}</b>
          <span className="mq-chip" style={{ color: state.colour, borderColor: state.colour }}>
            {state.words}
          </span>
          {e.asked_github === true && read && (
            <span className="mq-muted">
              GitHub checked at {read}
            </span>
          )}
        </div>
        {text(e.error) && (
          <div style={{ color: "var(--red)", fontSize: 13, marginBottom: 6 }}>{e.error}</div>
        )}
        {plain.map((s, i) => <p key={i} className="mq-why">{s}</p>)}
        {/* The columns are drawn only when the issues were read: empty boxes
            under a queue that is off say nothing. */}
        {listed && (
          <div className="mq-lanes">
            <QueueLane kind="ready" heading="Ready to work on" gh={e.github} cards={e.ready}
                       empty="No issue is ready." />
            <QueueLane kind="claimed" heading="Being worked on" gh={e.github} cards={e.claimed}
                       empty="Nobody is working on an issue." />
            <QueueLane kind="submitted" heading="Waiting for review" gh={e.github} cards={e.submitted}
                       empty="Nothing is waiting for review." />
          </div>
        )}
        {list(e.needs_person).length > 0 && (
          <div className="mq-foot">
            Claude could not finish these, so a person needs to look:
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
            {e.waiting} other open {e.waiting === 1 ? "issue is" : "issues are"} not marked ready.
            To mark one ready, type this in a terminal in this
            repository: <code className="mq-cmd">murmurent queue ready {"<n>"}</code>
            {Number(e.more) > 0 ? " " + e.more + " more issues are not shown; murmurent queue list shows them all." : ""}
          </div>
        )}
        <OtherCopies copies={e.other_copies} />
        {details.length > 0 && (
          <details className="mq-foot">
            <summary style={{ cursor: "pointer" }}>Technical details</summary>
            <ul style={{ margin: "4px 0 0", paddingLeft: 16 }}>
              {details.map((s, i) => <li key={i}>{s}</li>)}
            </ul>
          </details>
        )}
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
        "Turn the issue queue " + (on ? "on" : "off") + " for " + text(e.repo) + "?\n\n" +
        "This changes one line in the repository's settings file (.murmurent.yaml). " +
        "It starts no work.\n\n" +
        "The change counts for everyone in the project once you commit it and it is merged " +
        "into the main version on GitHub. Until then it does nothing.");
      if (!ok) return;
      setBusy(true);
      try {
        const r = await fetch("/api/queue/switch", {
          method: "POST", headers: { "Content-Type": "application/json" },
          body: JSON.stringify({ path: text(e.path), on: on }),
        });
        const j = await r.json().catch(() => ({}));
        if (!r.ok) throw new Error(text(j && j.detail) || ("HTTP " + r.status));
        setNote("The queue is turned " + (on ? "on" : "off") + " for " + text(e.repo) + ". " + text(j && j.note));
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
          <h2>Shared issue queue</h2>
          <button className="btn sm" disabled={busy} onClick={() => load(true)}
                  title="Check GitHub again now. Otherwise it is checked at most every 15 minutes.">
            {busy ? "Checking…" : "Refresh"}
          </button>
        </header>
        <div style={{ padding: "10px 14px" }}>
          <div className="mq-intro">
            <p>
              Share out work on GitHub issues. Someone marks an issue as ready. Another
              project member can then have their own Claude Code work on it. The result comes
              back as a proposed change, and a different person reviews it.
            </p>
            <p>
              <b>Turning the queue on starts no work.</b> It only allows the queue to be used
              for that repository, once the change is merged into the main version on GitHub.
            </p>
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
                updated at {read}
                {data && data.from_cache === true
                  ? ", with GitHub's answers up to 15 minutes old" : ""}
              </span>
            )}
          </div>
          {err && (
            <div style={{ color: "var(--red)", fontSize: 13, marginBottom: 8 }}>That did not work: {err}</div>
          )}
          {note && <div style={{ color: "var(--green)", fontSize: 13, marginBottom: 8 }}>{note}</div>}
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
