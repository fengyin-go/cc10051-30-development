"""重复检测资格判定 / 合并候选组 / 领用核验的专用接口。

通用资源路由 ``/api/{module}`` 继续负责 20 个模块的表格 CRUD；
本路由承载需求中新增的候选对规则核验、合并提交、领用与口径核验。
所有业务判定都在 ``app.services.merge_policy`` 中，路由只做参数适配。
"""
from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Query, Request

from app.services import merge_policy as policy

router = APIRouter(prefix="/api", tags=["重复检测与合并资格"])


async def _body(request: Request) -> dict[str, Any]:
    try:
        data = await request.json()
    except Exception:  # noqa: BLE001 - 空 body 时按空参数处理
        return {}
    return data if isinstance(data, dict) else {}


def _q(request: Request, *names: str, default: str | None = None) -> str | None:
    for name in names:
        if name in request.query_params and request.query_params[name] != "":
            return request.query_params[name]
    return default


# ---------------------------------------------------------------------------
# 口径版本 / 阈值
# ---------------------------------------------------------------------------

@router.get("/dup-detect/policy")
@router.get("/dup_detect/policy")
@router.get("/dup-detect/rules")
@router.get("/dup_detect/rules")
def get_policy_versions(entity_code: str | None = Query(default=None)) -> dict[str, Any]:
    versions = policy.list_policy_versions()
    if entity_code:
        # 版本快照仍整体返回，同时给出该实体在各版本中的阈值条目，方便页面对照两个口径。
        for version in versions:
            version["entity_thresholds"] = [
                t for t in version.get("thresholds", []) if t.get("实体编码") == entity_code
            ]
    current = policy.current_policy()
    return {
        "ok": True,
        "current_version": current.get("版本号") if current else None,
        "versions": versions,
    }


@router.post("/dup-detect/policy")
@router.post("/dup-detect/policy/tighten")
@router.post("/dup-detect/rules")
@router.post("/dup-detect/rules/tighten")
@router.post("/dup-detect/tighten")
async def tighten_policy(request: Request) -> dict[str, Any]:
    data = await _body(request)
    entity = str(policy.pick(data, "entity_code", "实体编码", "entity", default="CUSTOMER"))
    threshold = policy.pick(data, "threshold", "阈值", "new_threshold", "新阈值")
    if threshold is None:
        return {"ok": False, "message": "缺少新的阈值 threshold"}
    combo = str(policy.pick(data, "source_combo", "来源组合", "combo", default=policy.WILDCARD))
    combo_name = policy.pick(data, "combo_name", "来源组合名称")
    note = policy.pick(data, "note", "变更说明", "reason")
    operator = policy.pick(data, "operator", "操作人")
    row = policy.tighten_policy(
        entity, float(threshold), combo=combo, combo_name=combo_name,
        note=str(note) if note else None, operator=str(operator) if operator else None,
    )
    return {
        "ok": True,
        "message": f"口径已发布新版本 {row['版本号']}，旧口径保留；下一次新检测按 {float(threshold):.2f} 判定",
        "policy": row,
        "previous_versions": [v for v in policy.list_policy_versions() if v["id"] != row["id"]],
    }


# ---------------------------------------------------------------------------
# 候选对
# ---------------------------------------------------------------------------

@router.get("/candidate-pairs")
@router.get("/dup-detect/pairs")
@router.get("/dup_detect/pairs")
def list_pairs(
    batch: str | None = Query(default=None),
    entity_code: str | None = Query(default=None),
    status: str | None = Query(default=None),
) -> dict[str, Any]:
    pairs = policy.store.domain_rows("candidate_pair")
    if batch:
        b = policy.find_batch(batch)
        code = str(b.get("检测批次")) if b else batch
        pairs = [p for p in pairs if p.get("检测批次") == code]
    if entity_code:
        pairs = [p for p in pairs if p.get("实体编码") == entity_code]
    if status:
        pairs = [p for p in pairs if p.get("核验状态") == status]
    return {"ok": True, "items": pairs, "total": len(pairs)}


@router.post("/candidate-pairs")
@router.post("/dup-detect/pairs")
@router.post("/dup_detect/pairs")
async def create_pair(request: Request) -> dict[str, Any]:
    data = await _body(request)
    try:
        pair, created = policy.upsert_pair(data)
    except ValueError as exc:
        return {"ok": False, "message": str(exc)}
    return {
        "ok": True,
        "created": created,
        "deduped": not created,
        "message": "候选对已登记" if created else "同一候选关系已存在（调换顺序不重复建）",
        "pair": pair,
    }


@router.post("/dup-detect/verify-pair")
@router.post("/dup_detect/verify-pair")
@router.post("/dup-detect/verify")
@router.post("/dup_detect/verify")
async def verify_pair(request: Request) -> dict[str, Any]:
    data = await _body(request)
    version = policy.pick(data, "policy_version", "口径版本", "version")
    pair_id = policy.pick(data, "pair_id", "id", "候选对编号", "pair_no", "ref")
    result = policy.verify_pair(
        pair_id if pair_id is not None else None,
        version=str(version) if version else None,
        pair_data=data,
    )
    return result


@router.post("/dup-detect/judge")
@router.post("/dup_detect/judge")
async def judge_post(request: Request) -> dict[str, Any]:
    """规则判定的语义化别名：请求体即候选对描述。"""
    data = await _body(request)
    version = policy.pick(data, "policy_version", "口径版本", "version")
    return policy.verify_pair(pair_data=data, version=str(version) if version else None)


@router.get("/dup-detect/judge")
def judge_get(
    entity_code: str = Query(default="CUSTOMER"),
    a: str = Query(...),
    b: str = Query(...),
    score: float = Query(...),
    source_a: str = Query(default=""),
    source_b: str = Query(default=""),
    version: str | None = Query(default=None),
    batch_code: str = Query(default="JUDGE-QUERY"),
) -> dict[str, Any]:
    data = {
        "检测批次": batch_code,
        "实体编码": entity_code,
        "记录A": a,
        "记录B": b,
        "来源A": source_a,
        "来源B": source_b,
        "相似度": score,
    }
    return policy.verify_pair(pair_data=data, version=version)


@router.post("/dup-detect/verify-batch")
@router.post("/dup_detect/verify-batch")
async def verify_batch(request: Request) -> dict[str, Any]:
    data = await _body(request)
    batch_ref = policy.pick(data, "batch_id", "id", "batch_code", "检测批次", "batch")
    version = policy.pick(data, "policy_version", "口径版本", "version")
    if batch_ref is None:
        return {"ok": False, "message": "缺少检测批次 batch_id / batch_code"}
    return policy.verify_batch(batch_ref, str(version) if version else None)


# ---------------------------------------------------------------------------
# 合并提交与提交前核对
# ---------------------------------------------------------------------------

@router.post("/dup-detect/submit-merge")
@router.post("/dup_detect/submit-merge")
@router.post("/dup-detect/submit")
@router.post("/dup_detect/submit")
@router.post("/merge/submit")
async def submit_merge(request: Request) -> dict[str, Any]:
    data = await _body(request)
    return policy.submit_merge(data)


@router.post("/dup-detect/selection/precheck")
@router.post("/dup-detect/precheck")
@router.post("/dup_detect/precheck")
@router.post("/merge/precheck")
async def selection_precheck(request: Request) -> dict[str, Any]:
    data = await _body(request)
    return policy.precheck_selection(data)


# ---------------------------------------------------------------------------
# 批次回查
# ---------------------------------------------------------------------------

@router.get("/dup-detect/trace")
@router.get("/dup_detect/trace")
def trace_by_query(batch_code: str | None = Query(default=None),
                   batch_id: int | None = Query(default=None)) -> dict[str, Any]:
    return policy.trace_batch(batch_id or batch_code)


@router.get("/dup-detect/batches/{batch_ref}/trace")
def trace_by_path(batch_ref: str) -> dict[str, Any]:
    ref: Any = int(batch_ref) if batch_ref.isdigit() else batch_ref
    return policy.trace_batch(ref)


# ---------------------------------------------------------------------------
# 合并候选组与领用
# ---------------------------------------------------------------------------

@router.get("/merge-groups")
@router.get("/merge/groups")
@router.get("/merge-candidate-groups")
@router.get("/dup-detect/groups")
@router.get("/dup_detect/groups")
def list_merge_groups(
    status: str | None = Query(default=None),
    entity_code: str | None = Query(default=None),
    batch: str | None = Query(default=None),
    claimable: bool = Query(default=False),
) -> dict[str, Any]:
    groups = policy.list_groups(
        status=status, entity=entity_code, batch=batch, claimable_only=claimable
    )
    return {"ok": True, "items": groups, "total": len(groups)}


@router.get("/merge/claimable-groups")
def list_claimable_groups(
    entity_code: str | None = Query(default=None),
    batch: str | None = Query(default=None),
) -> dict[str, Any]:
    groups = policy.list_groups(entity=entity_code, batch=batch, claimable_only=True)
    return {"ok": True, "items": groups, "total": len(groups)}


@router.get("/merge-groups/lookup")
def lookup_group(ref: str = Query(...)) -> dict[str, Any]:
    group = policy.get_group(ref)
    if group is None:
        return {"ok": False, "message": f"合并候选组 {ref} 不存在"}
    return {"ok": True, "group": group}


@router.get("/merge-groups/{group_id}")
def get_merge_group(group_id: int) -> dict[str, Any]:
    group = policy.get_group(group_id)
    if group is None:
        return {"ok": False, "message": f"合并候选组 {group_id} 不存在"}
    return {"ok": True, "group": group}


@router.post("/merge-groups/claim")
@router.post("/merge/claim")
@router.post("/golden_merge/claim")
@router.post("/golden-merge/claim")
async def claim_by_body(request: Request) -> dict[str, Any]:
    data = await _body(request)
    ref = policy.pick(data, "group_id", "id", "group_no", "组编号", "ref")
    if ref is None:
        return {"ok": False, "message": "缺少要领用的合并候选组 group_id / group_no"}
    owner = policy.pick(data, "owner", "operator", "领用人")
    return policy.claim_group(ref, str(owner) if owner else None)


@router.post("/merge-groups/{group_id}/claim")
async def claim_by_id(group_id: int, request: Request) -> dict[str, Any]:
    data = await _body(request)
    owner = policy.pick(data, "owner", "operator", "领用人")
    return policy.claim_group(group_id, str(owner) if owner else None)


# ---------------------------------------------------------------------------
# 合并任务：处理前核验组成员及判定口径
# ---------------------------------------------------------------------------

@router.get("/golden-merge/tasks/{task_id}/basis")
@router.get("/golden_merge/tasks/{task_id}/basis")
def task_basis(task_id: int) -> dict[str, Any]:
    return policy.task_basis(task_id)


@router.post("/golden-merge/tasks/{task_id}/verify")
@router.post("/golden_merge/tasks/{task_id}/verify")
@router.post("/golden-merge/tasks/{task_id}/basis/verify")
def verify_task(task_id: int) -> dict[str, Any]:
    return policy.verify_task_basis(task_id)


# ---------------------------------------------------------------------------
# 聚合状态：页面一次拉全
# ---------------------------------------------------------------------------

@router.get("/merge-center/state")
def center_state(entity_code: str | None = Query(default=None),
                 batch: str | None = Query(default=None)) -> dict[str, Any]:
    policies = policy.list_policy_versions()
    current = policy.current_policy()
    pairs = policy.store.domain_rows("candidate_pair")
    groups = policy.store.domain_rows("merge_group")
    audits = policy.store.domain_rows("merge_audit")
    if entity_code:
        pairs = [p for p in pairs if p.get("实体编码") == entity_code]
        groups = [g for g in groups if g.get("实体编码") == entity_code]
    if batch:
        b = policy.find_batch(batch)
        code = str(b.get("检测批次")) if b else batch
        pairs = [p for p in pairs if p.get("检测批次") == code]
        groups = [g for g in groups if g.get("检测批次") == code]
    return {
        "ok": True,
        "current_version": current.get("版本号") if current else None,
        "policies": policies,
        "pairs": pairs,
        "groups": groups,
        "audits": audits[-30:][::-1],
    }
