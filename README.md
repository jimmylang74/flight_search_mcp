# 机票价格搜索 MCP Server（flight_search）

内部 MCP Server：通过 Playwright 爬取飞猪 / 携程的航班价格，对外提供 `search_flights`
工具（Streamable HTTP, Stateless, JSON 响应）。

## 功能

- 工具 `search_flights(出发城市, 目的城市, 日期)` → JSON：
  顶层 `链接`（一次查询只返回一个公用链接，所有航班共用）+
  `航班` 列表（航班号 / 起飞时间 / 出发城市 / 目的城市 / 价格 / 来源）
- 数据源可在 `config.json` 中开启/关闭，**默认仅使用飞猪**
- 反爬处理：登录墙/滑块验证识别、静态资源与风控 SDK 拦截、DOM 弹层自动关闭

## 目录结构

    flight_search_server.py        MCP Server 入口（FastMCP, Streamable HTTP）
    test_flight_search_server.py   测试客户端（连接运行中的 Server 调用工具）
    config.json                    数据源开关配置
    flight_search/
        browser.py                 Playwright 浏览器会话管理（桌面/移动模式）
        cities.py                  城市名 <-> 三字码（IATA）转换
        fliggy.py                  飞猪爬虫（结果页 URL 直接访问）
        ctrip.py                   携程爬虫（移动版 H5 表单交互）
        diag_*.py                  调试脚本（手动运行，不参与服务）

## 环境要求

- Python 3.11+
- 依赖：`pip install mcp playwright uvicorn httpx`
- 浏览器内核：`python3 -m playwright install chromium`

## 启动

    python3 flight_search_server.py            # 默认 0.0.0.0:8003

监听地址与端口默认取 `config.json` 的 `server` 段（默认 `0.0.0.0:8003`）。
环境变量优先级更高，可覆盖配置文件：

- `FLIGHT_MCP_HOST`：监听地址（默认 `0.0.0.0`）
- `FLIGHT_MCP_PORT`：监听端口（默认 `8003`）

说明：当前版本为内网使用场景，已关闭 MCP 传输层的 DNS rebinding Host/Origin 校验。

在 Helix.json 中注册：

    "flight_search": {"type": "server", "enabled": true, "url": "http://<host>:8003/mcp"}

## 配置（config.json）

数据源开关，修改后需重启服务生效：

| 字段             | 说明               | 默认值    |
| ---------------- | ------------------ | --------- |
| `server.host`    | 监听地址           | `0.0.0.0` |
| `server.port`    | 监听端口           | `8003`    |
| `sources.fliggy` | 是否使用飞猪       | `true`    |
| `sources.ctrip`  | 是否使用携程       | `false`   |

默认仅使用飞猪。如需同时使用两个数据源，将 `sources.ctrip` 改为 `true`：

    {
      "sources": {
        "fliggy": true,
        "ctrip": true
      }
    }

`server` 段可省略（省略时取默认 `0.0.0.0:8003`）。配置缺失或 JSON 解析失败时
自动回退默认配置（`0.0.0.0:8003`，仅飞猪），并在日志中提示。

## 测试

先启动服务，再运行测试客户端：

    python3 flight_search_server.py &
    python3 test_flight_search_server.py --date 2026-08-20 --dst 北京
    python3 test_flight_search_server.py --dep 上海 --date 2026-08-20 --dst 广州

## 数据源说明

- **飞猪**（默认启用）：直接访问结果页 URL（sjipiao.fliggy.com/flight_search_result.htm），
  无需表单交互；按价格升序返回，已过滤零价/中转航班。
- **携程**（默认禁用，可在 config.json 开启）：桌面版有 whaleguard 反爬无法匿名访问，
  改走移动版 m.ctrip.com 表单交互（选城市/日期 → 点击搜索）。

## 注意事项

- 两家平台均有反爬风控（登录墙、滑块验证、跳转登录等），被拦截时工具会在返回
  JSON 的错误字段中说明原因，属正常现象，稍后重试即可。
- 单数据源爬取约 1 分钟左右，启用多个数据源时耗时累加，调用方超时需放宽。
- 返回 JSON 的顶层 `链接` 为本次查询的公用链接：默认指向飞猪搜索结果页
  （匿名可访问）；仅启用携程时指向携程移动首页。所有航班共用一个链接，
  不再逐条返回购买链接。
