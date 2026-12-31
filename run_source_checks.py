"""Run the `run:` steps of a public PR head's own workflows, at that exact commit.

No tokens and no secrets: the source is public and cloned anonymously.
Steps are read from the workflow files at the tested commit. `uses:` steps are
not executed (checkout is done here; Node is set up by the carrier). The
source repository's own provenance guard needs a GitHub event from that
repository, so it is reported as SKIPPED, never as passed.
"""
import os, re, subprocess, sys, time, yaml
spec = yaml.safe_load(open("target.yml"))
fails = 0; ran = 0; skipped = []
src = os.path.abspath("source")
subprocess.run(["git", "clone", "-q", f"https://github.com/{spec['repo']}.git", src], check=True)
def git(*a): return subprocess.check_output(["git", "-C", src, *a], text=True).strip()
subprocess.run(["git", "-C", src, "fetch", "-q", "origin", f"pull/{spec['pr']}/head"], check=True)
subprocess.run(["git", "-C", src, "checkout", "-q", "--detach", spec["sha"]], check=True)
assert git("rev-parse", "HEAD") == spec["sha"]
print("SOURCE", spec["repo"], "PR", spec["pr"], "HEAD", spec["sha"], "TREE", git("rev-parse", "HEAD^{tree}"), flush=True)
main = spec["main"]
subprocess.run(["git", "-C", src, "-c", "user.name=ci", "-c", "user.email=ci@localhost", "merge", "-q", "--no-edit", main], check=True)
tested = git("rev-parse", "HEAD")
print("TESTED_MERGE_WITH_MAIN", main, "TREE", git("rev-parse", "HEAD^{tree}"), flush=True)
changed = git("diff", "--name-only", main, "HEAD").splitlines()
def rx(p):
    out = ""; i = 0
    while i < len(p):
        if p.startswith("**/", i): out += "(?:.*/)?"; i += 3
        elif p.startswith("**", i): out += ".*"; i += 2
        elif p[i] == "*": out += "[^/]*"; i += 1
        elif p[i] == "?": out += "[^/]"; i += 1
        else: out += re.escape(p[i]); i += 1
    return re.compile(out + r"\Z")
def selected(path):
    wf = yaml.safe_load(open(os.path.join(src, path)))
    on = wf.get("on", wf.get(True))
    if isinstance(on, (str, list)): return "pull_request" in on
    if "pull_request" not in on: return False
    pr = on["pull_request"] or {}
    if pr.get("branches") and "main" not in pr["branches"]: return False
    if "paths" in pr:
        def hit(f):
            ok = False
            for p in pr["paths"]:
                neg = p.startswith("!")
                if rx(p.lstrip("!")).match(f): ok = not neg
            return ok
        return any(hit(f) for f in changed)
    if "paths-ignore" in pr: return any(not any(rx(p).match(f) for p in pr["paths-ignore"]) for f in changed)
    return True
wfdir = ".github/workflows"
spec["workflows"] = sorted(f"{wfdir}/{f}" for f in os.listdir(os.path.join(src, wfdir)) if f.endswith((".yml", ".yaml")) and selected(f"{wfdir}/{f}"))
print("WORKFLOWS", len(spec["workflows"]), "CHANGED_FILES", len(changed), flush=True)
def expand(t):
    t = re.sub(r"\$\{\{\s*github\.event\.pull_request\.head\.sha(\s*\|\|\s*github\.sha)?\s*\}\}", tested, t)
    t = re.sub(r"\$\{\{\s*github\.base_ref\s*\}\}", "main", t)
    t = re.sub(r"\$\{\{\s*github\.event_name\s*\}\}", "pull_request", t)
    if "${{" in t: raise ValueError("unsupported expression: " + t)
    return t
for path in spec["workflows"]:
    wf = yaml.safe_load(open(os.path.join(src, path)))
    for job_name, job in wf["jobs"].items():
        subprocess.run(["git", "-C", src, "clean", "-qfdx", "-e", "target"], check=True)
        subprocess.run(["git", "-C", src, "checkout", "-q", "--", "."], check=True)
        for i, step in enumerate(job["steps"]):
            if "run" not in step: continue
            name = step.get("name") or step["run"].split("\n")[0][:70]
            label = f"{os.path.basename(path)}:{job_name}:{i} {name}"
            if "GITHUB_EVENT_PATH" in step["run"]:
                skipped.append(label); continue
            try: expand(step["run"]); [expand(str(v)) for sc in (wf, job, step) for v in (sc.get("env") or {}).values()]
            except ValueError as e: skipped.append(label + " :: " + str(e)[:80].replace("\n", " ")); continue
            env = dict(os.environ)
            for scope in (wf, job, step):
                for k, v in (scope.get("env") or {}).items(): env[k] = expand(str(v))
            cwd = os.path.join(src, step.get("working-directory", "."))
            t0 = time.time()
            r = subprocess.run(["bash", "-eo", "pipefail", "-c", expand(step["run"])], cwd=cwd, env=env, text=True, stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
            ran += 1; ok = r.returncode == 0; fails += not ok
            print(("PASS" if ok else f"FAIL({r.returncode})"), label, f"{time.time()-t0:.1f}s", flush=True)
            if not ok: print("\n".join("    " + l for l in r.stdout.splitlines()[-60:]), flush=True)
print("SUMMARY steps_run", ran, "failed", fails, "skipped", len(skipped)); [print("SKIPPED", s) for s in skipped]
sys.exit(1 if fails or not ran else 0)
