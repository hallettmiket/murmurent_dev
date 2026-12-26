/* Purpose: The dashboard's board for lab-in-the-loop projects. For each loop
            in the repositories on this computer it shows the cycle, the four
            stages (design, make, test, analyze) as four columns, each memo
            as a card, what is signed, who each step waits on, and the
            command to type next. It only reads: there is no button here
            that signs, sends, files, accepts or decides anything.
   Author:  Timothy Wu (with Claude Code)
   Date:    2026-12-25
   Input:   GET /api/loop/board, and GET /api/loop/check when the "check"
            button is pressed (src/murmurent/dashboard/loop_board.py).
   Output:  window.LoopBoard, a React component. It draws nothing when no
            repository on this computer has a loop.

   Everything the server sends is shown as text. Nothing here builds a link
   or markup from a record's text. What is shown for a project depends on
   its sensitivity, and the server decides that, not this file.
   Guide: docs/lab_loop.md, "On the dashboard". */

(function () {
  const STAGE_WORDS = { DESIGN: "Design", MAKE: "Make", TEST: "Test", ANALYZE: "Analyze" };
  const STAGE_ORDER = ["DESIGN", "MAKE", "TEST", "ANALYZE"];
  const STAGE_DOES = {
    DESIGN: "The plan of the cycle: written, audited, then signed.",
    MAKE: "Memos that ask for something to be made.",
    TEST: "Memos that ask for something to be measured.",
    ANALYZE: "The context pack, the analysis and the decision.",
  };

  /* The server's answer is treated as something that may lack any field. */
  const text = (v) => (v === null || v === undefined ? "" : String(v));
  const list = (v) => (Array.isArray(v) ? v : []);
  const dict = (v) => (v && typeof v === "object" && !Array.isArray(v) ? v : {});

  const CSS = `
    .lb-top { display: flex; flex-wrap: wrap; gap: 10px; align-items: center; margin-bottom: 10px; }
    .lb-top select { font-family: var(--mono); font-size: 12px; padding: 3px 6px;
      border: 1px solid var(--rule-strong); border-radius: 2px; background: var(--card);
      color: var(--ink); max-width: 100%; }
    .lb-label { font-family: var(--mono); font-size: 10px; letter-spacing: 1px;
      text-transform: uppercase; color: var(--muted); }
    .lb-facts { font-size: 13px; color: var(--ink-2); margin-bottom: 10px; line-height: 1.6; }
    .lb-facts b { color: var(--purple-deep); }
    .lb-note { font-size: 12px; color: var(--muted); }
    .lb-warn { font-size: 12px; color: var(--tiger-deep); }
    .lb-bad { font-size: 12px; color: var(--red); }
    .lb-scale { display: flex; align-items: stretch; gap: 6px; margin: 4px 0 4px; flex-wrap: wrap; }
    .lb-scale-end { font-family: var(--mono); font-size: 10px; letter-spacing: 1px;
      text-transform: uppercase; color: var(--muted); align-self: center; }
    .lb-place { flex: 1 1 120px; border: 1px solid var(--rule-strong); border-radius: 2px;
      padding: 5px 8px; font-size: 12px; color: var(--muted); background: var(--paper); }
    .lb-place.here { border: 2px solid var(--purple); color: var(--purple-deep);
      background: var(--card); font-weight: 600; }
    .lb-place.unbuilt { border-style: dashed; color: var(--muted-2); }
    .lb-cols { display: grid; grid-template-columns: repeat(4, minmax(0, 1fr)); gap: 10px;
      margin-top: 12px; }
    @media (max-width: 900px) { .lb-cols { grid-template-columns: repeat(2, minmax(0, 1fr)); } }
    .lb-col { border: 1px solid var(--rule); border-radius: 2px; background: var(--paper);
      min-width: 0; display: flex; flex-direction: column; }
    .lb-col > h3 { margin: 0; padding: 7px 10px; font-family: var(--serif); font-size: 14px;
      font-weight: 600; color: var(--purple-deep); border-bottom: 1px solid var(--rule);
      display: flex; align-items: center; gap: 8px; }
    .lb-col.now { border-color: var(--purple); }
    .lb-col.now > h3 { background: var(--purple); color: #fff; border-bottom-color: var(--purple); }
    .lb-dot { width: 8px; height: 8px; border-radius: 50%; background: var(--tiger);
      display: inline-block; animation: lb-breathe 2.4s ease-in-out infinite; }
    @keyframes lb-breathe { 0%, 100% { opacity: 1; } 50% { opacity: 0.35; } }
    @media (prefers-reduced-motion: reduce) { .lb-dot { animation: none; } }
    .lb-col-body { padding: 8px; display: flex; flex-direction: column; gap: 8px; }
    .lb-card { background: var(--card); border: 1px solid var(--rule-strong); border-radius: 2px;
      padding: 7px 9px; font-size: 12px; min-width: 0; overflow-wrap: anywhere; }
    .lb-card.waits { border-left: 3px solid var(--tiger); }
    .lb-card .lb-id { font-family: var(--mono); font-weight: 700; font-size: 12px;
      color: var(--purple-deep); }
    .lb-row { display: flex; flex-wrap: wrap; gap: 5px; align-items: center; margin-bottom: 4px; }
    .lb-line { margin-top: 3px; color: var(--ink-2); }
    .lb-cmd { display: block; font-family: var(--mono); font-size: 11px; background: var(--paper-2);
      border: 1px solid var(--rule); border-radius: 2px; padding: 3px 6px; margin-top: 3px;
      color: var(--ink); overflow-wrap: anywhere; user-select: all; }
    .lb-open { margin-top: 6px; border: 0; background: none; padding: 0; cursor: pointer;
      font-family: var(--mono); font-size: 10px; letter-spacing: 0.5px; color: var(--purple); }
    .lb-detail { margin-top: 6px; padding-top: 6px; border-top: 1px dotted var(--rule-strong);
      color: var(--ink-2); }
    .lb-detail ul { margin: 3px 0 6px; padding-left: 16px; }
    .lb-check { margin-top: 12px; border: 1px solid var(--rule); border-radius: 2px;
      padding: 8px 10px; font-size: 12px; background: var(--paper); }
    .lb-check ul { margin: 4px 0 0; padding-left: 16px; }
  `;

  /* A command to type, as text to copy. Nothing runs from here. */
  function Command({ line }) {
    const words = text(line);
    const [copied, setCopied] = React.useState(false);
    if (!words) return null;
    const copy = () => {
      try {
        if (navigator.clipboard) {
          navigator.clipboard.writeText(words).then(() => setCopied(true), () => {});
        }
      } catch (_) { /* the text can still be selected by hand */ }
    };
    return (
      <span>
        <code className="lb-cmd">{words}</code>
        <button type="button" className="lb-open" onClick={copy}
                title="Copy this line, then paste it in a terminal in the repository">
          {copied ? "copied" : "copy"}
        </button>
      </span>
    );
  }

  function Pill({ tone, children }) {
    return <span className={"pill " + text(tone)}>{children}</span>;
  }

  function SignedPill({ signed }) {
    return signed ? <Pill tone="green">signed</Pill> : <Pill tone="amber">not signed</Pill>;
  }

  /* A memo's state as one short word and a colour. */
  function stateTone(state, final) {
    const s = text(state);
    if (s.indexOf("signature broken") !== -1 || s === "unreadable") return "red";
    if (s === "accepted" || s === "admitted despite failure") return "green";
    if (s === "closed as failed" || s === "declined") return "outline";
    if (s === "returned" || s === "proposed") return "amber";
    return final ? "outline" : "tiger";
  }

  /* Who signs a record and what the signature covers: the guide's table. */
  function Covers({ signs, which }) {
    const row = dict(dict(signs)[which]);
    if (!row.covers) return null;
    return (
      <div className="lb-line">
        <span className="lb-label">its signature</span>
        <div>Signed by {text(row.who)}. It covers {text(row.covers)}.
          A later change to any of these undoes the signature.</div>
      </div>
    );
  }

  function History({ lines }) {
    if (!Array.isArray(lines)) return null;
    if (lines.length === 0) return <div className="lb-note">No history lines yet.</div>;
    return (
      <div className="lb-line">
        <span className="lb-label">history</span>
        <ul>
          {lines.map((h, i) => {
            const line = dict(h);
            return (
              <li key={i}>
                {text(line.date)} · {text(line.by)} · {text(line.to)}
                {line.at_terminal ? "" : " (not at a terminal)"}
                {line.text ? " · " + text(line.text) : ""}
              </li>
            );
          })}
        </ul>
      </div>
    );
  }

  /* One card. `more` is what opens in place when the card is opened. */
  function Card({ id, waits, isOpen, onToggle, children, more }) {
    return (
      <div className={"lb-card" + (waits ? " waits" : "")}>
        {children}
        {more && (
          <button type="button" className="lb-open" aria-expanded={!!isOpen}
                  onClick={() => onToggle(id)}>
            {isOpen ? "▾ less" : "▸ history and signature"}
          </button>
        )}
        {more && isOpen && <div className="lb-detail">{more}</div>}
      </div>
    );
  }

  function Waiting({ who, command }) {
    if (!who && !command) return null;
    return (
      <div className="lb-line">
        {who ? <div><span className="lb-label">waiting on</span> {text(who)}</div> : null}
        <Command line={command} />
      </div>
    );
  }

  function DesignCard({ entry, cycle, signs, open, onToggle }) {
    const d = cycle.design;
    if (!d) return <div className="lb-note">Withheld for this project.</div>;
    const design = dict(d);
    const record = dict(entry.loop_record);
    const cards = [];
    if (cycle.current && entry.loop_record && !record.signed) {
      cards.push(
        <Card key="loop" id="loop" waits={true} isOpen={open === "loop"} onToggle={onToggle}
              more={<><History lines={record.history} /><Covers signs={signs} which="loop" /></>}>
          <div className="lb-row"><span className="lb-id">loop record</span>
            <SignedPill signed={false} /></div>
          <div className="lb-line">{text(record.why) || "not signed"}</div>
          <Waiting who={entry.lead} command={design.signed ? "" : cycle.next} />
        </Card>
      );
    }
    cards.push(
      <Card key="design" id="design" waits={!design.signed} isOpen={open === "design"}
            onToggle={onToggle}
            more={<><History lines={design.history} /><Covers signs={signs} which="design" /></>}>
        <div className="lb-row"><span className="lb-id">design</span>
          <SignedPill signed={!!design.signed} />
          {design.audit ? <Pill tone="outline">audit: {text(design.audit)}</Pill> : null}
        </div>
        <div className="lb-line">
          {design.signed
            ? "Signed" + (design.signed_by ? " by " + text(design.signed_by) : "")
              + (design.signed_on ? " on " + text(design.signed_on) : "")
            : text(design.state)}
        </div>
        {design.audit_line ? <div className="lb-line lb-note">{text(design.audit_line)}</div> : null}
        {design.amendments ? (
          <div className="lb-warn">Amended after data {text(design.amendments)} time(s).</div>
        ) : null}
        {list(design.problems).map((p, i) => <div key={i} className="lb-bad">{text(p)}</div>)}
        {!design.signed && design.why ? <div className="lb-line">{text(design.why)}</div> : null}
        {!design.signed ? <Waiting who={design.waiting_on} command={design.next} /> : null}
      </Card>
    );
    return <>{cards}</>;
  }

  function MemoCard({ memo, signs, open, onToggle }) {
    const m = dict(memo);
    const id = "memo:" + text(m.memo);
    const hasMore = Array.isArray(m.history) || m.title !== undefined;
    const more = hasMore ? (
      <>
        {m.title ? <div className="lb-line"><span className="lb-label">title</span> {text(m.title)}</div> : null}
        <History lines={m.history} />
        <Covers signs={signs} which="memo" />
        {m.returns ? <Covers signs={signs} which="return" /> : null}
      </>
    ) : <Covers signs={signs} which="memo" />;
    return (
      <Card id={id} waits={!m.final} isOpen={open === id} onToggle={onToggle} more={more}>
        <div className="lb-row">
          <span className="lb-id">{text(m.memo)}</span>
          <Pill tone={stateTone(m.state, m.final)}>{text(m.state) || "no state"}</Pill>
          <SignedPill signed={!!m.signed} />
        </div>
        {m.assigned_to || m.due ? (
          <div className="lb-line">
            {m.assigned_to ? "for " + text(m.assigned_to) : ""}
            {m.assigned_to && m.due ? " · " : ""}
            {m.due ? "due " + text(m.due) : ""}
          </div>
        ) : null}
        {m.returns !== undefined ? (
          <div className="lb-line">
            {m.returns ? text(m.returns) + (m.returns === 1 ? " return" : " returns") : "no return yet"}
            {m.verdict ? " · verdict " + text(m.verdict) : ""}
            {m.outcome ? " · " + text(m.outcome)
              + (m.accepted_by ? " by " + text(m.accepted_by) : "")
              + (m.accepted_on ? " on " + text(m.accepted_on) : "") : ""}
          </div>
        ) : null}
        {m.booking ? <div className="lb-line">{text(m.booking)}</div> : null}
        {list(m.notes).map((n, i) => <div key={i} className="lb-warn">{text(n)}</div>)}
        {!m.final ? <Waiting who={m.waiting_on} command={m.next} /> : null}
      </Card>
    );
  }

  function MemoColumn({ cycle, stage, signs, open, onToggle }) {
    const mine = list(cycle.memos).filter((m) => {
      const s = text(dict(m).stage);
      return stage === "make" ? s === "make" : s !== "make";
    });
    /* What still waits on a person comes first; the order is otherwise the server's. */
    const sorted = mine.filter((m) => !dict(m).final).concat(mine.filter((m) => dict(m).final));
    if (sorted.length === 0) return <div className="lb-note">No {stage} memo in this cycle.</div>;
    return <>{sorted.map((m, i) => (
      <MemoCard key={text(dict(m).memo) || i} memo={m} signs={signs} open={open} onToggle={onToggle} />
    ))}</>;
  }

  function AnalyzeColumn({ entry, cycle, signs, open, onToggle }) {
    if (cycle.packs === undefined && cycle.decision === undefined) {
      return <div className="lb-note">Withheld for this project.</div>;
    }
    const packs = list(cycle.packs);
    const decision = cycle.decision ? dict(cycle.decision) : null;
    const atAnalysis = cycle.current && text(cycle.stage) === "ANALYZE";
    return (
      <>
        {packs.length === 0 && !decision && !atAnalysis
          ? <div className="lb-note">Nothing yet. The pack is built when every memo of the cycle has reached its end.</div>
          : null}
        {packs.map((p, i) => {
          const pack = dict(p);
          return (
            <div key={i} className="lb-card">
              <div className="lb-row"><span className="lb-id">context pack {text(pack.pack)}</span>
                {pack.with_reading ? <Pill tone="outline">with the researchers' reading</Pill> : null}
              </div>
              <div className="lb-line lb-note">Under the data root: {text(pack.path)}</div>
            </div>
          );
        })}
        {atAnalysis ? (
          <div className="lb-card waits">
            <div className="lb-row"><span className="lb-id">analysis</span></div>
            <Waiting who={cycle.waiting_on} command={cycle.next} />
          </div>
        ) : null}
        {decision ? (
          <Card id="decision" waits={!decision.signed} isOpen={open === "decision"} onToggle={onToggle}
                more={<Covers signs={signs} which="decision" />}>
            <div className="lb-row"><span className="lb-id">decision {text(decision.id)}</span>
              <SignedPill signed={!!decision.signed} />
            </div>
            <div className="lb-line">
              {text(decision.decision) || "no choice recorded"}
              {decision.outcome ? ", recorded as " + text(decision.outcome) : ""}
              {decision.signed_by ? " · " + text(decision.signed_by) : ""}
              {decision.signed_on ? " on " + text(decision.signed_on) : ""}
            </div>
            {!decision.signed && decision.why ? <div className="lb-bad">{text(decision.why)}</div> : null}
            {decision.draft ? (
              <div className="lb-warn">Written and not signed. Run the deciding command again in a terminal.</div>
            ) : null}
          </Card>
        ) : null}
      </>
    );
  }

  /* The scale from "people do the work" to "a model does the work". */
  function Spectrum({ places, involvement }) {
    const all = list(places);
    if (all.length === 0) return null;
    const here = all.find((p) => text(dict(p).key) === text(involvement));
    return (
      <div>
        <div className="lb-scale" role="list" aria-label="How much of the loop is left to people">
          <span className="lb-scale-end">people do the work</span>
          {all.map((p, i) => {
            const place = dict(p);
            const isHere = here === p;
            return (
              <span key={i} role="listitem"
                    className={"lb-place" + (isHere ? " here" : "") + (place.built ? "" : " unbuilt")}>
                {isHere ? "● " : ""}{text(place.label) || text(place.key)}
                {place.built ? "" : " (not available yet)"}
              </span>
            );
          })}
          <span className="lb-scale-end">a model does the work</span>
        </div>
        <div className="lb-note">
          {here
            ? text(dict(here).who_signs)
            : "The loop record says \"" + text(involvement) + "\", which is not a place on this scale."}
        </div>
      </div>
    );
  }

  function CheckResult({ result }) {
    const r = dict(result);
    if (r.error) return <div className="lb-check lb-bad">The check could not be read: {text(r.error)}</div>;
    const findings = list(r.findings);
    return (
      <div className="lb-check">
        <div>
          <b>{r.ok ? "Every record is in order." : text(r.problems) + (r.problems === 1 ? " problem." : " problems.")}</b>
          {r.notes ? " " + text(r.notes) + (r.notes === 1 ? " note." : " notes.") : ""}
          <span className="lb-note"> Checked in {text(r.seconds)} s{r.checked_at ? ", " + clock(r.checked_at) : ""}.
            The check changed nothing.</span>
        </div>
        {r.withheld ? (
          <div className="lb-warn">The sentences are withheld for this project. Read them in a terminal, in the repository.</div>
        ) : null}
        {findings.length > 0 ? (
          <ul>
            {findings.map((f, i) => {
              const finding = dict(f);
              return (
                <li key={i} className={finding.level === "problem" ? "lb-bad" : "lb-note"}>
                  {text(finding.level)}{finding.where ? " · " + text(finding.where) : ""}: {text(finding.message)}
                </li>
              );
            })}
          </ul>
        ) : null}
        {r.more ? <div className="lb-note">And {text(r.more)} more, not shown.</div> : null}
      </div>
    );
  }

  function clock(iso) {
    try {
      const d = new Date(text(iso));
      return isNaN(d.getTime()) ? text(iso) : d.toLocaleTimeString();
    } catch (_) { return text(iso); }
  }

  function Board({ span }) {
    const [data, setData] = React.useState(null);
    const [busy, setBusy] = React.useState(false);
    const [err, setErr] = React.useState(null);
    const [chosen, setChosen] = React.useState("");
    const [cycleNo, setCycleNo] = React.useState(null);
    const [open, setOpen] = React.useState("");
    const [checks, setChecks] = React.useState({});
    const [checking, setChecking] = React.useState(false);

    const load = async () => {
      setBusy(true);
      try {
        const r = await fetch("/api/loop/board");
        if (!r.ok) throw new Error("the dashboard answered " + r.status);
        setData(dict(await r.json()));
        setErr(null);
      } catch (ex) {
        setErr(text(ex && ex.message ? ex.message : ex));
      } finally {
        setBusy(false);
      }
    };
    React.useEffect(() => { load(); }, []);

    /* Every loop, with the repository it is in. */
    const loops = [];
    list(dict(data).repos).forEach((r) => {
      const repo = dict(r);
      list(repo.loops).forEach((l) => {
        const entry = dict(l);
        loops.push({ key: text(repo.path) + " | " + text(entry.loop), repo: text(repo.repo),
                     path: text(repo.path), entry: entry });
      });
    });
    if (loops.length === 0) return null;      /* no loop on this computer: draw nothing */

    const current = loops.find((l) => l.key === chosen) || loops[0];
    const entry = current.entry;
    const cycles = list(entry.cycles).map(dict);
    const cycle = cycles.find((c) => c.cycle === cycleNo) || cycles.find((c) => c.current)
      || cycles[cycles.length - 1] || null;
    const signs = dict(dict(data).signs);
    // No inherited names: a project called "constructor" is a key like any other.
    const groups = Object.create(null);
    loops.forEach((l) => {
      const project = text(l.entry.project) || l.repo;
      (groups[project] = groups[project] || []).push(l);
    });
    const choose = (key) => { setChosen(key); setCycleNo(null); setOpen(""); };
    const toggle = (id) => setOpen(open === id ? "" : id);

    const runCheck = async () => {
      setChecking(true);
      let result;
      try {
        const r = await fetch("/api/loop/check?path=" + encodeURIComponent(current.path)
                              + "&loop=" + encodeURIComponent(text(entry.loop)));
        const j = dict(await r.json().catch(() => ({})));
        result = r.ok ? j : { error: text(j.detail) || ("the dashboard answered " + r.status) };
      } catch (ex) {
        result = { error: text(ex && ex.message ? ex.message : ex) };
      }
      setChecks(Object.assign({}, checks, { [current.key]: result }));
      setChecking(false);
    };

    const stage = cycle ? text(cycle.stage) : "";
    const record = dict(entry.loop_record);
    return (
      <div className={"panel " + text(span || "c-12")}>
        <style>{CSS}</style>
        <header>
          <h2>Lab in the loop</h2>
          <span>
            <span className="lb-note" style={{marginRight: 8}}>
              {dict(data).read_at ? "read " + clock(dict(data).read_at) : ""}
            </span>
            <button className="btn sm" disabled={busy} onClick={load}
                    title="Read the loops again from the files on this computer">
              {busy ? "reading…" : "↻ refresh"}
            </button>
          </span>
        </header>
        <div className="body">
          <div className="lb-note" style={{marginBottom: 10}}>
            A loop is one question worked in cycles of design, make, test and analyze.
            This board only reads. Signing, sending, filing and deciding are done by a
            person in a terminal, and each card shows the command to type.
          </div>
          {err ? <div className="lb-bad" style={{marginBottom: 8}}>Could not read the loops again: {err}</div> : null}

          <div className="lb-top">
            <span className="lb-label">loop</span>
            <select value={current.key} onChange={(e) => choose(e.target.value)} aria-label="Loop">
              {Object.keys(groups).sort().map((project) => (
                <optgroup key={project} label={"project " + project}>
                  {groups[project].map((l) => (
                    <option key={l.key} value={l.key}>
                      {text(l.entry.loop)}{l.repo && l.repo !== project ? " (" + l.repo + ")" : ""}
                    </option>
                  ))}
                </optgroup>
              ))}
            </select>
            {cycles.length > 0 ? <span className="lb-label">cycle</span> : null}
            {cycles.map((c) => (
              <button key={text(c.cycle)} type="button"
                      className={"btn sm" + (cycle && c.cycle === cycle.cycle ? " primary" : "")}
                      aria-pressed={!!(cycle && c.cycle === cycle.cycle)}
                      onClick={() => { setCycleNo(c.cycle); setOpen(""); }}>
                {text(c.cycle)}{c.current ? " (current)" : ""}
              </button>
            ))}
            <span style={{flex: 1}}></span>
            {entry.checkable === false ? null : (
              <button className="btn sm" disabled={checking} onClick={runCheck}
                      title="Ask what murmurent loop check reports for this loop. It changes nothing.">
                {checking ? "checking…" : "check this loop"}
              </button>
            )}
          </div>
          {entry.name_note ? <div className="lb-bad">{text(entry.name_note)}</div> : null}

          {entry.error ? (
            <div>
              <div className="lb-bad">{text(entry.error)}</div>
              <Command line={entry.status_command} />
            </div>
          ) : (
            <>
              <div className="lb-facts">
                {entry.question ? <div><b>Question.</b> {text(entry.question)}</div> : null}
                <div>
                  {entry.sensitivity ? <Pill tone="outline">{text(entry.sensitivity)}</Pill> : null}{" "}
                  {entry.kind ? <span>Kind: {text(entry.kind)}. </span> : null}
                  {entry.lead ? <span>Lead: {text(entry.lead)}. </span> : null}
                  {list(entry.designated_members).length > 0
                    ? <span>Designated members: {list(entry.designated_members).map(text).join(", ")}. </span>
                    : null}
                  {entry.loop_record ? (
                    <span>Loop record: {record.signed
                      ? "signed" + (record.by ? " by " + text(record.by) : "") + (record.on ? " on " + text(record.on) : "")
                      : "not signed"}. </span>
                  ) : null}
                  {entry.max_cycles ? <span>Cycle {text(entry.cycle)} of at most {text(entry.max_cycles)}. </span> : null}
                </div>
                {entry.withheld ? (
                  <div className="lb-warn">
                    This project is protected, so the board shows only the loop's name, its
                    cycle and stage, and each memo's state. Read the rest in a terminal, in
                    the repository:
                    <Command line={entry.status_command} />
                  </div>
                ) : null}
              </div>

              <Spectrum places={dict(data).spectrum} involvement={entry.involvement} />

              {cycle ? (
                <>
                  {STAGE_ORDER.indexOf(stage) === -1 && stage ? (
                    <div className="lb-note" style={{marginTop: 10}}>
                      {stage === "STOPPED" ? "The loop is stopped."
                        : stage === "DECIDED" ? "This cycle is decided."
                        : stage === "NOT DECIDED" ? "This cycle has no signed decision."
                        : "Stage: " + stage}
                    </div>
                  ) : null}
                  {cycle.current && (cycle.next || cycle.waiting_on) && STAGE_ORDER.indexOf(stage) !== -1 ? (
                    <div className="lb-line" style={{marginTop: 10, fontSize: 13}}>
                      <b>Next.</b> {cycle.waiting_on ? "Waiting on " + text(cycle.waiting_on) + "." : ""}
                      <Command line={cycle.next} />
                    </div>
                  ) : null}
                  <div className="lb-cols">
                    {STAGE_ORDER.map((s) => (
                      <div key={s} className={"lb-col" + (stage === s ? " now" : "")}>
                        <h3 title={STAGE_DOES[s]}>
                          {stage === s ? <span className="lb-dot" aria-hidden="true"></span> : null}
                          {STAGE_WORDS[s]}
                          {stage === s ? <span className="lb-label" style={{color: "#fff"}}>now</span> : null}
                        </h3>
                        <div className="lb-col-body">
                          {s === "DESIGN" ? <DesignCard entry={entry} cycle={cycle} signs={signs} open={open} onToggle={toggle} /> : null}
                          {s === "MAKE" ? <MemoColumn cycle={cycle} stage="make" signs={signs} open={open} onToggle={toggle} /> : null}
                          {s === "TEST" ? <MemoColumn cycle={cycle} stage="test" signs={signs} open={open} onToggle={toggle} /> : null}
                          {s === "ANALYZE" ? <AnalyzeColumn entry={entry} cycle={cycle} signs={signs} open={open} onToggle={toggle} /> : null}
                        </div>
                      </div>
                    ))}
                  </div>
                </>
              ) : <div className="lb-note" style={{marginTop: 10}}>This loop has no cycle yet.</div>}
            </>
          )}

          {checks[current.key] ? <CheckResult result={checks[current.key]} /> : null}
        </div>
      </div>
    );
  }

  /* If drawing the board ever fails, the rest of the dashboard still draws. */
  class Guard extends React.Component {
    constructor(props) { super(props); this.state = { failed: false }; }
    static getDerivedStateFromError() { return { failed: true }; }
    render() {
      if (!this.state.failed) return this.props.children;
      return (
        <div className={"panel " + text(this.props.span || "c-12")}>
          <header><h2>Lab in the loop</h2></header>
          <div className="body" style={{fontSize: 12, color: "var(--muted)"}}>
            The board could not be drawn. The same is printed by murmurent loop status,
            run in the repository.
          </div>
        </div>
      );
    }
  }

  function LoopBoard({ span = "c-12" }) {
    return <Guard span={span}><Board span={span} /></Guard>;
  }

  window.LoopBoard = LoopBoard;
})();
