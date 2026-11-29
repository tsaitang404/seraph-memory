#!/usr/bin/env python3
"""
hermes-memory-sync.py — Hermes fact_store ↔ Trilium 知识图谱双向同步

正向（fact_store → Trilium）:
  - entities 表 → 实体节点（含 #entityType, #aliases）
  - facts 表 → 事实节点（含 #category, #tags, #trust, #factId）
  - fact_entities 连接 → ~entity 关系（图谱边）

反向（Trilium → fact_store）:
  - 在 Trilium 实体/事实节点上编辑内容或属性 → 回写 fact_store

用法:
  python3 hermes-memory-sync.py sync        # 双向同步
  python3 hermes-memory-sync.py forward     # 仅正向
  python3 hermes-memory-sync.py reverse     # 仅反向
  python3 hermes-memory-sync.py status      # 查看状态
"""

import os
import sys
import json
import sqlite3
import urllib.request
import urllib.error
from datetime import datetime

# ── 配置 ──────────────────────────────────────────────
# 目录 ID 从 ~/.hermes/.env 读取（TRILIUM_SYNC_*），每台机器各自配置
HERMES_HOME = os.path.expanduser("~/.hermes")
MEMORY_DB = os.path.join(HERMES_HOME, "memory_store.db")
ENV_FILE = os.path.join(HERMES_HOME, ".env")
ETAPI_BASE = os.environ.get("TRILIUM_SYNC_ETAPI_BASE", "http://127.0.0.1:8080/etapi")

def _env_dir(key, default=""):
    """从 .env 读 TRILIUM_SYNC_* 变量（先环境变量，再 .env 文件）"""
    val = os.environ.get(key, "")
    if not val:
        try:
            with open(ENV_FILE) as f:
                for line in f:
                    if line.startswith(key + "="):
                        val = line.split("=", 1)[1].strip()
                        break
        except OSError:
            pass
    return val or default

PARENT_ID = _env_dir("TRILIUM_SYNC_KG_ROOT")          # Hermes 知识图谱
ENTITY_DIR_ID = _env_dir("TRILIUM_SYNC_ENTITY_DIR")    # 实体目录
FACT_DIR_ID = _env_dir("TRILIUM_SYNC_FACT_DIR")        # 事实目录
HOST_DIR_ID = _env_dir("TRILIUM_SYNC_HOST_DIR")        # 主机目录
DEVICE_DIR_ID = _env_dir("TRILIUM_SYNC_DEVICE_DIR")    # 设备目录
SYSTEM_DIR_ID = _env_dir("TRILIUM_SYNC_SYSTEM_DIR")    # 系统目录
SERVICES_DIR_ID = _env_dir("TRILIUM_SYNC_SERVICES_DIR")  # 主机/服务 目录

# ── 工具 ──────────────────────────────────────────────
def get_token():
    for line in open(ENV_FILE):
        if line.startswith("TRILIUM_ETAPI_TOKEN="):
            return line.split("=", 1)[1].strip()
    raise RuntimeError("TRILIUM_ETAPI_TOKEN 未找到")

from datetime import datetime, timezone

TOKEN = get_token()

def etapi(method, path, body=None, raw=False):
    data = json.dumps(body).encode() if body is not None else None
    req = urllib.request.Request(ETAPI_BASE + path, method=method, data=data,
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "application/json"})
    try:
        with urllib.request.urlopen(req, timeout=20) as resp:
            text = resp.read().decode()
            if raw or not text:
                return text
            try:
                return json.loads(text)
            except json.JSONDecodeError:
                return text
    except urllib.error.HTTPError as e:
        return {"error": e.code, "body": e.read().decode()[:300]}

def _parse_dt(s):
    """统一解析时间戳为 UTC naive datetime"""
    if not s:
        return None
    s = s.strip()
    try:
        d = datetime.fromisoformat(s.replace("Z", "+00:00"))
    except Exception:
        # 尝试常见格式
        for fmt in ("%Y-%m-%d %H:%M:%S", "%Y-%m-%dT%H:%M:%S", "%Y-%m-%d %H:%M:%S.%f"):
            try:
                d = datetime.strptime(s, fmt)
                break
            except Exception:
                continue
        else:
            return None
    if d.tzinfo is not None:
        d = d.astimezone(timezone.utc).replace(tzinfo=None)
    return d

def _is_newer(a, b):
    """a 比 b 新（都为 UTC naive）"""
    da, db = _parse_dt(a), _parse_dt(b)
    if da is None or db is None:
        return True  # 解析失败时保守认为 a 新
    return da > db

def db_conn():
    return sqlite3.connect(MEMORY_DB)

# 实体类型 → 中文（画像【类型】行 + HTML 渲染用）
_ETYPE_ZH = {
    "server": "服务器", "device": "设备", "service": "服务", "domain": "域名",
    "tool": "工具", "project": "项目", "repo": "仓库", "resource": "资源",
    "system": "系统", "company": "公司", "person": "人员", "file": "文件",
    "script": "脚本", "package": "包", "account": "账号", "unknown": "未知",
}

# 关系动词 → 中文（画像关系列表渲染；未列出的保留英文）
_REL_ZH = {
    "uses": "使用", "part_of": "属于", "resolves_to": "解析到", "is": "是",
    "hosts": "托管", "stores_in": "存储于", "hosted_on": "托管于",
    "runs_on": "运行于", "deployed_on": "部署于", "connects_to": "连接",
    "has_ip": "IP", "contains": "包含", "hosts_on": "托管于",
    "proxies_to": "反代到", "manages": "管理", "has": "拥有",
    "removed_from": "移除自", "provides": "提供", "monitors": "监控",
    "runs_service": "运行服务", "runs": "运行", "includes": "包含",
    "pushes_to": "推送到", "mounts": "挂载", "has_group": "属于组",
    "dns_hosted_on": "DNS托管于", "stored_in": "存储于", "receives": "接收",
    "has_domain": "域名", "depends_on": "依赖", "backup_to": "备份到",
    "updates": "更新", "triggers": "触发", "syncs_via": "同步于",
    "sends": "发送", "restores_from": "从…恢复", "restore_from": "从…恢复",
    "requires": "需要", "registers_as": "注册为", "provides_access_to": "提供访问",
    "managed_by": "由…管理", "located_at": "位于", "listens_on": "监听",
    "is_entry_for": "是…入口", "indicates": "指示", "has_user": "用户",
    "exposes": "暴露", "enables": "启用", "deploys": "部署",
    "uses_ssh_key": "使用SSH密钥", "serves": "服务", "owned_by": "由…拥有",
    "notifies": "通知", "protects": "保护", "posts_to": "发布到",
    "is_firewall_of": "是…防火墙", "is_user_service_on": "用户服务", "is_service_on": "服务",
}

# ── 正向：fact_store → Trilium ─────────────────────────
def sync_forward():
    conn = db_conn()
    cur = conn.cursor()
    changed = 0

    entity_map = {}
    fact_map = {}
    scanned = set()

    def scan_children(note_id, kind):
        if (note_id, kind) in scanned:
            return
        scanned.add((note_id, kind))
        r = etapi("GET", f"/notes/{note_id}")
        if "error" in r:
            return
        for child_id in r.get("childNoteIds", []):
            n = etapi("GET", f"/notes/{child_id}")
            if "error" in n:
                continue
            for a in n.get("attributes", []):
                if a.get("type") == "label" and a.get("name") == "syncKey":
                    if kind == "entity":
                        entity_map[a.get("value", "")] = child_id
                    else:
                        fact_map[a.get("value", "")] = child_id
            # 递归（实体分域目录：主机/设备/系统 下还有子节点）
            if kind == "entity":
                scan_children(child_id, kind)

    scan_children(ENTITY_DIR_ID, "entity")
    scan_children(FACT_DIR_ID, "fact")

    # 全量扫描所有带 syncKey 的节点（用于删除同步）
    def _scan_all_synckeys():
        results = []
        def _scan(note_id, kind):
            r = etapi("GET", f"/notes/{note_id}")
            if "error" in r:
                return
            for child_id in r.get("childNoteIds", []):
                n = etapi("GET", f"/notes/{child_id}")
                if "error" in n:
                    continue
                for a in n.get("attributes", []):
                    if a.get("type") == "label" and a.get("name") == "syncKey":
                        results.append((child_id, a.get("value", ""), kind))
                _scan(child_id, kind)
        _scan(ENTITY_DIR_ID, "entity")
        _scan(FACT_DIR_ID, "fact")
        return results

    # 1. 实体
    _ent_cols = {row[1] for row in cur.execute("PRAGMA table_info(entities)").fetchall()}
    _has_desc = "description" in _ent_cols
    if _has_desc:
        rows = cur.execute("SELECT entity_id, name, entity_type, aliases, description FROM entities").fetchall()
    else:
        rows = cur.execute("SELECT entity_id, name, entity_type, aliases, '' FROM entities").fetchall()

    # 预加载：实体 → 关联事实（用于实体节点内容聚合兜底）
    _rel_facts = {}
    _rel_rows = cur.execute(
        "SELECT entity_id, fact_id FROM fact_entities"
    ).fetchall()
    for _eid, _fid in _rel_rows:
        _rel_facts.setdefault(str(_eid), []).append(str(_fid))

    # 预加载：name → note_id（用于画像内链；实体节点可能还没建，用 entity_map 反查）
    _name_to_note = {}
    for _r in cur.execute("SELECT entity_id, name FROM entities").fetchall():
        _eid_s = str(_r[0])
        if _eid_s in entity_map:
            _name_to_note[_r[1]] = entity_map[_eid_s]

    # 预加载：实体关系（source_label/relation/target_label + 端点 note_id）
    _rel_map = {}
    for _r in cur.execute(
        "SELECT source_entity, source_label, relation, target_entity, target_label FROM entity_relations"
    ).fetchall():
        _src_id, _src_lbl, _rel, _tgt_id, _tgt_lbl = _r
        # 去重：同一 (src,rel,tgt) 只保留一条（entity_relations 可能因不同 fact_id 重复）
        _triple = (_src_lbl, _rel, _tgt_lbl)
        _rel_map.setdefault(str(_src_id), []).append(_triple)
        _rel_map.setdefault(str(_tgt_id), []).append(_triple)

    def _link(label):
        """内部链接 HTML：label 是实体名且已知 note_id → reference-link，否则纯文本"""
        _nid = _name_to_note.get(label)
        if _nid:
            return f'<a class="reference-link" href="#root/{_nid}">{label}</a>'
        return label

    def _zh_rel(rel):
        return _REL_ZH.get(rel, rel)

    def _entity_content(name, etype, aliases, eid_key, description):
        """实体节点内容：HTML 形式。

        优先解析 LLM 画像的三行【类型】【别名】【说明】；无画像时兜底
        基本信息 + 关联事实。最后附上关系列表（带内部链接）。
        """
        parts = []
        type_zh = _ETYPE_ZH.get(etype, etype)

        desc_aliases = ""
        desc_note = ""
        if description and description.strip():
            for _line in description.strip().splitlines():
                _line = _line.strip()
                # 兼容全角【】与半角[]（旧版提示词可能输出半角）
                if _line.startswith("【类型】") or _line.startswith("[类型]"):
                    _t = _line.split("】", 1)[-1].split("]", 1)[-1].strip()
                    if _t and _t != "-":
                        type_zh = _t
                elif _line.startswith("【别名】") or _line.startswith("[别名]"):
                    desc_aliases = _line.split("】", 1)[-1].split("]", 1)[-1].strip()
                elif _line.startswith("【说明】") or _line.startswith("[说明]"):
                    desc_note = _line.split("】", 1)[-1].split("]", 1)[-1].strip()

        parts.append("<h3>类型</h3>")
        parts.append(f"<p>{type_zh}</p>")
        parts.append("<h3>别名</h3>")
        aliases_text = desc_aliases if desc_aliases and desc_aliases != "-" else (aliases or "-")
        parts.append(f"<p>{aliases_text}</p>")
        if desc_note:
            parts.append("<h3>说明</h3>")
            parts.append(f"<p>{desc_note}</p>")

        # 关系列表（带内部链接；显示完整三元组：来源 → 关系 → 目标）
        rels = _rel_map.get(eid_key, [])
        if rels:
            # 去重（同三元组可能因 src/tgt 双挂载重复）
            seen = set()
            uniq = []
            for _t in rels:
                if _t not in seen:
                    seen.add(_t)
                    uniq.append(_t)
            parts.append("<h3>关系</h3>")
            parts.append("<ul>")
            for _src, _rel, _tgt in uniq[:25]:
                if _src == name:
                    parts.append(f"<li><strong>{name}</strong> {_zh_rel(_rel)} {_link(_tgt)}</li>")
                elif _tgt == name:
                    parts.append(f"<li>{_link(_src)} {_zh_rel(_rel)} <strong>{name}</strong></li>")
                else:
                    parts.append(f"<li>{_link(_src)} {_zh_rel(_rel)} {_link(_tgt)}</li>")
            if len(uniq) > 25:
                parts.append(f"<li>… 等 {len(uniq)} 条</li>")
            parts.append("</ul>")

        # 兜底：无画像且无关系时附关联事实（保持节点不空白）
        if not description and not rels:
            fid_list = _rel_facts.get(eid_key, [])
            if fid_list:
                parts.append("<h3>关联事实</h3>")
                parts.append("<ul>")
                for _fid in fid_list[:10]:
                    _crow = cur.execute(
                        "SELECT content FROM facts WHERE fact_id=?", (int(_fid),)
                    ).fetchone()
                    if _crow:
                        _c = _crow[0].replace("\n", " ").strip()
                        parts.append(f"<li>{_c[:80]}</li>")
                if len(fid_list) > 10:
                    parts.append(f"<li>… 等 {len(fid_list)} 条</li>")
                parts.append("</ul>")
        return "\n".join(parts)

    for eid, name, etype, aliases, description in rows:
        key = str(eid)
        # 实体目标父目录（按类型归位）
        target_parent = ENTITY_DIR_ID
        if etype == "server":
            target_parent = HOST_DIR_ID
        elif etype == "device":
            target_parent = DEVICE_DIR_ID
        elif etype == "service":
            target_parent = SERVICES_DIR_ID
        if key in entity_map:
            note_id = entity_map[key]
            n = etapi("GET", f"/notes/{note_id}")
            # These canonical entities contain user-maintained asset records.
            # Keep their content, names, attributes and classification branches.
            if any(a.get("type") == "label" and a.get("name") == "knowledgeSource"
                   and a.get("value") == "trilium" for a in n.get("attributes", [])):
                continue
            if n.get("title") != name:
                etapi("PATCH", f"/notes/{note_id}", {"title": name})
                changed += 1
            # 同步 entityType 标签
            cur_type_attr = [a for a in n.get("attributes", []) if a.get("type") == "label" and a.get("name") == "entityType"]
            if not cur_type_attr or cur_type_attr[0].get("value") != etype:
                if cur_type_attr:
                    etapi("PATCH", f"/attributes/{cur_type_attr[0]['attributeId']}", {"value": etype})
                else:
                    etapi("POST", "/attributes", {"noteId": note_id, "type": "label", "name": "entityType", "value": etype})
                changed += 1
            # 类型变化 → 重新归位（移动到目标目录）
            cur_parents = n.get("parentNoteIds", [])
            if target_parent not in cur_parents:
                r = etapi("POST", "/branches", {"noteId": note_id, "parentNoteId": target_parent})
                if r.get("ok") or "branchId" in r:
                    # 删除旧父分支——注意：若目标是分域目录（非实体目录），
                    # 必须同时删除实体目录的兜底分支，否则产生双父重复。
                    for pid in cur_parents:
                        if pid != target_parent:
                            etapi("DELETE", f"/branches/{pid}_{note_id}")
                    changed += 1
            # 实体内容聚合：若内容还是旧模板文本，更新为含关联事实的完整画像
            new_content = _entity_content(name, etype, aliases, key, description)
            _cur_content = etapi("GET", f"/notes/{note_id}/content")
            _cur_text = _cur_content.get("text", "") if isinstance(_cur_content, dict) else str(_cur_content)
            if _cur_text != new_content:
                import urllib.request as _ur
                _req = urllib.request.Request(ETAPI_BASE + f"/notes/{note_id}/content",
                    method="PUT", data=new_content.encode(),
                    headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "text/plain"})
                try:
                    with urllib.request.urlopen(_req, timeout=20) as _resp:
                        if _resp.status in (200, 204):
                            changed += 1
                except Exception:
                    pass
        else:
            # 按实体类型归位：server→主机, device→设备, service→sad/服务, 其他→实体目录
            parent_id = ENTITY_DIR_ID
            if etype == "server":
                parent_id = HOST_DIR_ID
            elif etype == "device":
                parent_id = DEVICE_DIR_ID
            elif etype == "service":
                parent_id = SERVICES_DIR_ID
            r = etapi("POST", "/create-note", {
                "parentNoteId": parent_id,
                "title": name,
                "type": "text",
                "content": _entity_content(name, etype, aliases, key, description),
            })
            if "note" in r:
                note_id = r["note"]["noteId"]
                etapi("POST", "/attributes", {"noteId": note_id, "type": "label", "name": "syncKey", "value": key})
                etapi("POST", "/attributes", {"noteId": note_id, "type": "label", "name": "entityType", "value": etype})
                entity_map[key] = note_id
                _name_to_note[name] = note_id
                changed += 1
            else:
                print(f"  ⚠️ 实体创建失败: {name}: {r.get('error')}")

    # 2. 事实
    rows = cur.execute("SELECT fact_id, content, category, tags, trust_score FROM facts").fetchall()
    # title 列兼容（Seraph 有，holographic 旧库没有）
    _fact_cols = {row[1] for row in cur.execute("PRAGMA table_info(facts)").fetchall()}
    _has_title = "title" in _fact_cols
    for fid, content, category, tags, trust in rows:
        key = str(fid)
        # 优先用 title 做节点标题（Seraph），无 title 用 content[:80] 兜底
        title_text = ""
        if _has_title:
            trow = cur.execute("SELECT title FROM facts WHERE fact_id=?", (fid,)).fetchone()
            title_text = (trow[0] or "").strip() if trow else ""
        note_title = title_text if title_text else content[:80]
        if key in fact_map:
            note_id = fact_map[key]
            n = etapi("GET", f"/notes/{note_id}")
            if n.get("title") != note_title:
                etapi("PATCH", f"/notes/{note_id}", {"title": note_title})
                changed += 1
            # 内容同步（仅当 fact_store 更新于 Trilium 时，避免覆盖用户手动编辑）
            c = etapi("GET", f"/notes/{note_id}/content")
            if isinstance(c, str) and c != content:
                # 比较时间戳：fact_store updated_at > Trilium modified 才覆盖
                fact_row = cur.execute("SELECT updated_at FROM facts WHERE fact_id=?", (fid,)).fetchone()
                f_upd = (fact_row[0] or "") if fact_row else ""
                tri_mod = n.get("utcDateModified", "")
                do_sync = _is_newer(f_upd, tri_mod)
                if do_sync:
                    import urllib.request as _ur
                    _req = urllib.request.Request(ETAPI_BASE + f"/notes/{note_id}/content",
                        method="PUT", data=content.encode(),
                        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "text/plain"})
                    try:
                        with urllib.request.urlopen(_req, timeout=20) as _resp:
                            if _resp.status in (200, 204):
                                changed += 1
                                # 同步后把 fact_store 时间戳设为当前（避免反向误回写）
                                cur.execute("UPDATE facts SET updated_at=CURRENT_TIMESTAMP WHERE fact_id=?", (fid,))
                    except Exception:
                        pass
        else:
            r = etapi("POST", "/create-note", {
                "parentNoteId": FACT_DIR_ID,
                "title": note_title,
                "type": "text",
                "content": content,
            })
            if "note" in r:
                note_id = r["note"]["noteId"]
                etapi("POST", "/attributes", {"noteId": note_id, "type": "label", "name": "syncKey", "value": key})
                etapi("POST", "/attributes", {"noteId": note_id, "type": "label", "name": "category", "value": category})
                if tags:
                    etapi("POST", "/attributes", {"noteId": note_id, "type": "label", "name": "tags", "value": tags})
                etapi("POST", "/attributes", {"noteId": note_id, "type": "label", "name": "trust", "value": str(trust)})
                fact_map[key] = note_id
                changed += 1
            else:
                print(f"  ⚠️ 事实创建失败: {content[:40]}: {r.get('error')}")

    # 3. 关系（fact ↔ entity）
    rel_rows = cur.execute("SELECT fact_id, entity_id FROM fact_entities").fetchall()
    for fid, eid in rel_rows:
        f_key, e_key = str(fid), str(eid)
        if f_key not in fact_map or e_key not in entity_map:
            continue
        fact_note = fact_map[f_key]
        entity_note = entity_map[e_key]
        n = etapi("GET", f"/notes/{fact_note}")
        has_rel = False
        for a in n.get("attributes", []):
            if a.get("type") == "relation" and a.get("name") == "entity" and a.get("value") == entity_note:
                has_rel = True
                break
        if not has_rel:
            r = etapi("POST", "/attributes", {
                "noteId": fact_note,
                "type": "relation",
                "name": "entity",
                "value": entity_note,
            })
            if "attributeId" in r:
                changed += 1

    # 3.5 实体↔实体关系（Seraph entity_relations → Trilium ~relation 边）
    try:
        if "entity_relations" in [r[0] for r in cur.execute("SELECT name FROM sqlite_master WHERE type='table'").fetchall()]:
            er_rows = cur.execute(
                "SELECT source_entity, relation, target_entity, source_label, target_label FROM entity_relations"
            ).fetchall()
            for src_id, relation, tgt_id, src_label, tgt_label in er_rows:
                s_key, t_key = str(src_id), str(tgt_id)
                if s_key not in entity_map or t_key not in entity_map:
                    continue
                src_note = entity_map[s_key]
                tgt_note = entity_map[t_key]
                # 关系名：用 relation 作为 ~relation 名称
                rel_name = relation.strip() if relation else "related"
                # 检查目标实体上是否已有该关系
                n = etapi("GET", f"/notes/{tgt_note}")
                has_rel = False
                for a in n.get("attributes", []):
                    if a.get("type") == "relation" and a.get("name") == rel_name and a.get("value") == src_note:
                        has_rel = True
                        break
                if not has_rel:
                    r = etapi("POST", "/attributes", {
                        "noteId": tgt_note,
                        "type": "relation",
                        "name": rel_name,
                        "value": src_note,
                    })
                    if "attributeId" in r:
                        changed += 1
    except Exception as e:
        print(f"  ⚠️ entity_relations 同步失败: {e}")

    # 4. 删除同步（Trilium 有但 fact_store 没有的节点 = 已删除）
    # 注意：用 fact_store 的 fact_ids/entity_ids 对比，不能用 fact_map（它含 Trilium 扫描结果）
    fs_fact_ids = set(str(r[0]) for r in cur.execute("SELECT fact_id FROM facts").fetchall())
    fs_entity_ids = set(str(r[0]) for r in cur.execute("SELECT entity_id FROM entities").fetchall())
    orphan_scan = _scan_all_synckeys()
    for note_id, skey, kind in orphan_scan:
        if kind == "fact" and skey not in fs_fact_ids:
            r = etapi("DELETE", f"/notes/{note_id}")
            if (isinstance(r, dict) and r.get("ok")) or (isinstance(r, str) and r != ""):
                changed += 1
                print(f"  🗑️ 删除残留事实节点 syncKey={skey}")
        elif kind == "entity" and skey not in fs_entity_ids:
            r = etapi("DELETE", f"/notes/{note_id}")
            if (isinstance(r, dict) and r.get("ok")) or (isinstance(r, str) and r != ""):
                changed += 1
                print(f"  🗑️ 删除残留实体节点 syncKey={skey}")

    conn.close()
    # 时间戳写入 root content 必须用 text/plain（etapi() 的 application/json 会被 Trilium 拒绝，500）
    _ts = f"最后同步: {datetime.now().isoformat(timespec='seconds')}"
    _req = urllib.request.Request(ETAPI_BASE + f"/notes/{PARENT_ID}/content",
        method="PUT", data=_ts.encode(),
        headers={"Authorization": f"Bearer {TOKEN}", "Content-Type": "text/plain"})
    try:
        with urllib.request.urlopen(_req, timeout=20) as _resp:
            if _resp.status in (200, 204):
                print(f"  🕐 root 时间戳已写入: {_ts}")
    except Exception as _e:
        print(f"  ⚠️ root 时间戳写入失败: {_e}")
    print(f"✅ 正向同步完成，变更 {changed} 项")

# ── 反向：Trilium → fact_store ────────────────────────
def sync_reverse():
    conn = db_conn()
    cur = conn.cursor()

    r = etapi("GET", f"/notes/{FACT_DIR_ID}")
    if "error" in r:
        print("⚠️ 无法读取事实目录")
        return

    changed = 0
    for child_id in r.get("childNoteIds", []):
        n = etapi("GET", f"/notes/{child_id}")
        if "error" in n:
            continue
        sync_key = None
        category = None
        trust = None
        for a in n.get("attributes", []):
            if a.get("type") == "label":
                if a.get("name") == "syncKey":
                    sync_key = a.get("value")
                elif a.get("name") == "category":
                    category = a.get("value")
                elif a.get("name") == "trust":
                    trust = a.get("value")

        if sync_key is None:
            continue
        try:
            fid = int(sync_key)
        except ValueError:
            continue

        c = etapi("GET", f"/notes/{child_id}/content")
        if "error" in c:
            continue
        # ETAPI 的 GET content 返回纯文本（dict 结构不同：可能是 {"content": "..."} 或直接文本）
        if isinstance(c, dict) and "content" in c:
            content = str(c["content"])
        elif isinstance(c, dict):
            # 可能是 {"body": ...} 或其它
            content = str(c.get("body", "") or c.get("text", "") or "")
        else:
            content = str(c)

        existing = cur.execute("SELECT content, updated_at FROM facts WHERE fact_id=?", (fid,)).fetchone()
        if existing and existing[0] != content:
            # 只在 Trilium 内容比 fact_store 更新时回写（防止正向覆盖后反向又读回旧值）
            trilium_modified = n.get("utcDateModified", "")
            fact_updated = existing[1] or ""
            if _is_newer(trilium_modified, fact_updated):
                cur.execute("UPDATE facts SET content=?, updated_at=? WHERE fact_id=?", (content, trilium_modified, fid))
                changed += 1
        if category is not None:
            cur.execute("UPDATE facts SET category=? WHERE fact_id=?", (category, fid))
        if trust is not None:
            try:
                cur.execute("UPDATE facts SET trust_score=? WHERE fact_id=?", (float(trust), fid))
            except ValueError:
                pass

    conn.commit()
    conn.close()
    print(f"✅ 反向同步完成，更新 {changed} 项")

# ── 状态 ──────────────────────────────────────────────
def show_status():
    conn = db_conn()
    cur = conn.cursor()
    e = cur.execute("SELECT COUNT(*) FROM entities").fetchone()[0]
    f = cur.execute("SELECT COUNT(*) FROM facts").fetchone()[0]
    r = cur.execute("SELECT COUNT(*) FROM fact_entities").fetchone()[0]
    conn.close()
    print(f"fact_store: {e} 实体, {f} 事实, {r} 关系")
    n = etapi("GET", f"/notes/{PARENT_ID}")
    if "error" not in n:
        print(f"Trilium 节点: {n['title']} ({PARENT_ID})")

if __name__ == "__main__":
    cmd = sys.argv[1] if len(sys.argv) > 1 else "sync"
    if cmd == "forward":
        sync_forward()
    elif cmd == "reverse":
        sync_reverse()
    elif cmd == "sync":
        sync_forward()
        sync_reverse()
    elif cmd == "status":
        show_status()
    else:
        print(__doc__)
