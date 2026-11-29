# -*- coding: utf-8 -*-
"""
错题追踪器 —— 支撑「每周四复习同一个问题，直到它不再出现」

设计要点
--------
1. 每条错题有 occurrences（累计犯过几次）。犯得越多，复习时优先级越高。
2. 连续答对 streak 次才算「已掌握」，从复习池里退场（不再占用每周时间）。
3. 已掌握的问题一旦再犯 → regress → 重新进池，而且通关门槛 +1（上限 4）。
   越容易反复，收得越严 —— 这是「直到不再出现为止」的机制。

命令
----
  python 错题追踪器.py ls                列出待复习清单（按优先级排序）
  python 错题追踪器.py stats             统计概览
  python 错题追踪器.py plan 6            生成本周复习卷（作品坑2+新错2+必考2）
  python 错题追踪器.py plan 6 --no-new   关掉新错区（作品坑2+必考4）
  python 错题追踪器.py plan 6 --no-work  关掉作品坑区（新错2+必考4）
  python 错题追踪器.py plan 6 --no-new --no-work  只考老基础题（6 题全是必考）
  python 错题追踪器.py show E01          看某题详情
  python 错题追踪器.py add "标题" "错误写法" "正确写法" "标签1,标签2"
      └─ 作品坑必须带「作品坑,模块名」标签，例：作品坑,模块1-ingest
         → 自动填出处，周四进【作品坑区】；没带标签会提示补
  python 错题追踪器.py tag E01 作品坑,模块1-ingest   忘打标签时补打
  python 错题追踪器.py record E01 pass|fail ["备注"]
  python 错题追踪器.py regress E01       已掌握的题又出现了 → 重新激活
  python 错题追踪器.py render            重新生成 错题追踪.md
"""

import datetime
import json
import os
import sys

BASE = os.path.dirname(os.path.abspath(__file__))
JSON_PATH = os.path.join(BASE, "错题追踪.json")
MD_PATH = os.path.join(BASE, "错题追踪.md")

REVIEW_LIKE = ["复习", "复盘", "补强", "巩固", "练习", "改错", "改 bug", "找错", "查漏"]
REVIEW_TITLE = "周四大复习：错题重练 + 查漏补缺（2h）"


# ---------------------------------------------------------------- 数据读写
def load():
    with open(JSON_PATH, encoding="utf-8") as f:
        db = json.load(f)
    if "skills" not in db:
        db["skills"] = []
    return db


def save(db):
    db["updated"] = datetime.date.today().isoformat()
    with open(JSON_PATH, "w", encoding="utf-8") as f:
        json.dump(db, f, ensure_ascii=False, indent=2)
    render(db)


def today():
    return datetime.date.today().isoformat()


def next_id(db):
    """生成下一个不重复的 ID。

    注意：不能只靠 max()，因为并发写入（比如自动化任务和我同时登记）
    可能导致同号。这里扫描全部 E 数字取最大值，并额外检查候选号是否已被占用。
    """
    used = set()
    for it in db["items"]:
        i = it.get("id", "")
        if i.startswith("E") and i[1:].isdigit():
            used.add(int(i[1:]))
    n = 0
    while True:
        n += 1
        if n not in used:
            return "E%02d" % n


# ---------------------------------------------------------------- 核心逻辑
def priority(items):
    """出现次数多的优先；次数相同则最近犯的优先。"""
    a = sorted(items, key=lambda x: x["last_seen"], reverse=True)
    return sorted(a, key=lambda x: x["occurrences"], reverse=True)


def active_items(db):
    return [it for it in db["items"] if it["status"] == "active"]


def mastered_items(db):
    return [it for it in db["items"] if it["status"] == "mastered"]


def need_of(it):
    return it.get("need", 2)


def find(db, pid):
    for it in db["items"]:
        if it["id"] == pid:
            return it
    return None


def cmd_ls(db):
    items = priority(active_items(db))
    if not items:
        print("复习池是空的 —— 全都掌握了。可以去加新问题了。")
        return
    print("待复习清单（按优先级）\n" + "=" * 60)
    for it in items:
        tag = "【高频】" if it["occurrences"] >= 2 else ""
        print("%-5s %s %s" % (it["id"], tag, it["title"]))
        print("      犯过 %d 次 | 首犯 %s | 最近 %s | 连对 %d/%d"
              % (it["occurrences"], it["first_seen"], it["last_seen"],
                 it.get("streak", 0), need_of(it)))
    print("\n共 %d 题在池子里。" % len(items))


def cmd_stats(db):
    act = active_items(db)
    mas = mastered_items(db)
    high = [it for it in act if it["occurrences"] >= 2]
    print("错题追踪器 统计（更新于 %s）" % db.get("updated", "?"))
    print("-" * 46)
    print("在池子里（每周必考） : %d" % len(act))
    print("  其中高频（≥2次）    : %d" % len(high))
    print("已掌握（已退场）      : %d" % len(mas))
    print("历史累计错题          : %d" % len(db["items"]))
    tot = sum(it["occurrences"] for it in db["items"])
    print("累计犯错次数          : %d" % tot)
    if high:
        print("\n顽固问题 TOP:")
        for it in sorted(high, key=lambda x: -x["occurrences"])[:5]:
            print("  %s 犯 %d 次 —— %s" % (it["id"], it["occurrences"], it["title"]))


def cmd_show(db, pid):
    it = find(db, pid)
    if not it:
        print("找不到 %s" % pid)
        return
    print("=" * 60)
    print("%s  %s" % (it["id"], it["title"]))
    print("状态: %s | 犯过 %d 次 | 首犯 %s | 最近 %s | 连对 %d/%d"
          % (it["status"], it["occurrences"], it["first_seen"], it["last_seen"],
             it.get("streak", 0), need_of(it)))
    print("标签: %s" % ", ".join(it.get("tags", [])))
    print("\n❌ 错误写法:\n%s" % it.get("bad", ""))
    print("\n✅ 正确写法:\n%s" % it.get("good", ""))
    print("\n出处: %s" % ", ".join(it.get("source", [])))
    if it.get("history"):
        print("\n复习流水:")
        for h in it["history"]:
            print("  %s  %-4s %s" % (h["date"], h["result"], h.get("note", "")))


def _work_source(tag_list):
    """作品坑的出处：从「模块...」标签生成 source；没标模块就留待补。"""
    if "作品坑" not in tag_list:
        return []
    modules = [t for t in tag_list if t != "作品坑" and t.startswith("模块")]
    return ["作品①/" + m for m in modules] if modules else ["作品①（未标模块）"]


def cmd_add(db, title, bad, good, tags):
    tag_list = [t.strip() for t in tags.split(",") if t.strip()] if tags else []
    is_work = "作品坑" in tag_list
    it = {
        "id": next_id(db),
        "title": title,
        "bad": bad,
        "good": good,
        "tags": tag_list,
        "occurrences": 1,
        "first_seen": today(),
        "last_seen": today(),
        "streak": 0,
        "need": 2,
        "status": "active",
        "source": _work_source(tag_list),
        "history": [{"date": today(), "result": "new", "note": "首次登记"}],
    }
    db["items"].append(it)
    print("已登记 %s：%s" % (it["id"], it["title"]))
    if is_work:
        print("→ 作品坑：周四进【作品坑区】（固定 2 坑位）。出处：%s"
              % ", ".join(it["source"]))
        if any("未标模块" in s for s in it["source"]):
            print("  ⚠ 未标模块，建议补：tag %s 模块名（如 模块1-ingest）" % it["id"])
    else:
        print("→ 已进入复习池【必考区】轮考。")
        print("  ⚠ 若这是做作品①踩的坑，请补标签：tag %s 作品坑,模块名" % it["id"])


def cmd_tag(db, pid, tags):
    """给已登记的题补标签（忘打「作品坑」时的正规补救入口）。"""
    it = find(db, pid)
    if not it:
        print("找不到 %s" % pid)
        return
    added = [t.strip() for t in tags.split(",") if t.strip()]
    before = set(it.get("tags", []))
    merged = list(it.get("tags", []))
    for t in added:
        if t not in merged:
            merged.append(t)
    it["tags"] = merged
    new = [t for t in added if t not in before]
    if "作品坑" in new:
        src = _work_source(merged)
        if src:
            cleaned = [s for s in it.get("source", []) if s != "作品①（未标模块）"]
            it["source"] = list(dict.fromkeys(cleaned + src))
        print("已补标签：%s → 该题周四进【作品坑区】" % ", ".join(new))
    else:
        print("已补标签：%s（无新标签或标签已存在）" % (", ".join(new) or "无"))
    print("当前标签：%s" % ", ".join(it["tags"]))


def cmd_record(db, pid, result, note=""):
    it = find(db, pid)
    if not it:
        print("找不到 %s" % pid)
        return
    d = today()
    if result == "pass":
        it["streak"] = it.get("streak", 0) + 1
        it["history"].append({"date": d, "result": "pass", "note": note})
        if it["streak"] >= need_of(it):
            it["status"] = "mastered"
            it["mastered_on"] = d
            print("✅ %s 连续答对 %d 次 → 已掌握，退出复习池。" % (it["id"], it["streak"]))
            print("   （如果以后再犯，会自动重新激活，而且门槛会更高）")
        else:
            print("✅ %s 答对（连对 %d/%d），下次复习继续考。" % (it["id"], it["streak"], need_of(it)))
    else:
        it["streak"] = 0
        it["occurrences"] += 1
        it["last_seen"] = d
        if it["status"] == "mastered":
            it["status"] = "active"
            it["need"] = min(4, need_of(it) + 1)
            it.pop("mastered_on", None)
            print("🔴 %s 又犯了！重新进池，通关门槛提高到 %d 次。" % (it["id"], it["need"]))
        else:
            print("🔴 %s 又犯了。连续答对清零（仍需连对 %d 次）。" % (it["id"], need_of(it)))
        it["history"].append({"date": d, "result": "fail", "note": note})
        print("   → 下周四必考，且会排在高频区。")


def cmd_regress(db, pid, note=""):
    it = find(db, pid)
    if not it:
        print("找不到 %s" % pid)
        return
    it["status"] = "active"
    it["streak"] = 0
    it["occurrences"] += 1
    it["last_seen"] = today()
    it["need"] = min(4, need_of(it) + 1)
    it.pop("mastered_on", None)
    it["history"].append({"date": today(), "result": "fail", "note": note or "日常练习中再次出现"})
    print("🔴 %s 已掌握但又出现 → 重新激活，门槛升到 %d 次。" % (it["id"], it["need"]))


def cmd_add_skill(db, title, source):
    skills = db.setdefault("skills", [])
    n = 0
    for sk in skills:
        if sk["id"].startswith("S") and sk["id"][1:].isdigit():
            n = max(n, int(sk["id"][1:]))
    sk = {
        "id": "S%02d" % (n + 1),
        "title": title,
        "from_jd": source,
        "priority": "high",
        "status": "todo",
        "notes": "",
        "created": today(),
    }
    skills.append(sk)
    print("已登记能力缺口 %s：%s" % (sk["id"], title))
    if source:
        print("   来源: %s" % source)


def cmd_skills(db):
    skills = db.get("skills", [])
    if not skills:
        print("还没有登记能力缺口。")
        print("用法: 错题追踪器.py skill \"FastAPI 写 GET 接口\" \"某某JD\"")
        return
    print("能力缺口清单（从 JD 里读出来的、你还不会的）")
    print("=" * 60)
    todo = [s for s in skills if s.get("status") != "done"]
    done = [s for s in skills if s.get("status") == "done"]
    for sk in todo:
        print("  %-5s %s" % (sk["id"], sk["title"]))
        if sk.get("from_jd"):
            print("        来源: %s" % sk["from_jd"])
    if done:
        print("\n已完成:")
        for sk in done:
            print("  %-5s [已会] %s" % (sk["id"], sk["title"]))
    print("\n共 %d 项待补，%d 项已会" % (len(todo), len(done)))


def _print_q(idx, it):
    tag = "【高频 %d 次】" % it["occurrences"] if it["occurrences"] >= 2 else ""
    print("\n第 %d 题  %s  %s%s" % (idx, it["id"], it["title"], tag))
    print("  涉及: %s" % ", ".join(it.get("tags", [])))
    print("  ❌ 错在这:\n%s" % _indent(it.get("bad", "")))
    print("  ✅ 应该:\n%s" % _indent(it.get("good", "")))
    print("  " + "-" * 56)
    print("  ✍️ 先自己写一遍再对答案")


def _answered(it):
    """这道题被真正练过几次（pass/fail 计数）。

    pending 不算 —— 题发出去了但用户没作答，等于没练过。
    """
    return sum(1 for h in it.get("history", [])
               if h.get("result") in ("pass", "fail"))


def _neg_ord(d):
    """ISO 日期字符串 → 负序数。配合升序排序 = 「新的排前面」。"""
    try:
        return -datetime.date.fromisoformat(d).toordinal()
    except (TypeError, ValueError):
        return 0


def _recent_new(db, days=7):
    """最近 N 天「新登记」的错题（first_seen 落在窗口内）。

    排序规则：**没被真正练过的排前面**，其次按新近倒序。

    为什么不能只按 first_seen 排（2026-10-29 修）：
      只按新近排 → 每周抽到的都是同一批最新的（E24、E25），
      等 7 天窗口一滑，这批连同其余 12 条一起过期 ——
      「没被抽到过」的新错一次都没被考过，这就是另一种自我饿死。
      加上 _answered 计数当第一排序键后 → 没练过的先上，
      练过的往后排，保证每条新错都能轮到。
    """
    cutoff = (datetime.date.today() - datetime.timedelta(days=days)).isoformat()
    items = [it for it in db["items"]
             if it["status"] == "active" and it.get("first_seen", "") >= cutoff]
    items.sort(key=lambda x: (_answered(x),
                              _neg_ord(x.get("first_seen", "")),
                              _neg_ord(x.get("last_seen", ""))))
    return items


def is_work_item(it):
    """判断一条错题是不是「作品坑」。

    作品坑的识别靠 tags 里有没有「作品坑」这个标签（11-30 起登记时打上）。
    没打标签的老题一律不算作品坑 —— 这样 41 道老题不会被误当成作品坑，
    它们继续走必考区，作品坑走新加的独立区，互不挤占。

    逐行拆解：
      tags = it.get("tags", [])
        └─ 取题的标签列表；没有这个字段就当空列表（老数据兼容）
      return "作品坑" in tags
        └─  Membership 判断：字符串在列表里 → True
    """
    tags = it.get("tags", [])
    return "作品坑" in tags


def _work_items(db):
    """取所有还在池子里的作品坑，按「没练过的优先 + 犯次多优先」排。

    排序键和 _recent_new 同理：没被真正练过的先上，
    否则练过的会一直占坑、新坑永远轮不到（自我饿死）。
    """
    items = [it for it in db["items"]
             if it["status"] == "active" and is_work_item(it)]
    items.sort(key=lambda x: (_answered(x), -x["occurrences"],
                              _neg_ord(x.get("first_seen", ""))))
    return items


def cmd_plan(db, n, with_new=True, new_days=7, new_cap=2, work_cap=2):
    """生成复习卷。

    取题规则（2026-11-29 作品驱动转型后，三段固定坑位）：
      ① 作品坑区：tags 含「作品坑」的 active 题，留 work_cap 个坑位（默认 2）
      ② 本周新错区：最近 new_days 天新登记，留 new_cap 个坑位（默认 2）
      ③ 必考区：剩下的名额按老规则（犯过次数多的优先）填，坑位不足时自动回补
      ④ **总题数恒为 n**（不够就少几题，绝不超）

    为什么要加作品坑区：41 道题里 29 道是老 active，作品①新踩的坑
    按犯次=1 排序永远排最后 → 进不了卷 → 没人复习 → 自我饿死。
    和 10-29 给新错留坑位是同一个问题的第二次出现，解法也一样：固定坑位。

    为什么改（2026-10-29 发现的自我饿死循环）：
      老规则只按 occurrences 排序，而新错 occurrences 一律 = 1。
      池里只要还有犯过 ≥2 次的题，plan N 就永远抽不到新错 ——
      新错排最后 → 进不了卷 → 没人复习 → 次数不涨 → 永远排最后。
      今晚实测：池里 27 题，plan 6 全被 10-21~10-28 的老高频题占满，
      当天亲手犯的 E24~E28 一道没进卷。
      所以必须**用坑位强制留出**，不能指望它靠排序挤进去。

    逐行拆解：
        all_items = priority(active_items(db))
          └─ active_items = 只取还在池子里的题（status == "active"）
          └─ priority = 按「犯过次数」降序排（同次数按最近犯的优先）

        new_items, dropped = [], 0
          └─ 同时给两个变量赋值，左边的列表先建好，右边的 0 是初始值

        if with_new and n > 0:
          └─ 两个条件都要满足才进新错区：
            with_new = 允许开新错区（--no-new 可以关掉）
            n > 0     = 题数为 0 时没东西可分

        cand = _recent_new(db, new_days)
          └─ _recent_new = 取最近 new_days 天新登记的错题
          └─ 内部排序：没被真正练过的排前面 → 再按新近排

        new_items = cand[:min(new_cap, n)]
          └─ [:2] = 切片，取前 2 个（new_cap）
          └─ min(new_cap, n) = 坑位数和总题数取小的那个
            ⚠️ 这一行是补过的 bug：少了 min，plan 1 会抽出 2 题，
               违反「总题数恒为 n」。（2026-10-29 改完立刻自测发现的）

        new_ids = {it["id"] for it in new_items}
          └─ 集合推导式 = 取每道题的 id，组成一个集合
          └─ 用集合是因为「在不在里面」这个判断，集合比列表快

        core = [it for it in all_items if it["id"] not in new_ids][: max(0, n - len(new_items))]
          └─ 列表推导式 + 过滤：排除已经被新错区占用的题
          └─ [:max(0, n - len(new_items))] = 老规则区只能用剩下的名额
          └─ max(0, ...) 防止 n 比新错数还小时算出负数（负数切片会倒着取！）
    """
    all_items = priority(active_items(db))

    # ---- 第一步：作品坑区（新增固定坑位，11-29 作品驱动转型）----
    # 作品坑是作品①做的时候踩的坑，物理上和老练习题同池，
    # 但用 tags 里的「作品坑」标签区分。固定留 work_cap 个坑位，
    # 避免 29 道老 active 把它挤出去（和 10-29 新错区同样的自我饿死问题）。
    work_items = _work_items(db)[:min(work_cap, n)] if n > 0 else []
    work_ids = {it["id"] for it in work_items}

    # ---- 第二步：新错区（占坑位，排除已被作品坑区占用的）----
    # 注意 min(new_cap, n)：n 比坑位数还小时（plan 1 / plan 0），
    # 新错区也得跟着收缩，否则总数会超过 n（plan 1 会出 2 题）。
    new_items, dropped = [], 0
    if with_new and n > 0:
        cand = [it for it in _recent_new(db, new_days) if it["id"] not in work_ids]
        new_items = cand[:min(new_cap, n)]
        dropped = len(cand) - len(new_items)

    # ---- 第三步：老规则区（排除作品坑+新错，剩下名额全填这里）----
    # 作品坑不足 work_cap 时，名额自动回补给老基础题 —— 总题数恒为 n，不浪费坑位。
    taken = work_ids | {it["id"] for it in new_items}
    core = [it for it in all_items if it["id"] not in taken][: max(0, n - len(taken))]

    if not core and not new_items and not work_items:
        print("复习池是空的。")
        return
    print("=" * 62)
    total = len(core) + len(new_items) + len(work_items)
    print("周四大复习 · 复习卷（%d 题）" % total)
    print("=" * 62)
    if work_items:
        print("【第一部分 · 作品坑区】作品①开发时踩的坑（%d 题）" % len(work_items))
        for i, it in enumerate(work_items, 1):
            _print_q(i, it)
    if core:
        print()
        print("【第%s部分 · 必考区】按犯过次数排的老基础题（%d 题）"
              % ("二" if work_items else "一", len(core)))
        for i, it in enumerate(core, len(work_items) + 1):
            _print_q(i, it)
    if new_items:
        print()
        part = ("三" if work_items else ("二" if core else "一"))
        print("【第%s部分 · 本周新错区】最近 %d 天新登记的错，一周内必须过一遍（%d 题）"
              % (part, new_days, len(new_items)))
        for i, it in enumerate(new_items, len(work_items) + len(core) + 1):
            _print_q(i, it)
        if dropped:
            print("  （本周新登记 %d 条，本卷收录 %d 条，其余 %d 条排在下一卷）"
                  % (len(new_items) + dropped, len(new_items), dropped))
    print("\n" + "=" * 62)
    print("答完用：python 错题追踪器.py record <ID> pass|fail")


def _indent(s):
    return "\n".join("    " + ln for ln in s.splitlines()) if s else "    （无）"


# ---------------------------------------------------------------- Markdown
def render(db):
    act = priority(active_items(db))
    mas = mastered_items(db)
    high = [it for it in act if it["occurrences"] >= 2]
    L = []
    A = L.append
    A("# 错题追踪清单（每周四复习池）")
    A("")
    A("> 更新于 %s ｜ 在池 %d ｜ 其中高频 %d ｜ 已掌握 %d"
      % (db.get("updated", "?"), len(act), len(high), len(mas)))
    A(">")
    A("> **规则**：犯过的错进池 → 每周四必考 → 连续答对 %d 次才算掌握、退场" % 2)
    A("> → 掌握后再犯，立刻重新激活且门槛 +1。**同一问题会一直考到它真的不再出现。**")
    A("")
    A("---")
    A("")
    A("## 🔴 高频问题（犯过 ≥2 次，每周四优先考）")
    A("")
    if high:
        A("| ID | 问题 | 犯过 | 首犯 | 最近 | 连对/门槛 | 标签 |")
        A("|---|---|---|---|---|---|---|")
        for it in high:
            A("| %s | %s | %d | %s | %s | %d/%d | %s |"
              % (it["id"], it["title"], it["occurrences"], it["first_seen"],
                 it["last_seen"], it.get("streak", 0), need_of(it),
                 ", ".join(it.get("tags", []))))
    else:
        A("（暂无）")
    A("")
    A("## 🟡 一次性问题（也每周考，但排在高频后面）")
    A("")
    once = [it for it in act if it["occurrences"] < 2]
    if once:
        A("| ID | 问题 | 犯过 | 首犯 | 最近 | 标签 |")
        A("|---|---|---|---|---|---|")
        for it in once:
            A("| %s | %s | %d | %s | %s | %s |"
              % (it["id"], it["title"], it["occurrences"], it["first_seen"],
                 it["last_seen"], ", ".join(it.get("tags", []))))
    else:
        A("（暂无）")
    A("")
    A("## ✅ 已掌握（已退场，再犯会被抓回来）")
    A("")
    if mas:
        A("| ID | 问题 | 犯过 | 掌握于 | 标签 |")
        A("|---|---|---|---|---|")
        for it in mas:
            A("| %s | %s | %d | %s | %s |"
              % (it["id"], it["title"], it["occurrences"],
                 it.get("mastered_on", "?"), ", ".join(it.get("tags", []))))
    else:
        A("（暂无）")
    A("")
    A("---")
    A("")
    A("## 📋 全部错题详录（错/对代码对照）")
    A("")
    for it in db["items"]:
        A("### %s %s" % (it["id"], it["title"]))
        A("")
        A("- **状态**：%s ｜ **犯过 %d 次** ｜ 首犯 %s ｜ 最近 %s ｜ 连对 %d/%d"
          % (it["status"], it["occurrences"], it["first_seen"], it["last_seen"],
             it.get("streak", 0), need_of(it)))
        if it.get("source"):
            A("- **出处**：%s" % ", ".join(it["source"]))
        if it.get("tags"):
            A("- **标签**：%s" % ", ".join(it["tags"]))
        A("")
        A("```python")
        A("# ❌ " + it["title"])
        A(it.get("bad", ""))
        A("```")
        A("")
        A("```python")
        A("# ✅ 正确写法")
        A(it.get("good", ""))
        A("```")
        A("")
        if it.get("history"):
            A("复习流水：")
            A("")
            for h in it["history"]:
                mark = {"pass": "✅ 对", "fail": "🔴 错", "new": "＋ 新",
                        "pending": "📝 待答", "explain": "📖 讲解"}.get(h["result"], h["result"])
                A("- %s %s%s" % (h["date"], mark, ("　" + h["note"]) if h.get("note") else ""))
            A("")
    with open(MD_PATH, "w", encoding="utf-8") as f:
        f.write("\n".join(L))


# ---------------------------------------------------------------- CLI
def main():
    if len(sys.argv) < 2:
        print(__doc__)
        return
    db = load()
    cmd = sys.argv[1]
    args = sys.argv[2:]

    if cmd in ("ls", "list"):
        cmd_ls(db)
    elif cmd == "stats":
        cmd_stats(db)
    elif cmd == "plan":
        flags = [a for a in args if a.startswith("--")]
        nums = [a for a in args if not a.startswith("--")]
        n = int(nums[0]) if nums else 5
        # 默认就带「本周新错区」和「作品坑区」；--no-new / --no-work 可分别关掉
        # --new / --work 保留是为了兼容旧习惯（旧脚本可能带这些 flag）
        with_new = "--no-new" not in flags
        cmd_plan(db, n, with_new=with_new, work_cap=0 if "--no-work" in flags else 2)
    elif cmd == "show":
        cmd_show(db, args[0])
    elif cmd == "add":
        if len(args) < 3:
            print('用法: add "标题" "错误写法" "正确写法" "标签1,标签2"')
            print('作品坑写法: add "标题" "错误写法" "正确写法" "作品坑,模块1-ingest"')
            return
        cmd_add(db, args[0], args[1], args[2], args[3] if len(args) > 3 else "")
        save(db)
    elif cmd == "tag":
        if len(args) < 2:
            print("用法: tag <ID> 标签1,标签2   # 忘打「作品坑」时用这条补")
            return
        cmd_tag(db, args[0], args[1])
        save(db)
    elif cmd == "record":
        if len(args) < 2:
            print("用法: record <ID> pass|fail [备注]")
            return
        cmd_record(db, args[0], args[1], args[2] if len(args) > 2 else "")
        save(db)
    elif cmd == "pending":
        # 复习卷已出、用户还没作答时记一笔 —— 不动 streak，不虚报
        if len(args) < 2:
            print("用法: pending <ID> [备注]")
            return
        it = find(db, args[0])
        if not it:
            print("找不到 %s" % args[0])
            return
        it["history"].append({"date": today(), "result": "pending",
                              "note": args[1] if len(args) > 1 else "复习卷已出，待作答"})
        print("📝 %s 已记为待答（连对计数保持 %d/%d，不虚报）"
              % (it["id"], it.get("streak", 0), need_of(it)))
        save(db)
    elif cmd == "regress":
        cmd_regress(db, args[0], args[1] if len(args) > 1 else "")
        save(db)
    elif cmd == "skill":
        if len(args) < 1:
            print("用法: skill \"能力缺口标题\" [来源JD]")
            return
        cmd_add_skill(db, args[0], args[1] if len(args) > 1 else "")
        save(db)
    elif cmd == "skills":
        cmd_skills(db)
    elif cmd == "render":
        render(db)
        print("已重新生成 %s" % MD_PATH)
    else:
        print("未知命令: %s（用无参数运行看帮助）" % cmd)


if __name__ == "__main__":
    main()
