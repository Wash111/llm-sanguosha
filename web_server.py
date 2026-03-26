"""LLM 三国杀 Web 服务器 — 支持实时对战 SSE 推送和回放模式。

用法:
    python web_server.py              # 启动服务器 (默认 8080 端口)
    python web_server.py --port 3000  # 自定义端口
"""

from __future__ import annotations

import json
import logging
import os
import sys
import threading
import queue
from http.server import HTTPServer, BaseHTTPRequestHandler
from pathlib import Path
from urllib.parse import urlparse, parse_qs
from typing import Any, Dict, Optional

sys.path.insert(0, str(Path(__file__).parent))
from dotenv import load_dotenv
load_dotenv()

logging.basicConfig(level=logging.INFO, format="%(message)s")
logger = logging.getLogger("web_server")


def run_game_random(seed: Optional[int] = None):
    """运行随机AI对局（瞬间完成），返回完整数据。"""
    from engine.card import Deck
    from engine.hero import load_heroes
    from engine.game import GameEngine
    from llm.llm_player import RandomPlayer
    from engine.player import IDENTITY_NAMES

    players = [RandomPlayer(seat=i, name=f"AI_{i}") for i in range(5)]
    deck = Deck.from_config("config/cards.json", seed=seed)
    heroes = load_heroes("config/heroes.json")
    engine = GameEngine(players=players, deck=deck, heroes=heroes, seed=seed)
    winner = engine.run()

    return {
        "winner": winner,
        "winner_text": engine._winner_text(winner),
        "total_turns": engine.turn_number,
        "events": engine.events,
        "players": [
            {"seat": p.seat, "hero": p.hero_name, "identity": IDENTITY_NAMES.get(p.identity, p.identity),
             "skill": p.skill_name, "hp": p.hp, "max_hp": p.max_hp, "alive": p.alive}
            for p in engine.players
        ],
    }


def run_game_llm_stream(event_queue: queue.Queue, seed: Optional[int] = None):
    """在后台线程运行 LLM 对局，每产生事件就 push 到 queue。"""
    from engine.card import Deck
    from engine.hero import load_heroes
    from engine.game import GameEngine
    from llm.llm_player import LLMPlayer
    from llm.adapter import OpenRouterClient
    from engine.player import IDENTITY_NAMES

    api_key = os.environ.get("MINIMAX_API_KEY", "")
    base_url = os.environ.get("MINIMAX_BASE_URL", "https://api.minimaxi.com/v1")
    model = os.environ.get("MINIMAX_MODEL", "MiniMax-M2.5-highspeed")

    if not api_key:
        event_queue.put({"type": "error", "message": "未配置 MINIMAX_API_KEY"})
        event_queue.put(None)  # sentinel
        return

    client = OpenRouterClient(api_key=api_key, base_url=base_url)
    players = [LLMPlayer(seat=i, name=f"LLM_{i}", client=client, model=model, temperature=0.7) for i in range(5)]
    deck = Deck.from_config("config/cards.json", seed=seed)
    heroes = load_heroes("config/heroes.json")

    def on_event(evt):
        event_queue.put(evt)

    engine = GameEngine(players=players, deck=deck, heroes=heroes, seed=seed, on_event=on_event)

    try:
        winner = engine.run()
        # 发送最终摘要
        event_queue.put({
            "type": "game_summary",
            "winner": winner,
            "winner_text": engine._winner_text(winner),
            "total_turns": engine.turn_number,
            "players": [
                {"seat": p.seat, "hero": p.hero_name, "identity": IDENTITY_NAMES.get(p.identity, p.identity),
                 "skill": p.skill_name, "hp": p.hp, "max_hp": p.max_hp, "alive": p.alive}
                for p in engine.players
            ],
        })
    except Exception as e:
        event_queue.put({"type": "error", "message": str(e)})
    finally:
        event_queue.put(None)  # sentinel: 结束


class GameHandler(BaseHTTPRequestHandler):
    """处理 API 和静态文件请求。"""

    web_dir = str(Path(__file__).parent / "web")

    def do_GET(self):
        parsed = urlparse(self.path)
        path = parsed.path

        if path == "/api/game":
            self._handle_game_api(parsed)
        elif path == "/api/game/stream":
            self._handle_game_stream(parsed)
        elif path == "/" or path == "":
            self._serve_file("/index.html")
        else:
            self._serve_file(path)

    def _handle_game_api(self, parsed):
        """同步模式：随机AI瞬间跑完。"""
        qs = parse_qs(parsed.query)
        seed_str = qs.get("seed", [None])[0]
        seed = int(seed_str) if seed_str else None
        data = run_game_random(seed=seed)
        self._json_response(data)

    def _handle_game_stream(self, parsed):
        """SSE 模式：LLM 实时对战，逐事件推送。"""
        qs = parse_qs(parsed.query)
        seed_str = qs.get("seed", [None])[0]
        seed = int(seed_str) if seed_str else None

        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream; charset=utf-8")
        self.send_header("Cache-Control", "no-cache")
        self.send_header("Connection", "keep-alive")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()

        eq = queue.Queue()
        t = threading.Thread(target=run_game_llm_stream, args=(eq, seed), daemon=True)
        t.start()

        try:
            while True:
                evt = eq.get(timeout=300)  # 5分钟超时
                if evt is None:
                    # 发送结束信号
                    self.wfile.write(b"event: done\ndata: {}\n\n")
                    self.wfile.flush()
                    break
                data = json.dumps(evt, ensure_ascii=False)
                self.wfile.write(f"data: {data}\n\n".encode("utf-8"))
                self.wfile.flush()
        except (BrokenPipeError, ConnectionResetError):
            logger.info("客户端断开连接")
        except queue.Empty:
            self.wfile.write(b"event: error\ndata: {\"message\":\"timeout\"}\n\n")
            self.wfile.flush()

    def _json_response(self, data):
        body = json.dumps(data, ensure_ascii=False).encode("utf-8")
        self.send_response(200)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Access-Control-Allow-Origin", "*")
        self.end_headers()
        self.wfile.write(body)

    def _serve_file(self, path):
        """提供静态文件。"""
        file_path = os.path.join(self.web_dir, path.lstrip("/"))
        if not os.path.isfile(file_path):
            self.send_error(404)
            return

        ext = os.path.splitext(file_path)[1].lower()
        content_types = {
            ".html": "text/html; charset=utf-8",
            ".css": "text/css; charset=utf-8",
            ".js": "application/javascript; charset=utf-8",
            ".json": "application/json; charset=utf-8",
            ".png": "image/png",
            ".svg": "image/svg+xml",
            ".ico": "image/x-icon",
        }
        ct = content_types.get(ext, "application/octet-stream")

        with open(file_path, "rb") as f:
            data = f.read()
        self.send_response(200)
        self.send_header("Content-Type", ct)
        self.end_headers()
        self.wfile.write(data)

    def log_message(self, format, *args):
        if "/api/" in (args[0] if args else ""):
            logger.info(f"{self.client_address[0]} {args[0]}")


def main():
    import argparse
    parser = argparse.ArgumentParser(description="LLM 三国杀 Web GUI")
    parser.add_argument("--port", type=int, default=8080, help="端口号")
    args = parser.parse_args()

    Path(__file__).parent.joinpath("web").mkdir(exist_ok=True)

    server = HTTPServer(("0.0.0.0", args.port), GameHandler)
    print(f"🎮 LLM 三国杀 Web GUI")
    print(f"📍 http://localhost:{args.port}")
    print(f"🤖 LLM 实时对战: 点击「LLM 对战」按钮")
    print(f"🎲 随机AI回放: 点击「快速回放」按钮")
    print(f"按 Ctrl+C 停止")

    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\n服务已停止")
        server.server_close()


if __name__ == "__main__":
    main()
