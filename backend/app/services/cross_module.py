"""跨模块数据链路服务：提供文物修复保护档案系统各业务模块之间的关联查询与分析能力。

覆盖5条主链路：
- 主修复链路: artifact_register → damage_assess → material_analysis → restore_plan → restore_process → restore_accept
- 预防性保护链路: env_monitor → pest_control → artifact_register
- 展览管理链路: exhibit_plan → loan_out → transport_record → insurance_policy
- 数字化研究链路: digitize_project → artifact_register → research_pub
- 综合管理链路: skill_training + equipment_calib + standard_reg + annual_report
"""
from __future__ import annotations

from typing import Any

from app.services.identity import (
    _contains_code,
    artifact_catalog,
    artifact_identity,
    candidate_summary,
    project_code,
    resolve_artifact,
)
from app.store import store


def _rows(module: str) -> list[dict[str, Any]]:
    return list(store.rows(module))


def _count(module: str, status: str | None = None) -> int:
    rows = _rows(module)
    if status is not None:
        return sum(1 for r in rows if r.get("status") == status)
    return len(rows)


def _count_abnormal(module: str) -> int:
    rows = _rows(module)
    return sum(1 for r in rows if r.get("abnormal"))


# ── 主修复链路 ─────────────────────────────────────────────────────


def artifact_restore_chain(artifact_id: str | None = None) -> dict[str, Any]:
    """查询某件文物的完整修复链路：登记 → 病害评估 → 材料分析 → 修复方案 → 修复实施 → 修复验收。"""
    artifacts = _rows("artifact_register")
    if artifact_id:
        artifacts = [a for a in artifacts if str(a.get("id")) == artifact_id
                     or str(a.get("藏品编号")) == artifact_id]

    result: dict[str, Any] = {"artifact_count": len(artifacts), "chains": []}

    for artifact in artifacts[:20]:  # 最多返回20个文物的链
        art_name = artifact.get("藏品名称", "")
        art_id = artifact.get("藏品编号", str(artifact.get("id", "")))
        chain: dict[str, Any] = {
            "artifact": {"id": artifact["id"], "藏品编号": art_id, "藏品名称": art_name,
                         "status": artifact.get("status")},
            "damage_assess": [],
            "material_analysis": [],
            "restore_plan": [],
            "restore_process": [],
            "restore_accept": [],
        }

        # 病害评估（通过 关联藏品 或 藏品编号 匹配）
        for row in _rows("damage_assess"):
            ref = row.get("关联藏品", "")
            if art_name in ref or art_id in ref:
                chain["damage_assess"].append({
                    "id": row["id"], "病害类型": row.get("病害类型"),
                    "病害程度": row.get("病害程度"), "status": row.get("status"),
                })

        # 材料分析（通过 分析样品 字段匹配文物名称或编号）
        for row in _rows("material_analysis"):
            sample = row.get("分析样品", "")
            if art_name in sample or art_id in sample:
                chain["material_analysis"].append({
                    "id": row["id"], "分析方法": row.get("分析方法"),
                    "成分结果": row.get("成分结果"), "status": row.get("status"),
                })

        # 修复方案
        for row in _rows("restore_plan"):
            ref = row.get("关联藏品", "")
            if art_name in ref or art_id in ref:
                chain["restore_plan"].append({
                    "id": row["id"], "修复目标": row.get("修复目标"),
                    "修复工艺": row.get("修复工艺"), "status": row.get("status"),
                })

        # 修复实施
        for row in _rows("restore_process"):
            ref = row.get("关联方案", "")
            for plan in chain["restore_plan"]:
                if str(row.get("id")) in ref or str(plan.get("id")) in ref:
                    chain["restore_process"].append({
                        "id": row["id"], "操作步骤": row.get("操作步骤"),
                        "操作效果": row.get("操作效果"), "status": row.get("status"),
                    })
                    break
            if not any(str(p.get("id")) in ref for p in chain["restore_plan"]) and (art_name in ref or art_id in ref):
                chain["restore_process"].append({
                    "id": row["id"], "操作步骤": row.get("操作步骤"),
                    "操作效果": row.get("操作效果"), "status": row.get("status"),
                })

        # 修复验收
        for row in _rows("restore_accept"):
            ref = row.get("关联方案", "")
            for plan in chain["restore_plan"]:
                if str(row.get("id")) in ref or str(plan.get("id")) in ref:
                    chain["restore_accept"].append({
                        "id": row["id"], "验收项目": row.get("验收项目"),
                        "验收结果": row.get("验收结果"), "status": row.get("status"),
                    })
                    break

        chain["summary"] = {
            "has_damage": len(chain["damage_assess"]) > 0,
            "has_analysis": len(chain["material_analysis"]) > 0,
            "has_plan": len(chain["restore_plan"]) > 0,
            "has_process": len(chain["restore_process"]) > 0,
            "has_accept": len(chain["restore_accept"]) > 0,
            "stage_count": sum(1 for k in ["damage_assess", "material_analysis", "restore_plan",
                                           "restore_process", "restore_accept"] if len(chain[k]) > 0),
        }
        result["chains"].append(chain)

    result["total_chains"] = len(result["chains"])
    return result


def restore_pipeline_status() -> dict[str, Any]:
    """修复管线全景：从登记到验收的整体统计。"""
    return {
        "artifact_register": _count("artifact_register"),
        "artifact_repairing": _count("artifact_register", "修复中"),
        "artifact_loaned": _count("artifact_register", "借出"),
        "damage_assess": _count("damage_assess"),
        "damage_pending": _count("damage_assess", "待评估"),
        "damage_done": _count("damage_assess", "已评估"),
        "material_analysis": _count("material_analysis"),
        "analysis_done": _count("material_analysis", "已完成"),
        "restore_plan": _count("restore_plan"),
        "plan_running": _count("restore_plan", "执行中"),
        "plan_done": _count("restore_plan", "已完结"),
        "restore_process": _count("restore_process"),
        "process_done": _count("restore_process", "已完成"),
        "restore_accept": _count("restore_accept"),
        "accept_pass": _count("restore_accept", "通过"),
        "accept_fix": _count("restore_accept", "需整改"),
    }


# ── 预防性保护链路 ───────────────────────────────────────────────


def preventive_protection_chain(area: str | None = None) -> dict[str, Any]:
    """预防性保护链路：环境监控 → 虫霉防治 → 对受影响文物的预警。"""
    result: dict[str, Any] = {
        "env_monitor": [],
        "pest_control": [],
        "affected_artifacts": [],
        "alerts": [],
    }

    env_rows = _rows("env_monitor")
    if area:
        env_rows = [r for r in env_rows if area in str(r.get("监测区域", ""))]
    for r in env_rows:
        result["env_monitor"].append({
            "id": r["id"], "监测区域": r.get("监测区域"),
            "温度": r.get("温度"), "湿度": r.get("湿度"),
            "光照": r.get("光照"), "status": r.get("status"),
            "abnormal": r.get("abnormal"),
        })

    pest_rows = _rows("pest_control")
    if area:
        pest_rows = [r for r in pest_rows if area in str(r.get("监测区域", ""))]
    for r in pest_rows:
        result["pest_control"].append({
            "id": r["id"], "监测区域": r.get("监测区域"),
            "虫害种类": r.get("虫害种类"), "status": r.get("status"),
            "abnormal": r.get("abnormal"),
        })

    # 分析预警：环境超标或虫霉异常的记录
    env_danger = [r for r in env_rows if r.get("status") == "超出标准"]
    pest_danger = [r for r in pest_rows if r.get("status") == "发现异常"]
    if env_danger:
        result["alerts"].append({
            "type": "环境超标",
            "count": len(env_danger),
            "regions": sorted(set(r.get("监测区域", "") for r in env_danger)),
            "advice": "建议立即调控温湿度，检查对应库房文物状态",
        })
    if pest_danger:
        result["alerts"].append({
            "type": "虫霉异常",
            "count": len(pest_danger),
            "regions": sorted(set(r.get("监测区域", "") for r in pest_danger)),
            "advice": "建议立即隔离处理，对邻近文物进行检查",
        })

    result["summary"] = {
        "env_total": len(env_rows),
        "env_abnormal": sum(1 for r in env_rows if r.get("abnormal")),
        "pest_total": len(pest_rows),
        "pest_abnormal": sum(1 for r in pest_rows if r.get("abnormal")),
        "alert_count": len(result["alerts"]),
    }
    return result


# ── 展览管理链路 ───────────────────────────────────────────────────


def exhibition_chain(exhibit_name: str | None = None) -> dict[str, Any]:
    """展览管理链路：展览筹划 → 外借 → 运输 → 保险。"""
    result: dict[str, Any] = {
        "exhibits": [],
        "chains": [],
    }

    plans = _rows("exhibit_plan")
    if exhibit_name:
        plans = [p for p in plans if exhibit_name in str(p.get("展览名称", ""))]

    for plan in plans[:20]:
        plan_name = plan.get("展览名称", "")
        chain_data: dict[str, Any] = {
            "exhibit": {"id": plan["id"], "展览名称": plan_name,
                        "展览主题": plan.get("展览主题"), "status": plan.get("status")},
            "loans": [],
            "transports": [],
            "insurances": [],
        }
        plan_id = plan["id"]

        # 外借（通过借展项目 或 名称匹配）
        for row in _rows("loan_out"):
            ref = row.get("借展项目", "")
            if plan_name in ref or str(plan_id) in ref:
                chain_data["loans"].append({
                    "id": row["id"], "藏品编号": row.get("藏品编号"),
                    "借用单位": row.get("借用单位"), "status": row.get("status"),
                })

        # 运输（通过运输任务 或 文物清单匹配）
        for row in _rows("transport_record"):
            task = row.get("运输任务", "")
            items_list = row.get("文物清单", "")
            if plan_name in task or plan_name in items_list:
                chain_data["transports"].append({
                    "id": row["id"], "运输方式": row.get("运输方式"),
                    "承运单位": row.get("承运单位"), "status": row.get("status"),
                })

        # 保险（通过关联文物 匹配外借藏品编号）
        for row in _rows("insurance_policy"):
            ref = row.get("关联文物", "")
            for loan in chain_data["loans"]:
                if loan["藏品编号"] in ref:
                    chain_data["insurances"].append({
                        "id": row["id"], "保险公司": row.get("保险公司"),
                        "保险金额": row.get("保险金额"), "status": row.get("status"),
                    })
                    break
            if not any(loan["藏品编号"] in ref for loan in chain_data["loans"]) and plan_name in ref:
                chain_data["insurances"].append({
                    "id": row["id"], "保险公司": row.get("保险公司"),
                    "保险金额": row.get("保险金额"), "status": row.get("status"),
                })

        chain_data["summary"] = {
            "loan_count": len(chain_data["loans"]),
            "transport_count": len(chain_data["transports"]),
            "insurance_count": len(chain_data["insurances"]),
            "total_linked": len(chain_data["loans"]) + len(chain_data["transports"]) + len(chain_data["insurances"]),
        }
        result["chains"].append(chain_data)

    result["total_exhibits"] = len(plans)
    result["total_chains"] = len(result["chains"])
    return result


# ── 数字化研究链路 ───────────────────────────────────────────────


def _research_attribution(
    row: dict[str, Any], catalog: list[dict[str, Any]]
) -> dict[str, Any]:
    """按编号优先的方式判断学术成果实际归属，避免同名藏品互相借用成果。

    已发表旧稿如果当前引用因同名而歧义，仍以发表时保留的来源凭据/已核销回执里的
    明确藏品编号为准；来源凭据不因后来的归属更正而丢失。
    """
    resolved = resolve_artifact(row.get("关联文物"), catalog)
    artifact = resolved["artifact"]
    matched_by = resolved["matched_by"]
    ambiguous = resolved["ambiguous"]
    from_provenance = False

    if artifact is None or ambiguous:
        provenance_code = str((row.get("归属快照") or {}).get("藏品编号") or "")
        if not provenance_code:
            consumed = next(
                (
                    receipt for receipt in store.rows("research_receipt")
                    if str(receipt.get("成果")) == str(row.get("id"))
                    and receipt.get("status") == "已消费"
                    and receipt.get("藏品编号")
                ),
                None,
            )
            provenance_code = str((consumed or {}).get("藏品编号") or "")
        if provenance_code:
            provenance = resolve_artifact(provenance_code, catalog)
            if provenance["artifact"] is not None:
                artifact = provenance["artifact"]
                matched_by = "来源凭据"
                ambiguous = False
                from_provenance = True

    missing_code = not any(
        str(a.get("藏品编号") or "") in str(row.get("关联文物") or "")
        for a in catalog
    )
    return {
        "reference": resolved["reference"],
        "artifact": artifact,
        "matched_by": matched_by,
        "ambiguous": ambiguous,
        "candidates": resolved["candidates"],
        # 关联时没有写明藏品编号，只凭名称/当时缺归属：作为已发表旧稿的来源事实保留。
        "missing_code": missing_code,
        "from_provenance": from_provenance,
    }


def digitization_research_chain(artifact_id: str | None = None) -> dict[str, Any]:
    """数字化研究链路：数字化项目 → 藏品档案 → 学术成果。

    根因修复：优先用采集项目「关联藏品」里的藏品编号定位档案。编号明确时只认
    该编号记录；仅写名称且存在同名藏品时判为歧义，不借用同名另一藏品的成果。
    """
    catalog = artifact_catalog()
    projects = _rows("digitize_project")
    research_rows = _rows("research_pub")
    receipts = _rows("research_receipt")

    # 先逐条把采集任务解析到档案，再按调用方给的藏品编号筛选。
    resolved_projects: list[dict[str, Any]] = []
    for digi in projects:
        resolution = resolve_artifact(digi.get("关联藏品"), catalog)
        resolved_projects.append({"digitize": digi, "resolution": resolution})

    if artifact_id:
        reference = str(artifact_id)
        numeric = reference.isdigit()

        def matches_target(item: dict[str, Any]) -> bool:
            artifact = item["resolution"]["artifact"]
            digi_ref = str(item["digitize"].get("关联藏品", ""))
            if artifact is not None:
                if str(artifact.get("藏品编号")) == reference:
                    return True
                if numeric and str(artifact.get("id")) == reference:
                    return True
            # 名称歧义时，候选里包含目标编号仍要带出来，由看板显示歧义警告而不是静默隐藏。
            if item["resolution"]["ambiguous"]:
                return any(
                    str(candidate.get("藏品编号")) == reference
                    or (numeric and str(candidate.get("id")) == reference)
                    for candidate in item["resolution"]["candidates"]
                )
            return _contains_code(digi_ref, reference)

        resolved_projects = [item for item in resolved_projects if matches_target(item)]

    chains: list[dict[str, Any]] = []
    warnings: list[str] = []
    linked_research_ids: set[int] = set()

    for item in resolved_projects[:20]:
        digi = item["digitize"]
        resolution = item["resolution"]
        artifact = resolution["artifact"]
        code = project_code(digi)
        research: list[dict[str, Any]] = []

        if artifact is not None:
            art_id = artifact.get("id")
            for row in research_rows:
                attribution = _research_attribution(row, catalog)
                linked = attribution["artifact"]
                if linked is not None and linked.get("id") == art_id and not attribution["ambiguous"]:
                    linked_research_ids.add(int(row["id"]))
                    research.append({
                        "id": row["id"], "成果标题": row.get("成果标题"),
                        "研究领域": row.get("研究领域"), "作者": row.get("作者"),
                        "发表刊物": row.get("发表刊物"), "发表时间": row.get("发表时间"),
                        "status": row.get("status"),
                        "归属依据": attribution["matched_by"],
                        "归属": artifact_identity(linked),
                        "来源备注": row.get("备注说明"),
                    })
        elif resolution["ambiguous"]:
            warnings.append(
                f"采集任务 {code} 的关联藏品「{resolution['reference']}」对应多件同名藏品，"
                f"无法确定档案：{candidate_summary(resolution['candidates'])}；"
                "请补充藏品编号后再核对科研用途回执。"
            )
        else:
            warnings.append(
                f"采集任务 {code} 的关联藏品「{resolution['reference'] or '（空）'}」"
                "无法定位藏品档案，且没有可用藏品编号。"
            )

        project_receipts = [
            {
                "id": receipt["id"], "status": receipt.get("status"),
                "项目号": receipt.get("项目号"), "藏品编号": receipt.get("藏品编号"),
                "领用人": receipt.get("领用人"), "出刊材料": receipt.get("出刊材料"),
                "成果": receipt.get("成果"), "核验时间": receipt.get("核验时间"),
                "消费时间": receipt.get("消费时间"),
            }
            for receipt in receipts
            if _contains_code(str(receipt.get("项目号")), code)
            or (
                artifact is not None
                and _contains_code(str(receipt.get("藏品编号")), str(artifact.get("藏品编号") or ""))
            )
        ]

        chain_data: dict[str, Any] = {
            "digitize": {
                "id": digi["id"], "项目号": code,
                "关联藏品": digi.get("关联藏品"),
                "采集方式": digi.get("采集方式"), "分辨率": digi.get("分辨率"),
                "数据格式": digi.get("数据格式"), "status": digi.get("status"),
            },
            "artifact": artifact_identity(artifact) if artifact else None,
            "attribution": {
                "matched_by": resolution["matched_by"],
                "ambiguous": resolution["ambiguous"],
                "reference": resolution["reference"],
                "candidates": resolution["candidates"],
                "missing_code": resolution["matched_by"] != "藏品编号",
            },
            "research": research,
            "receipts": project_receipts,
            "has_artifact": artifact is not None,
            "has_research": len(research) > 0,
        }
        chains.append(chain_data)

    # 尚未归属到任一采集任务的成果（编号歧义或只有名称）单独列出，避免静默丢失。
    orphan_research: list[dict[str, Any]] = []
    for row in research_rows:
        if int(row["id"]) in linked_research_ids:
            continue
        attribution = _research_attribution(row, catalog)
        orphan_research.append({
            "id": row["id"], "成果标题": row.get("成果标题"),
            "关联文物": row.get("关联文物"), "status": row.get("status"),
            "归属": artifact_identity(attribution["artifact"]) if attribution["artifact"] else None,
            "歧义": attribution["ambiguous"],
            "候选": attribution["candidates"],
            "当时缺少归属": attribution["missing_code"],
        })

    return {
        "digitize_count": len(resolved_projects),
        "research_count": len(linked_research_ids),
        "total_research_count": len(research_rows),
        "chains": chains,
        "orphan_research": orphan_research,
        "warnings": warnings,
        "total_chains": len(chains),
    }
# ── 综合管理链路 ──────────────────────────────────────────────────


def management_aggregate(year: str | None = None) -> dict[str, Any]:
    """综合管理看板：培训、设备校准、标准、年报的聚合统计。"""
    training = _rows("skill_training")
    equipments = _rows("equipment_calib")
    standards = _rows("standard_reg")
    reports = _rows("annual_report")
    if year:
        reports = [r for r in reports if year in str(r.get("报告年份", ""))]

    result: dict[str, Any] = {
        "skill_training": {
            "total": len(training),
            "in_progress": sum(1 for r in training if r.get("status") == "培训中"),
            "completed": sum(1 for r in training if r.get("status") == "已完成"),
            "passed": sum(1 for r in training if r.get("status") == "考核通过"),
            "need_retrain": sum(1 for r in training if r.get("status") == "需补训"),
            "abnormal": _count_abnormal("skill_training"),
            "recent": [{"id": t["id"], "培训主题": t.get("培训主题"), "培训日期": t.get("培训日期"),
                        "考核结果": t.get("考核结果")} for t in training[-3:]],
        },
        "equipment_calib": {
            "total": len(equipments),
            "qualified": sum(1 for r in equipments if r.get("status") == "合格"),
            "unqualified": sum(1 for r in equipments if r.get("status") == "不合格"),
            "pending": sum(1 for r in equipments if r.get("status") == "待校准"),
            "abnormal": _count_abnormal("equipment_calib"),
            "recent": [{"id": e["id"], "设备名称": e.get("设备名称"), "校准结果": e.get("校准结果"),
                        "校准日期": e.get("校准日期")} for e in equipments[-3:]],
        },
        "standard_reg": {
            "total": len(standards),
            "current": sum(1 for r in standards if r.get("status") == "现行"),
            "upcoming": sum(1 for r in standards if r.get("status") == "即将实施"),
            "repealed": sum(1 for r in standards if r.get("status") == "已废止"),
            "abnormal": _count_abnormal("standard_reg"),
        },
        "annual_report": {
            "total": len(reports),
            "published": sum(1 for r in reports if r.get("status") == "已发布"),
            "draft": sum(1 for r in reports if r.get("status") == "编制中"),
            "archived": sum(1 for r in reports if r.get("status") == "已存档"),
            "abnormal": _count_abnormal("annual_report"),
            "recent": [{"id": rpt["id"], "报告年份": rpt.get("报告年份"), "保护项目": rpt.get("保护项目"),
                        "取得成果": rpt.get("取得成果")} for rpt in reports[-3:]],
        },
    }

    result["summary"] = {
        "total_training": result["skill_training"]["total"],
        "total_equipment": result["equipment_calib"]["total"],
        "total_standards": result["standard_reg"]["total"],
        "total_reports": result["annual_report"]["total"],
        "total_abnormal": (result["skill_training"]["abnormal"] + result["equipment_calib"]["abnormal"]
                           + result["standard_reg"]["abnormal"] + result["annual_report"]["abnormal"]),
    }
    return result


# ── 全系统健康检查 ────────────────────────────────────────────────


def system_health_panel() -> dict[str, Any]:
    """全系统健康面板：所有模块的状态聚合。"""
    module_names = store.module_names()
    panel: dict[str, Any] = {"modules": {}, "summary": {}}
    for name in module_names:
        rows = _rows(name)
        by_status = {}
        for r in rows:
            s = r.get("status", "未知")
            by_status[s] = by_status.get(s, 0) + 1
        panel["modules"][name] = {
            "total": len(rows),
            "pending": sum(1 for r in rows if r.get("pending")),
            "abnormal": sum(1 for r in rows if r.get("abnormal")),
            "by_status": by_status,
        }
    panel["summary"] = {
        "total_modules": len(module_names),
        "total_records": sum(v["total"] for v in panel["modules"].values()),
        "total_pending": sum(v["pending"] for v in panel["modules"].values()),
        "total_abnormal": sum(v["abnormal"] for v in panel["modules"].values()),
    }
    return panel


# ── 统计数据队列（各模块可读取其他模块的业务对象）─────────────────


def cross_snapshot() -> dict[str, Any]:
    """供前端仪表板使用的全局跨模块快照。"""
    sn: dict[str, Any] = {}
    for name in store.module_names():
        rows = _rows(name)
        by_status = {}
        for r in rows:
            s = r.get("status", "")
            by_status[s] = by_status.get(s, 0) + 1
        sn[name] = {"total": len(rows), "by_status": by_status,
                     "abnormal": sum(1 for r in rows if r.get("abnormal"))}
    return sn