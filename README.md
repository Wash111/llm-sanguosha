# 🎴 LLM 三国杀

让大模型玩三国杀！5人标准局（主公/忠臣/反贼×2/内奸），评测 LLM 的推理、伪装、策略和协作能力。

## 🚀 快速开始

### 1. 安装依赖

```bash
pip install -r requirements.txt
```

### 2. 配置 API Key

复制配置模板：
```bash
cp .env.example .env
```

编辑 `.env` 文件，填入你的 API Key：
```bash
# 使用 OpenRouter（推荐，支持多种模型）
OPENROUTER_API_KEY=sk-or-v1-your-key-here

# 或者使用 MiniMax
MINIMAX_API_KEY=your-minimax-key-here
MINIMAX_BASE_URL=https://api.minimaxi.com/v1
MINIMAX_MODEL=MiniMax-M2.5-highspeed
```

**获取 API Key：**
- OpenRouter: https://openrouter.ai/keys
- MiniMax: https://platform.minimaxi.com/

### 3. 运行游戏

**随机 AI 模式**（测试引擎，不需要 API Key）：
```bash
python main.py
```

**LLM 对战模式**（需要配置 API Key）：
```bash
python main.py --llm
```

**指定随机种子**（可复现）：
```bash
python main.py --seed 42
```

### 4. 观看回放（可选）

启动 Web 服务器：
```bash
python web_server.py --port 8080
```

打开浏览器访问 http://localhost:8080 观看精美的 5 人圆桌回放界面。

## 📁 项目结构

```
llm-sanguosha/
├── engine/           # 核心引擎
│   ├── game.py       # 回合流转、胜负判定
│   ├── card.py       # 牌堆定义
│   ├── hero.py       # 武将技能
│   ├── player.py     # 玩家抽象
│   ├── rules.py      # 规则判定
│   └── state.py      # 状态序列化
├── llm/              # LLM 接入层
│   ├── adapter.py    # API 适配器
│   ├── prompt.py     # Prompt 构建
│   ├── parser.py     # 输出解析
│   └── llm_player.py # LLM 玩家实现
├── config/           # 配置文件
│   ├── cards.json    # 牌堆配置
│   ├── heroes.json   # 武将配置
│   └── llm_settings.toml
├── web/              # Web 回放界面
├── main.py           # 入口
└── web_server.py     # Web 服务器
```

## 🎮 游戏规则

### 身份与胜利条件

| 身份 | 人数 | 胜利条件 |
|------|------|----------|
| 主公 | 1 | 消灭所有反贼和内奸 |
| 忠臣 | 1 | 主公存活，消灭所有反贼和内奸 |
| 反贼 | 2 | 消灭主公 |
| 内奸 | 1 | 最后存活（需先帮主公清反贼，再单挑主公）|

### 精简牌堆

- **基本牌**：杀、闪、桃
- **锦囊牌**：决斗、南蛮入侵、万箭齐发、无中生有、过河拆桥、无懈可击
- **装备牌**：诸葛连弩、青龙偃月刀、八卦阵、+1马、-1马

### 武将（10个）

刘备、关羽、张飞、诸葛亮、赵云、曹操、司马懿、甄姬、孙权、吕布

每个武将都有独特技能，详见 `config/heroes.json`。

## 🔧 配置说明

### LLM 设置

编辑 `config/llm_settings.toml` 可以：
- 为不同位置配置不同模型
- 调整 temperature 等参数
- 设置超时时间

### 自定义牌堆/武将

编辑 `config/cards.json` 和 `config/heroes.json`。

## 💡 灵感来源

本项目灵感来自 [LLM 三国志大赛](https://km.woa.com/group/29321/articles/show/625021)（作者 slothwu），但我们做的是三国杀（卡牌），不是三国志（策略）。

核心思路：从传统 benchmark 的 **PVE 刷分** 转变为 **PVP 竞技对抗**，测试 LLM 在：
- 🧠 推理能力（身份推断）
- 🎭 伪装能力（内奸演技）
- ♟️ 策略规划（出牌决策）
- 🤝 协作能力（反贼集火）

## 📝 License

MIT
