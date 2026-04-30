# skillify SDK 使用指南

## 安装

```bash
pip install dist/skillify-0.1.0-py3-none-any.whl
```

## 快速开始

```python
from skillify import SkillManager, SkillContext

# 初始化 — 自动扫描目录，注册所有 Skill
sm = SkillManager(skill_dirs=["./skills/reminder", "./skills/train"])

# 创建上下文（6 个基础字段 + 任意自定义字段）
ctx = SkillContext(
    user_id="user_001",
    timezone="Asia/Shanghai",
    city="苏州",
)

# 执行 Skill（主 Agent 提取参数后直接调用）
result = await sm.execute("local_reminder", {
    "action": "create",
    "category": "alarm",
    "content": "起床",
    "time": "2026-04-28 07:00",
}, ctx)
print(result.result.reply)
```

## 核心 API

### SkillManager — 唯一入口

```python
from skillify import SkillManager

sm = SkillManager(
    skill_dirs=["./skills/reminder"],    # Skill 配置目录（支持多个）
    python_packages=["my_skills"],       # Python 包名（自动发现 Skill 子类）
    enable_harness=True,                 # 启用校验框架（默认开启）
    storage_factory=None,                # 存储工厂（默认内存存储）
)
```

| 方法 | 说明 | 返回类型 |
|------|------|---------|
| `list_skills()` | 列出所有已注册 Skill 元数据 | `list[SkillDef]` |
| `get_skill(name)` | 按名称获取 Skill 实例 | `Skill \| None` |
| `to_tool_definitions()` | 转为 LLM function calling 格式 | `list[dict]` |
| `fast_match(user_input)` | 关键词快通道匹配（<1ms） | `MatchResult` |
| `execute(name, params, ctx)` | 执行指定 Skill | `ExecuteResult` |
| `execute_match(match, ctx)` | 执行快通道匹配结果 | `ExecuteResult` |
| `handle(user_input, ctx)` | **一站式处理** — 自动路由 | `HandleResult` |
| `register_skill(skill)` | 动态注册 Skill | `None` |
| `unregister_skill(name)` | 卸载 Skill | `None` |
| `get_all_context_requirements()` | 聚合所有 Skill 的 context 需求（去重） | `list[ContextRequirement]` |
| `harness` | 校验框架实例（添加自定义规则） | `Harness \| None` |

### SkillContext — 执行上下文

SkillContext 只保留引擎运行必需的 **6 个基础字段**，其余通过 `**extras` 自由扩展：

```python
from skillify import SkillContext

ctx = SkillContext(
    user_id="user_001",           # 基础字段：用户标识
    timezone="Asia/Shanghai",     # 基础字段：时区（注入工具）
    locale="zh-CN",               # 基础字段：语言环境
    llm_model="qwen3-max",        # 基础字段：LLM 模型名
    llm_client=openai_client,     # 基础字段：LLM 客户端
    storage_factory=my_factory,   # 基础字段：存储工厂
    # ↓ 以下为上层自定义字段（**extras），按需传入
    city="苏州",                  # 用户所在城市
)

# 访问方式统一
ctx.user_id    # → "user_001"  (引擎字段)
ctx.city       # → "苏州"       (自定义字段，自动兜底到 extras)

# 显式 get/set 接口
ctx.set("last_query", "今天天气")
last = ctx.get("last_query")  # → "今天天气"
```

**基础字段（引擎必需）：**

| 字段 | 类型 | 说明 |
|------|------|------|
| `user_id` | `str` | 用户唯一标识，CRUD 数据隔离 |
| `timezone` | `str` | IANA 时区名（如 `"Asia/Shanghai"`），注入工具 |
| `locale` | `str` | 语言环境（如 `"zh-CN"`），控制回复语言 |
| `llm_model` | `str` | LLM 模型名称 |
| `llm_client` | `Any` | LLM 客户端（OpenAI 兼容接口） |
| `storage_factory` | `Callable` | 存储工厂函数，为 Skill 提供持久化 |

**自定义字段：** 任意 `key=value` 通过构造函数传入，Skill 通过 `context.get(key)` 或 `context.key` 读取。具体字段由各 Skill 的 `context` 声明决定（见下文）。

### Context 依赖声明

Skill 通过 SKILL.md frontmatter 的 `context` 字段声明自己需要哪些自定义 context 字段，上层主 Agent 通过 `get_all_context_requirements()` 聚合查询后注入 system prompt。

**SKILL.md 声明格式：**

```yaml
# 简洁列表
context:
  - city
  - location

# 完整字典（推荐，带描述）
context:
  city:
    description: "用户所在城市，作为默认出发站"
    required: false
  location:
    description: "用户当前位置，辅助查询"
    required: false
```

**上层查询与注入：**

```python
# 聚合所有 Skill 的 context 需求（自动去重）
reqs = sm.get_all_context_requirements()
for req in reqs:
    print(f"{req.key}: {req.description}, required={req.required}")
# → city: 用户所在城市，作为默认出发站, required=False

# 注入到主 Agent system prompt
context_lines = []
for req in reqs:
    value = ctx.get(req.key)
    if value:
        label = req.description or req.key
        context_lines.append(f"- {label}: {value}")
# → "- 用户所在城市，作为默认出发站: 苏州"
```

**设计原则：**
- context 声明是**信息性**的，不做强制校验
- 上层 Agent 负责从用户配置/设备信息中获取值并传入 SkillContext
- Skill 不关心值从哪来，只通过 `context.get(key)` 读取

### 数据模型

```python
from skillify import (
    ResultStatus,       # 执行状态: SUCCESS / FAILED / NEED_CLARIFY
    MatchConfidence,    # 匹配置信度: EXACT / HIGH / MEDIUM / LOW / NONE
    ContextRequirement, # Context 依赖声明（key, description, required）
    SkillDef,           # Skill 元数据（name, description, parameters, context_requirements）
    SkillResult,        # Skill 执行结果（status, reply, data）
    MatchResult,        # 快通道匹配结果（skill_name, confidence, params）
    ExecuteResult,      # 完整执行结果（SkillResult + ValidationResult）
    HandleResult,       # handle() 返回值（source, match, execute_result）
    HandleSource,       # 路由来源: FAST / LLM / SUBAGENT / LLM_INTENT / NONE
    FunctionCall,       # 标准化函数调用（name + arguments）
    ValidationResult,   # 校验结果（passed, issues, score）
)
```

## Skill 类型体系

所有 Skill 都推荐使用 **Markdown 格式**（YAML frontmatter + 正文）。

### 1. `skill` 类型 — 配置驱动

配置驱动 Skill，无需 Python 代码，支持三种子模式：

#### Rule 模式 — 关键词匹配回复

```markdown
---
name: greeting
type: skill
description: 问候回复
triggers:
  - 你好
  - 早上好
  - 晚安
rules:
  - pattern: 你好
    response: "你好！有什么可以帮你的吗？"
  - pattern: 早上好
    response: "早上好！新的一天加油"
default: "收到消息"
---
```

#### CRUD 模式 — 数据增删改查

```markdown
---
name: todo
type: skill
label: 待办事项
description: 待办事项管理。触发词: 待办、任务
fields:
  - title
  - priority
  - due_date
display_format: "{title}（{priority}，截止 {due_date}）"
seed:
  - title: 整理文档
    priority: 中
    due_date: 2026-04-25
---
```

CRUD 操作通过 `action` 参数区分：

```python
# 创建
result = await sm.execute("todo", {"action": "create", "title": "买牛奶", "priority": "高"})

# 查询
result = await sm.execute("todo", {"action": "query"})

# 更新
result = await sm.execute("todo", {"action": "update", "title": "买牛奶", "priority": "低"})

# 删除
result = await sm.execute("todo", {"action": "delete", "title": "买牛奶"})
```

#### Dispatch 模式 — 结构化参数直接分发

Dispatch 模式是当前主要的 Skill 模式（reminder、calendar、train 均使用此模式）。主 Agent LLM 负责理解意图、提取参数，Skill 只做执行器，**无内部 LLM 循环，延迟 < 100ms**。

```markdown
---
name: local_reminder
type: skill
dispatch: reminder_store
triggers:
  - 提醒
  - 闹钟
  - 备忘
description: 本地提醒管理，支持闹钟、提醒、备忘、倒计时
tools:
  - reminder_store
context:
  city:
    description: "用户所在城市"
    required: false
---

# 提醒 Skill — 主 Agent 参数提取指南

本 Skill 由主 Agent 负责理解用户意图并提取参数，直接传 JSON 调用。

## 参数 Schema

所有调用通过 `action` 字段指定操作类型：

### create — 创建提醒/闹钟/备忘/倒计时
参数: category, content, time, repeat, bell

### query — 查询提醒
参数: category, status, keyword
...
```

Dispatch Skill 需要配合 `scripts/` 下的工具脚本：

```python
# skills/reminder/scripts/reminder_store.py

DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "reminder_create",
            "description": "创建提醒",
            "parameters": {
                "type": "object",
                "properties": {
                    "category": {"type": "string", "description": "类型: alarm/reminder/memo/countdown"},
                    "content": {"type": "string", "description": "提醒内容"},
                    "time": {"type": "string", "description": "触发时间，格式 YYYY-MM-DD HH:MM"},
                },
                "required": ["category", "content", "time"],
            },
        },
    },
    # ... reminder_query, reminder_delete 等
]

EXECUTORS = {
    "reminder_create": lambda args: create_reminder(args),
    "reminder_query": lambda args: query_reminders(args),
    # ...
}


async def dispatch(params: dict, execute_fn, *, _storage=None) -> dict:
    """结构化分发函数 — 根据 action 路由到对应工具执行。

    Args:
        params: 包含 action 和业务参数的字典
        execute_fn: 工具执行函数，签名 (tool_name, args) -> result
    """
    action = params.get("action", "query")
    _ACTION_TO_TOOL = {
        "create": "reminder_create",
        "query": "reminder_query",
        "delete": "reminder_delete",
        "update": "reminder_update",
    }
    tool_name = _ACTION_TO_TOOL.get(action)
    if not tool_name:
        return {"reply": f"不支持的操作: {action}"}
    return await execute_fn(tool_name, params)
```

**脚本约定：**
- 文件放在 `skills/<name>/scripts/` 目录下
- 必须导出 `DEFINITIONS`（list[dict]）和 `EXECUTORS`（dict[str, Callable]）
- Dispatch 模式必须导出 `dispatch(params, execute_fn, *, _storage=None)` 函数
- 文件名以 `_` 开头的会被跳过（内部工具模块）

### 2. Python Skill — 自定义逻辑

继承 `Skill` 基类实现完全自定义的业务逻辑：

```python
from skillify import Skill, SkillContext, SkillResult, ResultStatus, SkillManager


class WeatherSkill(Skill):

    def name(self) -> str:
        return "weather"

    def description(self) -> str:
        return "查询天气信息。触发词: 天气、气温"

    def parameters_schema(self) -> dict:
        return {
            "type": "object",
            "properties": {
                "city": {"type": "string", "description": "城市名"},
                "date": {"type": "string", "description": "日期，如 2026-04-13"},
            },
            "required": ["city"],
        }

    async def execute(self, params: dict, context: SkillContext) -> SkillResult:
        city = params["city"]
        reply = f"{city}今天晴，气温 25°C"
        return SkillResult(status=ResultStatus.SUCCESS, reply=reply)

    def triggers(self) -> list[str]:
        return ["天气", "气温"]

    def context_requirements(self) -> list:
        """声明此 Skill 需要的 context 自定义字段。"""
        from skillify import ContextRequirement
        return [ContextRequirement(key="city", description="用户所在城市")]


# 注册
sm = SkillManager()
sm.register_skill(WeatherSkill())
```

### 3. `subagent` 类型 — LLM 多轮对话

Subagent 拥有独立的 LLM 循环，适用于需要复杂推理、多轮澄清的场景（如设备筛选、场景创建）。

```markdown
---
name: travel_planner
type: subagent
triggers:
  - 帮我规划行程
  - 旅游推荐
  - 周末去哪玩
description: 旅行规划助手
tools:
  - search_spots
  - get_weather
context:
  city:
    description: "用户所在城市"
    required: false
---

# 旅行规划助手

你是一个旅行规划助手...
（此处为 LLM 的 system prompt，指导 LLM 如何使用工具）
```

**Subagent 执行流程：**
1. `preprocess()` 快思考命中 → 直接返回话术（跳过 LLM）
2. `params` 有 `action` 字段 → `_execute_structured()` 结构化分发
3. 否则 → LLM 多轮对话循环（最多 10 轮，工具调用 → 结果回传 → 继续推理）

### Skill 模式对比

| 维度 | Rule | CRUD | Dispatch | Subagent |
|------|------|------|----------|----------|
| 适用场景 | 简单指令（快捷回复） | 数据管理（待办/笔记） | 结构化操作（提醒/日历/火车票） | 复杂推理（旅行规划/数据分析） |
| 参数来源 | Pattern 匹配 | 自动按 fields 提取 | 主 Agent LLM 提取 | Subagent 内部 LLM 循环 |
| LLM 调用 | 0 次 | 0 次 | 0 次（Skill 侧） | 2~5 次 |
| 延迟 | < 1ms | < 10ms | < 100ms | ~2s |
| frontmatter 标识 | `rules` 字段 | `fields` 字段 | `dispatch` 字段 | `type: subagent` |
| 工具脚本 | 不需要 | 不需要 | `scripts/` + `dispatch()` | `scripts/` + `EXECUTORS` |

## handle() 路由逻辑

```
用户输入 → fast_match() → 命中 Skill 类型 → FAST（自动执行）
                        → 命中 Subagent → SUBAGENT（handoff）
                        → 未命中 + 有 LLM → LLM_INTENT（意图兜底）
                        → 未命中 + 无 LLM → NONE
```

```python
result = await sm.handle("你好", context)

if result.executed:
    # 已自动执行完成（Rule/CRUD/Dispatch）
    print(result.execute_result.result.reply)
elif result.source == HandleSource.SUBAGENT:
    # Subagent 类型，需要上层 handoff
    skill = sm.get_skill(result.match.skill_name)
    reply = await skill.execute({"task": "你好"}, context)
elif result.source == HandleSource.NONE:
    print("未匹配任何 Skill")
```

### HandleSource 枚举

| 值 | 含义 | `executed` | 后续操作 |
|---|------|-----------|---------|
| `FAST` | Pattern 快通道命中 | True | 直接取 `reply` |
| `FAST` | Pattern 命中 Subagent | False | 调用 `skill.execute()` |
| `LLM_INTENT` | LLM 意图分类命中 Skill | True | 直接取 `reply` |
| `LLM_INTENT` | LLM 意图分类命中 Subagent | False | 调用方 handoff |
| `NONE` | 无匹配 | — | 兜底闲聊或拒绝 |

## 存储系统

### 默认：内存存储

```python
sm = SkillManager(skill_dirs=["./skills"])
# CRUD/Dispatch Skill 默认使用内存存储，进程退出数据丢失
```

### 切换到 SQLite 持久化

```python
from skillify.io.storage import create_storage, StorageType, set_default_factory

# 方式 1: 全局切换（推荐，在创建 SkillManager 之前调用）
set_default_factory(lambda name: create_storage(StorageType.SQLITE, prefix=name))
sm = SkillManager(skill_dirs=["./skills"])

# 方式 2: 通过构造函数参数
sm = SkillManager(
    skill_dirs=["./skills"],
    storage_factory=lambda name: create_storage(
        StorageType.SQLITE,
        prefix=name,
        db_path="data/skills.db",
    ),
)
```

### 切换到 MCP 边侧存储

MCPStorage 通过 MCP 协议访问边侧设备存储，数据存放在边侧，云端 skillify 只做计算：

```python
from skillify.io.mcp_storage import MCPStorage

# mcp_client 由边侧提供，需要实现 call_tool(name, args)
sm = SkillManager(
    skill_dirs=["./skills"],
    storage_factory=lambda name: MCPStorage(name, mcp_client=mcp_client),
)
```

**职责分工（MCP 模式）：**
- skillify：业务逻辑、查询过滤、工具调用
- 边侧设备：数据持久化、过期物理清理、触发引擎

### StorageBackend 接口

```python
from skillify.io.storage import StorageBackend

class MyStorage(StorageBackend):
    async def create(self, item: dict) -> dict: ...
    async def query(self, filters: dict | None = None) -> list[dict]: ...
    async def get(self, item_id: str) -> dict | None: ...
    async def delete(self, item_id: str) -> dict | None: ...
    async def update(self, item_id: str, updates: dict) -> dict | None: ...
```

## 校验框架（Harness）

### 内置规则（9 条）

| 规则 | 阶段 | 说明 |
|------|------|------|
| `RequiredParamsRule` | pre | 检查必填参数 |
| `FullParamsSchemaRule` | pre | 完整参数 schema 校验 |
| `DispatchParamsRule` | pre | dispatch 模式 action 合法性和必填参数校验 |
| `ReplyNotEmptyRule` | post | 检查回复非空 |
| `NoDangerousContentRule` | post | 检测危险指令（rm -rf 等） |
| `ResponseLengthRule` | post | 回复长度超 2000 字符告警 |
| `NoMarkdownFormatRule` | post | 检测 Markdown 表格/代码块/标题（语音场景无法播报） |
| `NoBrokenEncodingRule` | post | 检测乱码字符 |
| `ResultSchemaRule` | post | 按 output_schema 校验返回数据结构 |

### 添加自定义规则

```python
from skillify.core.harness import ValidationRule, ValidationResult

class SensitiveWordRule(ValidationRule):
    @property
    def name(self) -> str:
        return "sensitive_word"

    def validate(self, skill, params, result, context) -> ValidationResult:
        vr = ValidationResult(passed=True)
        if result and "违禁词" in result.reply:
            vr.add_issue(self.name, Severity.ERROR, "回复包含敏感词", "reply")
        return vr

# 注册
sm.harness.add_rule(SensitiveWordRule())
```

## 配置文件格式

支持三种格式，放在 `skill_dirs` 指定的目录下：

| 格式 | 扩展名 | 说明 |
|------|--------|------|
| Markdown | `.md` | YAML frontmatter + Markdown body（**推荐**） |
| YAML | `.yaml` / `.yml` | 配置驱动 Skill 兼容格式 |
| JSON | `.json` | YAML 的替代 |

### Frontmatter 完整字段参考

```yaml
---
name: my_skill              # 必填：Skill 唯一标识
type: skill                 # skill / subagent
description: 功能描述         # 必填：LLM function calling 的 description
triggers:                   # 快通道触发词
  - 关键词1
  - 关键词2
dispatch: store_name        # Dispatch 模式标识（scripts/ 下的模块名）
tools:                      # 依赖的工具模块列表
  - store_name
context:                    # Context 依赖声明
  city:
    description: "用户所在城市"
    required: false
rules:                      # Rule 模式匹配规则
  - pattern: 你好
    response: "你好！"
fields:                     # CRUD 模式字段定义
  - title
  - priority
display_format: "{title}"   # CRUD 显示格式
label: "显示名"              # CRUD 回复中的标签
seed:                       # 初始数据
  - title: 示例
extends: parent_skill       # 配置继承
config:                     # 行为配置
  tone: gentle
---
```

## 完整示例

```python
import asyncio
from skillify import (
    SkillManager,
    SkillContext,
    HandleSource,
    HandleResult,
    ContextRequirement,
)


async def main():
    # 初始化
    from skillify.io.storage import create_storage, StorageType, set_default_factory

    set_default_factory(
        lambda name: create_storage(StorageType.SQLITE, prefix=name, db_path="data.db")
    )

    sm = SkillManager(skill_dirs=["./skills/reminder", "./skills/train"])

    # 查看已注册的 Skill 及其 context 需求
    for sd in sm.list_skills():
        reqs = ", ".join(r.key for r in sd.context_requirements) or "无"
        print(f"  {sd.name} ({sd.skill_type}): {sd.description} [context: {reqs}]")

    # 聚合查询所有 context 需求
    all_reqs = sm.get_all_context_requirements()
    print(f"\n需要传入的 context 字段: {[r.key for r in all_reqs]}")

    # 创建上下文（基础字段 + 满足 context 声明的自定义字段）
    ctx = SkillContext(
        user_id="user_001",
        timezone="Asia/Shanghai",
        city="苏州",
        location="办公室",
    )

    # 快通道匹配
    match = sm.fast_match("提醒我明天开会")
    if match.matched:
        print(f"匹配到: {match.skill_name}（{match.confidence.value}）")

    # 执行 Dispatch Skill（主 Agent 提取参数后直接调用）
    result = await sm.execute("train", {
        "action": "query",
        "from_station": "苏州",
        "to_station": "南京",
        "date": "2026-04-28",
    }, ctx)
    print(result.result.reply)


asyncio.run(main())
```
