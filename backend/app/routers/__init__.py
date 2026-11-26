"""业务路由汇总：合并资格专用路由先注册，其余模块共用一套资源路由。"""
from __future__ import annotations

from app.routers import merge_center, resource

ROUTERS = [merge_center, resource]
