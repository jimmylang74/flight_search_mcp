#!/usr/bin/env python3
"""
内部 MCP Server: 机票价格搜索（Streamable HTTP, Stateless, JSON 响应）。

基于 mcp pip 包（FastMCP），使用 Streamable HTTP Transport（Stateless），
返回 JSON 格式的 list/tools 与 tools/call 结果。

    工具:
        search_flights(出发城市, 目的城市, 日期) -> JSON
        通过 Playwright 爬取携程与飞猪的航班价格，输出航班列表
        （顶层公用链接 + 航班号 / 起飞时间 / 出发城市 / 目的城市 / 价格 / 来源）。

启动:
    python3 mcp/flight_search_server.py            # 默认 0.0.0.0:8003
    FLIGHT_MCP_HOST=127.0.0.1 FLIGHT_MCP_PORT=8003 python3 mcp/flight_search_server.py

    # 或通过 uvicorn（模块路径依赖当前目录为 mcp/）:
    cd mcp && uvicorn flight_search_server:app --host 0.0.0.0 --port 8003

在 Helix.json 中注册:
    "flight_search": {"type": "server", "enabled": true, "url": "http://<host>:8003/mcp"}

依赖:
    pip install mcp playwright uvicorn
    python3 -m playwright install chromium
"""

import asyncio
import json
import os
import sys
from typing import Any, Optional

# 保证 `python3 mcp/flight_search_server.py` 与 `uvicorn` 两种方式都能导入 flight_search 包
sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from mcp.server.fastmcp import FastMCP  # noqa: E402
from mcp.server.transport_security import TransportSecuritySettings  # noqa: E402

try:
    # 以模块方式导入（如从工作区根目录 uvicorn mcp.flight_search_server:app）
    from .flight_search.cities import to_iata
    from .flight_search.ctrip import CTRIP_INDEX_URL, search_ctrip
    from .flight_search.fliggy import fliggy_search_url, search_fliggy
except ImportError:
    # 直接以脚本方式运行（python3 mcp/flight_search_server.py）
    from flight_search.cities import to_iata  # pyright: ignore[reportImplicitRelativeImport]
    from flight_search.ctrip import CTRIP_INDEX_URL, search_ctrip  # pyright: ignore[reportImplicitRelativeImport]
    from flight_search.fliggy import fliggy_search_url, search_fliggy  # pyright: ignore[reportImplicitRelativeImport]

# 配置文件路径：与 server 脚本同目录
CONFIG_PATH = os.path.join(os.path.dirname(os.path.abspath(__file__)), "config.json")

# 默认配置：监听地址/端口 + 数据源开关（默认仅飞猪）
_DEFAULT_CONFIG: dict[str, Any] = {
    "server": {"host": "0.0.0.0", "port": 8003},
    "sources": {"fliggy": True, "ctrip": False},
}


def load_config() -> dict[str, Any]:
    """读取 config.json；文件缺失/损坏时回退默认配置。"""
    try:
        with open(CONFIG_PATH, encoding="utf-8") as f:
            cfg = json.load(f)
    except FileNotFoundError:
        print(f"[flight] 未找到配置文件 {CONFIG_PATH}，使用默认配置", flush=True)
        return _DEFAULT_CONFIG
    except json.JSONDecodeError as e:
        print(f"[flight] 配置文件 {CONFIG_PATH} 解析失败: {e}，使用默认配置", flush=True)
        return _DEFAULT_CONFIG
    server = cfg.get("server", {})
    sources = cfg.get("sources", {})
    return {
        "server": {
            "host": server.get("host", _DEFAULT_CONFIG["server"]["host"]),
            "port": int(server.get("port", _DEFAULT_CONFIG["server"]["port"])),
        },
        "sources": {
            "fliggy": bool(sources.get("fliggy", _DEFAULT_CONFIG["sources"]["fliggy"])),
            "ctrip": bool(sources.get("ctrip", _DEFAULT_CONFIG["sources"]["ctrip"])),
        },
    }


CONFIG = load_config()

# 监听地址/端口：环境变量优先，其次 config.json（默认 0.0.0.0:8003）
HOST = os.environ.get("FLIGHT_MCP_HOST") or CONFIG["server"]["host"]
PORT = int(os.environ.get("FLIGHT_MCP_PORT") or CONFIG["server"]["port"])


# 内网部署：关闭 DNS rebinding Host/Origin 校验（非浏览器场景）
TRANSPORT_SECURITY = TransportSecuritySettings(
    enable_dns_rebinding_protection=False,
)

mcp = FastMCP(
    "flight-search",
    instructions=(
        "机票价格搜索：通过 Playwright 爬取携程（ctrip.com）与飞猪（fliggy.com）"
        "的航班价格，返回航班列表 JSON。"
    ),
    stateless_http=True,   # Streamable HTTP 无状态模式：每个请求独立，无会话跟踪
    json_response=True,    # 响应使用 JSON 而非 SSE 流
    transport_security=TRANSPORT_SECURITY,
)


@mcp.tool(description="搜索航班价格")
async def search_flights(出发城市: str, 目的城市: str, 日期: str) -> str:
    """搜索指定日期从出发城市到目的城市的航班价格。

    Args:
        出发城市: 出发城市名（如"上海"）或三字码（如"SHA"）
        目的城市: 目的城市名（如"北京"）或三字码（如"BJS"）
        日期: 出发日期，格式 YYYY-MM-DD
    """
    import time as _time

    _t0 = _time.time()
    print(f"[flight] ===== tools/call search_flights 开始: {出发城市} -> {目的城市} {日期} =====", flush=True)

    result: dict[str, Any] = {
        "查询": {
            "出发城市": 出发城市.strip(),
            "目的城市": 目的城市.strip(),
            "日期": 日期.strip(),
        },
        "链接": "",
        "航班": [],
    }
    errors: list[dict[str, str]] = []

    try:
        dep_iata = to_iata(出发城市)
        arr_iata = to_iata(目的城市)
        print(f"[flight] 城市解析: {出发城市} -> {dep_iata}, {目的城市} -> {arr_iata}", flush=True)
    except ValueError as e:
        print(f"[flight] 城市解析失败: {e}", flush=True)
        result["错误"] = [{"说明": str(e)}]
        return json.dumps(result, ensure_ascii=False)

    dep_city = 出发城市.strip()
    arr_city = 目的城市.strip()

    # 数据源开关（config.json）：全部禁用时直接返回
    if not CONFIG["sources"]["fliggy"] and not CONFIG["sources"]["ctrip"]:
        print(f"[flight] config.json 中所有数据源均已禁用，直接返回", flush=True)
        result["错误"] = [{"说明": "config.json 中所有数据源均已禁用（sources.fliggy / sources.ctrip）"}]
        return json.dumps(result, ensure_ascii=False)

    # 公用链接：整个查询只返回一个（优先飞猪结果页，匿名可访问；仅携程时取其首页）
    result["链接"] = (
        fliggy_search_url(dep_city, arr_city, 日期.strip())
        if CONFIG["sources"]["fliggy"]
        else CTRIP_INDEX_URL
    )

    # 同步 Playwright 爬虫需在独立线程执行（FastMCP 在事件循环内调用工具函数）
    # 携程（默认禁用，config.json 中 sources.ctrip=true 可开启）
    if CONFIG["sources"]["ctrip"]:
        _t1 = _time.time()
        print(f"[flight] [携程] 开始爬取 {dep_iata}->{arr_iata} {日期}", flush=True)
        ctrip_flights, ctrip_err = await asyncio.to_thread(
            search_ctrip, dep_iata, arr_iata, 日期.strip(), dep_city, arr_city
        )
        print(f"[flight] [携程] 结束，耗时 {_time.time()-_t1:.1f}s，航班 {len(ctrip_flights)} 条，错误: {ctrip_err}", flush=True)
        if ctrip_err:
            errors.append({"来源": "携程", "错误": ctrip_err})
        result["航班"].extend(ctrip_flights)
    else:
        print(f"[flight] [携程] 未启用（config.json sources.ctrip=false），跳过", flush=True)

    # 飞猪（默认启用，config.json 中 sources.fliggy=false 可关闭）
    if CONFIG["sources"]["fliggy"]:
        _t2 = _time.time()
        print(f"[flight] [飞猪] 开始爬取 {dep_city}->{arr_city} {日期}", flush=True)
        fliggy_flights, fliggy_err = await asyncio.to_thread(search_fliggy, dep_city, arr_city, 日期.strip())
        print(f"[flight] [飞猪] 结束，耗时 {_time.time()-_t2:.1f}s，航班 {len(fliggy_flights)} 条，错误: {fliggy_err}", flush=True)
        if fliggy_err:
            errors.append({"来源": "飞猪", "错误": fliggy_err})
        result["航班"].extend(fliggy_flights)
    else:
        print(f"[flight] [飞猪] 未启用（config.json sources.fliggy=false），跳过", flush=True)

    if errors:
        result["错误"] = errors

    # 统一按价格升序返回（与 README 描述一致；缺失/非法价格排在最后）
    result["航班"].sort(
        key=lambda f: f.get("价格") if isinstance(f.get("价格"), (int, float)) else float("inf")
    )

    print(f"[flight] ===== tools/call search_flights 完成，总耗时 {_time.time()-_t0:.1f}s，航班 {len(result['航班'])} 条 ===== ", flush=True)
    return json.dumps(result, ensure_ascii=False)


app = mcp.streamable_http_app()


if __name__ == "__main__":
    import uvicorn

    uvicorn.run(app, host=HOST, port=PORT, log_level="info")
