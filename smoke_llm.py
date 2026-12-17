r"""
LLM 接入点冒烟测试（零依赖，只需 openai）

用法：
    .\.venv\Scripts\python.exe smoke_llm.py            # 测所有已配置的厂商
    .\.venv\Scripts\python.exe smoke_llm.py zhipu      # 只测智谱
    .\.venv\Scripts\python.exe smoke_llm.py aliyun     # 只测百炼

它按 Agent 项目的真实需求测三件事：
    1. 基础对话    —— 端点 / Key / 模型名 是否通
    2. 单工具调用  —— Function Calling 能不能用、参数填得对不对
    3. 相似工具区分 —— 在长得像的工具里选对那个（Agent 的真正门槛）

第 3 项是关键。很多轻量模型会聊天，但一给相似工具就选错，
这种模型做不了 Agent —— 早发现比写完一半代码再发现便宜得多。

为什么不用 python-dotenv：少一个依赖，换机器少一次装包。
"""

import json
import os
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parent

# ---------------------------------------------------------------- 厂商配置
PROVIDERS = {
    "aliyun": {
        "label": "阿里云百炼",
        "key_env": "DASHSCOPE_API_KEY",
        "base_env": "DASHSCOPE_BASE_URL",
        "base_default": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "model_env": "LLM_MODEL",
        "model_default": "qwen3.7-plus",
    },
    "zhipu": {
        "label": "智谱 BigModel",
        "key_env": "ZHIPU_API_KEY",
        "base_env": "ZHIPU_BASE_URL",
        "base_default": "https://open.bigmodel.cn/api/paas/v4",
        "model_env": "ZHIPU_MODEL",
        "model_default": "glm-4.5-air",
    },
}

# ---------------------------------------------------------------- 工具定义
# 刻意做成"两个很像的天气工具"，用来测模型能不能靠 description 区分
TOOL_NOW = {
    "type": "function",
    "function": {
        "name": "get_weather_now",
        "description": "查询某个城市此刻的实时天气和温度。只能回答当下，不能回答未来。",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "城市名称，例如 广州"},
            },
            "required": ["city"],
        },
    },
}

TOOL_FORECAST = {
    "type": "function",
    "function": {
        "name": "get_weather_forecast",
        "description": "查询某个城市未来若干天的天气预报，必须指定天数。用于询问明天、后天、未来几天的情况。",
        "parameters": {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "城市名称，例如 广州"},
                "days": {"type": "integer", "description": "预报天数，1 到 7 之间的整数"},
            },
            "required": ["city", "days"],
        },
    },
}

TOOL_SEARCH = {
    "type": "function",
    "function": {
        "name": "search_docs",
        "description": "在本地知识库里检索文档片段。用于查资料、找文档内容。",
        "parameters": {
            "type": "object",
            "properties": {
                "query": {"type": "string", "description": "检索关键词"},
                "top_k": {"type": "integer", "description": "返回条数，默认 3"},
            },
            "required": ["query"],
        },
    },
}


# ---------------------------------------------------------------- .env 解析
def load_env(path: Path) -> dict:
    """极简 .env 解析：KEY=VALUE，# 开头为注释。不覆盖已存在的系统环境变量。"""
    data = {}
    if not path.exists():
        return data
    for raw in path.read_text(encoding="utf-8").splitlines():
        line = raw.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, _, val = line.partition("=")
        key, val = key.strip(), val.strip().strip('"').strip("'")
        if key and key not in os.environ:
            data[key] = val
    return data


def resolve(name: str):
    """取出某厂商的可用配置；没配 Key 就返回 None。"""
    p = PROVIDERS[name]
    key = os.getenv(p["key_env"], "").strip()
    if not key or "在这里填" in key or key.lower().startswith("your"):
        return None
    base = os.getenv(p["base_env"], "").strip() or p["base_default"]
    model = os.getenv(p["model_env"], "").strip() or p["model_default"]
    return {"key": key, "base": base, "model": model, "label": p["label"]}


def translate_error(text: str) -> list:
    """把各家五花八门的报错翻译成人话。返回若干条提示。"""
    low = text.lower()
    tips = []
    # 业务空间端点的权限问题必须排在通用 403 前面判断，否则会被误诊成"额度用完"
    if "workspace endpoint access denied" in low or "access_denied" in low:
        tips.append("专属域名拒绝了这次访问：这把 Key 与该业务空间端点不匹配")
        tips.append(
            "把 DASHSCOPE_BASE_URL 换回通用域名：https://dashscope.aliyuncs.com/compatible-mode/v1"
        )
    elif "freetieronly" in low or "allocationquota" in low:
        tips.append("免费额度已用完，『用完即停』生效了 —— 这是保护机制在工作，不是故障")
    elif (
        "401" in text
        or "invalid_api_key" in low
        or "incorrect api key" in low
        or "authentication" in low
    ):
        tips.append("Key 无效 或 与端点不匹配（智谱的 Key 不能用在阿里云，反之亦然）")
        tips.append("百炼的 Key 要确认是『华北2（北京）』地域创建")
    elif "403" in text:
        tips.append(
            "403 权限不足：检查 Key 权限是否为『全部』、业务空间是否选对、目标模型是否已开通"
        )
    elif "404" in text:
        tips.append("base_url 或模型名写错。base_url 结尾不要带 /chat/completions")
    elif "400" in text and "model" in low:
        tips.append("模型名不存在，或该地域不支持这个模型")
    elif "429" in text:
        tips.append("触发限流，稍等重试；也可能是免费额度并发受限")
    elif "timeout" in low or "timed out" in low:
        tips.append("超时。先重试一次；持续超时换模型试")
    elif "insufficient" in low or "余额" in text or "quota" in low:
        tips.append("额度或余额不足")
    if not tips:
        tips.append("未识别的错误，直接看上面的原始报错")
    return tips


# ---------------------------------------------------------------- 三个测试
def _call(client, model, messages, tools=None):
    kw = {}
    if tools:
        kw["tools"] = tools
        kw["tool_choice"] = "auto"
    return client.chat.completions.create(
        model=model,
        messages=messages,
        temperature=0.2,
        max_tokens=300,
        **kw,
    )


def test_chat(client, model):
    """测 1：基础对话。"""
    began = time.perf_counter()
    try:
        resp = _call(
            client,
            model,
            [
                {"role": "system", "content": "回答不超过 20 字。"},
                {"role": "user", "content": "用一句话证明你在线。"},
            ],
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"失败 {time.perf_counter() - began:.1f}s", str(exc)

    text = (resp.choices[0].message.content or "").strip().replace("\n", " ")
    usage = resp.usage
    spend = f"{usage.total_tokens}tok" if usage else "?"
    return True, f"OK {time.perf_counter() - began:.1f}s {spend}", text[:40]


def _grab_tool_call(resp):
    """从响应里取出第一个 tool_call，返回 (name, args_dict) 或 (None, 原因)。"""
    msg = resp.choices[0].message
    calls = getattr(msg, "tool_calls", None)
    if not calls:
        return None, "没触发工具调用（直接文字回答了）"
    fn = calls[0].function
    raw = fn.arguments or "{}"
    try:
        args = json.loads(raw)
    except json.JSONDecodeError:
        return None, f"参数不是合法 JSON：{raw[:60]}"
    return fn.name, args


def test_tool_simple(client, model):
    """测 2：单工具 —— 给一个工具，看它会不会调、参数填不填对。"""
    began = time.perf_counter()
    try:
        resp = _call(
            client, model, [{"role": "user", "content": "广州现在多少度？"}], tools=[TOOL_NOW]
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"失败 {time.perf_counter() - began:.1f}s", str(exc)

    name, extra = _grab_tool_call(resp)
    if name is None:
        return False, "未调用工具", extra
    if name != "get_weather_now":
        return False, f"调错了：{name}", ""
    city = str(extra.get("city", ""))
    ok = "广州" in city
    return ok, f"{'OK' if ok else '参数错'} {time.perf_counter() - began:.1f}s", f"city={city}"


def test_tool_disambiguate(client, model):
    """测 3：相似工具区分 —— 两个都叫天气的工具，问"未来三天"该选 forecast 且填 days=3。"""
    began = time.perf_counter()
    try:
        resp = _call(
            client,
            model,
            [{"role": "user", "content": "帮我看看广州未来三天的天气"}],
            tools=[TOOL_NOW, TOOL_FORECAST, TOOL_SEARCH],
        )
    except Exception as exc:  # noqa: BLE001
        return False, f"失败 {time.perf_counter() - began:.1f}s", str(exc)

    name, extra = _grab_tool_call(resp)
    if name is None:
        return False, "未调用工具", extra
    if name != "get_weather_forecast":
        return False, f"选错工具：{name}", ""
    days = extra.get("days")
    ok = days == 3
    return (
        ok,
        f"{'OK' if ok else f'days={days}'} {time.perf_counter() - began:.1f}s",
        f"days={days} city={extra.get('city')}",
    )


# ---------------------------------------------------------------- 主流程
def run_provider(name: str) -> dict:
    cfg = resolve(name)
    if cfg is None:
        return {"name": name, "skipped": f"未配置 {PROVIDERS[name]['key_env']}"}

    print("=" * 60)
    print(f"厂商   : {cfg['label']}")
    print(f"端点   : {cfg['base']}")
    print(f"模型   : {cfg['model']}")
    k = cfg["key"]
    print(f"Key    : {k[:6]}{'*' * 8}{k[-4:] if len(k) > 10 else '****'}")
    print("-" * 60)

    if cfg["base"].rstrip("/").endswith("/chat/completions"):
        print("[X] base_url 多写了 /chat/completions，SDK 会自己拼")
        return {"name": name, "skipped": "base_url 写错"}

    try:
        from openai import OpenAI
    except ImportError:
        print(r"[X] 没装 openai，执行：.\.venv\Scripts\python.exe -m pip install openai")
        return {"name": name, "skipped": "缺 openai"}

    client = OpenAI(api_key=cfg["key"], base_url=cfg["base"], timeout=60.0)

    results = {}
    errs = []
    for key, title, fn in (
        ("chat", "1. 基础对话", test_chat),
        ("tool", "2. 单工具调用", test_tool_simple),
        ("pick", "3. 相似工具区分", test_tool_disambiguate),
    ):
        ok, brief, detail = fn(client, cfg["model"])
        results[key] = ok
        mark = "[OK]" if ok else "[X] "
        print(f"{mark} {title:<16} {brief}")
        if detail:
            print(f"       {detail}")
        if not ok and detail and len(detail) > 40:
            errs.append(detail)

    if errs:
        print("\n  诊断：")
        for tip in translate_error(errs[0]):
            print(f"    · {tip}")

    print()
    return {"name": cfg["label"], "results": results}


def main() -> int:
    env = load_env(ROOT / ".env")
    for k, v in env.items():
        os.environ.setdefault(k, v)

    targets = [a.lower() for a in sys.argv[1:]] or list(PROVIDERS)
    unknown = [t for t in targets if t not in PROVIDERS]
    if unknown:
        print(f"[X] 不认识的厂商：{', '.join(unknown)}")
        print(f"    可选：{', '.join(PROVIDERS)}")
        return 2

    if not (ROOT / ".env").exists():
        print("[!] 没找到 .env 文件，只读系统环境变量")
        print(r"    要建的话：Copy-Item .env.example .env")
        print()

    report = [run_provider(t) for t in targets]

    print("=" * 60)
    print("汇总")
    print("-" * 60)
    print(f"{'厂商':<16}{'对话':<8}{'单工具':<10}{'多工具':<10}")
    for row in report:
        if "skipped" in row:
            print(f"{PROVIDERS[row['name']]['label']:<16}跳过：{row['skipped']}")
            continue
        r = row["results"]
        f = lambda b: "OK" if b else "X"  # noqa: E731
        print(f"{row['name']:<16}{f(r['chat']):<8}{f(r['tool']):<10}{f(r['pick']):<10}")
    print("=" * 60)

    any_done = any("results" in r for r in report)
    if not any_done:
        print("没有任何厂商被测试。往 .env 里填一个 Key 再来。")
        return 1

    all_ok = all(all(r["results"].values()) for r in report if "results" in r)
    if all_ok:
        print("全通。可以开始写业务代码了。")
        return 0
    print("有项目没过 —— 只影响对应能力，先看清是哪一项再决定要不要换模型。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
