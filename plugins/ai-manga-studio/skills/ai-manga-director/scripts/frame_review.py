"""Present every decoded source frame in order, then validate coverage independently of artistic judgment."""
import json
from collections import OrderedDict, deque
from contextlib import contextmanager
from io import BytesIO
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
import secrets
import threading
import time
from urllib.parse import urlsplit

import film_layout


def decode(movie):
    import av

    frames = []
    with av.open(str(movie)) as container:
        video = container.streams.video[0]
        rate = float(video.average_rate or video.guessed_rate)
        for index, frame in enumerate(container.decode(video)):
            pts = round(float(frame.time if frame.time is not None else index / rate) * 1000000)
            frames.append(pts)
        sound = bool(container.streams.audio)
    if not frames:
        raise ValueError("源文件没有可回放的画面")
    return frames, rate, sound


@contextmanager
def frame_reader(movie):
    """Serve long films without writing a full-resolution copy of every single frame."""
    import av

    with av.open(str(movie)) as media:
        stream = media.streams.video[0]
        decoder = iter(media.decode(stream))
        recent = OrderedDict()
        index = -1

        def get(wanted):
            nonlocal decoder, index
            if wanted in recent:
                return recent[wanted]
            if wanted <= index:
                media.seek(stream.start_time or 0, stream=stream)
                decoder, index = iter(media.decode(stream)), -1
            while index < wanted:
                frame = next(decoder)
                index += 1
            output = BytesIO()
            frame.to_image().save(output, "JPEG", quality=94)
            recent[wanted] = output.getvalue()
            if len(recent) > 12:
                recent.popitem(last=False)
            return recent[wanted]
        yield get


def verify(movie, record, frames=None, source_sha=None):
    if frames is None:
        frames, _, _ = decode(movie)
    if (record.get("format") != "sequential-playback-v1" or record.get("source_sha256") != (source_sha or film_layout.digest(movie))
            or record.get("frames") != len(frames) or record.get("status") != "playback_complete"):
        raise ValueError("需要同一版本回片从首帧到末帧的可见播放记录")
    history = record.get("displayed", [])
    if len(history) != len(frames):
        raise ValueError("逐帧回放记录缺帧")
    elapsed = -1
    for index, (entry, pts) in enumerate(zip(history, frames)):
        if (not isinstance(entry, list) or len(entry) != 3 or entry[:2] != [index, pts]
                or not isinstance(entry[2], int) or entry[2] <= elapsed or (index and entry[2] - elapsed < 12)):
            raise ValueError(f"第 {index} 帧缺失、乱序或未经单独呈现")
        elapsed = entry[2]
    return {"source_sha256": record["source_sha256"], "frames": len(frames), "first": 0,
            "last": len(frames) - 1, "source_pts_us": [frames[0], frames[-1]]}


def boundary_images(movie, clip, limit, tail):
    """Keep only native frames inside the actual edit range, in presentation order."""
    import av
    from PIL import Image, ImageOps

    images = deque(maxlen=limit)
    start = round(float(clip.get("in", 0)) * 1000000)
    end = round(float(clip["out"]) * 1000000)
    with av.open(str(movie)) as media:
        video = media.streams.video[0]
        origin = None
        for frame in media.decode(video):
            if frame.time is None:
                raise ValueError("接点源缺少可核对的帧时间")
            if origin is None:
                origin = frame.time
            pts = round((frame.time - origin) * 1000000)
            if pts >= end:
                break
            if pts >= start:
                images.append(ImageOps.pad(frame.to_image(), (96, 64), method=Image.Resampling.BOX))
                if not tail and len(images) == limit:
                    break
    return list(images)


def verify_joins(plan, base):
    """Verify complete playback of the real outgoing and incoming frames at each trim."""
    from PIL import ImageChops, ImageStat

    clips = plan.get("clips", [])
    joins = plan.get("join_reviews", [])
    if not clips or len(joins) != len(clips) - 1:
        raise ValueError("每个实际剪接点都须有一份连续回放记录")
    result = []
    for left, right, join in zip(clips, clips[1:], joins):
        left_file, right_file = [(base / c["file"]).resolve(strict=True) for c in (left, right)]
        hashes = [film_layout.digest(f) for f in (left_file, right_file)]
        if [join.get("left_sha256"), join.get("right_sha256")] != hashes:
            raise ValueError("接点来源次序或回片版本与剪辑单不符")
        trims = [[round(float(c.get("in",0))*1000000),round(float(c["out"])*1000000)] for c in (left,right)]
        if join.get("trim_us") != trims:
            raise ValueError("接点回放所登记的裁切范围与剪辑单不符")
        window = (base / join["file"]).resolve(strict=True)
        record = film_layout.read(base / join["frame_playback"])
        played = verify(window, record)
        split, count = join.get("cut_frame"), played["frames"]
        if type(split) is not int or not 1 < split < count - 1:
            raise ValueError("接点回放须包含切换前后连续的动作画格")
        expected = boundary_images(left_file, left, split, True) + boundary_images(right_file, right, count-split, False)
        actual = boundary_images(window, {"out": (played["source_pts_us"][1]+1000000)/1000000}, count, False)
        if len(expected) != count or len(actual) != count:
            raise ValueError("接点窗口超出实际裁切区间")
        for index, (native, shown) in enumerate(zip(expected, actual)):
            if max(ImageStat.Stat(ImageChops.difference(native, shown)).mean) > 4:
                raise ValueError(f"接点窗口第 {index} 帧不属于剪辑单对应的连续原画面")
        result.append({**played, "cut_frame": split, "left_sha256": hashes[0], "right_sha256": hashes[1],"trim_us":trims})
    return result


def command(args):
    from shot_preflight import save_receipt

    movie = Path(args.file).resolve(strict=True)
    output = Path(args.out).resolve()
    if movie == output or output.suffix.lower() != ".json":
        raise ValueError("回放记录须单独存为 JSON")
    key = secrets.token_urlsafe(24)
    with frame_reader(movie) as picture:
        pts, fps, sound = decode(movie)
        count = len(pts)
        record = {"format": "sequential-playback-v1", "source": movie.name, "source_sha256": film_layout.digest(movie),
                  "frames": count, "fps": fps, "has_audio": sound, "displayed": [], "status": "in_progress"}
        tickets = {}
        lock = threading.Lock()
        opened = time.monotonic()
        journal = output.with_suffix(output.suffix + ".displayed")
        if journal.exists() and not output.exists():
            raise ValueError("已有未结束的播放记录缺少来源凭据，请另选输出名")
        if output.exists():
            saved = film_layout.read(output)
            if saved.get("source_sha256") != record["source_sha256"] or saved.get("format") != record["format"]:
                raise ValueError("已有回放记录属于另一版本，请另存")
            log = saved.get("displayed", [])
            if journal.exists():
                with journal.open(encoding="ascii") as stream:
                    for line in stream:
                        if line.endswith("\n"):
                            event = json.loads(line)
                            if event[0] >= len(log): log.append(event)
            if (len(log) > count or any(not isinstance(e, list) or len(e) != 3 or e[:2] != [i, pts[i]]
                                      or not isinstance(e[2], int) or e[2] <= (log[i-1][2] if i else -1)
                                      for i, e in enumerate(log))):
                raise ValueError("已有回放记录不连续")
            record["displayed"] = log
            if log:
                opened -= (log[-1][2] + 1) / 1000
            if len(log) == count:
                record["status"] = "playback_complete"
        save_receipt(output, record)
        journal.unlink(missing_ok=True)
        html = (Path(__file__).parent / "frame_review.html").read_bytes()

        class Handler(BaseHTTPRequestHandler):
            def reply(self, code, data, kind):
                self.send_response(code)
                self.send_header("Content-Type", kind)
                self.send_header("Content-Length", str(len(data)))
                self.send_header("Cache-Control", "no-store")
                self.end_headers()
                self.wfile.write(data)

            def path_in_session(self):
                path = urlsplit(self.path).path
                prefix = "/" + key + "/"
                return path[len(prefix):] if path.startswith(prefix) else None

            def do_GET(self):
                route = self.path_in_session()
                if route == "":
                    return self.reply(200, html, "text/html; charset=utf-8")
                if route == "info":
                    data = {"name": movie.name, "count": count, "fps": fps, "pts": pts, "done": len(record["displayed"])}
                    return self.reply(200, json.dumps(data, ensure_ascii=False).encode(), "application/json")
                if route == "source":
                    size = movie.stat().st_size
                    first, last = 0, size-1
                    requested = self.headers.get("Range")
                    if requested:
                        import re
                        span = re.fullmatch(r"bytes=(\d+)-(\d*)", requested)
                        if not span: return self.reply(416, b"", "text/plain")
                        first = int(span[1])
                        last = min(size-1, int(span[2])) if span[2] else size-1
                        if first > last: return self.reply(416, b"", "text/plain")
                    self.send_response(206 if requested else 200)
                    self.send_header("Content-Type", "video/quicktime" if movie.suffix.lower() == ".mov" else "video/mp4")
                    self.send_header("Accept-Ranges", "bytes")
                    if requested: self.send_header("Content-Range", f"bytes {first}-{last}/{size}")
                    length = last-first+1
                    self.send_header("Content-Length", str(length))
                    self.end_headers()
                    with movie.open("rb") as stream:
                        stream.seek(first)
                        while length:
                            block = stream.read(min(length,65536))
                            if not block: break
                            try: self.wfile.write(block)
                            except (BrokenPipeError,ConnectionResetError): break
                            length -= len(block)
                    return
                if route and route.startswith("frame/") and route[6:].isdigit():
                    i = int(route[6:])
                    with lock:
                        if not 0 <= i < count or i > len(record["displayed"]):
                            return self.reply(409, b"frame gap", "text/plain")
                        token = secrets.token_urlsafe(16)
                        tickets[i] = (token, time.monotonic())
                        image = picture(i)
                    self.send_response(200)
                    self.send_header("Content-Type", "image/jpeg")
                    self.send_header("Content-Length", str(len(image)))
                    self.send_header("X-Frame", token)
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()
                    self.wfile.write(image)
                    return
                self.reply(404, b"", "text/plain")

            def do_POST(self):
                if self.path_in_session() != "display":
                    return self.reply(404, b"", "text/plain")
                try:
                    size = int(self.headers.get("Content-Length", "0"))
                    if not 1 <= size <= 1024:
                        raise ValueError("size")
                    data = json.loads(self.rfile.read(size))
                    i = data["index"]
                    with lock:
                        ticket, issued = tickets.pop(i, (None, 0))
                        if (type(i) is not int or not ticket or not secrets.compare_digest(ticket, data["ticket"])
                                or data.get("visible") is not True or i > len(record["displayed"])
                                or time.monotonic() - issued < .012):
                            return self.reply(409, b"frame was not presented", "text/plain")
                        if i == len(record["displayed"]):
                            entry = [i, pts[i], round((time.monotonic()-opened)*1000)]
                            with journal.open("a", encoding="ascii") as log:
                                log.write(json.dumps(entry) + "\n")
                            record["displayed"].append(entry)
                            if i == count - 1:
                                record["status"] = "playback_complete"
                                save_receipt(output, record)
                                journal.unlink(missing_ok=True)
                except (KeyError, TypeError, ValueError):
                    return self.reply(400, b"invalid display", "text/plain")
                self.reply(200, b"ok", "text/plain")

            def log_message(self, *_):
                pass

        with ThreadingHTTPServer(("127.0.0.1", args.port), Handler) as server:
            url = f"http://127.0.0.1:{server.server_port}/{key}/"
            if args.session:
                save_receipt(Path(args.session), {"url": url, "file": str(movie), "frames": count})
            print(url, flush=True)
            server.serve_forever()

