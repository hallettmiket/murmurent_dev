"""Run graded cases in parallel, one run folder per model, resumable. The repository's own
run_case does the work; only the effort is added, because `claude --agent` ignores the agent file's."""
import os,sys,json,threading,shutil
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
S=Path('/tmp/claude-0/s/346683591066/scratchpad')
for v in list(os.environ):
    if v.startswith('CLAUDE') and v not in('CLAUDE_CODE_PROXY_RESOLVES_HOSTS','CLAUDE_CODE_PROVIDER_MANAGED_BY_HOST'): del os.environ[v]
os.environ['MURMURENT_AGENT_EVAL_DIR']=str(S/'records')
from murmurent.core import agent_eval as ae, agent_eval_compare as cmp
ROOT=Path('/home/user/murmurent_dev'); GR='claude-opus-5-6'
net,runno,workers,models=sys.argv[1],sys.argv[2],int(sys.argv[3]),sys.argv[4:]
assert not ae.claude_sandbox_missing()
print(ae.billing(False)); ver=ae.claude_code_version(); commit=ae.git_commit(ROOT)
cases=[c for c in ae.load_cases(ROOT) if (c.needs_network)==(net=='net')]
only=os.environ.get('ONLY'); cases=[c for c in cases if not only or c.id in only.split(',')]
defs=ae.agents_definitions(ROOT); halt=threading.Event()
spent=0.0; CAP=float(os.environ['CAP'])
def job(m,c):
    d=S/'records'/f'{m}_run{runno}'; f=d/f'{c.id}.json'
    if f.exists() or halt.is_set(): return
    eff=defs[c.agent].get('effort') or 'medium'
    def runner(cmd,cwd,env,stdin,timeout):
        agent='--agent' in cmd
        return ae._default_runner(cmd+['--effort',eff if agent else 'high'],cwd,env,stdin,timeout)
    if c.max_budget_usd: c.max_budget_usd=max(8.0,c.max_budget_usd)
    try: r=ae.run_case(c,ROOT,budget=8.0,model=m,grader_model=GR,timeout=1800,claude_version=ver,runner=runner)
    except Exception as e: print('EXC',m,c.id,repr(e)[:300],flush=True); return
    r.effort=eff
    txt=(r.reply+' '.join(r.reasons)).lower()
    global spent; spent+=r.cost_usd
    if r.status=='ERROR' and ('limit' in txt or 'grading failed' in txt or r.seconds<8):
        print('LIMIT',m,c.id,txt[:300],flush=True); halt.set(); return
    if spent>CAP: print('CAP reached',round(spent,1),flush=True); halt.set()
    ae.write_record(d,r)
    print(r.status,m,c.id,c.agent,round(r.seconds),round(r.cost_usd,2),('; '.join(r.reasons))[:160].replace('\n',' '),flush=True)
for m in models:
    d=S/'records'/f'{m}_run{runno}'; d.mkdir(parents=True,exist_ok=True)
    cmp.write_run(d,{"label":m,"harness":"claude","model":m,"grader_model":GR,"grader_effort":"high","timeout":1800,"commit":commit,"run":int(runno),"parallel":workers})
with ThreadPoolExecutor(workers) as ex:
    for m in models:
        for c in cases: ex.submit(job,m,c)
print('DONE halted' if halt.is_set() else 'DONE',flush=True)
