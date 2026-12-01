"""测试用 xiaozhi-server 进程内实例。"""

import asyncio
import socket
import threading
import time
from unittest.mock import patch

from core.connection import ConnectionHandler
from core.websocket_server import WebSocketServer
from config.logger import logger as loguru_logger
import core.connection as connection_module

LOG_CONFIG = {
    "log_format": "{message}",
    "log_format_file": "{message}",
    "log_level": "ERROR",
    "log_dir": "tmp",
    "log_file": "simulator-test.log",
    "data_dir": "data",
}


def free_port():
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def make_server_config(port):
    return {
        "read_config_from_api": False,
        "log": LOG_CONFIG,
        "server": {
            "ip": "127.0.0.1",
            "port": port,
            "http_port": 0,
            "websocket": f"ws://127.0.0.1:{port}/xiaozhi/v1/",
            "vision_explain": f"http://127.0.0.1:{port}/mcp/vision/explain",
            "auth_key": "simulator-test-secret",
            "auth": {"enabled": False, "allowed_devices": []},
        },
        "xiaozhi": {
            "type": "hello",
            "version": 1,
            "transport": "websocket",
            "audio_params": {"format": "opus", "sample_rate": 24000, "channels": 1, "frame_duration": 60},
        },
        "exit_commands": ["退出"],
        "selected_module": {},
        "enable_websocket_ping": True,
        "close_connection_no_voice_time": 120,
        "delete_audio": True,
        "tts_timeout": 15,
    }


async def _never(*_args, **_kwargs):
    await asyncio.Event().wait()


class ServerThread:
    """在后台线程跑 WebSocketServer；协议测试不需要初始化任何模型组件。"""

    def __init__(self, port=None):
        self.port = port or free_port()
        self.config = make_server_config(self.port)
        self.url = self.config["server"]["websocket"]
        self.loop = asyncio.new_event_loop()
        self.stop_event = asyncio.Event()
        self.task = None
        self.error = None
        self.thread = threading.Thread(target=self._run, daemon=True)

    def _run(self):
        asyncio.set_event_loop(self.loop)
        patches = [
            # ConnectionHandler 在事件循环里调 setup_logging()，生产环境靠已加载的配置缓存；
            # 测试里直接给 logger，避免 asyncio.run(load_config()) 在运行中的 loop 里报错
            patch.object(connection_module, "setup_logging", lambda *_a, **_k: loguru_logger),
            patch.object(ConnectionHandler, "_initialize_components", lambda _self: None),
            patch.object(ConnectionHandler, "_check_timeout", _never),
            patch.object(ConnectionHandler, "_check_aec_cache_expiry", _never),
        ]
        try:
            for p in patches:
                p.start()
            self.task = self.loop.create_task(WebSocketServer(self.config).start())
            self.loop.run_until_complete(self.stop_event.wait())
        except BaseException as e:  # pragma: no cover - 启动失败时把异常带回主线程
            self.error = e
        finally:
            if self.task is not None and not self.task.done():
                self.task.cancel()
                self.loop.run_until_complete(asyncio.gather(self.task, return_exceptions=True))
            for p in patches:
                p.stop()
            self.loop.close()

    def start(self, timeout=10):
        self.thread.start()
        deadline = time.time() + timeout
        while time.time() < deadline:
            if self.error is not None:
                raise RuntimeError("测试服务器启动失败") from self.error
            try:
                with socket.create_connection(("127.0.0.1", self.port), timeout=0.2):
                    return self
            except OSError:
                time.sleep(0.05)
        raise TimeoutError("测试服务器端口未就绪")

    def stop(self):
        if not self.thread.is_alive():
            if self.error is not None:
                raise self.error
            return
        try:
            self.loop.call_soon_threadsafe(self.stop_event.set)
        except RuntimeError:
            pass
        self.thread.join(timeout=5)
        if self.error is not None:
            raise self.error
