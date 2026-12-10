#!/usr/bin/env python3
"""验证 spec-end 内嵌机检的 impact-scope 判据（含可配置体积阈值）。

做法：从 spec-end/SKILL.md 提取 `python3 - "<SPEC-DIR>" <<'PYEOF'` 之间的真实代码，
在一次性临时 SPEC-DIR 上运行，断言 impact-scope.html 相关 violation 的有无。
其它契约（报告骨架等）violation 不计入判定，只做背景噪声。
"""
import os
import re
import shutil
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone

def _find_root(start):
    cur = os.path.abspath(start)
    while True:
        if os.path.isfile(os.path.join(cur, "spec-end", "SKILL.md")):
            return cur
        parent = os.path.dirname(cur)
        if parent == cur:
            raise SystemExit("未找到含 spec-end/SKILL.md 的 skills 仓根目录")
        cur = parent


ROOT = _find_root(os.path.dirname(os.path.abspath(__file__)))
SKILL = os.path.join(ROOT, "spec-end", "SKILL.md")
RUN_DIR = os.path.dirname(os.path.abspath(__file__))
LOG = os.path.join(RUN_DIR, "test-evidence.log")

started = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
log_lines = []


def emit(section):
    log_lines.append(section)


def run(cmd, cwd, env=None, label=None):
    """执行命令，记录 Command/Started_at/Exit code/Output 四要素。"""
    t0 = datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")
    p = subprocess.run(cmd, cwd=cwd, env=env, capture_output=True, text=True)
    out = (p.stdout or "") + (p.stderr or "")
    log_lines.append(
        "Command: %s\nStarted_at: %s\nExit code: %d\nOutput:\n%s"
        % (label or " ".join(cmd), t0, p.returncode, out.strip()[:4000])
    )
    return p


def extract_gate():
    text = open(SKILL, encoding="utf-8").read()
    m = re.search(r"python3 - \"<SPEC-DIR>\" <<'PYEOF'\n(.*?)\nPYEOF", text, re.S)
    if not m:
        sys.exit("未能在 spec-end/SKILL.md 中定位内嵌机检代码块")
    return m.group(1)


GATE = extract_gate()
assert "IMPACT_SCOPE_MIN_BYTES" in GATE, "内嵌机检缺少可配置阈值实现"

FILL = "<p>" + ("影响面说明：页面/接口/角色与数据流。" * 12) + "</p>"
META = '<meta name="rk:type" content="impact-scope">'
ANCHORS = (
    '<section id="impact-scope">影响面</section>'
    '<section id="must-test">P0 必测</section>'
    '<section id="not-test">不测：历史归档 Spec 不追溯</section>'
    '<section id="risks">风险与不覆盖</section>'
)


def page(*, meta=True, anchors=None, notest=True, pad=0, fill=None):
    a = ANCHORS if anchors is None else anchors
    body = (META if meta else "") + a + (FILL if fill is None else fill)
    if notest is False:
        body = body.replace("不测：历史归档 Spec 不追溯", "范围说明：略")
    body += "<p>" + ("占位说明。" * pad) + "</p>"
    return "<!DOCTYPE html><html lang=\"zh-CN\"><head><meta charset=\"utf-8\">" + (
        META if meta else ""
    ) + "</head><body>" + body + "</body></html>"


def run_gate(spec_dir, env_extra=None):
    env = dict(os.environ)
    env.pop("IMPACT_SCOPE_MIN_BYTES", None)
    if env_extra:
        env.update(env_extra)
    with tempfile.NamedTemporaryFile("w", suffix=".py", delete=False, encoding="utf-8") as f:
        f.write(GATE)
        gate_path = f.name
    try:
        p = run(["python3", gate_path, spec_dir], cwd=ROOT, env=env,
                label="python3 <gate> %s  (IMPACT_SCOPE_MIN_BYTES=%s)" %
                      (os.path.basename(spec_dir), env.get("IMPACT_SCOPE_MIN_BYTES", "<unset>")))
    finally:
        os.unlink(gate_path)
    return (p.stdout or "") + (p.stderr or "")


def make_spec_dir(html=None):
    d = tempfile.mkdtemp(prefix="spec-impact-")
    art = os.path.join(d, "tester", "artifacts")
    os.makedirs(art, exist_ok=True)
    if html is not None:
        open(os.path.join(art, "impact-scope.html"), "w", encoding="utf-8").write(html)
    return d


IMPACT_MARKERS = (
    "缺影响范围产物",
    "缺小节锚点",
    'rk:type" content="impact-scope',
    "内容过短",
    "缺少「不测」",
)


def impact_lines(out):
    """只取 impact-scope 自身的判据行；HTML 骨架等通用契约 violation 不计入。"""
    return [ln for ln in out.splitlines() if any(m in ln for m in IMPACT_MARKERS)]


CASES = []


def case(name, expect, html, env_extra=None, needle=None):
    d = make_spec_dir(html)
    try:
        out = run_gate(d, env_extra)
    finally:
        shutil.rmtree(d, ignore_errors=True)
    lines = impact_lines(out)
    ok = (bool(lines) if expect == "violate" else not lines)
    if needle:
        ok = ok and (any(needle in ln for ln in lines) if expect == "violate" else True)
    CASES.append({"name": name, "expect": expect, "needle": needle, "ok": ok})
    print(("PASS" if ok else "FAIL"), name, "| impact violations:", len(lines))
    for ln in lines:
        print("   ", ln)
    return ok


ok = True
valid_html = page()
valid_size = len(valid_html.encode("utf-8"))
min_override = valid_size + 300
print("valid page size = %d bytes; override min = %d" % (valid_size, min_override))
ok &= case("missing-impact-scope", "violate", None, needle="缺影响范围产物")
ok &= case("valid-%d-bytes-default" % valid_size, "pass", valid_html)
ok &= case("valid-%d-bytes-min-%d" % (valid_size, min_override), "violate", valid_html,
           env_extra={"IMPACT_SCOPE_MIN_BYTES": str(min_override)}, needle="内容过短")
short_html = page(fill="")
short_size = len(short_html.encode("utf-8"))
assert short_size < 600, short_size
ok &= case("short-%d-bytes-default" % short_size, "violate", short_html, needle="内容过短")
ok &= case("missing-notest-text", "violate", page(notest=False), needle="不测")
ok &= case("missing-must-test-anchor", "violate",
           page(anchors=ANCHORS.replace('<section id="must-test">P0 必测</section>', "")),
           needle='缺小节锚点 id="must-test"')
ok &= case("missing-rk-type", "violate", page(meta=False), needle="rk:type")
ok &= case("invalid-env-fallback-600", "pass", valid_html,
           env_extra={"IMPACT_SCOPE_MIN_BYTES": "abc"})

# 文档一致性（机械检查，同一日志留证）
g = run(["grep", "-c", "## 可配置项与环境变量", "README.md"], cwd=ROOT)
ok &= g.returncode == 0
g = run(["grep", "-c", "IMPACT_SCOPE_MIN_BYTES", "README.md"], cwd=ROOT)
ok &= g.returncode == 0
g = run(["grep", "-n", r"^\*\*版本\*\*: 2\.11\.1$", "README.md"], cwd=ROOT)
ok &= g.returncode == 0
g = run(["grep", "-n", r"^\*\*最后更新\*\*: 2026-12-10$", "README.md"], cwd=ROOT)
ok &= g.returncode == 0
g = run(["git", "log", "--oneline", "-6"], cwd=ROOT)
ok &= g.returncode == 0

emit("\n".join(log_lines))
emit("\nSummary: %d/%d cases passed, overall=%s\nStarted_at: %s"
     % (sum(1 for c in CASES if c["ok"]), len(CASES), "PASS" if ok else "FAIL", started))
open(LOG, "w", encoding="utf-8").write("\n\n".join(log_lines) + "\n")
print("\nSummary: %d/%d, overall=%s" % (sum(1 for c in CASES if c["ok"]), len(CASES), "PASS" if ok else "FAIL"))
print("log:", LOG)
sys.exit(0 if ok else 1)
