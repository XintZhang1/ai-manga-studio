"""Compile Seedance 2.5 direction locally and hand the official final to the canvas."""
import argparse
import re
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

import sd25_compiler
import sd25_take


def init(args):
    if args.platform == "KlingAI":
        import manga_legacy
        return manga_legacy.init(args)

    root = Path(args.project).resolve()
    if args.canvas and not re.fullmatch(r"[\da-fA-F]{32}", args.canvas):
        raise ValueError("请输入实际 LibTV 画布的 UUID。")
    if root.exists() and (not root.is_dir() or any(root.iterdir())):
        raise ValueError("已有项目请直接接续。新项目须使用空目录。")
    for folder in ("story", "assets", "characters", "references", "blender", "shots",
                   "handoffs", "returns", "edit", "delivery"):
        (root / folder).mkdir(parents=True, exist_ok=True)
    project = {
        "schema_version": 4, "plugin": "ai-manga-studio@3.0.0", "title": args.title,
        "platform": args.platform, "model": "star-video2.5", "format": "sd25-shot/1",
        "libtv_project_id": args.canvas, "allow_blockout": False, "resolution": "720p",
        "fps": 24, "require_director_prompt_approval": True, "production_stage": "sample",
        "sample_policy": {"status": "awaiting_user_confirmation", "resolution": "720p"},
        "created_at": datetime.now(timezone.utc).isoformat(),
    }
    if args.series:
        project["series_review"] = {"version": 1, "listener_enabled": False}
    sd25_compiler.save(root / "project.json", project)
    shutil.copyfile(sd25_compiler.SCHEMA, root / "shots/shot.schema.json")
    (root / "HANDOFF.md").write_text(
        f"# {args.title}\n\n按原剧本和已认可的分镜填写镜头 JSON。真实定妆与场景图分别绑定。"
        "对照官方教程编译一次，由官方 sd25-pe 定稿。建节点后将终稿发飞书，等导演明确批准。"
        "剪辑和接拍以导演选用的原片为准。\n", encoding="utf-8")
    print(root)


def main():
    for stream in (sys.stdout, sys.stderr):
        if hasattr(stream, "reconfigure"):
            stream.reconfigure(encoding="utf-8")
    parser = argparse.ArgumentParser(description="AI 漫剧导演工作台 3.0 · 本地编译、官方调优、无白模制作",
                                     epilog="既有项目与其他平台的命令见 legacy --help。")
    sub = parser.add_subparsers(dest="command", required=True)
    new = sub.add_parser("init", help="建立 720p 真人参考项目")
    new.add_argument("project")
    new.add_argument("--title", required=True)
    new.add_argument("--canvas", help="LibTV 项目 UUID")
    new.add_argument("--series", action="store_true")
    new.add_argument("--platform", choices=("LibTV", "KlingAI"), default="LibTV")
    new.set_defaults(func=init)
    sd25_compiler.register(sub)
    sd25_take.register(sub)
    if len(sys.argv) > 1:
        cmd = sys.argv[1]
        if cmd == "legacy" or (not cmd.startswith("-") and cmd not in sub.choices):
            if cmd == "legacy":
                del sys.argv[1]
            import manga_legacy
            return manga_legacy.main()
    args = parser.parse_args()
    try:
        args.func(args)
    except (ValueError, KeyError, OSError) as exc:
        parser.exit(1, f"ERROR: {exc}\n")


if __name__ == "__main__":
    main()
