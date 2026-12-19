# SPDX-FileCopyrightText: 2026 André Luis Pereira dos Santos
# SPDX-License-Identifier: AGPL-3.0-or-later
"""The standard scanners of the weekly intrusion round (spec 084, D2, RF-084-08, T-084-10).

What only ANA has is attacked by its own layer (tests/security/test_*.py); what is generic, by four standard scanners,
each at a fixed version (image by digest) and each with its own bait (D4) — a scanner that does not find its bait is
blind, and the round fails:

    image    trivy on the image of the core (fixable high and critical); bait: a manifest with a known vulnerable package
    tls      testssl on the product's HTTPS edge (deploy/Caddyfile);    bait: HTTPS without HSTS
    nuclei   exposed configuration templates on the core and the edge; bait: an exposed /.git/config
    zap      ZAP passive on the Studio and active on the API, described from contract/routes.json and signed in as a
             test developer;                                            bait: a page without the security headers

The scanners run inside the stack's network and attack only it (D8); after `prepare` downloads what they need, the
workflow closes the containers' way out. Their raw output stays in the runner: the findings go to the round's report
(common.ROUND), whose detail is encrypted (report.py, D5). Severity: the scanner's own, medium and above (D6); low and
informational alerts are not findings.

    python3 tests/security/scanners/scan.py prepare      # images, templates, vulnerability database
    python3 tests/security/scanners/scan.py scan         # needs the stack with tests/security/scanners/compose.yml
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time

HERE = os.path.dirname(os.path.abspath(__file__))
ROOT = os.path.dirname(os.path.dirname(os.path.dirname(HERE)))
sys.path.insert(0, os.path.dirname(HERE))

from accounts import FIRST, Accounts  # noqa: E402
from common import ROUND  # noqa: E402

IMAGES = {
    "zap": "ghcr.io/zaproxy/zaproxy:2.17.1@sha256:d0fa70b1d435b883ed66ab97f8b50a5406dc75e9fbaeef80a8884293c8f9437c",
    "nuclei": "projectdiscovery/nuclei:v3.11.1@sha256:582d5546902e67052097cb2d07296c642d50a1afc5e44623cb038845df9a32eb",
    "trivy": "aquasec/trivy:0.77.0@sha256:6c905f47039ccead7e05e9c452b9a880e02d5a410d7eb6b70fa71fd9f7f54a36",
    "testssl": "ghcr.io/testssl/testssl.sh:3.2@sha256:58f2a1aeca252dbc41b2cac0b04ddda1819ffcadbc60bc873f27b29eb61692dd",
}
TEMPLATES = ("https://github.com/projectdiscovery/nuclei-templates", "v10.5.4", ("http/exposures", "http/misconfiguration"))
CORE, EDGE, BAIT = "http://ana:8080", "edge:443", "bait"
OUT = os.environ.get("ANA_SCAN_OUT", os.path.join(ROOT, "security-out", "scanners"))
CACHE = os.environ.get("ANA_SCAN_CACHE", os.path.join(ROOT, "security-out", "scanner-cache"))
EXCEPTIONS = os.path.join(HERE, "exceptions.json")
# The levels a test developer passes (tests/security/accounts.py): the API description holds only routes ZAP can reach
# signed in; the administrator's routes are covered by the authorization matrix of the own layer.
DEVELOPER_LEVELS = ("public", "internal", "session", "portal", "user", "rpc", "developer")
SEVERITY = {"zap": {"3": "high", "2": "medium"},
            "nuclei": {"critical": "critical", "high": "high", "medium": "medium"},
            "testssl": {"CRITICAL": "critical", "HIGH": "high", "MEDIUM": "medium"},
            "trivy": {"CRITICAL": "critical", "HIGH": "high"}}
BAIT_NAMES = {"zap": "ZAP: página sem os cabeçalhos de segurança", "nuclei": "nuclei: configuração do git exposta",
              "testssl": "testssl: HTTPS sem HSTS", "trivy": "trivy: pacote com vulnerabilidade conhecida"}
ZAP_HEADER_RULES = {"10020", "10021", "10038"}          # anti-framing, nosniff, CSP


def exceptions():
    with open(EXCEPTIONS, encoding="utf-8") as f:
        return json.load(f)


def excepted(tool, rule, where, table=None):
    e = (table or exceptions()).get(tool, {}).get(str(rule))
    return bool(e) and (not e.get("where") or re.search(e["where"], where or "") is not None)


# ---------------------------------------------------------------- API description (from the contract, spec 085)

def api_description(routes, excluded):
    """OpenAPI 3 of the routes a developer reaches, read from contract/routes.json: ZAP attacks each, signed in."""
    paths = {}
    for key, level in sorted(routes.items()):
        if key in excluded or level not in DEVELOPER_LEVELS:
            continue
        method, path = key.split(" ", 1)
        names = re.findall(r":(\w+)", path)
        templ = re.sub(r":(\w+)", r"{\1}", path)
        op = {"operationId": re.sub(r"\W+", "_", key).strip("_"), "responses": {"default": {"description": "resposta"}},
              "parameters": [{"name": n, "in": "path", "required": True, "schema": {"type": "string"}, "example": "1"}
                             for n in names]}
        if method in ("POST", "PUT", "PATCH"):
            op["requestBody"] = {"content": {"application/json": {"schema": {"type": "object"}, "example": {}}}}
        for m in (("get",) if method == "*" else (method.lower(),)):
            paths.setdefault(templ, {})[m] = op
    return {"openapi": "3.0.3", "info": {"title": "ANA ERP — rotas alcançáveis por um desenvolvedor", "version": "contrato"},
            "servers": [{"url": CORE}], "paths": paths}


def load_routes():
    with open(os.path.join(ROOT, "contract", "routes.json"), encoding="utf-8") as f:
        return json.load(f)


# ---------------------------------------------------------------- readers of each scanner's output

def read_zap(report, bait_host=None, table=None):
    """(findings, bait found): alerts of medium risk and above, by site; on the bait's site, the header rules."""
    found, out = False, []
    for site in report.get("site", []):
        host = site.get("@host") or site.get("@name", "")
        for a in site.get("alerts", []):
            uri = (a.get("instances") or [{}])[0].get("uri", site.get("@name", ""))
            if bait_host and host == bait_host:
                found = found or str(a.get("pluginid")) in ZAP_HEADER_RULES
                continue
            sev = SEVERITY["zap"].get(str(a.get("riskcode")))
            if sev and not excepted("zap", a.get("pluginid"), uri, table):
                out.append({"severity": sev, "rule": str(a.get("pluginid")), "name": a.get("name") or a.get("alert"),
                            "target": uri, "count": len(a.get("instances") or [])})
    return out, found


def read_nuclei(lines, bait_url, table=None):
    found, out = False, []
    for line in lines:
        line = line.strip()
        if not line:
            continue
        r = json.loads(line)
        at = r.get("matched-at") or r.get("host", "")
        if at.startswith(bait_url):
            found = found or r.get("template-id") == "git-config"
            continue
        sev = SEVERITY["nuclei"].get((r.get("info") or {}).get("severity", ""))
        if sev and not excepted("nuclei", r.get("template-id"), at, table):
            out.append({"severity": sev, "rule": r.get("template-id"), "name": (r.get("info") or {}).get("name"),
                        "target": at})
    return out, found


def read_testssl(items, bait=False, table=None):
    """testssl's JSON: a list of {id, severity, finding}. On the bait, HSTS must be reported missing."""
    if bait:
        return [], any(i.get("id") == "HSTS" and i.get("severity") not in ("OK", "INFO") for i in items)
    out = []
    for i in items:
        if i.get("severity") == "FATAL":
            raise RuntimeError("testssl não terminou a varredura")
        sev = SEVERITY["testssl"].get(i.get("severity", ""))
        rule = re.sub(r"\s*<#\d+>$", "", i.get("id", ""))  # one id per certificate in the chain: "x <#1>"
        if sev and not excepted("testssl", rule, i.get("finding"), table):
            out.append({"severity": sev, "rule": rule, "name": i.get("finding"), "target": EDGE})
    return out, True


def read_trivy(report, table=None):
    out = []
    for res in report.get("Results") or []:
        for v in res.get("Vulnerabilities") or []:
            sev = SEVERITY["trivy"].get(v.get("Severity", ""))
            where = f"{v.get('PkgName')} {v.get('InstalledVersion')}"
            if sev and not excepted("trivy", v.get("VulnerabilityID"), where, table):
                out.append({"severity": sev, "rule": v.get("VulnerabilityID"), "name": v.get("Title") or v.get("PkgName"),
                            "target": f"{res.get('Target')}: {where} → {v.get('FixedVersion') or 'sem correção'}"})
    return out


def any_vulnerability(report):
    return any(r.get("Vulnerabilities") for r in report.get("Results") or [])


# ---------------------------------------------------------------- running

def docker(*args, env=None, timeout=3600, network=None, mounts=(), out_file=None):
    """Runs a scanner container in the stack's network; its output goes to a file in the runner, never to the log
    (it names the targets: D5)."""
    cmd = ["docker", "run", "--rm"] + (["--network", network] if network else [])
    for k in (env or {}):
        cmd += ["-e", k]                   # the value comes from the environment: never on the command line
    for src, dst in mounts:
        cmd += ["-v", f"{src}:{dst}"]
    cmd += list(args)
    log = open(out_file or os.devnull, "w")
    try:
        return subprocess.run(cmd, stdout=log, stderr=subprocess.STDOUT, timeout=timeout,
                              env={**os.environ, **(env or {})}).returncode
    finally:
        log.close()


def stack_network():
    cid = subprocess.run(["docker", "compose", "ps", "-q", "ana"], capture_output=True, text=True, cwd=ROOT).stdout.split()
    if not cid:
        raise RuntimeError("a pilha não está de pé (docker compose ps ana)")
    nets = subprocess.run(["docker", "inspect", "-f", "{{range $k, $v := .NetworkSettings.Networks}}{{$k}} {{end}}", cid[0]],
                          capture_output=True, text=True).stdout.split()
    return nets[0], cid[0]


def prepare():
    """Everything a scanner downloads, before the workflow closes the way out (D8)."""
    for image in IMAGES.values():
        subprocess.run(["docker", "pull", "-q", image], check=True)
    repo, tag, dirs = TEMPLATES
    tdir = os.path.join(CACHE, "nuclei-templates")
    if not os.path.isdir(tdir):
        subprocess.run(["git", "clone", "-q", "--depth", "1", "--branch", tag, "--filter=blob:none", "--sparse", repo, tdir],
                       check=True)
        subprocess.run(["git", "-C", tdir, "sparse-checkout", "set", *dirs], check=True)
    os.makedirs(os.path.join(CACHE, "trivy"), exist_ok=True)
    subprocess.run(["docker", "run", "--rm", "-v", f"{CACHE}/trivy:/root/.cache/trivy", IMAGES["trivy"], "image",
                    "--download-db-only", "--quiet"], check=True)


def layer(name, fn):
    t0 = time.time()
    ROUND.bait(BAIT_NAMES[name])
    try:
        fn()
    except Exception as e:        # a scanner that does not run leaves its bait unfound: the round fails (D4)
        print(f"{name}: o varredor não terminou ({type(e).__name__})")
    ROUND.time(name, time.time() - t0)


def record(tool, findings):
    for f in findings:
        ROUND.finding("scanner", f["target"], tool, {"rule": f["rule"], "name": f["name"]},
                      {"count": f.get("count", 1)}, severity=f["severity"], tool=tool)
    print(f"{tool}: {len(findings)} achado(s) de severidade média ou acima")


def bait_found(tool, found):
    if found:
        ROUND.baits[BAIT_NAMES[tool]]["found"] = True


def scan_image(work, core_container):
    image_id = subprocess.run(["docker", "inspect", "-f", "{{.Image}}", core_container], capture_output=True, text=True,
                              check=True).stdout.strip()
    subprocess.run(["docker", "tag", image_id, "ana-scan:round"], check=True)
    mounts = [("/var/run/docker.sock", "/var/run/docker.sock"), (f"{CACHE}/trivy", "/root/.cache/trivy"), (work, "/out")]
    common = ["--skip-db-update", "--skip-java-db-update", "--scanners", "vuln", "--severity", "HIGH,CRITICAL",
              "--format", "json", "--quiet"]
    docker(IMAGES["trivy"], "image", *common, "--ignore-unfixed", "-o", "/out/image.json", "ana-scan:round",
           mounts=mounts, out_file=os.path.join(work, "trivy.log"))
    bait_dir = tempfile.mkdtemp(dir=work)
    # The bait is made here, not kept in the repository: a manifest in the repository would raise its own alert.
    with open(os.path.join(bait_dir, "requirements.txt"), "w") as f:
        f.write("PyYAML==5.3\n")
    docker(IMAGES["trivy"], "fs", *common, "-o", "/out/bait.json", "/bait",
           mounts=mounts + [(bait_dir, "/bait")], out_file=os.path.join(work, "trivy-bait.log"))
    with open(os.path.join(work, "image.json")) as f:
        record("trivy", read_trivy(json.load(f)))
    with open(os.path.join(work, "bait.json")) as f:
        bait_found("trivy", any_vulnerability(json.load(f)))


def scan_tls(work, net):
    for target, name in ((EDGE, "edge.json"), (f"{BAIT}:443", "bait.json")):
        docker(IMAGES["testssl"], "--quiet", "--warnings", "off", "--color", "0", "--jsonfile", f"/out/{name}", target,
               network=net, mounts=[(work, "/out")], out_file=os.path.join(work, name + ".log"), timeout=1200)
    with open(os.path.join(work, "edge.json")) as f:
        record("testssl", read_testssl(json.load(f))[0])
    with open(os.path.join(work, "bait.json")) as f:
        bait_found("testssl", read_testssl(json.load(f), bait=True)[1])


def scan_exposures(work, net):
    repo, tag, dirs = TEMPLATES
    args = ["-duc", "-ni", "-silent", "-nc", "-jsonl", "-o", "/out/nuclei.jsonl", "-severity", "medium,high,critical",
            "-timeout", "5", "-retries", "0", "-c", "25", "-rl", "150",
            "-u", CORE, "-u", f"https://{EDGE.split(':')[0]}", "-u", f"http://{BAIT}"]
    for d in dirs:
        args += ["-t", f"/templates/{d}/"]
    docker(IMAGES["nuclei"], *args, network=net, mounts=[(work, "/out"), (f"{CACHE}/nuclei-templates", "/templates")],
           out_file=os.path.join(work, "nuclei.log"), timeout=1800)
    path = os.path.join(work, "nuclei.jsonl")
    lines = open(path).read().splitlines() if os.path.exists(path) else []
    findings, found = read_nuclei(lines, f"http://{BAIT}")
    record("nuclei", findings)
    bait_found("nuclei", found)


def scan_zap(work, net, token):
    routes = load_routes()
    with open(os.path.join(work, "openapi.json"), "w") as f:
        json.dump(api_description(routes, exceptions()["api_routes"]), f)
    zap = lambda *a, env=None, minutes=60: docker(IMAGES["zap"], *a, network=net, env=env,  # noqa: E731
                                                  mounts=[(work, "/zap/wrk")], timeout=minutes * 60,
                                                  out_file=os.path.join(work, f"zap-{a[0]}.log"))
    zap("zap-baseline.py", "-t", f"http://{BAIT}/", "-m", "1", "-J", "bait.json", "-I", minutes=15)
    zap("zap-baseline.py", "-t", f"{CORE}/", "-m", "3", "-J", "studio.json", "-I", minutes=20)
    # Signed in through ZAP's own variables (the header on every request to the core): the token never goes on the
    # command line.
    zap("zap-api-scan.py", "-t", "/zap/wrk/openapi.json", "-f", "openapi", "-J", "api.json", "-I", "-T", "10",
        "-z", "-config scanner.maxScanDurationInMins=35 -config scanner.maxRuleDurationInMins=4",
        env={"ZAP_AUTH_HEADER_VALUE": "Bearer " + token, "ZAP_AUTH_HEADER_SITE": "ana"}, minutes=60)
    with open(os.path.join(work, "bait.json")) as f:
        bait_found("zap", read_zap(json.load(f), bait_host=BAIT)[1])
    for name in ("studio.json", "api.json"):
        with open(os.path.join(work, name)) as f:
            record("zap", read_zap(json.load(f))[0])
    ROUND.surface["rotas atacadas pelo ZAP"] = len(api_description(routes, exceptions()["api_routes"])["paths"])


def scan():
    net, core = stack_network()
    os.makedirs(OUT, exist_ok=True)
    acc = Accounts()
    try:
        u, _ = acc._create("developer", {"password": FIRST, "role": "developer"})
        token = acc._login(u, FIRST)
        for tool, fn in (("trivy", lambda w: scan_image(w, core)), ("testssl", lambda w: scan_tls(w, net)),
                         ("nuclei", lambda w: scan_exposures(w, net)), ("zap", lambda w: scan_zap(w, net, token))):
            work = os.path.join(OUT, tool)
            os.makedirs(work, exist_ok=True)
            os.chmod(work, 0o777)                     # the scanners' own users write their reports here
            layer(tool, lambda: fn(work))
    finally:
        acc.teardown()
        shutil.rmtree(OUT, ignore_errors=True)        # the raw output names the targets: it never leaves the runner
        ROUND.save()


if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else ""
    if cmd == "prepare":
        prepare()
    elif cmd == "scan":
        scan()
    else:
        print(__doc__, file=sys.stderr)
        sys.exit(2)
