"""内存数据仓库：给每个业务模块准备一份可筛选、可流转的示例数据。

真实项目里这里会换成数据库访问层；当前实现只依赖标准库，保证克隆下来就能起。

除 20 个标准业务模块表外，去重合并资格域使用独立的 domain 集合
（规则口径版本、候选对、合并候选组、审计日志），它们不计入
``module_names`` / overview 的业务模块数量。
"""
from __future__ import annotations

from typing import Any

from app.domain_seed import DOMAIN_SEED
from app.seed import SEED_ROWS


class Store:
    def __init__(self) -> None:
        self._tables: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in SEED_ROWS.items()
        }
        self._domain: dict[str, list[dict[str, Any]]] = {
            name: [dict(row) for row in rows] for name, rows in DOMAIN_SEED.items()
        }

    def module_names(self) -> list[str]:
        return sorted(self._tables)

    def rows(self, module: str) -> list[dict[str, Any]]:
        return self._tables.setdefault(module, [])

    def find(self, module: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.rows(module):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    # ---- 去重合并资格域集合：不进通用模块清单/概览计数 ----

    def domain_rows(self, name: str) -> list[dict[str, Any]]:
        return self._domain.setdefault(name, [])

    def domain_find(self, name: str, entry_id: int) -> dict[str, Any] | None:
        for row in self.domain_rows(name):
            if int(row.get("id", 0)) == entry_id:
                return row
        return None

    def domain_next_id(self, name: str) -> int:
        rows = self.domain_rows(name)
        return max((int(row.get("id", 0)) for row in rows), default=0) + 1

    def overview(self) -> dict[str, object]:
        modules: list[dict[str, object]] = []
        for name in self.module_names():
            rows = self.rows(name)
            modules.append({
                "name": name,
                "created": len(rows),
                "pending": sum(1 for row in rows if row.get("pending")),
                "abnormal": sum(1 for row in rows if row.get("abnormal")),
            })
        cards = [
            {"label": "业务模块", "value": len(modules)},
            {"label": "今日新增", "value": sum(int(item["created"]) for item in modules)},
            {"label": "待处理", "value": sum(int(item["pending"]) for item in modules)},
            {"label": "异常量", "value": sum(int(item["abnormal"]) for item in modules)},
        ]
        return {"cards": cards, "modules": modules}


store = Store()
