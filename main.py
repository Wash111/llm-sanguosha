"""LLM 三国杀 - 入口文件。

用法:
    python main.py                    # 5个随机AI对战（测试用）
    python main.py --llm              # 5个LLM对战
    python main.py --seed 42          # 指定随机种子
    python main.py --random           # 使用随机AI（默认）
"""

from __future__ import annotations

import argparse
import logging
import os
import sys
import time
from datetime import datetime
from pathlib import Path

from dotenv import load_dotenv


def setup_logging(log_dir: str = "logs") -> str:
    """设置日志，返回日志文件路径。"""
    Path(log_dir).mkdir(exist_ok=True)
    timestamp = datetime.now().strftime("%Y%m%d_%H%M%S")
    log_file = os.path.join(log_dir, f"game_{timestamp}.log")

    logging.basicConfig(
        level=logging.INFO,
        format="%(message)s",
        handlers=[
            logging.StreamHandler(sys.stdout),
            logging.FileHandler(log_file, encoding="utf-8"),
        ],
    )
    return log_file


def load_llm_config() -> dict:
    """加载 LLM 配置。"""
    config_path = Path("config/llm_settings.toml")
    if not config_path.exists():
        return {"default_model": "google/gemini-2.5-flash-preview", "temperature": 0.7}

    try:
        import tomli
    except ImportError:
        import tomllib as tomli  # Python 3.11+

    with open(config_path, "rb") as f:
        return tomli.load(f)


def create_players(mode: str, llm_config: dict):
    """创建5个玩家。"""
    from engine.card import Deck
    from engine.hero import load_heroes

    if mode == "random":
        from llm.llm_player import RandomPlayer
        return [RandomPlayer(seat=i, name=f"AI_{i}") for i in range(5)]

    elif mode == "llm":
        from llm.llm_player import LLMPlayer
        from llm.adapter import OpenRouterClient

        api_key = os.environ.get("OPENROUTER_API_KEY", "")
        if not api_key or api_key.startswith("sk-or-v1-your"):
            print("错误: 请设置 OPENROUTER_API_KEY 环境变量或在 .env 文件中配置")
            sys.exit(1)

        client = OpenRouterClient(api_key=api_key)
        default_model = llm_config.get("llm", {}).get("default_model", "google/gemini-2.5-flash-preview")
        temperature = llm_config.get("llm", {}).get("temperature", 0.7)
        seats_config = llm_config.get("seats", {})

        players = []
        for i in range(5):
            seat_cfg = seats_config.get(f"seat_{i}", {})
            model = seat_cfg.get("model", default_model)
            temp = seat_cfg.get("temperature", temperature)
            players.append(LLMPlayer(
                seat=i, name=f"LLM_{i}",
                client=client, model=model, temperature=temp,
            ))
        return players

    else:
        raise ValueError(f"未知模式: {mode}")


def main():
    parser = argparse.ArgumentParser(description="LLM 三国杀对战")
    parser.add_argument("--llm", action="store_true", help="使用 LLM 对战")
    parser.add_argument("--random", action="store_true", default=True, help="使用随机AI（默认）")
    parser.add_argument("--seed", type=int, default=None, help="随机种子")
    args = parser.parse_args()

    # 加载环境变量
    load_dotenv()

    # 设置日志
    log_file = setup_logging()
    logger = logging.getLogger(__name__)

    mode = "llm" if args.llm else "random"
    logger.info(f"LLM 三国杀 - {mode.upper()} 模式")
    logger.info(f"日志文件: {log_file}")
    if args.seed is not None:
        logger.info(f"随机种子: {args.seed}")

    # 加载配置
    llm_config = load_llm_config()
    heroes_path = Path("config/heroes.json")
    cards_path = Path("config/cards.json")

    from engine.card import Deck
    from engine.hero import load_heroes
    from engine.game import GameEngine

    # 创建组件
    heroes = load_heroes(heroes_path)
    deck = Deck.from_config(cards_path, seed=args.seed)
    players = create_players(mode, llm_config)

    # 创建引擎并运行
    engine = GameEngine(players=players, deck=deck, heroes=heroes, seed=args.seed)

    logger.info(f"\n{'='*50}")
    logger.info(f"游戏开始！5人三国杀")
    logger.info(f"{'='*50}")

    start_time = time.time()
    winner = engine.run()
    elapsed = time.time() - start_time

    # 输出结果摘要
    logger.info(f"\n{'='*50}")
    logger.info(f"对局摘要")
    logger.info(f"{'='*50}")
    logger.info(f"总回合数: {engine.turn_number}")
    logger.info(f"耗时: {elapsed:.1f}秒")
    logger.info(f"胜利方: {winner}")
    logger.info("")
    for p in engine.players:
        status = "存活" if p.alive else "阵亡"
        from engine.player import IDENTITY_NAMES
        logger.info(f"  P{p.seat}[{p.hero_name}] {IDENTITY_NAMES.get(p.identity, p.identity)} "
                     f"- {status} (HP:{p.hp}/{p.max_hp} 手牌:{p.hand_count})")

    # LLM 模式输出 API 调用统计
    if mode == "llm":
        logger.info("\nAPI 调用统计:")
        for p in players:
            if hasattr(p, "stats"):
                s = p.stats
                logger.info(f"  P{p.seat}[{p.hero_name}]: "
                             f"调用{s.get('api_calls', 0)}次 "
                             f"失败{s.get('failures', 0)}次 "
                             f"总延迟{s.get('total_latency_ms', 0)}ms")

    logger.info(f"\n日志已保存到: {log_file}")


if __name__ == "__main__":
    main()
