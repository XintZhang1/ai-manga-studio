"""Collect Feishu messages and LibTV canvas results for the ai-manga chat."""

import argparse
import json
import logging
import os
import queue
import re
import sqlite3
import subprocess
import threading
import time
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path

import httpx


FEISHU_INTERVAL = 15
LIBTV_INTERVAL = 30
ACTIVE_TRIAL_STATES = {"queued", "generating", "submitted", "running"}
TERMINAL_MCP_STATES = {"completed", "succeeded", "failed", "cancelled", "canceled", "rejected"}


def iso_time(milliseconds):
    return datetime.fromtimestamp(milliseconds / 1000, UTC).isoformat(timespec="milliseconds")


def now_ms():
    return time.time_ns() // 1_000_000


def state_path(project):
    path = (project / "handoffs" / "review-listener.sqlite3").resolve()
    if not path.is_relative_to(project):
        raise ValueError("监听状态须保存在项目内。")
    return path


def database(project, *, read_only=False):
    path = state_path(project)
    if read_only:
        return sqlite3.connect(f"{path.as_uri()}?mode=ro", uri=True, timeout=10)
    path.parent.mkdir(exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.executescript("""
        CREATE TABLE IF NOT EXISTS state (name TEXT PRIMARY KEY, value TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS events (
            id TEXT PRIMARY KEY, observed_ms INTEGER NOT NULL, payload TEXT NOT NULL, acknowledged_ms INTEGER
        );
        CREATE TABLE IF NOT EXISTS active_tasks (id TEXT PRIMARY KEY);
        CREATE TABLE IF NOT EXISTS mcp_tasks (id TEXT PRIMARY KEY);
    """)
    return db


def state(db, name, default=None):
    row = db.execute("SELECT value FROM state WHERE name = ?", (name,)).fetchone()
    return json.loads(row[0]) if row else default


def set_state(db, name, value):
    db.execute("INSERT OR REPLACE INTO state VALUES (?, ?)", (name, json.dumps(value, ensure_ascii=False)))


def enqueue(db, event_id, payload, observed_ms):
    return db.execute("INSERT OR IGNORE INTO events (id, observed_ms, payload) VALUES (?, ?, ?)",
                      (event_id, observed_ms, json.dumps(payload, ensure_ascii=False))).rowcount


def pending_events(project, limit=20):
    if not 1 <= limit <= 50:
        raise ValueError("每次可查询 1 至 50 条事件。")
    if not state_path(project).is_file():
        return {"listener": {"pid": None}, "pending_count": 0, "events": []}
    with closing(database(project, read_only=True)) as db:
        rows = db.execute("SELECT id, payload FROM events WHERE acknowledged_ms IS NULL ORDER BY observed_ms, id LIMIT ?",
                          (limit,)).fetchall()
        count = db.execute("SELECT COUNT(*) FROM events WHERE acknowledged_ms IS NULL").fetchone()[0]
        return {
            "listener": {name: state(db, name) for name in ("pid", "feishu", "libtv", "libtv_mcp")},
            "pending_count": count,
            "events": [{"event_id": event_id, **json.loads(payload)} for event_id, payload in rows],
        }


def acknowledge_events(project, event_ids):
    if not 1 <= len(event_ids) <= 50 or any(not re.fullmatch(r"(?:feishu|libtv):[A-Za-z0-9_-]+", x) for x in event_ids):
        raise ValueError("请提供 1 至 50 个监听事件 ID。")
    if not state_path(project).is_file():
        return {"acknowledged": 0}
    stamp = now_ms()
    with closing(database(project)) as db, db:
        result = db.executemany("UPDATE events SET acknowledged_ms = ? WHERE id = ? AND acknowledged_ms IS NULL",
                                [(stamp, event_id) for event_id in event_ids])
        return {"acknowledged": result.rowcount}


def watch_libtv_task(project, task_id):
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,128}", task_id):
        raise ValueError("请使用 LibTV MCP 返回的任务 ID。")
    with closing(database(project)) as db, db:
        if db.execute("SELECT 1 FROM events WHERE id = ?", (f"libtv:{task_id}",)).fetchone():
            return {"task_id": task_id, "status": "already_observed"}
        db.execute("INSERT OR IGNORE INTO mcp_tasks VALUES (?)", (task_id,))
    return {"task_id": task_id, "status": "watching"}


def project_record(project):
    return json.loads((project / "project.json").read_text(encoding="utf-8-sig"))


def last_feishu_check(record, fallback):
    for review in (record.get("current_trial", {}), record.get("previs", {})):
        checked = review.get("feishu_delivery", {}).get("last_checked_at")
        if checked:
            return int(datetime.fromisoformat(checked).timestamp() * 1000)
    return fallback


def collect_feishu(db, api, now, reviewer=None):
    from feishu_review_mcp import feedback_text,reviewer_message
    mode=api.request("核对会话类型","GET",f"/im/v1/chats/{api.chat}").get("chat_mode")

    start = state(db, "feishu_start_ms")
    cursor = state(db, "feishu_cursor_ms", start)
    messages = list(api.history(max(start, cursor - 15_000)))
    with db:
        count = 0
        for message in messages:
            created = int(message["create_time"])
            cursor = max(cursor, created)
            if created < start or not reviewer_message(message,api.chat,mode,reviewer):
                continue
            message_id = message["message_id"]
            count += enqueue(db, f"feishu:{message_id}", {
                "source": "Feishu", "type": "message", "message_id": message_id,
                "received_at": iso_time(created), "message_type": message["msg_type"],
                "reply_to": message.get("root_id") or message.get("parent_id"),
                "text": feedback_text(message),
            }, now)
        set_state(db, "feishu_cursor_ms", cursor)
        set_state(db, "feishu", {"checked_at": iso_time(now), "status": "ready"})
    return count


class LibTV:
    """Use the installed plugin's OAuth through a private, ephemeral app-server session."""

    def __init__(self, executable, project, project_id):
        self.sequence = 0
        self.responses = queue.Queue()
        self.process = subprocess.Popen([str(executable), "app-server", "--stdio"], cwd=project,
                                        stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                                        text=True, encoding="utf-8", creationflags=subprocess.CREATE_NO_WINDOW)
        self.reader = threading.Thread(target=self.read_responses, daemon=True)
        self.reader.start()
        try:
            self.rpc("initialize", {"clientInfo": {"name": "ai-manga-review-listener", "version": "1.0"},
                                    "capabilities": {"experimentalApi": True}})
            self.write({"method": "initialized"})
            session = self.rpc("thread/start", {"cwd": str(project), "ephemeral": True})["thread"]
            if session.get("ephemeral") is not True or session.get("path"):
                raise RuntimeError("Codex 未返回临时 MCP 会话。")
            self.session_id = session["id"]
            if self.call("doctor", {}).get("status") != "ready":
                raise RuntimeError("LibTV 当前连接未就绪。")
            target = self.call("target_project", {"projectId": project_id, "openInBrowser": False})
            if target.get("projectId") != project_id:
                raise RuntimeError("LibTV 未定位到指定项目。")
        except Exception:
            self.close()
            raise

    def read_responses(self):
        try:
            for line in self.process.stdout:
                result = json.loads(line)
                if "id" in result:
                    self.responses.put(result)
        finally:
            self.responses.put(None)

    def write(self, request):
        self.process.stdin.write(json.dumps(request, ensure_ascii=False) + "\n")
        self.process.stdin.flush()

    def rpc(self, method, params):
        self.sequence += 1
        self.write({"id": self.sequence, "method": method, "params": params})
        try:
            response = self.responses.get(timeout=25)
        except queue.Empty:
            raise RuntimeError(f"Codex {method} 读取超时。") from None
        if not response or response.get("id") != self.sequence or "error" in response:
            raise RuntimeError(f"Codex {method} 未取得有效回执。")
        return response["result"]

    def call(self, tool, arguments):
        response = self.rpc("mcpServer/tool/call", {"threadId": self.session_id, "server": "libtv",
                                                      "tool": tool, "arguments": arguments})
        if response.get("isError") or not isinstance(response.get("structuredContent"), dict):
            raise RuntimeError(f"LibTV {tool} 未取得有效回执。")
        return response["structuredContent"]

    def close(self):
        if self.process.poll() is None:
            self.process.terminate()
            self.process.wait(timeout=5)
        self.process.stdin.close()
        self.reader.join(timeout=2)
        self.process.stdout.close()


def collect_libtv(db, api, project, project_id, now):
    view = api.call("read_project", {"projectId": project_id, "view": "nodes"})
    if view.get("projectId") != project_id:
        raise RuntimeError("LibTV 回读项目不一致。")
    record = project_record(project)
    known = {trial.get("task_id") for trial in (record.get("current_trial", {}), record.get("active_user_trial", {}))
             if trial.get("status") in ACTIVE_TRIAL_STATES}
    start = state(db, "started_ms")
    with db:
        count = 0
        for node in view["nodes"]:
            data = node.get("data", {})
            task = data.get("taskInfo") or {}
            task_id = task.get("taskId")
            if not task_id or node["type"] not in {"video", "image", "audio"}:
                continue
            status = task.get("status")
            if task.get("loading") or status in (0, 1):
                db.execute("INSERT OR IGNORE INTO active_tasks VALUES (?)", (task_id,))
                continue
            tracked = db.execute("SELECT 1 FROM active_tasks WHERE id = ?", (task_id,)).fetchone()
            submitted = (task.get("tracking") or {}).get("submittedAtMs", 0)
            if not tracked and task_id not in known and not (isinstance(submitted, int) and submitted >= start):
                continue
            urls = data.get("url")
            if status == 2 and not urls:
                continue
            if not isinstance(status, int) or status < 2:
                continue
            count += enqueue(db, f"libtv:{task_id}", {
                "source": "LibTV", "type": "generation_result", "project_id": project_id, "node_id": node["id"],
                "task_id": task_id, "name": data.get("name"), "media_type": node["type"],
                "model": (data.get("params") or {}).get("model"), "status": "completed" if status == 2 else "ended",
                "status_code": status, "observed_at": iso_time(now),
            }, now)
            db.execute("DELETE FROM active_tasks WHERE id = ?", (task_id,))
        set_state(db, "libtv", {"checked_at": iso_time(now), "status": "ready"})
    return count + collect_mcp_tasks(db, api, project_id, now)


def collect_mcp_tasks(db, api, project_id, now):
    count = unavailable = 0
    for (task_id,) in db.execute("SELECT id FROM mcp_tasks").fetchall():
        event_id = f"libtv:{task_id}"
        if db.execute("SELECT 1 FROM events WHERE id = ?", (event_id,)).fetchone():
            with db:
                db.execute("DELETE FROM mcp_tasks WHERE id = ?", (task_id,))
            continue
        try:
            result = api.call("task_status", {"project_id": project_id, "task_id": task_id})
            if result.get("task_id") != task_id or result.get("projectId", project_id) != project_id:
                raise RuntimeError("LibTV MCP 回执与登记的任务不一致。")
        except RuntimeError:
            unavailable += 1
            continue
        status = result.get("status")
        if status in TERMINAL_MCP_STATES:
            with db:
                count += enqueue(db, event_id, {
                    "source": "LibTV", "type": "mcp_task_result", "project_id": project_id, "task_id": task_id,
                    "task_kind": result.get("taskKind"), "node_id": result.get("subjectNodeId") or result.get("nodeId"),
                    "status": status, "observed_at": iso_time(now),
                }, now)
                db.execute("DELETE FROM mcp_tasks WHERE id = ?", (task_id,))
    with db:
        set_state(db, "libtv_mcp", {"checked_at": iso_time(now), "status": "error" if unavailable else "ready",
                                    "unavailable_tasks": unavailable})
    return count


def run(project, config, executable):
    import msvcrt

    from feishu_review_mcp import FEISHU, Feishu, load_credentials

    record = project_record(project)
    if (record.get("series_review") or {}).get("listener_enabled") is False:
        raise ValueError("本项目已关闭监听，请按需查收审阅意见。")
    project_id = record["libtv_project_id"]
    credentials = load_credentials(config)
    lock_path = state_path(project).with_suffix(".lock")
    lock_path.parent.mkdir(exist_ok=True)
    with lock_path.open("a+b") as lock:
        lock.seek(0)
        try:
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError:
            raise RuntimeError("该项目的监听进程已在运行。") from None
        with closing(database(project)) as db, httpx.Client(base_url=FEISHU, timeout=20, trust_env=False) as http:
            with db:
                set_state(db, "pid", os.getpid())
                set_state(db, "stop_requested", False)
                if state(db, "started_ms") is None:
                    started = now_ms()
                    set_state(db, "started_ms", started)
                    set_state(db, "feishu_start_ms", last_feishu_check(record, started))
            feishu = libtv = None
            due_feishu = due_libtv = refresh_auth = 0.0
            try:
                while not state(db, "stop_requested", False):
                    if (project_record(project).get("series_review") or {}).get("listener_enabled") is False:
                        break
                    if time.monotonic() >= due_feishu:
                        try:
                            if feishu is None or time.monotonic() >= refresh_auth:
                                feishu = Feishu(http, credentials)
                                refresh_auth = time.monotonic() + 3600
                            collect_feishu(db, feishu, now_ms(),(record.get("series_review") or {}).get("reviewer_id"))
                        except (RuntimeError, OSError, ValueError) as error:
                            feishu = None
                            with db:
                                set_state(db, "feishu", {"checked_at": iso_time(now_ms()), "status": "error",
                                                         "detail": str(error)})
                        due_feishu = time.monotonic() + FEISHU_INTERVAL
                    if time.monotonic() >= due_libtv:
                        try:
                            if libtv is None:
                                libtv = LibTV(executable, project, project_id)
                            collect_libtv(db, libtv, project, project_id, now_ms())
                        except (RuntimeError, OSError, ValueError) as error:
                            if libtv is not None:
                                libtv.close()
                            libtv = None
                            with db:
                                set_state(db, "libtv", {"checked_at": iso_time(now_ms()), "status": "error",
                                                        "detail": str(error)})
                        due_libtv = time.monotonic() + LIBTV_INTERVAL
                    time.sleep(1)
            finally:
                if libtv is not None:
                    libtv.close()
                with db:
                    set_state(db, "pid", None)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("run", "pending", "ack", "watch", "stop"))
    parser.add_argument("--project", type=Path, required=True)
    parser.add_argument("--config", type=Path)
    parser.add_argument("--codex", type=Path)
    parser.add_argument("--events", nargs="+")
    parser.add_argument("--task-id")
    args = parser.parse_args()
    project = args.project.resolve(strict=True)
    if not (project / "project.json").is_file():
        parser.error("请选择 ai-manga 项目。")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    if args.action == "run":
        if not args.config or not args.codex:
            parser.error("run 需要 --config 与 --codex。")
        run(project, args.config.resolve(strict=True), args.codex.resolve(strict=True))
    elif args.action == "pending":
        print(json.dumps(pending_events(project), ensure_ascii=False))
    elif args.action == "ack":
        print(json.dumps(acknowledge_events(project, args.events or []), ensure_ascii=False))
    elif args.action == "watch":
        if not args.task_id:
            parser.error("watch 需要 --task-id。")
        print(json.dumps(watch_libtv_task(project, args.task_id), ensure_ascii=False))
    elif state_path(project).is_file():
        with closing(database(project)) as db, db:
            set_state(db, "stop_requested", True)


if __name__ == "__main__":
    main()
