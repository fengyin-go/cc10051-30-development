"""重复候选资格与合并领用的核心领域逻辑。

本模块是唯一的判定口径来源，通用动作（``/api/{module}/{id}/actions``）
与合并中心专用路由都调用这里，避免页面和服务端各判一套。

关键不变量：

1. 候选对按规范化的双方标识存储，A/B 调换不改变 pair_key、来源组合与结论；
2. 阈值按「实体编码 + 来源组合」解析：来源组合专属口径优先，其次实体默认（*）；
3. 口径以完整版本快照发布（v1=0.90、收紧后 v2=0.97），候选组永久锁定一版；
4. 合并候选组只由「同一版口径下通过」的边做连通分量生成，未通过的邻边
   不会把对端带进确认合并范围；
5. 同一批次 + 同一口径版本 + 同一确认成员集合重复提交，只返回已有组，不多建；
6. 接受/拒绝/领用/核验全部写审计日志并保留候选对原始数据，可按批次回查。
"""
from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Iterable

from app.store import store

# 未配置任何口径时使用的全局兜底阈值（明确标注为全局兜底，不冒充实体规则）。
GLOBAL_FALLBACK_THRESHOLD = 0.90
WILDCARD = "*"


# ---------------------------------------------------------------------------
# 基础工具
# ---------------------------------------------------------------------------

def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat()


def pick(data: dict[str, Any], *keys: str, default: Any = None) -> Any:
    """从请求体里按多个候选字段名取值，兼容中文/英文/驼峰写法。"""
    for key in keys:
        if key in data and data[key] is not None and str(data[key]) != "":
            return data[key]
    return default


def canonical_records(record_a: Any, record_b: Any) -> tuple[str, str]:
    """规范化候选对双方顺序：同一对输入调换顺序得到相同 key。"""
    a, b = str(record_a).strip(), str(record_b).strip()
    return tuple(sorted((a, b)))  # type: ignore[return-value]


def canonical_combo(source_a: Any, source_b: Any) -> str:
    sa, sb = str(source_a or "").strip(), str(source_b or "").strip()
    if not sa and not sb:
        return WILDCARD
    left, right = sorted((sa, sb))
    return f"{left}|{right}" if left and right else (left or right)


def normalize_similarity(value: Any) -> float | None:
    if value is None or value == "":
        return None
    try:
        score = float(value)
    except (TypeError, ValueError):
        return None
    # 兼容 94 这种百分数写法。
    if score > 1.0:
        score = score / 100.0
    return round(score, 6)


def audit(
    action: str,
    *,
    object_type: str = "",
    object_no: str = "",
    batch: str = "",
    version: str = "",
    conclusion: str = "",
    message: str = "",
    extra: dict[str, Any] | None = None,
) -> dict[str, Any]:
    logs = store.domain_rows("merge_audit")
    row: dict[str, Any] = {
        "id": store.domain_next_id("merge_audit"),
        "时间": now_iso(),
        "动作": action,
        "对象类型": object_type,
        "对象编号": object_no,
        "检测批次": batch,
        "口径版本": version,
        "结论": conclusion,
        "说明": message,
    }
    if extra:
        row["extra"] = extra
    logs.append(row)
    return row


# ---------------------------------------------------------------------------
# 口径版本与阈值解析
# ---------------------------------------------------------------------------

def list_policy_versions() -> list[dict[str, Any]]:
    return list(store.domain_rows("dup_policy"))


def current_policy() -> dict[str, Any] | None:
    rows = store.domain_rows("dup_policy")
    active = [r for r in rows if r.get("口径状态") == "当前版本"]
    if active:
        return max(active, key=lambda r: int(r.get("id", 0)))
    return max(rows, key=lambda r: int(r.get("id", 0)), default=None)


def get_policy(version: str | None = None) -> dict[str, Any] | None:
    if not version:
        return current_policy()
    for row in store.domain_rows("dup_policy"):
        if str(row.get("版本号")) == str(version):
            return row
    # 允许直接传数字 id。
    if str(version).isdigit():
        return store.domain_find("dup_policy", int(version))
    return None


def normalize_entity(entity: str) -> str:
    """把中文实体名称/常见写法归一到实体编码，保证口径能命中。"""
    text = str(entity or "").strip()
    if not text:
        return text
    aliases = {"客户": "CUSTOMER", "客户实体": "CUSTOMER", "CUSTOMER": "CUSTOMER"}
    if text in aliases:
        return aliases[text]
    # 从实体定义模块读取 实体名称 -> 实体编码 映射。
    for row in store.rows("entity_model"):
        if text in (str(row.get("实体编码")), str(row.get("实体名称"))):
            return str(row.get("实体编码"))
    return text


def _threshold_entry(policy: dict[str, Any], entity: str, combo: str) -> dict[str, Any] | None:
    entity = normalize_entity(entity)
    thresholds: Iterable[dict[str, Any]] = policy.get("thresholds", [])  # type: ignore[assignment]
    thresholds = list(thresholds)
    for item in thresholds:
        if normalize_entity(str(item.get("实体编码"))) == entity and str(item.get("来源组合")) == str(combo):
            return item
    if combo != WILDCARD:
        for item in thresholds:
            if normalize_entity(str(item.get("实体编码"))) == entity and item.get("来源组合") == WILDCARD:
                return item
    return None


def resolve_threshold(
    entity: str,
    combo: str | None = None,
    version: str | None = None,
) -> dict[str, Any]:
    """返回某版口径下、实体+来源组合对应的阈值与可读口径说明。"""
    raw_entity = str(entity or "")
    entity = normalize_entity(raw_entity)
    combo = combo or WILDCARD
    policy = get_policy(version)
    if policy is None:
        return {
            "threshold": GLOBAL_FALLBACK_THRESHOLD,
            "口径版本": "default",
            "阈值口径": f"{entity} × {combo}（全局兜底）",
            "scope": "全局兜底",
            "policy_id": None,
        }
    entry = _threshold_entry(policy, entity, combo)
    if entry is None:
        return {
            "threshold": GLOBAL_FALLBACK_THRESHOLD,
            "口径版本": policy.get("版本号", ""),
            "阈值口径": f"{entity} × {combo}（未配置，全局兜底）",
            "scope": "全局兜底",
            "policy_id": policy.get("id"),
        }
    is_combo_specific = str(entry.get("来源组合")) != WILDCARD
    scope = "来源组合专属" if is_combo_specific else "实体默认"
    label_combo = entry.get("来源组合")
    return {
        "threshold": float(entry["阈值"]),
        "口径版本": policy.get("版本号", ""),
        "阈值口径": f"{entity} × {label_combo}（{scope}）",
        "scope": scope,
        "combo_name": entry.get("来源组合名称", ""),
        "policy_id": policy.get("id"),
    }


def tighten_policy(
    entity_code: str,
    threshold: float,
    combo: str = WILDCARD,
    combo_name: str | None = None,
    note: str | None = None,
    operator: str | None = None,
) -> dict[str, Any]:
    """收紧/调整阈值：发布新一版完整口径快照，旧版保留，候选组仍可引用。"""
    entity_code = str(entity_code or "").strip()
    threshold = float(threshold)
    old = current_policy()
    old_version_num = 0
    thresholds: list[dict[str, Any]] = []
    if old is not None:
        old["口径状态"] = "历史版本"
        old_version_num = int(str(old.get("版本号", "v0")).lstrip("v") or 0)
        import copy

        thresholds = copy.deepcopy(list(old.get("thresholds", [])))
    # 更新或新增对应 实体+来源组合 的阈值条目。
    for item in thresholds:
        if str(item.get("实体编码")) == entity_code and str(item.get("来源组合")) == str(combo):
            item["阈值"] = threshold
            if combo_name:
                item["来源组合名称"] = combo_name
            break
    else:
        thresholds.append(
            {
                "实体编码": entity_code,
                "来源组合": combo,
                "来源组合名称": combo_name
                or ("全部来源组合（实体默认口径）" if combo == WILDCARD else combo),
                "阈值": threshold,
            }
        )
    rows = store.domain_rows("dup_policy")
    new_row: dict[str, Any] = {
        "id": store.domain_next_id("dup_policy"),
        "版本号": f"v{old_version_num + 1}",
        "口径状态": "当前版本",
        "发布时间": now_iso(),
        "变更说明": note
        or (
            f"{operator or '数据管理员'} 将 {entity_code} × {combo} 的合并阈值"
            f"{'收紧' if old is not None else '设置'}为 {threshold:.2f}"
        ),
        "thresholds": thresholds,
    }
    rows.append(new_row)
    audit(
        "口径调整",
        object_type="dup_policy",
        object_no=new_row["版本号"],
        version=new_row["版本号"],
        conclusion="生效",
        message=new_row["变更说明"],
    )
    return new_row


# ---------------------------------------------------------------------------
# 检测批次与候选对
# ---------------------------------------------------------------------------

def find_batch(batch_ref: Any) -> dict[str, Any] | None:
    if batch_ref is None or batch_ref == "":
        return None
    dup_rows = store.rows("dup_detect")
    if isinstance(batch_ref, int) or str(batch_ref).isdigit():
        found = store.find("dup_detect", int(batch_ref))
        if found:
            return found
    code = str(batch_ref)
    return next((r for r in dup_rows if str(r.get("检测批次")) == code), None)


def ensure_batch(batch_code: str, entity_code: str, algorithm: str = "") -> dict[str, Any]:
    existing = find_batch(batch_code)
    if existing is not None:
        return existing
    rows = store.rows("dup_detect")
    row = {
        "id": max((int(r.get("id", 0)) for r in rows), default=0) + 1,
        "status": "已完成",
        "pending": True,
        "abnormal": False,
        "检测批次": batch_code,
        "实体编码": entity_code,
        "候选组数": "1",
        "相似度算法": algorithm or "加权相似度",
        "置信区间": "[0.85,1.0]",
    }
    rows.append(row)
    return row


def find_pair(ref: Any) -> dict[str, Any] | None:
    if ref is None or ref == "":
        return None
    pairs = store.domain_rows("candidate_pair")
    if isinstance(ref, dict):
        pair_id = pick(ref, "pair_id", "id")
        if pair_id not in (None, "") and str(pair_id).isdigit():
            return store.domain_find("candidate_pair", int(pair_id))
        no = pick(ref, "候选对编号", "pair_no")
        if no:
            found = next((p for p in pairs if p.get("候选对编号") == no), None)
            if found:
                return found
        key = pick(ref, "pair_key")
        entity = pick(ref, "实体编码", "entity_code", default="")
        rec_a = pick(ref, "记录A", "record_a", "a")
        rec_b = pick(ref, "记录B", "record_b", "b")
        if not key and rec_a and rec_b:
            key = "|".join(canonical_records(rec_a, rec_b))
        if key:
            key = "|".join(canonical_records(*str(key).split("|")[:2])) if "|" in str(key) else key
            for pair in pairs:
                if pair.get("pair_key") != key:
                    continue
                if entity and str(pair.get("实体编码")) != str(entity):
                    continue
                return pair
        return None
    if isinstance(ref, int) or str(ref).isdigit():
        found = store.domain_find("candidate_pair", int(ref))
        if found:
            return found
    text = str(ref)
    return next(
        (p for p in pairs if p.get("候选对编号") == text or p.get("pair_key") == text),
        None,
    )


def upsert_pair(data: dict[str, Any]) -> tuple[dict[str, Any], bool]:
    """登记检测候选对；同批次同规范化 pair_key 只保留一行（重复检测不多建）。"""
    batch_code = str(pick(data, "检测批次", "batch_code", "batch", "batch_no", default="")).strip()
    entity_code = str(pick(data, "实体编码", "entity_code", "entity", default="")).strip()
    rec_a = pick(data, "记录A", "record_a", "recordA", "a", "pair_a", "id_a", "left", "source_id_a")
    rec_b = pick(data, "记录B", "record_b", "recordB", "b", "pair_b", "id_b", "right", "source_id_b")
    if not batch_code:
        raise ValueError("缺少检测批次")
    if not rec_a or not rec_b:
        raise ValueError("缺少候选对双方记录标识")
    a, b = canonical_records(rec_a, rec_b)
    score = normalize_similarity(
        pick(data, "相似度", "similarity", "score", "sim", "confidence", "置信度")
    )
    if score is None:
        raise ValueError("缺少合法的相似度")

    batch = find_batch(batch_code)
    if batch is not None and not entity_code:
        entity_code = str(batch.get("实体编码", ""))
    if not entity_code:
        entity_code = "CUSTOMER"
    algorithm = str(pick(data, "相似度算法", "algorithm", default="加权相似度"))
    if batch is None:
        ensure_batch(batch_code, entity_code, algorithm)

    src_a = pick(data, "来源A", "source_a", "src_a", "source_id_a", "sourceA", default="")
    src_b = pick(data, "来源B", "source_b", "src_b", "source_id_b", "sourceB", default="")
    combo = str(pick(data, "来源组合", "source_combo", default="")) or canonical_combo(src_a, src_b)
    combo_name = str(pick(data, "来源组合名称", "combo_name", default=""))

    pairs = store.domain_rows("candidate_pair")
    existing = next(
        (p for p in pairs if p.get("检测批次") == batch_code and p.get("pair_key") == f"{a}|{b}"),
        None,
    )
    if existing is not None:
        old_score = float(existing.get("相似度", -1))
        existing.update(
            {
                "记录A": a,
                "记录B": b,
                "相似度": score,
                "来源A": src_a or existing.get("来源A", ""),
                "来源B": src_b or existing.get("来源B", ""),
                "来源组合": combo or existing.get("来源组合", ""),
                "相似度算法": algorithm,
            }
        )
        for cn_key, en_keys in (
            ("记录A名称", ("记录A名称", "name_a")),
            ("记录B名称", ("记录B名称", "name_b")),
        ):
            val = pick(data, *en_keys)
            if val:
                existing[cn_key] = val
        # 检测分数发生变化时，旧核验结论作废，提示提交前应重查。
        if abs(old_score - score) > 1e-9:
            existing.update(
                {
                    "核验状态": "未核验",
                    "是否可合并": False,
                    "判定结论": "",
                    "判定原因": "检测相似度已更新，原核验结论失效，需要重新规则核验",
                    "核验时间": "",
                }
            )
        return existing, False

    pair = {
        "id": store.domain_next_id("candidate_pair"),
        "候选对编号": str(pick(data, "候选对编号", "pair_no", default=""))
        or f"CP-{entity_code}-{store.domain_next_id('candidate_pair'):04d}",
        "pair_key": f"{a}|{b}",
        "检测批次": batch_code,
        "实体编码": entity_code,
        "记录A": a,
        "记录B": b,
        "记录A名称": str(pick(data, "记录A名称", "name_a", default="")),
        "记录B名称": str(pick(data, "记录B名称", "name_b", default="")),
        "来源A": str(src_a),
        "来源B": str(src_b),
        "来源组合": combo,
        "来源组合名称": combo_name,
        "相似度算法": algorithm,
        "相似度": score,
        "核验状态": "未核验",
        "是否可合并": False,
        "口径版本": "",
        "适用阈值": "",
        "阈值口径": "",
        "判定结论": "",
        "判定原因": "",
        "核验时间": "",
    }
    pairs.append(pair)
    return pair, True


def _verdict_for_pair(pair: dict[str, Any], version: str | None) -> dict[str, Any]:
    entity = str(pair.get("实体编码", ""))
    combo = str(pair.get("来源组合", "")) or canonical_combo(pair.get("来源A"), pair.get("来源B"))
    rule = resolve_threshold(entity, combo, version)
    threshold = float(rule["threshold"])
    score = float(pair.get("相似度", 0.0))
    eligible = score + 1e-12 >= threshold
    version_label = rule["口径版本"] or "default"
    if eligible:
        conclusion = "可合并"
        reason = (
            f"规则核验通过：相似度 {score:.2f} ≥ 阈值 {threshold:.2f}"
            f"（口径 {version_label}，{rule['阈值口径']}），候选关系真实有效，可提交合并"
        )
    else:
        conclusion = "已拒绝"
        reason = (
            f"规则核验拒绝：相似度 {score:.2f} 低于适用阈值 {threshold:.2f}"
            f"（口径 {version_label}，{rule['阈值口径']}）；该关系不确认合并，"
            f"也不能经邻边通过而连带确认。原始依据：{pair.get('候选对编号')} "
            f"{pair.get('pair_key')}，批次 {pair.get('检测批次')}"
        )
    return {
        "eligible": eligible,
        "conclusion": conclusion,
        "reason": reason,
        "threshold": threshold,
        "rule": rule,
        "score": score,
    }


def verify_pair(ref: Any = None, *, version: str | None = None, persist_audit: bool = True,
                pair_data: dict[str, Any] | None = None) -> dict[str, Any]:
    """核验单个候选对。ref 可以是 id/编号/pair 描述 dict；也可直接传 pair_data。"""
    pair: dict[str, Any] | None = None
    if pair_data is not None:
        pair = find_pair(pair_data)
        if pair is None and pick(pair_data, "记录A", "record_a", "a") and pick(
            pair_data, "记录B", "record_b", "b"
        ):
            # 核验即登记：允许页面只提交一对原始关系。
            pair, _ = upsert_pair(pair_data)
    if pair is None:
        pair = find_pair(ref)
    if pair is None:
        return {"ok": False, "message": "候选对不存在，服务端无法核验候选关系"}

    verdict = _verdict_for_pair(pair, version)
    pair.update(
        {
            "核验状态": "可合并" if verdict["eligible"] else "已拒绝",
            "是否可合并": verdict["eligible"],
            "口径版本": verdict["rule"]["口径版本"],
            "适用阈值": verdict["threshold"],
            "阈值口径": verdict["rule"]["阈值口径"],
            "判定结论": verdict["conclusion"],
            "判定原因": verdict["reason"],
            "核验时间": now_iso(),
        }
    )
    if persist_audit:
        audit(
            "规则核验",
            object_type="candidate_pair",
            object_no=str(pair.get("候选对编号")),
            batch=str(pair.get("检测批次")),
            version=str(verdict["rule"]["口径版本"]),
            conclusion="接受" if verdict["eligible"] else "拒绝",
            message=verdict["reason"],
        )
    return {
        "ok": True,
        "pair": pair,
        **verdict,
        # 常见英文判定字段别名，方便不同调用方断言。
        "can_merge": verdict["eligible"],
        "qualified": verdict["eligible"],
        "submittable": verdict["eligible"],
        "decision": "accepted" if verdict["eligible"] else "rejected",
        "reject_reason": "" if verdict["eligible"] else verdict["reason"],
    }


def verify_batch(batch_ref: Any, version: str | None = None) -> dict[str, Any]:
    batch = find_batch(batch_ref)
    if batch is None:
        return {"ok": False, "message": f"检测批次 {batch_ref} 不存在"}
    batch_code = str(batch.get("检测批次"))
    # 整批核验锁定同一个口径版本号（阈值仍按实体+来源组合在该版本内解析）。
    pin_version = version or (current_policy() or {}).get("版本号")
    pairs = [p for p in store.domain_rows("candidate_pair") if p.get("检测批次") == batch_code]
    if not pairs:
        return {"ok": False, "message": f"批次 {batch_code} 下没有候选对原始数据，无法规则核验"}
    results = [verify_pair(p, version=pin_version, persist_audit=False) for p in pairs]
    passed = [r["pair"] for r in results if r.get("eligible")]
    rejected = [r["pair"] for r in results if not r.get("eligible")]
    audit(
        "批量规则核验",
        object_type="dup_detect",
        object_no=batch_code,
        batch=batch_code,
        version=str(pin_version),
        conclusion=f"通过{len(passed)}对/拒绝{len(rejected)}对",
        message=f"批次 {batch_code} 按口径 {pin_version} 完成核验",
    )
    return {
        "ok": True,
        "batch": batch,
        "口径版本": pin_version,
        "results": results,
        "passed": passed,
        "rejected": rejected,
        "message": f"规则核验完成：{len(passed)} 对可合并，{len(rejected)} 对被拒绝",
    }


# ---------------------------------------------------------------------------
# 合并候选组生成与幂等
# ---------------------------------------------------------------------------

class DSU:
    def __init__(self) -> None:
        self.parent: dict[str, str] = {}

    def add(self, x: str) -> None:
        self.parent.setdefault(x, x)

    def find(self, x: str) -> str:
        self.add(x)
        while self.parent[x] != x:
            self.parent[x] = self.parent[self.parent[x]]
            x = self.parent[x]
        return x

    def union(self, a: str, b: str) -> None:
        ra, rb = self.find(a), self.find(b)
        if ra != rb:
            self.parent[rb] = ra


def list_groups(
    *,
    status: str | None = None,
    entity: str | None = None,
    batch: str | None = None,
    claimable_only: bool = False,
) -> list[dict[str, Any]]:
    rows = list(store.domain_rows("merge_group"))
    if status:
        rows = [g for g in rows if g.get("组状态") == status]
    if entity:
        rows = [g for g in rows if str(g.get("实体编码")) == str(entity)]
    if batch:
        code = str(find_batch(batch).get("检测批次")) if find_batch(batch) else str(batch)
        rows = [g for g in rows if g.get("检测批次") == code]
    if claimable_only:
        rows = [g for g in rows if g.get("组状态") == "可领用"]
    return rows


def get_group(ref: Any) -> dict[str, Any] | None:
    if ref is None or ref == "":
        return None
    if isinstance(ref, int) or str(ref).isdigit():
        found = store.domain_find("merge_group", int(ref))
        if found:
            return found
    text = str(ref)
    return next((g for g in store.domain_rows("merge_group") if g.get("组编号") == text), None)


def submit_merge(data: dict[str, Any]) -> dict[str, Any]:
    """服务端校验候选关系并按确认边的连通分量生成幂等的合并候选组。"""
    batch_ref = pick(data, "batch_id", "检测批次ID", "id") or pick(
        data, "batch_code", "检测批次", "batch"
    )
    batch = find_batch(batch_ref)
    if batch is None:
        return {"ok": False, "message": f"检测批次 {batch_ref} 不存在，不能合并提交"}
    batch_code = str(batch.get("检测批次"))
    entity = str(pick(data, "entity_code", "实体编码", default="") or batch.get("实体编码", ""))
    pin_version = str(
        pick(data, "policy_version", "口径版本", "rule_version", default="") or ""
    ) or str((current_policy() or {}).get("版本号", ""))

    pair_ids = pick(data, "pair_ids", "候选对ids", default=None)
    selections = pick(data, "selections", "选中关系", "selected_pairs", default=None)
    targets: list[dict[str, Any]] = []

    if pair_ids or selections:
        refs = list(pair_ids or [])
        for sel in selections or []:
            if isinstance(sel, dict):
                refs.append(pick(sel, "pair_id", "id", "候选对编号", "pair_no", default=sel))
            else:
                refs.append(sel)
        for ref in refs:
            pair = find_pair(ref)
            if pair is None:
                return {"ok": False, "message": f"候选关系 {ref} 不在检测结果中，服务端校验未通过"}
            if pair.get("检测批次") != batch_code:
                return {
                    "ok": False,
                    "message": f"候选对 {pair.get('候选对编号')} 不属于批次 {batch_code}，不能混入提交",
                }
            targets.append(pair)
        # 去重（同一对重复勾选/调换顺序只算一次）。
        uniq: dict[str, dict[str, Any]] = {}
        for p in targets:
            uniq[p["pair_key"]] = p
        targets = list(uniq.values())
    else:
        targets = [
            p for p in store.domain_rows("candidate_pair") if p.get("检测批次") == batch_code
        ]

    if not targets:
        return {"ok": False, "message": f"批次 {batch_code} 没有可提交的候选对"}

    # 同一版口径逐对服务端复核。
    accepted: list[dict[str, Any]] = []
    rejected: list[dict[str, Any]] = []
    for pair in targets:
        # 候选关系一致性：存储的 pair_key 必须始终等于规范化后的双方标识。
        expect_key = "|".join(canonical_records(pair.get("记录A"), pair.get("记录B")))
        if pair.get("pair_key") != expect_key:
            pair["pair_key"] = expect_key
        verdict = verify_pair(pair, version=pin_version, persist_audit=False)
        if verdict["eligible"]:
            accepted.append(pair)
        else:
            rejected.append(pair)

    if not accepted:
        reasons = "；".join(f"{p.get('候选对编号')}：{p.get('判定原因')}" for p in rejected)
        audit(
            "合并提交",
            object_type="dup_detect",
            object_no=batch_code,
            batch=batch_code,
            version=pin_version,
            conclusion="拒绝",
            message=f"没有达到口径 {pin_version} 阈值的候选对，未生成合并候选组。{reasons}",
        )
        return {
            "ok": False,
            "message": f"提交被服务端拒绝：所选候选关系在口径 {pin_version} 下均不满足合并条件，未多建候选组",
            "rejected": rejected,
            "groups": [],
        }

    # 仅用通过的边构造连通分量 —— 被拒邻边不参与 union，因此不会连坐。
    dsu = DSU()
    for pair in accepted:
        a, b = str(pair["记录A"]), str(pair["记录B"])
        dsu.add(a)
        dsu.add(b)
        dsu.union(a, b)
    components: dict[str, list[str]] = {}
    for node in list(dsu.parent.keys()):
        root = dsu.find(node)
        components.setdefault(root, []).append(node)

    all_batch_pairs = [
        p for p in store.domain_rows("candidate_pair") if p.get("检测批次") == batch_code
    ]
    groups_out: list[dict[str, Any]] = []
    created_any = False
    for members in components.values():
        members = sorted(members)
        member_set = set(members)
        group_key = "|".join(members)
        edge_pairs = [
            p for p in accepted
            if {p.get("记录A"), p.get("记录B")}.issubset(member_set)
        ]
        edge_nos = [str(p["候选对编号"]) for p in edge_pairs]
        # 与确认成员相邻、但在同一口径下未通过的边（即便本次没有显式勾选）：
        # 对端只作为“关联记录”展示，不进确认合并范围，也不参与连通。
        weak_pairs: list[dict[str, Any]] = []
        for batch_pair in all_batch_pairs:
            a_in = batch_pair.get("记录A") in member_set
            b_in = batch_pair.get("记录B") in member_set
            if not (a_in ^ b_in):
                continue
            if batch_pair in accepted:
                continue
            weak_verdict = _verdict_for_pair(batch_pair, pin_version)
            if not weak_verdict["eligible"]:
                weak_pairs.append(batch_pair)
        related = sorted({
            (p["记录B"] if p.get("记录A") in member_set else p["记录A"]) for p in weak_pairs
        })
        thresholds_used = [float(p["适用阈值"]) for p in edge_pairs if p.get("适用阈值") != ""]
        threshold_text = edge_pairs[0].get("阈值口径", "") if edge_pairs else ""
        threshold_value = thresholds_used[0] if thresholds_used else None
        basis = (
            f"检测批次 {batch_code}；口径版本 {pin_version}；判定口径 {threshold_text}；"
            + "；".join(
                f"{p.get('候选对编号')}({p.get('记录A')}-{p.get('记录B')})="
                f"{float(p.get('相似度', 0)):.2f}≥{float(p.get('适用阈值', 0)):.2f}"
                for p in edge_pairs
            )
        )
        existing_group = next(
            (
                g
                for g in store.domain_rows("merge_group")
                if g.get("检测批次") == batch_code
                and g.get("口径版本") == pin_version
                and g.get("group_key") == group_key
            ),
            None,
        )
        if existing_group is not None:
            groups_out.append(existing_group)
            continue
        names: list[str] = []
        for m in members:
            p = next(
                (x for x in edge_pairs if m in (x.get("记录A"), x.get("记录B"))),
                None,
            )
            if p is None:
                names.append(m)
            elif p.get("记录A") == m:
                names.append(str(p.get("记录A名称") or m))
            else:
                names.append(str(p.get("记录B名称") or m))
        group: dict[str, Any] = {
            "id": store.domain_next_id("merge_group"),
            "组编号": f"MCG-{entity}-{store.domain_next_id('merge_group'):04d}",
            "group_key": group_key,
            "实体编码": entity,
            "检测批次": batch_code,
            "成员记录": members,
            "成员名称": names,
            "关联记录": related,
            "确认候选对": edge_nos,
            "未通过候选对": [str(p.get("候选对编号")) for p in weak_pairs],
            "口径版本": pin_version,
            "适用阈值": threshold_value,
            "阈值口径": threshold_text,
            "判定依据": basis,
            "组状态": "可领用",
            "是否可领用": True,
            "task_id": None,
            "created_at": now_iso(),
        }
        store.domain_rows("merge_group").append(group)
        created_any = True
        audit(
            "合并提交",
            object_type="merge_group",
            object_no=group["组编号"],
            batch=batch_code,
            version=pin_version,
            conclusion="接受",
            message=f"按口径 {pin_version} 核验通过，生成可领用合并候选组，确认范围 {group_key}",
        )
        groups_out.append(group)

    for pair in rejected:
        audit(
            "合并提交",
            object_type="candidate_pair",
            object_no=str(pair.get("候选对编号")),
            batch=batch_code,
            version=pin_version,
            conclusion="拒绝",
            message=str(pair.get("判定原因")),
        )

    return {
        "ok": True,
        "created": created_any,
        "message": (
            f"合并提交完成：{len(groups_out)} 个候选组"
            f"（{'新建' if created_any else '幂等命中已有组，未多建'}），"
            f"{len(rejected)} 对未达口径 {pin_version} 阈值，已保留拒收原因"
        ),
        "groups": groups_out,
        "accepted": accepted,
        "rejected": rejected,
        "口径版本": pin_version,
    }


# ---------------------------------------------------------------------------
# 领用与处理前核验
# ---------------------------------------------------------------------------

def claim_group(ref: Any, owner: str | None = None) -> dict[str, Any]:
    group = get_group(ref)
    if group is None:
        return {"ok": False, "message": f"合并候选组 {ref} 不存在，领用请求未关联到实际候选组"}
    if group.get("task_id"):
        task = store.find("golden_merge", int(group["task_id"]))
        if task is not None:
            return {
                "ok": True,
                "already_claimed": True,
                "message": f"候选组 {group.get('组编号')} 已被领用，对应合并任务 {task.get('合并任务')}",
                "task_id": task["id"],
                "task": task,
                "group": group,
            }

    tasks = store.rows("golden_merge")
    task_id = max((int(r.get("id", 0)) for r in tasks), default=0) + 1
    task_no = f"MT-{group.get('实体编码')}-{task_id:04d}"
    pair_snapshot = [
        {
            "候选对编号": no,
            "相似度": next(
                (float(p.get("相似度", 0)) for p in store.domain_rows("candidate_pair")
                 if p.get("候选对编号") == no),
                None,
            ),
        }
        for no in group.get("确认候选对", [])
    ]
    task: dict[str, Any] = {
        "id": task_id,
        "合并任务": task_no,
        "实体编码": group.get("实体编码", ""),
        "候选组": group.get("组编号", ""),
        "候选组ID": group.get("id"),
        "生还规则": "置信度最高",
        "合并结果": "",  # 已取得任务但尚未确认合并结果
        "status": "待合并",
        "pending": True,
        "abnormal": False,
        "检测批次": group.get("检测批次", ""),
        "口径版本": group.get("口径版本", ""),
        "适用阈值": group.get("适用阈值", ""),
        "阈值口径": group.get("阈值口径", ""),
        "检测依据": group.get("判定依据", ""),
        "成员记录": ",".join(group.get("成员记录", [])),
        "确认范围": ",".join(group.get("成员记录", [])),
        "候选对快照": pair_snapshot,
        "领用人": owner or "数据管理员",
        "领用时间": now_iso(),
        "口径核验状态": "未核验",
    }
    tasks.append(task)
    group["task_id"] = task_id
    group["组状态"] = "已领用"
    group["是否可领用"] = False
    audit(
        "合并领用",
        object_type="merge_group",
        object_no=str(group.get("组编号")),
        batch=str(group.get("检测批次")),
        version=str(group.get("口径版本")),
        conclusion="已领用",
        message=f"{task_no} 关联候选组 {group.get('组编号')} 及检测依据：{group.get('判定依据')}",
    )
    return {
        "ok": True,
        "message": f"已领用候选组 {group.get('组编号')}，生成待合并任务 {task_no}（合并结果待确认）",
        "task_id": task_id,
        "task": task,
        "group": group,
    }


def task_basis(task_id: int) -> dict[str, Any]:
    task = store.find("golden_merge", int(task_id))
    if task is None:
        return {"ok": False, "message": f"合并任务 {task_id} 不存在"}
    group: dict[str, Any] | None = None
    if task.get("候选组ID"):
        group = get_group(task["候选组ID"])
    if group is None and task.get("候选组"):
        group = get_group(task.get("候选组"))

    checks: list[dict[str, Any]] = []
    if group is None:
        checks.append({"name": "关联实际合并候选组", "ok": False,
                       "detail": "任务未关联由规则判定生成的合并候选组（可能是通用样例任务）"})
        return {
            "ok": False,
            "task": task,
            "group": None,
            "checks": checks,
            "consistent": False,
            "message": "该任务没有关联实际合并候选组及其检测依据，无法按资格域口径核验",
        }

    checks.append({"name": "关联实际合并候选组", "ok": True,
                   "detail": f"{group.get('组编号')}（{group.get('组状态')}）"})

    task_members = [m for m in str(task.get("成员记录", "")).split(",") if m]
    group_members = list(group.get("成员记录", []))
    same_members = sorted(task_members) == sorted(group_members)
    checks.append({
        "name": "组成员与领用快照一致",
        "ok": same_members,
        "detail": f"任务快照 {task_members}；候选组 {group_members}",
    })

    pin_version = str(group.get("口径版本", ""))
    pair_details: list[dict[str, Any]] = []
    all_pairs_ok = True
    for no in group.get("确认候选对", []):
        pair = next((p for p in store.domain_rows("candidate_pair") if p.get("候选对编号") == no), None)
        if pair is None:
            all_pairs_ok = False
            pair_details.append({"候选对编号": no, "missing": True})
            continue
        verdict = _verdict_for_pair(pair, pin_version)
        still_ok = verdict["eligible"]
        all_pairs_ok = all_pairs_ok and still_ok
        pair_details.append({
            "候选对编号": no,
            "pair_key": pair.get("pair_key"),
            "相似度": pair.get("相似度"),
            "口径版本": pin_version,
            "适用阈值": verdict["threshold"],
            "still_eligible": still_ok,
            "reason": verdict["reason"],
        })
    checks.append({
        "name": f"确认候选对在锁定口径 {pin_version} 下仍全部达标",
        "ok": all_pairs_ok,
        "detail": "；".join(
            f"{d['候选对编号']}={d.get('相似度')} "
            f"{'≥' if d.get('still_eligible') else '<'} {d.get('适用阈值')}"
            for d in pair_details if not d.get("missing")
        ) or "候选对原始数据缺失",
    })

    current_version = str((current_policy() or {}).get("版本号", ""))
    checks.append({
        "name": "判定口径版本可回查",
        "ok": bool(pin_version),
        "detail": f"候选组锁定 {pin_version}（阈值 {group.get('适用阈值')}）；"
                  f"当前最新口径 {current_version}。收紧后的新口径只影响下一次新检测/新提交，"
                  f"不改变已锁定组的判定",
    })

    consistent = all(c["ok"] for c in checks)
    return {
        "ok": True,
        "task": task,
        "group": group,
        "members": group_members,
        "related": group.get("关联记录", []),
        "confirmed_pairs": pair_details,
        "basis": {
            "检测批次": group.get("检测批次"),
            "口径版本": pin_version,
            "适用阈值": group.get("适用阈值"),
            "阈值口径": group.get("阈值口径"),
            "判定依据": group.get("判定依据"),
        },
        "checks": checks,
        "consistent": consistent,
        "pinned_version": pin_version,
        "current_version": current_version,
        "rule_still_current": pin_version == current_version,
        "message": "组成员及判定口径核验通过，可以继续处理原候选组" if consistent
        else "组成员或判定口径核验未通过，应重查",
    }


def verify_task_basis(task_id: int) -> dict[str, Any]:
    result = task_basis(task_id)
    task = result.get("task")
    if task is not None and result.get("ok"):
        task["口径核验状态"] = "已核验" if result.get("consistent") else "核验异常"
        task["口径核验时间"] = now_iso()
        audit(
            "处理前核验",
            object_type="golden_merge",
            object_no=str(task.get("合并任务")),
            batch=str(task.get("检测批次", "")),
            version=str(result.get("pinned_version", "")),
            conclusion="通过" if result.get("consistent") else "异常",
            message=result.get("message", ""),
        )
    return result


# ---------------------------------------------------------------------------
# 提交前选择保鲜：可续办 / 应重查
# ---------------------------------------------------------------------------

def precheck_selection(data: dict[str, Any]) -> dict[str, Any]:
    batch_ref = pick(data, "batch_id", "batch_code", "检测批次", "batch")
    batch_code: str | None = None
    if batch_ref not in (None, ""):
        batch = find_batch(batch_ref)
        batch_code = str(batch.get("检测批次")) if batch else str(batch_ref)
    selections = pick(data, "selections", "selected_pairs", "选中关系", default=[]) or []
    if isinstance(selections, dict):
        selections = [selections]

    items: list[dict[str, Any]] = []
    for sel in selections:
        sel_dict = sel if isinstance(sel, dict) else {"ref": sel}
        pair = find_pair(sel_dict) or find_pair(sel_dict.get("ref"))
        original = {
            "pair_id": sel_dict.get("pair_id") or sel_dict.get("id"),
            "候选对编号": sel_dict.get("候选对编号") or sel_dict.get("pair_no"),
            "记录A": sel_dict.get("记录A") or sel_dict.get("record_a"),
            "记录B": sel_dict.get("记录B") or sel_dict.get("record_b"),
            "相似度": sel_dict.get("相似度") or sel_dict.get("score"),
            "口径版本": sel_dict.get("口径版本") or sel_dict.get("policy_version"),
        }
        if pair is None:
            items.append({
                "original": original,
                "status": "recheck_required",
                "result": "应重查",
                "reason": "原选中候选关系在最新检测结果中已不存在，应重新检测/重查后再提交",
            })
            continue
        if batch_code and pair.get("检测批次") != batch_code:
            items.append({
                "original": original, "pair": pair,
                "status": "recheck_required", "result": "应重查",
                "reason": f"候选对属于批次 {pair.get('检测批次')}，与当前批次 {batch_code} 不一致",
            })
            continue
        old_score = normalize_similarity(original.get("相似度"))
        new_score = float(pair.get("相似度", 0.0))
        if old_score is not None and abs(old_score - new_score) > 1e-9:
            items.append({
                "original": original, "pair": pair,
                "status": "recheck_required", "result": "应重查",
                "reason": f"检测结果已变化：相似度由 {old_score:.2f} 变为 {new_score:.2f}，原选中关系保留，请重查判定",
            })
            continue

        pinned = original.get("口径版本") or None
        if pinned:
            verdict = _verdict_for_pair(pair, str(pinned))
            if verdict["eligible"]:
                items.append({
                    "original": original, "pair": pair,
                    "status": "continuable", "result": "可续办",
                    "reason": f"可续办：原关系未变化，沿用已锁定口径 {pinned}"
                              f"（阈值 {verdict['threshold']:.2f}）仍可合并，原选中关系已保留",
                })
            else:
                items.append({
                    "original": original, "pair": pair,
                    "status": "recheck_required", "result": "应重查",
                    "reason": f"应重查：按原锁定口径 {pinned} 复核已不达标：{verdict['reason']}",
                })
        else:
            current_version = str((current_policy() or {}).get("版本号", ""))
            verdict = _verdict_for_pair(pair, None)
            if verdict["eligible"]:
                items.append({
                    "original": original, "pair": pair,
                    "status": "continuable", "result": "可续办",
                    "reason": f"可续办：原选中关系在现行口径 {current_version}"
                              f"（阈值 {verdict['threshold']:.2f}）下仍可合并，选择已保留",
                })
            else:
                items.append({
                    "original": original, "pair": pair,
                    "status": "recheck_required", "result": "应重查",
                    "reason": f"应重查：口径已收紧为 {current_version} 的 {verdict['threshold']:.2f}，"
                              f"{new_score:.2f} 不再达标；可核对拒收原因后改选其他可合并候选",
                })

    overall = "可续办" if items and all(i["status"] == "continuable" for i in items) else "应重查"
    return {
        "ok": True,
        "result": overall,
        "continuable": overall == "可续办",
        "items": items,
        "kept_selection": selections,
        "message": (
            "全部选中关系可续办，可沿用原选择继续合并提交"
            if overall == "可续办"
            else "存在需要重查的选中关系：原选中关系已保留，请按原因重查或改选"
        ),
    }


# ---------------------------------------------------------------------------
# 批次回查
# ---------------------------------------------------------------------------

def trace_batch(batch_ref: Any) -> dict[str, Any]:
    batch = find_batch(batch_ref)
    if batch is None:
        return {"ok": False, "message": f"检测批次 {batch_ref} 不存在，无法回查"}
    code = str(batch.get("检测批次"))
    pairs = [p for p in store.domain_rows("candidate_pair") if p.get("检测批次") == code]
    groups = [g for g in store.domain_rows("merge_group") if g.get("检测批次") == code]
    tasks = [t for t in store.rows("golden_merge") if t.get("检测批次") == code]
    task_group_ids = {t.get("候选组") for t in tasks}
    for g in groups:
        if g.get("组编号") in task_group_ids and not any(
            t.get("候选组") == g.get("组编号") for t in tasks
        ):
            pass
        linked = next((t for t in tasks if t.get("候选组") == g.get("组编号")), None)
        if linked is None and g.get("task_id"):
            linked = store.find("golden_merge", int(g["task_id"]))
            if linked is not None:
                tasks.append(linked)
    logs = [a for a in store.domain_rows("merge_audit") if a.get("检测批次") == code]
    accepted_pairs = [p for p in pairs if p.get("核验状态") == "可合并"]
    rejected_pairs = [p for p in pairs if p.get("核验状态") == "已拒绝"]
    return {
        "ok": True,
        "batch": batch,
        "pairs": pairs,
        "groups": groups,
        "tasks": tasks,
        "audits": logs,
        "accepted_pairs": accepted_pairs,
        "rejected_pairs": rejected_pairs,
        "summary": {
            "候选对总数": len(pairs),
            "已接受": len(accepted_pairs),
            "已拒绝": len(rejected_pairs),
            "候选组数": len(groups),
            "合并任务数": len(tasks),
        },
    }
