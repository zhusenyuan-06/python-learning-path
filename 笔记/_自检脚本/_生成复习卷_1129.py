# -*- coding: utf-8 -*-
"""生成「作品驱动版」周四大复习卷（答案剥离）。

背景：2026-11-29 学习思路从「学会了再做」转为「做着学着」，
复习题库来源从纯练习题改为「作品坑 + 老基础题 + 本周新错」三区。
追踪器 cmd_plan 已支持三区取题，本脚本负责把 plan 输出渲染成卷子文件。

与 1119 版的区别：
  1. 不硬编码 FORCE_EXTRA（指定复考某题）—— 三区由追踪器自动取，不再手工补位。
  2. 卷头说明改成三区（作品坑 / 必考 / 本周新错），不再提「今日指定复考」。
  3. 上下文：作品坑登记时 tags 含「作品坑」，若 JSON 里带 context 字段则用，
     没有则在卷面明确标注「⚠️ 上下文待人工补齐」，提醒出卷人补——不静默用裸 bad 片段。
  4. 其余规范全沿用：答案绝不进卷、代码块只放错误版本、作答区留白、
     答案标记自检、代码块数/作答区数自检。

三条硬规则（沿用 10-29 / 11-19）：
  1. 答案绝不进卷子（只用 bad 字段，不含 good）
  2. 题目顺序以 plan 输出为准，不自行重排
  3. 必带本周新错 + 作品坑（追踪器默认给坑位）
"""
import datetime
import json
import re
import subprocess
from pathlib import Path

ROOT = Path(r"D:\AI应用工程师\01-学习仓库-Python学习路径\pythonProject")
BASE = ROOT / "笔记"
TRACKER = ROOT / "projects" / "error-tracker" / "错题追踪器.py"
JSON_PATH = ROOT / "projects" / "error-tracker" / "错题追踪.json"
PY = r"D:\AAAA\python.exe"

# 日期参数：默认今天；命令行第一个参数可覆盖（补制历史卷用）
TODAY = (datetime.date.today().isoformat()
         if len(__import__("sys").argv) < 2 else __import__("sys").argv[1])
OUT = BASE / "复习卷" / ("周四大复习_%s_复习卷.md" % TODAY)

Q_RE = re.compile(r"^第 (\d+) 题\s+(E\d+)\s+(.*)$", re.M)

# 卷头：三区说明，答案另存
HEAD = """# 周四大复习 · 复习卷 · {today}

> **本卷共 {n} 题**，三区：
> **第一部分 · 作品坑区** {nwork} 题 —— 作品①开发时亲手踩的坑（11-30 起登记）；
> **第二部分 · 必考区** {ncore} 题 —— 老基础题里犯过次数最多的；
> **第三部分 · 本周新错区** {nnew} 题 —— 最近 7 天新登记的错。
>
> **答案不在这个文件里。** 写完一整份再对照讲解：
> `周四大复习_{today}_答案与讲解.md`（等你交卷后单独生成）。

## 作答规则

1. **先别翻答案**。每题只看 ❌ 那段代码，自己说出哪里错、自己改写。
2. 写不出来就写"不会" —— 那也是有用的信息，别空着蒙。**空着 = 不会**，当场补讲。
3. **建议每题 12 分钟**；卡住的题标个记号先跳，最后回头攻。
4. **题目给你完整上下文**（变量从哪来、函数被谁调用、期望输出是什么）。
   ⚠️ 标注「上下文待人工补齐」的题，先补齐再做 —— 别凭空脑补一个你猜的版本。
5. **做完整份再 record**（不要一题一题提前记）：

```
cd "D:\\AI应用工程师\\01-学习仓库-Python学习路径\\pythonProject\\projects\\error-tracker"
"D:\\AAAA\\python.exe" 错题追踪器.py record <题号> pass "你的理解"
"D:\\AAAA\\python.exe" 错题追踪器.py record <题号> fail "又错在哪"
```

6. 全卷做完后收尾：

```
"D:\\AAAA\\python.exe" 错题追踪器.py render
"D:\\AAAA\\python.exe" 错题追踪器.py stats
```

| 题号 | ID | 考点 | 犯过几次 | 连对 | 区 |
|---|---|---|---|---|---|
{table}

> 答错不丢人，答错不记才丢人。作品坑是主线 —— 它们直接来自你正在做的作品。

---

"""

TAIL = """
---

# 📌 最后一件事：这周写作品时，有没有踩到清单里没记的坑？

哪怕是当时自己绕过去的小坑，也记下来 —— 下卷作品坑区必考。
**当天不登记 = 白踩。**

**我的新作品坑：**

```
```

（没有就写"这周没新的"。）

---
"""


def _answered(it):
    """真正练过几次（pass/fail 才算，pending 不算 —— 发出去了但没作答 = 没练过）。"""
    return len([h for h in it.get("history", []) if h.get("result") in ("pass", "fail")])


def _q_block(idx, it, zone=""):
    """一题：题目 + 标签 + ❌错代码 + 留白作答区。**不含答案 good 字段。**

    上下文来源优先级：
      1. JSON 的 context 字段（作品坑登记时可带，含变量来源/调用现场/期望输出）
      2. JSON 的 bad 字段（老题）—— 若判定上下文不足，卷面加醒目标注
    判定「不足」的粗判据：代码少于 3 行 或 没有注释/print（无法独立看懂）。
    """
    tags = " / ".join(it.get("tags", [])) or "—"
    occ = it.get("occurrences", 0)
    ctx = it.get("context", "").strip()
    code = (ctx or it.get("bad", "")).rstrip()
    # 上下文不足提示：没有 context 字段 且 代码看起来是裸片段
    need_ctx = (not ctx) and (len(code.splitlines()) < 3 or "print" not in code)
    L = []
    L.append("## 第 %d 题（%s）· %s" % (idx, it["id"], it["title"]))
    L.append("")
    L.append("**涉及标签**：%s　｜　**犯过 %d 次**　｜　**连对 %d/%d**%s"
             % (tags, occ, it.get("streak", 0), it.get("need", 2),
                ("　｜　**%s**" % zone) if zone else ""))
    L.append("")
    if need_ctx:
        L.append("> ⚠️ **上下文待人工补齐**：本题只有错误代码片段，缺变量来源/调用现场/期望输出。"
                 "出卷人须补 context 字段后再正式使用；作答前先问清楚这段代码在干什么。")
        L.append("")
    L.append("```python")
    L.append(code)
    L.append("```")
    L.append("")
    L.append("### 你要做的")
    L.append("")
    L.append("1. 这段代码错在哪？逐行指出来（一句话就行）")
    L.append("2. 把它改写成正确版本")
    L.append("3. 说说：改完之后，凭什么就「跑得对」了？（原来为什么没报错）")
    L.append("")
    L.append("**你的作答：**")
    L.append("")
    L.append("```")
    L.append("①")
    L.append("")
    L.append("②")
    L.append("")
    L.append("改写后的代码：")
    L.append("")
    L.append("")
    L.append("③")
    L.append("```")
    L.append("")
    L.append("---")
    L.append("")
    return "\n".join(L)


def main():
    """跑追踪器 plan 6 → 解析三区 → 从 JSON 取详情 → 拼卷子 → 自检 → 写文件。"""
    r = subprocess.run([PY, str(TRACKER), "plan", "6"],
                       capture_output=True, text=True, encoding="utf-8")
    if r.returncode != 0:
        raise SystemExit("plan 失败：" + r.stderr)
    out = r.stdout

    # 1) 题目顺序以 plan 输出为准
    order = [(int(m.group(1)), m.group(2)) for m in Q_RE.finditer(out)]
    if not order:
        raise SystemExit("plan 没有输出题目：\n" + out[:400])

    # 2) 三区判定：直接调追踪器的取题函数，和 cmd_plan 同源，不靠解析 stdout 文本
    #    （字符串切分区踩过坑：作品坑区/新错区为空时标题不打印，边界会错位）
    db = json.loads(JSON_PATH.read_text(encoding="utf-8"))
    import sys
    sys.path.insert(0, str(TRACKER.parent))
    import 错题追踪器 as tracker
    work_ids = {it["id"] for it in tracker._work_items(db)[:2]}
    new_ids = {it["id"] for it in [x for x in tracker._recent_new(db)
                                   if x["id"] not in work_ids][:2]}
    zones = {}
    for idx, pid in order:
        if pid in work_ids:
            zones[pid] = "作品坑区"
        elif pid in new_ids:
            zones[pid] = "本周新错区"
        else:
            zones[pid] = "必考区"

    # 3) 详情从 JSON 取
    by_id = {it["id"]: it for it in db["items"]}
    n_work = sum(1 for z in zones.values() if z == "作品坑区")
    n_new = sum(1 for z in zones.values() if z == "本周新错区")
    n_core = sum(1 for z in zones.values() if z == "必考区")

    rows = []
    for i, (idx, pid) in enumerate(order, 1):
        it = by_id[pid]
        rows.append("| %d | %s | %s | %d | %d/%d | %s |"
                    % (i, pid, it["title"].replace("|", "/"), it.get("occurrences", 0),
                       it.get("streak", 0), it.get("need", 2), zones[pid]))

    body = "\n".join(_q_block(i, by_id[pid], zones[pid])
                     for i, (idx, pid) in enumerate(order, 1))
    text = HEAD.format(today=TODAY, n=len(order), nwork=n_work, ncore=n_core,
                       nnew=n_new, table="\n".join(rows))
    text += body + TAIL

    # 4) 自检：答案绝不进卷 + 每题都有代码块和作答区（规则 H4）
    for bad in ("✅ 应该", "✅ 正确写法", "修法：", "✅", "应该：", "正确写法"):
        assert bad not in text, "答案泄漏进卷子了！%s" % bad
    assert text.count("```python") == len(order), "有题没渲染代码块"
    assert text.count("### 你要做的") == len(order), "有题没渲染作答区"

    OUT.parent.mkdir(parents=True, exist_ok=True)
    OUT.write_text(text, encoding="utf-8", newline="\n")
    print("已保存：" + str(OUT))
    print("题数：%d（作品坑 %d + 必考 %d + 新错 %d）" % (len(order), n_work, n_core, n_new))
    print("题目：" + " ".join(pid for _, pid in order))
    print("自检：答案标记 0 / 代码块 %d / 作答区 %d"
          % (text.count("```python"), text.count("### 你要做的")))


if __name__ == "__main__":
    main()
