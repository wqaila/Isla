"""
本机 Flask 服务:接收板端 / 模拟器上传的 IMU 数据,落盘 JSON,提供查询 API 与 Web 页面。

为什么用 JSON 文件而不是 SQLite?
- 任务卡"当堂验证"要求"对照采集值、VPS 原始记录和页面变化",
  JSON 文件可以直接记事本打开核对,排错更直观。
- 演示规模下(每秒几条)完全够用,真上量再换 SQLite 即可。

启动:
    pip install -r requirements.txt
    python app.py

浏览器打开 http://127.0.0.1:8000/
"""

from __future__ import annotations
import json
import os
import time
import uuid
from collections import deque
from pathlib import Path
from threading import Lock, RLock

from flask import Flask, jsonify, render_template, request, send_file

import nlq      # 第 4 周:自然语言查询的意图解析(规则式,可离线运行)
import vision   # 第 8 周:视觉基线(画面可用性/遮挡识别,启发式)
import inquiry  # 第 9 周:视觉事件触发主动询问(确认/忽略/冷却)
import sources  # 第 10 周:多源观测状态(采集/观测/接收时间分离)
import context  # 第 11 周:多源证据上下文(原始观测/派生状态/交互决策)
import preferences  # 第 12 周:用户纠错影响后续提醒(显式偏好/去重/版本回退)
import runtime as runtime_map  # 第 13 周:运行位置清单与能力路由
import offline  # 第 14 周:离线队列与补传状态
import chaos    # 第 15 周:异常序列注入与去重/过期/取消联调
import usertest  # 第 16 周:体验测试记录与指标(不补造参与者)
import migration  # 第 17 周:模块迁移、前后对照与发布索引
import acceptance  # 第 18 周:现场验收、证据类型与未完成能力

BASE_DIR = Path(__file__).resolve().parent
DATA_FILE = BASE_DIR / "data.json"
TASK_FILE = BASE_DIR / "tasks.json"
MAX_RECORDS = 5000  # 内存里最多保留这么多,旧的落盘但不再驻留
MAX_TASKS = 200     # 内存里保留的任务数
TASK_TIMEOUT_MS = 15000   # 任务超时时间:15 秒内没完成算超时

# ---------- 第 7/8 周:按需图像 ----------
IMAGE_DIR = BASE_DIR / "images"          # JPEG 落盘目录
IMAGE_FILE = BASE_DIR / "images.jsonl"   # 图像元数据(关联 request_id/采集时间/视觉结果/反馈)
MAX_IMAGES = 60                          # 保留上限(超过删最旧的文件),保证"最少保留"且不无限占盘
MAX_IMAGE_BYTES = 2 * 1024 * 1024        # 单张上限 2MB,异常大的直接拒,避免误传撑爆内存

app = Flask(__name__, static_folder="static", template_folder="templates")

_lock = Lock()
_records: deque[dict] = deque(maxlen=MAX_RECORDS)

# ---------- 采集任务(第 2 周:Web 远程采集指令) ----------
# 注意:必须用 RLock(可重入锁),因为 _persist_tasks() 内部也会获取该锁,
# 若用普通 Lock,在持有锁时调用 _persist_tasks() 会死锁。
_task_lock = RLock()
_tasks: dict[str, dict] = {}     # request_id -> task

# 第 7/8 周:图像元数据。images.jsonl 里每条:
#   image_id, request_id, group_id, device_id, ts_ms(板端采集时刻),
#   received_at_ms(服务端收到时刻), w, h, size, source(capture/replay),
#   task_status(收到图时任务状态), late(迟到/取消后的图), vision(第8周判定), feedback(人工纠错)
_image_lock = RLock()
_images: dict[str, dict] = {}    # image_id -> meta


def _persist_images():
    """图像元数据落盘(最近 MAX_IMAGES 条),便于重开核对。"""
    try:
        with _image_lock:
            items = sorted(_images.values(), key=lambda x: x["received_at_ms"])[-MAX_IMAGES:]
        with IMAGE_FILE.open("w", encoding="utf-8") as f:
            for it in items:
                f.write(json.dumps(it, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[server] persist images failed: {e}")


def _load_images():
    if not IMAGE_FILE.exists():
        return
    try:
        with IMAGE_FILE.open("r", encoding="utf-8") as f:
            for line in f:
                line = line.strip()
                if not line:
                    continue
                try:
                    it = json.loads(line)
                    if it.get("image_id"):
                        _images[it["image_id"]] = it
                except json.JSONDecodeError:
                    continue
        print(f"[server] loaded {len(_images)} image records")
    except Exception as e:
        print(f"[server] load images failed: {e}")


def _prune_images():
    """超过 MAX_IMAGES 时删最旧的 JPEG 文件(元数据仍可留在文件里做核对)。"""
    try:
        with _image_lock:
            if len(_images) <= MAX_IMAGES:
                return
            old = sorted(_images.values(), key=lambda x: x["received_at_ms"])[:-MAX_IMAGES]
            for it in old:
                p = IMAGE_DIR / it["image_id"]
                try:
                    p.unlink(missing_ok=True)
                except Exception:
                    pass
            for it in old:
                _images.pop(it["image_id"], None)
    except Exception as e:
        print(f"[server] prune images failed: {e}")


def _persist_tasks():
    """任务落盘,便于重启后回看(仅保留最近 MAX_TASKS 条)。"""
    try:
        with _task_lock:
            items = sorted(_tasks.values(), key=lambda t: t["created_at_ms"])[-MAX_TASKS:]
        with TASK_FILE.open("w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[server] persist tasks failed: {e}")


def _load_tasks():
    if not TASK_FILE.exists():
        return
    try:
        with TASK_FILE.open("r", encoding="utf-8") as f:
            items = json.load(f)
        with _task_lock:
            for t in items:
                rid = t.get("request_id")
                if rid:
                    _tasks[rid] = t
        print(f"[server] loaded {len(_tasks)} tasks from {TASK_FILE}")
    except Exception as e:
        print(f"[server] load tasks failed: {e}")


def _refresh_task_status(task: dict) -> dict:
    """按时间动态刷新任务状态(超时判定)。调用方需持有 _task_lock。"""
    if task["status"] in ("pending", "received"):
        age = int(time.time() * 1000) - task["created_at_ms"]
        if age > TASK_TIMEOUT_MS:
            task["status"] = "timeout"
            task["timeout_at_ms"] = int(time.time() * 1000)
    return task


def _tail_lines(path: Path, n: int, chunk_size: int = 65536) -> list[str]:
    """只读文件最后 n 行(从尾部倒序块读)。

    data.json 是按行追加的,体积只会增长;全量解析会让重启越来越慢。
    内存里本来就只保留最近 MAX_RECORDS 条,所以启动时读尾部就够了。
    """
    with path.open("rb") as f:
        f.seek(0, os.SEEK_END)
        end = f.tell()
        buf = b""
        lines: list[bytes] = []
        while end > 0 and len(lines) <= n:
            step = min(chunk_size, end)
            end -= step
            f.seek(end)
            buf = f.read(step) + buf
            lines = buf.split(b"\n")
        # 最左侧一行可能被块边界截断,取末尾 n 行即可避开
        return [l.decode("utf-8", "replace").rstrip("\r\n") for l in lines if l.strip()][-n:]


def _rotate_if_big(path: Path, max_bytes: int, label: str) -> None:
    """文件超过 max_bytes 时按时间戳轮转,旧文件保留(任务卡要求能手开核对)。"""
    try:
        if not path.exists() or path.stat().st_size < max_bytes:
            return
        stamp = time.strftime("%Y%m%d-%H%M%S")
        rotated = path.with_name(f"{path.stem}.{stamp}{path.suffix}")
        path.rename(rotated)
        print(f"[server] {label} rotated -> {rotated.name}")
    except Exception as e:
        print(f"[server] rotate {label} failed: {e}")


DATA_MAX_BYTES = 50 * 1024 * 1024      # data.json 50MB 轮转
VOICE_LOG_MAX_BYTES = 2 * 1024 * 1024  # voice_log.jsonl 2MB 轮转


def _load_existing():
    if not DATA_FILE.exists():
        return
    try:
        # 只读尾部 MAX_RECORDS 行:文件长期运行后会很大,全量解析拖慢重启
        lines = _tail_lines(DATA_FILE, MAX_RECORDS)
        n = 0
        for line in lines:
            line = line.strip()
            if not line:
                continue
            try:
                _records.append(json.loads(line))
                n += 1
            except json.JSONDecodeError:
                continue
        print(f"[server] loaded {n} recent records (tail of {DATA_FILE.name})")
    except Exception as e:
        print(f"[server] load existing data failed: {e}")


def _append_to_disk(record: dict):
    _rotate_if_big(DATA_FILE, DATA_MAX_BYTES, "data.json")
    with DATA_FILE.open("a", encoding="utf-8") as f:
        f.write(json.dumps(record, ensure_ascii=False) + "\n")


@app.after_request
def _no_cache_static(resp):
    """开发阶段:静态资源禁用缓存。

    否则改完 JS/CSS 后页面仍用旧文件(必须 Ctrl+F5 才生效),
    表现为"改了配置但刷新频率/点数没变"。
    """
    if request.path.startswith("/static"):
        resp.headers["Cache-Control"] = "no-store, must-revalidate"
    return resp


@app.get("/")
def index():
    return render_template("index.html")


@app.post("/api/data")
def receive_data():
    """板端 / 模拟器把 JSON POST 过来。

    若带 request_id,说明是响应某个采集任务,会顺带把任务标记为 completed。
    """
    if not request.is_json:
        return jsonify({"ok": False, "error": "Content-Type must be application/json"}), 400
    try:
        data = request.get_json(force=True, silent=False)
    except Exception as e:
        return jsonify({"ok": False, "error": f"invalid json: {e}"}), 400

    # 标准化字段(没有就填空)
    record = {
        "received_at_ms": int(time.time() * 1000),
        "group_id": str(data.get("group_id", "unknown")),
        "device_id": str(data.get("device_id", "unknown")),
        "ts_ms": data.get("ts_ms"),
        "status": str(data.get("status", "ok")),
        "data": {k: v for k, v in data.items()
                 if k not in ("group_id", "device_id", "ts_ms", "status")},
    }

    with _lock:
        _records.append(record)
        try:
            _append_to_disk(record)
        except Exception as e:
            print(f"[server] persist failed: {e}")

    # 第 10 周:把这条上报拆成"运动"与"网络"两个独立来源记录 ——
    # 它们的观测时刻可能不同(网络 RSSI 是此刻的,运动样本可能是早一点的),
    # 分开记录才能避免把旧数据当成当前状态。
    d = record.get("data") or {}
    obs_ms = record.get("ts_ms") if record.get("ts_ms") is not None else record["received_at_ms"]
    # 运动源:status=simulated 用 not_attempted 语义更诚实,但真实板子 status=ok
    motion_status = "ok" if record.get("status") == "ok" else "failed"
    try:
        sources.record(source="motion", group_id=record["group_id"], device_id=record["device_id"],
                       status=motion_status, collected_at_ms=obs_ms, observed_at_ms=obs_ms,
                       raw={"acc_x": d.get("acc_x"), "acc_y": d.get("acc_y"),
                            "acc_z": d.get("acc_z"), "n_samples": d.get("n_samples"),
                            "sensor": d.get("sensor"), "up_status": record.get("status")},
                       note=f"IMU 上报(status={record.get('status')})")
    except Exception as e:
        print(f"[sources] motion record failed: {e}")
    if d.get("rssi") is not None:
        try:
            sources.record(source="network", group_id=record["group_id"], device_id=record["device_id"],
                           status="ok", collected_at_ms=record["received_at_ms"],
                           observed_at_ms=record["received_at_ms"],
                           raw={"rssi": d.get("rssi"), "ssid": d.get("ssid")},
                           note="WiFi RSSI 随数据上报,观测时刻为服务端收到时刻")
        except Exception as e:
            print(f"[sources] network record failed: {e}")

    # ---- 如果这条数据是某个采集任务的响应,标记任务完成 ----
    req_id = data.get("request_id")
    if req_id:
        matched = False
        late = False
        with _task_lock:
            task = _tasks.get(str(req_id))
            if task:
                if task.get("cancelled"):
                    # 第 6 周:取消之后才上传的数据属于"迟到结果" ——
                    # 数据本身保留(它是真实采样),但任务状态绝不回退,
                    # 也不会被算作"这次采集成功"(取消后迟到结果不触发动作)。
                    task["late_ack"] = True
                    task["note"] = (task.get("note") or "") + "[late data 已忽略]"
                    late = True
                else:
                    task["status"] = "completed"
                    task["completed_at_ms"] = record["received_at_ms"]
                    task["elapsed_ms"] = record["received_at_ms"] - task["created_at_ms"]
                    task["record_index"] = len(_records) - 1
                    matched = True
        # 注意:持久化必须放在锁块之外,避免与 _persist_tasks 内部的加锁冲突
        if matched:
            _persist_tasks()
            print(f"[task] {req_id} completed in {task['elapsed_ms']} ms")
        elif late:
            _persist_tasks()
            print(f"[task] {req_id} LATE data after cancel (ignored)")

    return jsonify({"ok": True, "count": len(_records)})


@app.get("/api/latest")
def latest():
    """某分组最新一条;不传 group_id 就返回最近的任意一条。"""
    group_id = request.args.get("group_id", "").strip()
    with _lock:
        snapshot = list(_records)[::-1]  # 倒序查找
    target = None
    for r in snapshot:
        if not group_id or r.get("group_id") == group_id:
            target = r
            break
    if target is None:
        return jsonify({"ok": True, "record": None, "msg": "no data for this group"}), 200
    return jsonify({"ok": True, "record": target})


@app.get("/api/history")
def history():
    """历史记录查询。

    兼容原有参数(limit),新增 since_ms 时间范围过滤。
    since_ms: 只返回 received_at_ms >= since_ms 的记录(用于"最近1分钟/5分钟"等)
    """
    group_id = request.args.get("group_id", "").strip()
    try:
        limit = int(request.args.get("limit", 60))
    except ValueError:
        limit = 60
    limit = max(1, min(limit, 5000))

    since_ms = request.args.get("since_ms", "").strip()
    since = None
    if since_ms:
        try:
            since = int(float(since_ms))
        except ValueError:
            since = None

    with _lock:
        snapshot = [
            r for r in _records
            if (not group_id or r.get("group_id") == group_id)
            and (since is None or int(r.get("received_at_ms") or 0) >= since)
        ]
    total_matched = len(snapshot)
    # 数据量大时只取末尾 limit 条,避免一次返回过多
    truncated = total_matched > limit
    snapshot = snapshot[-limit:]
    return jsonify({
        "ok": True,
        "records": snapshot,
        "count": len(snapshot),
        "total_matched": total_matched,
        "truncated": truncated,
    })


def _flatten(record: dict) -> dict:
    """把嵌套的 record 拍平,便于统计和导出。"""
    d = record.get("data") or {}
    return {
        "received_at_ms": record.get("received_at_ms"),
        "ts_ms": record.get("ts_ms"),
        "group_id": record.get("group_id"),
        "device_id": record.get("device_id"),
        "status": record.get("status"),
        # 响应采集任务时板端会把 request_id 放在 data 里,顶层也可能有
        # (第 2 周验收要点:新观测必须能追溯到是哪次采集请求产生的)
        "request_id": record.get("request_id") or d.get("request_id"),
        "acc_x": d.get("acc_x"),
        "acc_y": d.get("acc_y"),
        "acc_z": d.get("acc_z"),
        "acc_x_g": d.get("acc_x_g"),
        "acc_y_g": d.get("acc_y_g"),
        "acc_z_g": d.get("acc_z_g"),
        "rssi": d.get("rssi"),
        "sensor": d.get("sensor"),
        "uptime_s": d.get("uptime_s"),
        "n_samples": d.get("n_samples"),
    }


def _filter_rows(group_id: str = "", since_ms: int | None = None) -> list[dict]:
    """按 group_id / 时间下界过滤内存记录。

    抽出来是为了让第 4 周的 `/api/nlq` 与 `/api/stats` 用同一套过滤口径,
    避免"页面统计"和"问一句话得到的统计"对不上。
    """
    with _lock:
        return [
            r for r in _records
            if (not group_id or r.get("group_id") == group_id)
            and (since_ms is None or int(r.get("received_at_ms") or 0) >= since_ms)
        ]


def _describe_all(rows: list[dict]) -> dict:
    """对一批记录算 X/Y/Z/合加速度/RSSI 的统计量 + 采样质量。"""
    def series_of(key):
        vals = []
        for r in rows:
            v = (r.get("data") or {}).get(key)
            try:
                fv = float(v)
            except (TypeError, ValueError):
                continue
            vals.append(fv)
        return vals

    def describe(vals):
        if not vals:
            return None
        n = len(vals)
        mean = sum(vals) / n
        var = sum((v - mean) ** 2 for v in vals) / n
        return {
            "count": n,
            "min": min(vals),
            "max": max(vals),
            "avg": mean,
            "std": var ** 0.5,
            "peak_to_peak": max(vals) - min(vals),
        }

    ax, ay, az = series_of("acc_x"), series_of("acc_y"), series_of("acc_z")
    # 合加速度:按同一时刻的三轴合成
    mags = []
    for r in rows:
        d = r.get("data") or {}
        try:
            x, y, z = float(d.get("acc_x")), float(d.get("acc_y")), float(d.get("acc_z"))
        except (TypeError, ValueError):
            continue
        mags.append((x * x + y * y + z * z) ** 0.5)

    rssi = series_of("rssi")

    # ---- 采样质量 ----
    recv = sorted(int(r.get("received_at_ms") or 0) for r in rows)
    quality = {
        "record_count": len(rows),
        "duration_s": round((recv[-1] - recv[0]) / 1000.0, 2) if len(recv) > 1 else 0,
        "actual_hz": None,
        "expected_hz": 5.0,          # 板端设计为 200ms 一条(5Hz)
        "gap_count": 0,
        "max_gap_ms": 0,
        "duplicate_ts": 0,
        "out_of_order": 0,
        "score": None,               # 0~100 数据质量分
    }
    if len(recv) > 1:
        span_s = (recv[-1] - recv[0]) / 1000.0
        quality["actual_hz"] = round((len(recv) - 1) / span_s, 3) if span_s > 0 else None
        gaps = [recv[i] - recv[i - 1] for i in range(1, len(recv))]
        # 超过 3 倍预期间隔算一次丢包
        quality["gap_count"] = sum(1 for g in gaps if g > 3000)
        quality["max_gap_ms"] = max(gaps)
        quality["out_of_order"] = sum(1 for g in gaps if g < 0)

        ts_list = [r.get("ts_ms") for r in rows if r.get("ts_ms") is not None]
        quality["duplicate_ts"] = len(ts_list) - len(set(ts_list))

        # 质量分:按"断流"计分,而不是拿吞吐对比理论频率。
        # 板端是"采样 20Hz + 每 200ms 上传一次",HTTP 往返 100~600ms 属正常,
        # 实际稳定在 3.5~4.5Hz 是设计使然,不该被判成丢数据;
        # 真正的问题是"长时间没有新记录"(断流/离线),按缺口的超出部分扣分。
        long_gaps = [g for g in gaps if g > 1000]          # 超过 1 秒算一次断流
        lost_ms = sum(g - 200 for g in long_gaps)          # 超出正常周期的部分
        span_ms = max(1.0, span_s * 1000.0)
        ratio = 1.0 - lost_ms / span_ms
        quality["score"] = int(max(0, min(100, round(ratio * 100))))

    return {
        "ok": True,
        "acc_x": describe(ax),
        "acc_y": describe(ay),
        "acc_z": describe(az),
        "acc_magnitude": describe(mags),
        "rssi": describe(rssi),
        "quality": quality,
    }


_stats_cache: dict = {"key": None, "result": None}


@app.get("/api/stats")
def stats():
    """对选定时间范围内的数据做统计。

    返回 X/Y/Z 与合加速度的 max/min/avg/std/peak_to_peak,以及采样质量指标。

    缓存:key = (分组, 起始时间, 记录数, 最新一条时间戳) —— 数据没变就直接复用,
    前端每 500ms 轮询也不会反复全量重算(5000 条时一次约 10ms)。
    """
    group_id = request.args.get("group_id", "").strip()
    since_ms = request.args.get("since_ms", "").strip()
    since = None
    if since_ms:
        try:
            since = int(float(since_ms))
        except ValueError:
            since = None

    with _lock:
        count = len(_records)
        last_ts = _records[-1].get("received_at_ms") if _records else None
    key = (group_id, since, count, last_ts)
    if _stats_cache["key"] == key and _stats_cache["result"] is not None:
        return jsonify(_stats_cache["result"])

    rows = _filter_rows(group_id, since)
    result = _describe_all(rows)
    result["group_id"] = group_id or None
    result["since_ms"] = since
    _stats_cache["key"] = key
    _stats_cache["result"] = result
    return jsonify(result)


@app.get("/api/export.csv")
def export_csv():
    """导出 CSV。字段与提示词要求一致,并保留 data 里的其他字段。"""
    import csv
    import io

    group_id = request.args.get("group_id", "").strip()
    since_ms = request.args.get("since_ms", "").strip()
    try:
        limit = int(request.args.get("limit", 5000))
    except ValueError:
        limit = 5000
    limit = max(1, min(limit, 20000))

    since = None
    if since_ms:
        try:
            since = int(float(since_ms))
        except ValueError:
            since = None

    with _lock:
        rows = [
            r for r in _records
            if (not group_id or r.get("group_id") == group_id)
            and (since is None or int(r.get("received_at_ms") or 0) >= since)
        ]
    rows = rows[-limit:]

    # 固定列 + data 里的额外列
    base_cols = ["timestamp", "received_at_ms", "device_id", "group_id",
                 "acc_x", "acc_y", "acc_z", "acc_x_g", "acc_y_g", "acc_z_g",
                 "rssi", "sensor", "uptime_s", "status"]
    extra_cols: list[str] = []
    for r in rows:
        for k in (r.get("data") or {}):
            if k not in base_cols and k not in extra_cols:
                extra_cols.append(k)
    cols = base_cols + extra_cols

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(cols)
    for r in rows:
        flat = _flatten(r)
        d = r.get("data") or {}
        row = []
        for c in cols:
            if c == "timestamp":
                ts = r.get("received_at_ms")
                row.append(time.strftime("%Y-%m-%d %H:%M:%S", time.localtime(ts / 1000.0)) if ts else "")
            elif c in flat:
                row.append(flat.get(c))
            else:
                row.append(d.get(c))
        writer.writerow(row)

    from flask import Response
    fname = f"imu_{group_id or 'all'}_{time.strftime('%Y%m%d_%H%M%S')}.csv"
    return Response(
        "\ufeff" + buf.getvalue(),   # BOM:Excel 打开中文不乱码
        mimetype="text/csv; charset=utf-8",
        headers={"Content-Disposition": f"attachment; filename={fname}"},
    )


@app.get("/api/groups")
def groups():
    with _lock:
        snapshot = list(_records)
    info: dict[str, dict] = {}
    for r in snapshot:
        g = r.get("group_id", "unknown")
        d = r.get("device_id", "unknown")
        info.setdefault(g, {"group_id": g, "devices": set(), "count": 0, "last_seen_ms": 0})
        info[g]["devices"].add(d)
        info[g]["count"] += 1
        if r.get("received_at_ms", 0) > info[g]["last_seen_ms"]:
            info[g]["last_seen_ms"] = r["received_at_ms"]
    for g in info.values():
        g["devices"] = sorted(g["devices"])
    return jsonify({"ok": True, "groups": sorted(info.values(), key=lambda x: x["group_id"])})


@app.get("/api/health")
def health():
    return jsonify({"ok": True, "time_ms": int(time.time() * 1000), "count": len(_records)})


# ============================================================
#  第 2 周:Web 远程采集指令与执行结果反馈
#  流程:Web 创建任务 → 板端拉命令 → 板端采集并回执 → 状态完成/超时
# ============================================================

def _new_task(group_id: str, device_id: str, action: str, channel: str = "") -> dict:
    """创建一个任务并落盘。

    抽成独立函数,是为了让第 4 周的 `/api/nlq` 能复用同一套创建逻辑,
    保证「点按钮」和「说一句话」走的是完全相同的代码路径。
    channel: "text" / "voice" —— 记录任务从哪个交互入口来(第 5 周)。
    """
    now = int(time.time() * 1000)
    request_id = f"req-{now}-{uuid.uuid4().hex[:6]}"
    task = {
        "request_id": request_id,
        "group_id": group_id,
        "device_id": device_id,
        "action": action,
        "status": "pending",        # pending → received → completed / failed / timeout / cancelled
        "created_at_ms": now,
        "dispatched_at_ms": None,   # 板端拉走命令的时间
        "received_at_ms": None,     # 板端回执"已接收"
        "completed_at_ms": None,
        "elapsed_ms": None,
        "record_index": None,       # 对应 data.json 里的记录序号
        "cancelled": False,         # 第 6 周:用户中途取消
        "cancelled_at_ms": None,
        "late_ack": False,          # 第 6 周:取消之后才到的回执(迟到结果,已忽略)
        "channel": channel,         # 第 5 周:text / voice —— 这个任务从哪个入口来
        "note": "",
    }
    with _task_lock:
        _tasks[request_id] = task
        # 清理过旧的任务,避免无限增长
        if len(_tasks) > MAX_TASKS:
            for rid in sorted(_tasks, key=lambda k: _tasks[k]["created_at_ms"])[:len(_tasks) - MAX_TASKS]:
                _tasks.pop(rid, None)
    _persist_tasks()
    print(f"[task] created {request_id} for {device_id} (group={group_id}, action={action})")
    return task


def _resolve_device_id(group_id: str, device_id: str = "") -> str:
    """没指定设备时,取该组最近上报过的那个设备。"""
    device_id = (device_id or "").strip()
    if device_id:
        return device_id
    with _lock:
        for r in reversed(_records):
            if r.get("group_id") == group_id:
                return str(r.get("device_id", ""))
    return ""


# ============================================================
#  第 4 周:自然语言查询与请求采集
#
#  分工:`nlq.py` 只负责"听懂这句话",这里负责"真的去查 / 真的下发任务"。
#    - 查询类(latest/stats/count/device_status/events)直接读内存记录,纯本地;
#    - 动作类(sample/pause/resume)复用第 2 周的任务通道 `_new_task()`,
#      所以"说一句话"和"点按钮"走的是同一条代码路径,结果可以互相对照。
#    - 板端不在线时,动作类会如实超时,绝不把"已下发"说成"已采集成功"。
# ============================================================
NLQ_WAIT_MS = 12000     # 动作类最长等待板端回执的时间(略小于任务超时 15s)
ONLINE_AGE_MS = 10000   # 最后一条数据距今小于这个值才算"在线"

_METRIC_KEY = {"x": "acc_x", "y": "acc_y", "z": "acc_z", "mag": "acc_magnitude"}
_METRIC_CN2 = {"x": "X 轴", "y": "Y 轴", "z": "Z 轴", "mag": "合加速度"}
_AGG_CN2 = {
    "max": "最大值", "min": "最小值", "avg": "平均值",
    "std": "标准差", "peak_to_peak": "峰峰值",
}


def _default_group_id() -> str:
    """没指定组时,用最近一条上报记录的组。"""
    with _lock:
        for r in reversed(_records):
            if r.get("group_id"):
                return str(r["group_id"])
    return ""


def _human_ago(ms) -> str:
    if not ms:
        return "未知"
    d = int(time.time() * 1000) - int(ms)
    d = max(d, 0)
    if d < 1000:
        return f"{d} 毫秒前"
    if d < 60_000:
        return f"{d / 1000:.1f} 秒前"
    if d < 3_600_000:
        return f"{d / 60_000:.1f} 分钟前"
    if d < 86_400_000:
        return f"{d / 3_600_000:.1f} 小时前"
    return f"{d / 86_400_000:.1f} 天前"


def _fmt_num(v, nd: int = 3) -> str:
    try:
        return f"{float(v):.{nd}f}"
    except (TypeError, ValueError):
        return "—"


def _wait_task(request_id: str, timeout_ms: int = NLQ_WAIT_MS):
    """等任务进入终态(completed / failed / timeout / cancelled),返回快照。

    第 6 周:cancelled 也是终态 —— 用户点了"停止"就不必再等板端,
    板端迟到的回执由 ack 接口标记 late_ack,不会被当成执行成功。
    """
    deadline = time.time() + timeout_ms / 1000.0
    while time.time() < deadline:
        with _task_lock:
            t = _tasks.get(request_id)
            if t:
                _refresh_task_status(t)
                if t["status"] in ("completed", "failed", "timeout", "cancelled"):
                    return dict(t)
        time.sleep(0.2)
    with _task_lock:
        t = _tasks.get(request_id)
        return dict(t) if t else None


def _find_record_of_task(request_id: str):
    """找到某次采集任务对应上传的那条数据记录(用于把采样值回给用户)。"""
    if not request_id:
        return None
    with _lock:
        for r in reversed(list(_records)):
            if r.get("request_id") == request_id:
                return dict(r)
            d = r.get("data") or {}
            if d.get("request_id") == request_id:
                return dict(r)
    return None


def _find_image_of_task(request_id: str):
    """第 7 周:找到某次 snapshot 任务对应的那张图(按 request_id 精确关联)。

    关键:绝不能"取最近一张图"来顶替 —— 那会把上次成功的图标成本次成功。
    只有 request_id 完全一致的图才算这次任务的证据。
    """
    if not request_id:
        return None
    with _image_lock:
        matches = [it for it in _images.values() if it.get("request_id") == request_id]
    if not matches:
        return None
    return dict(max(matches, key=lambda x: x["received_at_ms"]))


def _vision_answer(vres: dict) -> str:
    """第 8 周:把视觉判定翻译成一句"看到了什么 + 还有什么不能确定"的话。

    诚实纪律:
      - 只说画面可用性/遮挡,不推断具体场景/位置/人身安全;
      - confidence 是未校准的置信度,不写成准确率;
      - rejected(低分)时明说"无法确定",不硬猜。
    """
    if not vres or vres.get("error"):
        return "图像解析失败,无法给出画面判定。"
    label = vres.get("label", "unknown")
    conf = vres.get("confidence")
    rejected = vres.get("rejected")
    if rejected or label == "unknown":
        return ("画面判定:无法确定(置信度低于阈值,系统不做判断)。"
                "建议重新采集或人工纠正 —— 这个分数未经过校准,不能当成准确率。")
    label_cn = vres.get("label_cn", label)
    reasons = vres.get("reasons") or []
    why = ";".join(reasons[:2])
    conf_s = f"{conf:.2f}" if isinstance(conf, (int, float)) else "—"
    return (f"画面判定:{label_cn}(置信度 {conf_s},这是未校准的置信度、不是准确率):{why}。"
            "我只判断画面是否可用/是否被遮挡,不推断具体场景或位置。")


# ============================================================
#  第 5/6 周:语音交互 —— 会话、计时、取消与迟到结果隔离
#
#  设计(对照第 6 周任务卡):
#  - 每次语音交互有 session_id;动作类任务另有 request_id,两者关联进同一份日志;
#  - 取消(cancel)同时标记「会话取消」和「任务取消」:
#      · 任务还没创建 → 睡醒后不再下发(取消后不会补触发);
#      · 任务已下发 → 状态置 cancelled,板端迟到的回执标记 late_ack 并忽略;
#  - 测量三个时间:输入结束 → 首次反馈(服务端响应)、输入结束 → 任务完成。
# ============================================================
VOICE_LOG_FILE = BASE_DIR / "voice_log.jsonl"
_voice_sessions: dict[str, dict] = {}   # session_id -> {"cancelled": bool, "cancelled_at_ms": int|None}
_voice_history: deque = deque(maxlen=200)  # 最近交互日志(内存)
_voice_lock = Lock()


def _voice_session_touch(session_id: str) -> None:
    """登记一个会话(首次见到就建档)。"""
    if not session_id:
        return
    with _voice_lock:
        _voice_sessions.setdefault(session_id, {"cancelled": False, "cancelled_at_ms": None})


def _voice_session_cancelled(session_id: str) -> bool:
    if not session_id:
        return False
    with _voice_lock:
        s = _voice_sessions.get(session_id)
        return bool(s and s.get("cancelled"))


def _voice_session_cancel(session_id: str) -> bool:
    """取消会话。返回 True 表示本次调用真的执行了取消(重复调用返回 False)。"""
    if not session_id:
        return False
    with _voice_lock:
        s = _voice_sessions.setdefault(session_id, {"cancelled": False, "cancelled_at_ms": None})
        if s.get("cancelled"):
            return False
        s["cancelled"] = True
        s["cancelled_at_ms"] = int(time.time() * 1000)
        return True


def _with_voice(resp: dict, channel: str, session_id: str,
                input_end_ms, request_at_ms: int, task) -> dict:
    """给 /api/nlq 响应附上语音入口的计时信息,并记录一次交互日志。"""
    _voice_session_touch(session_id)
    respond_at_ms = int(time.time() * 1000)
    timing = {
        "channel": channel,
        "session_id": session_id,
        "input_end_ms": input_end_ms,
        "request_at_ms": request_at_ms,
        "respond_at_ms": respond_at_ms,
        "respond_ms": respond_at_ms - request_at_ms,                      # 服务端处理耗时
        "first_feedback_ms": (respond_at_ms - input_end_ms) if input_end_ms else None,  # 输入结束→首次反馈
        "task_completed_ms": None,                                        # 输入结束→任务完成
    }
    if task:
        st = task.get("status")
        cat = task.get("completed_at_ms")
        if st in ("completed", "failed", "timeout", "cancelled") and cat and input_end_ms:
            timing["task_completed_ms"] = cat - input_end_ms
    resp["voice"] = timing
    _log_voice_session(resp, task)
    return resp


def _log_voice_session(resp: dict, task) -> None:
    """把一次交互写进 voice_log.jsonl(语言交互版本 / 时序记录,提交与迁移用)。"""
    try:
        v = resp.get("voice") or {}
        entry = {
            "session_id": v.get("session_id"),
            "channel": v.get("channel"),
            "text": resp.get("text"),
            "intent": resp.get("intent"),
            "answer": (resp.get("answer") or "")[:200],
            "request_id": (task or {}).get("request_id"),
            "task_status": (task or {}).get("status"),
            "cancelled": bool((task or {}).get("cancelled")) or _voice_session_cancelled(v.get("session_id") or ""),
            "late_ack": bool((task or {}).get("late_ack")),
            "input_end_ms": v.get("input_end_ms"),
            "request_at_ms": v.get("request_at_ms"),
            "respond_at_ms": v.get("respond_at_ms"),
            "first_feedback_ms": v.get("first_feedback_ms"),
            "task_completed_ms": v.get("task_completed_ms"),
            "created_at_ms": int(time.time() * 1000),
        }
        with _voice_lock:
            _voice_history.append(entry)
            _rotate_if_big(VOICE_LOG_FILE, VOICE_LOG_MAX_BYTES, "voice_log.jsonl")
            with VOICE_LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(json.dumps(entry, ensure_ascii=False) + "\n")
    except Exception as e:
        print(f"[voice] log failed: {e}")


@app.post("/api/nlq")
def nlq_query():
    """自然语言查询。body: {"text": "...", "group_id": "G03", "wait": true}

    返回:解析结果 + 一句人类可读的 answer + 结构化 data(前端渲染用)。

    第 5 周语音入口复用本接口(同一条代码路径),附加参数:
      channel      "text" / "voice" —— 任务从哪个交互入口来
      session_id   一次语音交互的标识(第 6 周用 request_id/session_id 关联日志)
      input_end_ms 用户"说完话"的客户端时间戳(用于测量 输入结束→首次反馈)
      delay_ms     演示用延迟注入(0~10000),复现"慢响应/迟到"(第 6 周)
    """
    body = request.get_json(silent=True) or {}
    text = str(body.get("text") or "").strip()
    request_at_ms = int(time.time() * 1000)
    channel = str(body.get("channel") or "text").strip() or "text"
    session_id = str(body.get("session_id") or "").strip()
    input_end_ms = body.get("input_end_ms")
    try:
        input_end_ms = int(input_end_ms) if input_end_ms else None
    except (TypeError, ValueError):
        input_end_ms = None
    try:
        delay_ms = max(0, min(10000, int(body.get("delay_ms") or 0)))
    except (TypeError, ValueError):
        delay_ms = 0

    if not text:
        # 空输入不算错误:给一句引导,前端直接展示即可
        resp = {
            "ok": True, "text": "", "intent": "empty", "parsed": nlq.parse(""),
            "answer": "你还没输入内容。可以试试「现在加速度是多少」。",
            "data": {}, "task": None,
        }
        return jsonify(_with_voice(resp, channel, session_id, input_end_ms,
                                   request_at_ms, None))

    group_id = str(body.get("group_id") or "").strip() or _default_group_id()
    device_id = str(body.get("device_id") or "").strip()
    want_wait = body.get("wait")
    wait = True if want_wait is None else bool(want_wait)

    parsed = nlq.parse(text)
    intent = parsed["intent"]
    slots = parsed.get("slots") or {}
    now = int(time.time() * 1000)
    since_ms = slots.get("since_ms")
    since = (now - int(since_ms)) if since_ms else None

    answer = ""
    data: dict = {}
    task_snapshot = None

    # ---------------------------------------------------------- 查询类
    if intent == "latest":
        rows = _filter_rows(group_id, None)
        if not rows:
            answer = f"组 {group_id or '(未知)'} 目前一条数据都没有。"
        else:
            r = rows[-1]
            d = r.get("data") or {}
            try:
                x, y, z = float(d.get("acc_x")), float(d.get("acc_y")), float(d.get("acc_z"))
                mag = (x * x + y * y + z * z) ** 0.5
            except (TypeError, ValueError):
                x = y = z = mag = None
            data = {
                "record": _flatten(r),
                "acc_x": x, "acc_y": y, "acc_z": z, "acc_magnitude": mag,
                "received_at_ms": r.get("received_at_ms"),
                "age_ms": now - int(r.get("received_at_ms") or 0),
                "device_id": r.get("device_id"),
                "rssi": (r.get("data") or {}).get("rssi"),
            }
            answer = (
                f"最新一条(来自 {r.get('device_id') or '未知设备'},{_human_ago(r.get('received_at_ms'))}):"
                f"X={_fmt_num(x)} Y={_fmt_num(y)} Z={_fmt_num(z)} m/s²,"
                f"合加速度={_fmt_num(mag)} m/s²(约 {_fmt_num((mag or 0) / 9.80665)} g)。"
            )

    elif intent == "stats":
        metric = slots.get("metric", "mag")
        agg = slots.get("agg", "avg")
        key = _METRIC_KEY[metric]
        rows = _filter_rows(group_id, since)
        st = _describe_all(rows)
        s = st.get(key)
        if not s:
            answer = (
                f"{'最近 ' + nlq.human_ms(since_ms) if since_ms else '全部'}范围内没有可用数据,"
                f"算不出{_METRIC_CN2[metric]}的{_AGG_CN2[agg]}。"
            )
        else:
            scope = f"最近 {nlq.human_ms(since_ms)}" if since_ms else "全部数据"
            data = {"scope": scope, "metric": metric, "agg": agg,
                    "value": s[agg], "count": s["count"], "stat": s}
            answer = (
                f"{scope}({s['count']} 条样本)内,{_METRIC_CN2[metric]}的"
                f"{_AGG_CN2[agg]} = {_fmt_num(s[agg])} m/s²"
                f"(最小 {_fmt_num(s['min'])} / 最大 {_fmt_num(s['max'])} / 标准差 {_fmt_num(s['std'])})。"
            )

    elif intent == "count":
        rows = _filter_rows(group_id, since)
        scope = f"最近 {nlq.human_ms(since_ms)}" if since_ms else "全部"
        with _lock:
            total = len([r for r in _records if (not group_id or r.get("group_id") == group_id)])
        data = {"scope": scope, "count": len(rows), "total": total,
                "duration_s": _describe_all(rows)["quality"]["duration_s"]}
        answer = f"{scope}共 {len(rows)} 条数据(该组累计 {total} 条)。"

    elif intent == "device_status":
        rows = _filter_rows(group_id, None)
        if not rows:
            answer = f"组 {group_id or '(未知)'} 没有任何上报记录,无法判断设备状态 —— 我不能说它在线。"
            data = {"online": None}
        else:
            r = rows[-1]
            age = now - int(r.get("received_at_ms") or 0)
            online = age < ONLINE_AGE_MS
            recent = _describe_all(_filter_rows(group_id, now - 60_000))["rssi"]
            data = {
                "online": online,
                "device_id": r.get("device_id"),
                "age_ms": age,
                "last_seen_ms": r.get("received_at_ms"),
                "rssi_last": (r.get("data") or {}).get("rssi"),
                "rssi_avg_1min": recent["avg"] if recent else None,
                "actual_hz": _describe_all(_filter_rows(group_id, now - 60_000))["quality"]["actual_hz"],
            }
            if online:
                answer = (
                    f"{r.get('device_id')} 在线:最后一条数据 {_human_ago(r.get('received_at_ms'))},"
                    f"RSSI {_fmt_num((r.get('data') or {}).get('rssi'), 0)} dBm,"
                    f"最近 1 分钟实际频率 {data['actual_hz'] or '—'} Hz。"
                )
            else:
                answer = (
                    f"{r.get('device_id')} 目前离线:最后一条数据是 {_human_ago(r.get('received_at_ms'))}"
                    f"({time.strftime('%Y-%m-%d %H:%M:%S', time.localtime((r.get('received_at_ms') or 0) / 1000))})。"
                    f"我不会把它当成在线。"
                )

    elif intent == "events":
        with _event_lock:
            items = [dict(e) for e in _events.values()
                     if (not group_id or e["group_id"] == group_id)]
        items.sort(key=lambda e: e["received_at_ms"], reverse=True)
        unacked = [e for e in items if e["status"] == "received"]
        data = {"count": len(items), "unacked": len(unacked), "events": items[:10]}
        if not items:
            answer = "服务端还没收到过任何按键事件。"
        else:
            answer = (
                f"服务端共收到 {len(items)} 次按键触发,最近一次 {_human_ago(items[0]['received_at_ms'])},"
                f"其中 {len(unacked)} 次还没被回应。"
            )

    # ---------------------------------------------------------- 第 9 周:回应主动询问
    elif intent in ("retake", "dismiss"):
        # 语音 / 文字入口都能回应系统的主动询问 —— 三课协同(语音+视觉+交互)。
        if delay_ms:
            time.sleep(delay_ms / 1000.0)   # 延迟注入:可复现"迟到回应被隔离"
        if session_id and _voice_session_cancelled(session_id):
            answer = "这个语音任务已经取消,没有回应询问(取消后不补触发)。"
            return jsonify(_with_voice({
                "ok": True, "text": text, "intent": intent, "parsed": parsed,
                "answer": answer, "data": {}, "task": None,
            }, channel, session_id, input_end_ms, request_at_ms, None))
        active = inquiry.get_active(group_id or _default_group_id())
        if not active:
            answer = ("当前没有待回应的询问 —— 我不会凭空发起一次重拍。"
                      "想主动抓拍可以说「拍一张环境照片」。" if intent == "retake"
                      else "当前没有待回应的询问,无需忽略。")
            data = {"inquiry": None, "no_active": True}
        else:
            r = (inquiry.confirm(active["inquiry_id"], channel or "text")
                 if intent == "retake" else
                 inquiry.ignore(active["inquiry_id"], channel or "text"))
            data = {"inquiry": r["inquiry"], "late_response": r.get("late_response"),
                    "task": r.get("task")}
            answer = r.get("answer", "")
            if r.get("late_response"):
                answer = "这次回应来晚了(询问已结束),不会触发重拍。"
        task_snapshot = data.get("task")

    # ---------------------------------------------------------- 动作类
    elif intent in ("sample", "pause", "resume", "snapshot"):
        # 第 6 周:延迟注入(演示"慢响应")。睡眠期间用户可能点"停止",
        # 所以睡醒后第一件事是检查会话是否已被取消 —— 取消就不下发。
        if delay_ms:
            time.sleep(delay_ms / 1000.0)
        if session_id and _voice_session_cancelled(session_id):
            answer = "这个语音任务已经被取消,没有给板子下发新命令(取消后不会补触发)。"
            return jsonify(_with_voice({
                "ok": True, "text": text, "intent": intent, "parsed": parsed,
                "answer": answer, "data": {}, "task": None,
            }, channel, session_id, input_end_ms, request_at_ms, None))

        if not group_id:
            answer = "还不知道要给哪个组下发(没有任何历史数据可推断),请先确认设备在上报。"
            return jsonify(_with_voice({
                "ok": True, "text": text, "intent": intent, "parsed": parsed,
                "answer": answer, "data": {}, "task": None,
            }, channel, session_id, input_end_ms, request_at_ms, None))
        device_id = _resolve_device_id(group_id, device_id)
        if not device_id:
            answer = f"组 {group_id} 没有历史数据,推断不出设备 ID,无法下发命令。"
            return jsonify(_with_voice({
                "ok": True, "text": text, "intent": intent, "parsed": parsed,
                "answer": answer, "data": {}, "task": None,
            }, channel, session_id, input_end_ms, request_at_ms, None))

        task = _new_task(group_id, device_id, intent, channel=channel)
        task_snapshot = dict(task)
        if wait:
            task_snapshot = _wait_task(task["request_id"]) or dict(task)

        status = task_snapshot.get("status")
        elapsed = task_snapshot.get("elapsed_ms")
        if status == "completed":
            if intent == "sample":
                rec = _find_record_of_task(task_snapshot["request_id"])
                d = (rec or {}).get("data") or {}
                data = {"record": _flatten(rec) if rec else None}
                if rec:
                    answer = (
                        f"已采集成功(耗时 {elapsed} ms):"
                        f"X={_fmt_num(d.get('acc_x'))} Y={_fmt_num(d.get('acc_y'))} "
                        f"Z={_fmt_num(d.get('acc_z'))} m/s²。"
                    )
                else:
                    answer = f"板端回执已完成(耗时 {elapsed} ms),但没找到对应数据记录。"
            elif intent == "pause":
                answer = f"已让板端暂停周期上报(耗时 {elapsed} ms),命令通道仍保持。"
            elif intent == "snapshot":
                # 第 7/8 周:按 request_id 精确关联这次抓拍的图,再用视觉基线判定。
                # 若没有图(板端回执成功但没上传,或图迟到),如实说明,绝不拿旧图顶替。
                img = _find_image_of_task(task_snapshot["request_id"])
                if img and not img.get("late"):
                    vres = img.get("vision") or {}
                    data = {
                        "image_id": img["image_id"],
                        "image_url": f"/api/image/{img['image_id']}",
                        "ts_ms": img.get("ts_ms"),
                        "received_at_ms": img.get("received_at_ms"),
                        "vision": vres,
                        "feedback": img.get("feedback"),
                    }
                    captured = (time.strftime("%H:%M:%S", time.localtime(img["ts_ms"] / 1000))
                                if img.get("ts_ms") else "未知时刻")
                    answer = (f"抓拍成功(耗时 {elapsed} ms,画面采于 {captured}):"
                              f"{_vision_answer(vres)}")
                elif img and img.get("late"):
                    data = {"image_id": img["image_id"], "late": True}
                    answer = ("这次抓拍的图是取消/超时之后才到的「迟到结果」,已保存但不算本次采集成功。")
                else:
                    answer = ("板端回执抓拍完成(耗时 {0} ms),但没找到本次 request_id 对应的图像,"
                              "我不会拿上一次的图冒充这次的结果。").format(elapsed)
            else:
                answer = f"已让板端恢复周期上报(耗时 {elapsed} ms)。"
        elif status == "failed":
            answer = f"板端报告执行失败:{task_snapshot.get('note') or '无备注'}。"
        elif status == "timeout":
            answer = (
                f"命令已下发,但 {NLQ_WAIT_MS} ms 内没等到板端回执(超时)。"
                f"这通常意味着板子离线或断网 —— 我不会把它算作执行成功。"
            )
        elif status == "cancelled":
            # 第 6 周:用户中途取消。板端迟到的回执会被标记 late_ack 并忽略,
            # 不会重新播放,也不会触发动作。
            answer = (
                "已经取消这个任务。取消之后板端即使回执,也只会被记录为"
                "「迟到结果」并忽略 —— 不会重新播放或触发动作。"
            )
        else:
            # 等到 NLQ_WAIT_MS 仍没终态(任务 15s 才判超时,这里先到 12s):
            # 不把"已下发"说成成功,而是明确告知"没等到回执",并给出最可能的原因。
            answer = (
                f"命令已下发,但 {NLQ_WAIT_MS} ms 内没等到板端回执(当前状态 {status})。"
                f"这通常意味着板子离线或断网 —— 我不会把它算作执行成功。"
            )

    elif intent == "help":
        answer = nlq.HELP_TEXT
        data = {"help": True}

    else:  # unknown / empty
        answer = (
            f"没听懂「{text}」。目前我能处理这几类:"
            "查当前值、查统计、查设备在线、查数据量、查按键事件、远程采集一次、"
            "拍一张环境照片、重拍/不用了(回应询问)、暂停/恢复上报。"
            "输入「你能做什么」看完整示例。"
        )

    return jsonify(_with_voice({
        "ok": True,
        "text": text,
        "intent": intent,
        "parsed": parsed,
        "answer": answer,
        "data": data,
        "task": task_snapshot,
    }, channel, session_id, input_end_ms, request_at_ms, task_snapshot))


@app.post("/api/task")
def create_task():
    """Web 端创建一次采集任务。

    body: {"group_id": "G03", "device_id": "esp32s3-eye-01", "action": "sample"}
    返回 request_id,前端据此追踪本次采集结果。
    """
    if not request.is_json:
        return jsonify({"ok": False, "error": "Content-Type must be application/json"}), 400
    try:
        body = request.get_json(force=True, silent=True) or {}
    except Exception:
        body = {}

    group_id = str(body.get("group_id", "")).strip()
    device_id = str(body.get("device_id", "")).strip()
    action = str(body.get("action", "sample")).strip() or "sample"
    channel = str(body.get("channel", "") or "").strip()   # 第 5 周:text / voice

    if not group_id:
        return jsonify({"ok": False, "error": "group_id is required"}), 400
    if not device_id:
        # 没指定设备就取该组最近上报的设备
        with _lock:
            for r in reversed(_records):
                if r.get("group_id") == group_id:
                    device_id = str(r.get("device_id", ""))
                    break
    if not device_id:
        return jsonify({"ok": False, "error": "device_id is required (且该组暂无历史数据可推断)"}), 400

    now = int(time.time() * 1000)
    request_id = f"req-{now}-{uuid.uuid4().hex[:6]}"
    task = {
        "request_id": request_id,
        "group_id": group_id,
        "device_id": device_id,
        "action": action,
        "status": "pending",        # pending → received → completed / failed / timeout / cancelled
        "created_at_ms": now,
        "dispatched_at_ms": None,   # 板端拉走命令的时间
        "received_at_ms": None,     # 板端回执"已接收"
        "completed_at_ms": None,
        "elapsed_ms": None,
        "record_index": None,       # 对应 data.json 里的记录序号
        "cancelled": False,         # 第 6 周:用户中途取消
        "cancelled_at_ms": None,
        "late_ack": False,          # 第 6 周:取消之后才到的回执(迟到结果,已忽略)
        "channel": channel,         # 第 5 周:text / voice
        "note": "",
    }
    with _task_lock:
        _tasks[request_id] = task
        # 清理过旧的任务,避免无限增长
        if len(_tasks) > MAX_TASKS:
            for rid in sorted(_tasks, key=lambda k: _tasks[k]["created_at_ms"])[:len(_tasks) - MAX_TASKS]:
                _tasks.pop(rid, None)
    _persist_tasks()

    print(f"[task] created {request_id} for {device_id} (group={group_id}, action={action})")
    return jsonify({"ok": True, "task": task})


@app.get("/api/command")
def get_command():
    """板端轮询:拉取属于自己的待执行任务。

    query: device_id
    返回 command=null 表示暂无任务;有任务时同时把状态置为 received。
    """
    device_id = request.args.get("device_id", "").strip()
    if not device_id:
        return jsonify({"ok": False, "error": "device_id is required"}), 400

    now = int(time.time() * 1000)
    picked = None
    with _task_lock:
        # 先刷新所有任务状态(把超时的挑出来)
        for t in _tasks.values():
            _refresh_task_status(t)
        # 取该设备最早的一个待执行任务
        candidates = [
            t for t in _tasks.values()
            if t["device_id"] == device_id and t["status"] == "pending"
        ]
        if candidates:
            picked = min(candidates, key=lambda t: t["created_at_ms"])
            picked["status"] = "received"
            picked["dispatched_at_ms"] = now
    if picked:
        _persist_tasks()
        print(f"[task] {picked['request_id']} dispatched to {device_id}")

    return jsonify({
        "ok": True,
        "command": (
            {"request_id": picked["request_id"], "action": picked["action"]}
            if picked else None
        ),
        # 给板端对表用:板子没有 RTC,靠这个值把 millis() 换算成墙上时钟,
        # 这样"本地确认时刻"才能和"服务端收到时刻"做真实对比。
        "server_time_ms": now,
    })


@app.post("/api/ack")
def ack_task():
    """板端回执。

    body: {"request_id": "...", "device_id": "...", "stage": "received"|"started"|"failed", "note": "..."}
    """
    if not request.is_json:
        return jsonify({"ok": False, "error": "Content-Type must be application/json"}), 400
    body = request.get_json(force=True, silent=True) or {}
    request_id = str(body.get("request_id", "")).strip()
    stage = str(body.get("stage", "received")).strip()
    note = str(body.get("note", "")).strip()

    if not request_id:
        return jsonify({"ok": False, "error": "request_id is required"}), 400

    now = int(time.time() * 1000)
    with _task_lock:
        task = _tasks.get(request_id)
        if not task:
            return jsonify({"ok": False, "error": "unknown request_id"}), 404
        # 第 6 周:任务已被用户取消,之后才到的回执属于"迟到结果" ——
        # 只记录、不改状态,保证"取消后迟到结果不得重新播放或触发动作"。
        if task.get("cancelled"):
            task["late_ack"] = True
            task["note"] = (task.get("note") or "") + f"[late ack:{stage} 已忽略]"
            _persist_tasks()
            print(f"[task] {request_id} LATE ack after cancel: {stage} (ignored)")
            return jsonify({"ok": True, "task": dict(task), "late_ignored": True})
        if stage == "failed":
            task["status"] = "failed"
            task["completed_at_ms"] = now
            task["elapsed_ms"] = now - task["created_at_ms"]
            # 第 9 周:采集失败(如摄像头初始化失败)→ 也主动询问是否重拍。
            # 取消后的迟到 failed 已在上面 return,不会走到这里。
            if task.get("action") == "snapshot":
                try:
                    inquiry.maybe_trigger(
                        group_id=task["group_id"], device_id=task["device_id"],
                        request_id=request_id, reason_hint="capture_failed",
                    )
                except Exception as e:
                    print(f"[inquiry] capture_failed trigger failed: {e}")
        elif stage == "completed":
            # 不需要采集数据的命令(pause/resume 等)由板端直接回 completed
            task["status"] = "completed"
            task["received_at_ms"] = task["received_at_ms"] or now
            task["completed_at_ms"] = now
            task["elapsed_ms"] = now - task["created_at_ms"]
        else:
            task["received_at_ms"] = task["received_at_ms"] or now
            if task["status"] == "pending":
                task["status"] = "received"
        if note:
            task["note"] = note
    _persist_tasks()
    print(f"[task] {request_id} ack: {stage}")
    return jsonify({"ok": True, "task": task})


@app.get("/api/task/<request_id>")
def get_task(request_id: str):
    """查询单个任务状态(前端轮询用)。"""
    with _task_lock:
        task = _tasks.get(request_id)
        if not task:
            return jsonify({"ok": False, "error": "unknown request_id"}), 404
        _refresh_task_status(task)
        snapshot = dict(task)
    return jsonify({"ok": True, "task": snapshot})


@app.get("/api/tasks")
def list_tasks():
    """任务列表(默认最近 20 条)。"""
    group_id = request.args.get("group_id", "").strip()
    device_id = request.args.get("device_id", "").strip()
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        limit = 20
    limit = max(1, min(limit, 100))

    with _task_lock:
        for t in _tasks.values():
            _refresh_task_status(t)
        items = [
            dict(t) for t in _tasks.values()
            if (not group_id or t["group_id"] == group_id)
            and (not device_id or t["device_id"] == device_id)
        ]
    items.sort(key=lambda t: t["created_at_ms"], reverse=True)
    return jsonify({"ok": True, "tasks": items[:limit], "count": len(items)})


# ==================================================================
#  第 3 周:按键触发事件(本地确认 与 远端接收 严格分离)
#
#  核心原则(任务卡要求):
#    - 板端按下按键 → 本地立即确认(屏幕有反馈),这是【本地证据】
#    - 事件 POST 到服务端 → 才算【远端收到】
#    - 二者是两件事:断网时本地仍能确认,但服务端没有该事件,
#      页面绝不能显示"对方已收到"。
#    - 所以服务端只记录它【真正收到过】的事件,不臆造状态。
# ==================================================================
EVENT_FILE = BASE_DIR / "events.json"
MAX_EVENTS = 200

_event_lock = RLock()
_events: dict[str, dict] = {}          # event_id -> event
# 待下发给板端的回应/取消:event_id -> {"action": "ack"|"cancel", "note": str}
_event_cmds: dict[str, dict] = {}


def _persist_events():
    try:
        with _event_lock:
            items = sorted(_events.values(), key=lambda e: e["received_at_ms"])[-MAX_EVENTS:]
        with EVENT_FILE.open("w", encoding="utf-8") as f:
            json.dump(items, f, ensure_ascii=False, indent=2)
    except Exception as e:
        print(f"[server] persist events failed: {e}")


def _load_events():
    if not EVENT_FILE.exists():
        return
    try:
        with EVENT_FILE.open("r", encoding="utf-8") as f:
            items = json.load(f)
        with _event_lock:
            for e in items:
                eid = e.get("event_id")
                if eid:
                    _events[eid] = e
        print(f"[server] loaded {len(_events)} events from {EVENT_FILE}")
    except Exception as e:
        print(f"[server] load events failed: {e}")


@app.post("/api/event")
def receive_event():
    """板端上报一次本地触发。

    板端必须先在本地给出反馈(屏幕),再来上报。
    这里只登记"服务端确实收到了",不修改板端的本地状态。
    """
    body = request.get_json(silent=True) or {}
    event_id = str(body.get("event_id") or "").strip()
    if not event_id:
        return jsonify({"ok": False, "error": "missing event_id"}), 400

    now = int(time.time() * 1000)
    with _event_lock:
        if event_id in _events:
            ev = _events[event_id]          # 重传/重复上报:不重复建,也不改状态
            ev["resend_count"] = ev.get("resend_count", 0) + 1
        else:
            ev = {
                "event_id": event_id,
                "group_id": str(body.get("group_id") or "").strip(),
                "device_id": str(body.get("device_id") or "").strip(),
                "type": str(body.get("type") or "button_press"),
                # 板端本地确认时刻(墙上时钟,由板端用 server_time_ms 对表后填)
                "local_confirmed_at_ms": body.get("local_confirmed_at_ms"),
                # 兜底:板上电毫秒数,始终有效。local 为 0 表示当时还没对上表
                "local_uptime_ms": body.get("local_uptime_ms"),
                # 服务端真正收到的时刻 —— 这才是"远端已收到"的证据
                "received_at_ms": now,
                "status": "received",       # received → acked / cancelled
                "acked_at_ms": None,
                "cancelled_at_ms": None,
                "note": str(body.get("note") or ""),
                "resend_count": 0,
            }
            _events[event_id] = ev
        snapshot = dict(ev)
    _persist_events()
    return jsonify({"ok": True, "event": snapshot})


@app.get("/api/events")
def list_events():
    """事件列表(前端展示)。按服务端收到时间倒序。"""
    group_id = request.args.get("group_id", "").strip()
    device_id = request.args.get("device_id", "").strip()
    try:
        limit = int(request.args.get("limit", 20))
    except ValueError:
        limit = 20
    limit = max(1, min(limit, 100))

    with _event_lock:
        items = [
            dict(e) for e in _events.values()
            if (not group_id or e["group_id"] == group_id)
            and (not device_id or e["device_id"] == device_id)
        ]
    items.sort(key=lambda e: e["received_at_ms"], reverse=True)
    return jsonify({"ok": True, "events": items[:limit], "count": len(items)})


@app.post("/api/event/<event_id>/ack")
def ack_event(event_id: str):
    """远端回应某个事件(页面点"已收到/回应")。

    入队一条 ack 命令,等板端轮询取走 —— 板端收到后才更新自己的屏幕。
    """
    body = request.get_json(silent=True) or {}
    note = str(body.get("note") or "").strip()
    now = int(time.time() * 1000)
    with _event_lock:
        ev = _events.get(event_id)
        if not ev:
            return jsonify({"ok": False, "error": "event not found"}), 404
        if ev["status"] == "cancelled":
            return jsonify({"ok": False, "error": "event already cancelled"}), 409
        ev["status"] = "acked"
        ev["acked_at_ms"] = now
        if note:
            ev["note"] = note
        _event_cmds[event_id] = {"action": "ack", "note": note, "at_ms": now}
        snapshot = dict(ev)
    _persist_events()
    return jsonify({"ok": True, "event": snapshot})


@app.post("/api/event/<event_id>/cancel")
def cancel_event(event_id: str):
    """远端取消某个事件(页面点"取消")。"""
    body = request.get_json(silent=True) or {}
    note = str(body.get("note") or "").strip()
    now = int(time.time() * 1000)
    with _event_lock:
        ev = _events.get(event_id)
        if not ev:
            return jsonify({"ok": False, "error": "event not found"}), 404
        ev["status"] = "cancelled"
        ev["cancelled_at_ms"] = now
        if note:
            ev["note"] = note
        _event_cmds[event_id] = {"action": "cancel", "note": note, "at_ms": now}
        snapshot = dict(ev)
    _persist_events()
    return jsonify({"ok": True, "event": snapshot})


@app.get("/api/event/pending")
def event_pending():
    """板端轮询:取走待处理的回应/取消命令。

    返回后立即出队(与第 2 周 /api/command 的语义一致:领走即消费)。
    """
    device_id = request.args.get("device_id", "").strip()
    updates = []
    with _event_lock:
        for eid in list(_event_cmds.keys()):
            cmd = _event_cmds.pop(eid)
            ev = _events.get(eid)
            if ev and (not device_id or ev["device_id"] == device_id):
                updates.append({"event_id": eid, **cmd})
    return jsonify({"ok": True, "updates": updates})


@app.get("/favicon.ico")
def favicon():
    """浏览器总会请求 favicon,没有就会在控制台留一条 404 噪音。

    这里直接返回 204(无内容):既消掉噪音,也不必额外引入图标文件。
    """
    from flask import Response
    return Response(status=204)


# ============================================================
#  第 5 周:语音识别(离线 Vosk)—— 授权录音备用路径
#
#  为什么需要它:浏览器实时识别(SpeechRecognition)依赖在线识别服务,
#  麦克风故障或网络不稳时就断了。授权录音文件走「服务器离线识别」,
#  整条"音频 → 文本"链路不依赖任何云端服务,可复现、可自动验证。
#
#  输入:WAV(PCM,16kHz,单声道,16bit)—— 前端用 WebAudio 重采样后编码,
#        共享音频站录的音也按这个格式导出,格式一致才能互相对照。
# ============================================================
VOSK_MODEL_DIR = BASE_DIR / "models" / "vosk-model-small-cn-0.22"
_vosk_model = None


def _get_vosk_model():
    """懒加载 Vosk 中文模型(首次调用约 1~2 秒,之后常驻内存)。"""
    global _vosk_model
    if _vosk_model is None:
        if not VOSK_MODEL_DIR.exists():
            raise RuntimeError(
                f"离线识别模型未安装(期望目录:{VOSK_MODEL_DIR});"
                "请下载 vosk-model-small-cn-0.22 并解压到 server/models/ 下")
        from vosk import Model, SetLogLevel
        SetLogLevel(-1)               # 关掉 Vosk 的日志噪音
        _vosk_model = Model(str(VOSK_MODEL_DIR))
    return _vosk_model


@app.post("/api/voice/asr")
def voice_asr():
    """授权录音识别(备用路径)。multipart: audio=*.wav(16k 单声道 16bit PCM)。

    返回 {ok, text, duration_ms, engine, sample_rate}。
    识别不出内容时 text 为空串并给出可理解的 note,不猜、不编。
    """
    f = request.files.get("audio")
    if not f or not f.filename:
        return jsonify({"ok": False, "error": "缺少音频文件(字段名 audio)"}), 400

    import io
    import wave
    raw = f.read()
    try:
        wf = wave.open(io.BytesIO(raw), "rb")
    except Exception as e:
        return jsonify({
            "ok": False,
            "error": f"无法解析音频:{e}。请提交 WAV(PCM 16kHz 单声道 16bit),"
                     "浏览器端会自动重采样编码。",
        }), 400

    channels = wf.getnchannels()
    rate = wf.getframerate()
    width = wf.getsampwidth()
    frames = wf.getnframes()
    duration_ms = int(frames / rate * 1000) if rate else 0

    if channels != 1 or width != 2 or rate != 16000:
        return jsonify({
            "ok": False,
            "error": f"音频格式不符:{rate}Hz/{channels}声道/{width*8}bit,"
                     "需要 16000Hz/单声道/16bit。",
        }), 400

    try:
        from vosk import KaldiRecognizer
        rec = KaldiRecognizer(_get_vosk_model(), 16000)
        rec.SetWords(False)
        text_parts = []
        CHUNK = 4000
        while True:
            data = wf.readframes(CHUNK)
            if not data:
                break
            if rec.AcceptWaveform(data):
                pass
        result = json.loads(rec.FinalResult())
        text = (result.get("text") or "").strip()
    except Exception as e:
        return jsonify({"ok": False, "error": f"识别失败:{e}"}), 500
    finally:
        wf.close()

    print(f"[voice/asr] file={f.filename} {duration_ms}ms -> '{text}'")
    return jsonify({
        "ok": True,
        "text": text,
        "duration_ms": duration_ms,
        "engine": "vosk-small-cn-0.22(离线)",
        "sample_rate": rate,
        "note": "" if text else "没有识别出内容(可能录音太短或环境太吵)",
    })


@app.post("/api/voice/cancel")
def voice_cancel():
    """第 6 周:取消当前语音交互。

    body: {"session_id": "...", "request_id": "..."(可选)}
    - 标记会话取消:还没创建的任务不再下发(取消后不会补触发);
    - 任务已创建且未终态 → 状态置 cancelled,板端迟到回执将被忽略。
    """
    body = request.get_json(silent=True) or {}
    session_id = str(body.get("session_id") or "").strip()
    request_id = str(body.get("request_id") or "").strip()

    cancelled_session = _voice_session_cancel(session_id) if session_id else False
    task_info = None
    if request_id:
        now = int(time.time() * 1000)
        with _task_lock:
            t = _tasks.get(request_id)
            if t and t["status"] in ("pending", "received"):
                t["cancelled"] = True
                t["cancelled_at_ms"] = now
                t["status"] = "cancelled"
                task_info = dict(t)
        if task_info:
            _persist_tasks()
            print(f"[voice/cancel] task {request_id} cancelled by user")

    return jsonify({
        "ok": True,
        "session_cancelled": cancelled_session,
        "task": task_info,
        "note": "取消后,迟到的回执只会被记录为 late_ack,不会重新播放或触发动作。",
    })


@app.get("/api/voice/log")
def voice_log():
    """最近语音/文字交互日志(第 6 周:request_id 关联日志、时序记录)。"""
    try:
        limit = max(1, min(100, int(request.args.get("limit", 20))))
    except ValueError:
        limit = 20
    with _voice_lock:
        items = list(_voice_history)[-limit:][::-1]
    return jsonify({"ok": True, "items": items, "count": len(items)})


# ============================================================
#  第 7 周:按需环境图像 —— 采集、存储、关联 request_id 与采集时间
#  第 8 周:视觉基线判定 + 结构化反馈 + 人工纠错
#
#  关键纪律(对照任务卡"当堂验证"):
#   - 一张图只在 POST /api/image 时产生,带唯一 request_id 与板端采集时刻 ts_ms;
#   - "上次成功图像"绝不标成本次成功:前端/查询都按 request_id 精确关联,
#     失败的 snapshot 任务没有新图,就不会拿到旧图冒充结果;
#   - 采集失败保持明确 failed 状态(由 /api/ack 的 stage=failed 决定,见板端);
#   - 图像元数据里保留接收时刻 received_at_ms(服务端)与采集时刻 ts_ms(板端),
#     两者分离,能说明"采到的是哪一时刻的画面"。
# ============================================================
@app.post("/api/image")
def receive_image(force_source: str | None = None):
    """板端上传一张按需抓拍的 JPEG(二进制 body)。

    query: group_id, device_id, request_id, ts_ms, w, h
    返回: {ok, image_id, vision, late, ...}

    source=capture 表示真实按需采集;replay 由 /api/image/replay 单独标记,
    避免"回放的历史图"被当成真实推理证据(第 8 周备用路径纪律)。
    force_source: 仅 replay 入口传入,强制把这张图标为回放。
    """
    raw = request.get_data(cache=False) or b""
    if not raw:
        return jsonify({"ok": False, "error": "empty image body"}), 400
    if len(raw) > MAX_IMAGE_BYTES:
        return jsonify({"ok": False, "error": f"image too large (>{MAX_IMAGE_BYTES} bytes)"}), 413

    req_id = request.args.get("request_id", "").strip()
    group_id = request.args.get("group_id", "").strip()
    device_id = request.args.get("device_id", "").strip()
    ts_raw = request.args.get("ts_ms", "").strip()
    source = (force_source or request.args.get("source", "capture").strip() or "capture")
    try:
        ts_ms = int(float(ts_raw)) if ts_raw else None
    except ValueError:
        ts_ms = None
    try:
        w = int(request.args.get("w", 0) or 0)
        h = int(request.args.get("h", 0) or 0)
    except ValueError:
        w = h = 0

    now = int(time.time() * 1000)
    image_id = f"img-{now}-{uuid.uuid4().hex[:6]}"

    # 判定这张图是否属于"迟到结果":任务被取消 / 已超时 / 已失败才到的图。
    # 图本身照常保存(它是真实采到的),但不会把任务状态改成 completed ——
    # 任务状态的唯一来源是 /api/ack,这里绝不越权。
    late = False
    task_status_at_upload = None
    if req_id:
        with _task_lock:
            task = _tasks.get(req_id)
            if task:
                _refresh_task_status(task)
                task_status_at_upload = task["status"]
                if task.get("cancelled") or task["status"] in ("timeout", "failed", "cancelled"):
                    late = True
                    task["late_ack"] = True
                    task["note"] = (task.get("note") or "") + "[late image 已保存,不算本次成功]"
        if late:
            _persist_tasks()

    # 第 8 周:跑视觉基线。解析失败时 vision 里带 error,不抛异常给板端。
    vres = vision.analyze_bytes(raw)

    meta = {
        "image_id": image_id,
        "request_id": req_id or None,
        "group_id": group_id or None,
        "device_id": device_id or None,
        "ts_ms": ts_ms,                    # 板端采集时刻(墙上时钟,靠 /api/command 对表)
        "received_at_ms": now,            # 服务端收到时刻
        "capture_to_server_ms": (now - ts_ms) if ts_ms else None,
        "w": w, "h": h, "size": len(raw),
        "source": source,                 # capture / replay
        "task_status": task_status_at_upload,
        "late": late,
        "vision": vres,
        "feedback": None,                 # 第 8 周人工纠错入口
    }

    IMAGE_DIR.mkdir(parents=True, exist_ok=True)
    try:
        (IMAGE_DIR / image_id).write_bytes(raw)
    except Exception as e:
        return jsonify({"ok": False, "error": f"save image failed: {e}"}), 500

    with _image_lock:
        _images[image_id] = meta
    _persist_images()
    _prune_images()

    # 第 10 周:视觉作为独立来源记录(与运动/网络时间分离)。
    # 画面不可用/拒识按 failed 记(no_fix 语义),但"失败"不等于设备故障。
    try:
        vst = "ok"
        if vres.get("error"):
            vst = "failed"
        elif vres.get("rejected") or vres.get("label") in inquiry.UNUSABLE_LABELS:
            vst = "no_fix"   # 画面无有效解,语义同 GNSS no_fix:不是设备故障
        sources.record(source="vision", group_id=group_id or _default_group_id(),
                       device_id=device_id, status=vst,
                       collected_at_ms=ts_ms, observed_at_ms=ts_ms,
                       raw={"label": vres.get("label"), "confidence": vres.get("confidence"),
                            "rejected": vres.get("rejected"), "source": source,
                            "late": late, "image_id": image_id},
                       note=f"视觉基线判定:{vres.get('label')}(回放图不计真实证据)" if source == "replay"
                            else f"视觉基线判定:{vres.get('label')}",
                       event_id=f"src-vision-{image_id}")
    except Exception as e:
        print(f"[sources] vision record failed: {e}")

    # 第 9 周:画面不可用 / 模型失败 → 主动询问"是否重拍"。
    # 迟到图、回放图、已纠错图由 inquiry 内部排除;不影响板端回执。
    # 第 12 周:先过偏好/去重关 —— 用户关闭该类提醒、冷却中、同一事件重放
    # 都不再触发新询问(尊重选择、不反复打扰)。
    inq = None
    pref_decision = None
    try:
        unusable = bool(vres.get("error")) or bool(vres.get("rejected")) or \
                   (vres.get("label") in inquiry.UNUSABLE_LABELS)
        gid = group_id or _default_group_id()
        if unusable and source != "replay" and not late:
            event_key = f"vision-unusable:{gid}:{req_id or image_id}"
            pref_decision = preferences.should_remind(
                gid, event_key, reason="unusable_vision")
        else:
            pref_decision = {"remind": False, "reason": "not_unusable"}
        if pref_decision.get("remind", False):
            inq = inquiry.maybe_trigger(
                group_id=gid, device_id=device_id,
                image_id=image_id, request_id=req_id or None,
                label=vres.get("label"), rejected=bool(vres.get("rejected")),
                vision_error=bool(vres.get("error")), source=source, late=late,
                corrected=False,
            )
    except Exception as e:
        print(f"[inquiry] trigger hook failed: {e}")

    print(f"[image] {image_id} req={req_id or '-'} {len(raw)}B "
          f"label={vres.get('label')} late={late} inquiry={(inq or {}).get('inquiry_id')}")
    return jsonify({
        "ok": True,
        "image_id": image_id,
        "vision": vres,
        "late": late,
        "task_status": task_status_at_upload,
        "inquiry": inq,   # 第 9 周:若触发了主动询问,一并回给前端
        "pref_decision": pref_decision,  # 第 12 周:偏好/去重判定(为何提醒或不提醒)
        "note": "迟到图像已保存但不算本次采集成功" if late else
                ("回放图像,不计入真实推理证据" if source == "replay" else ""),
    })


@app.post("/api/image/replay")
def replay_image():
    """第 7/8 周备用路径:上传一张"已授权的真实历史图",标为回放。

    与 /api/image 相同,但强制 source=replay —— 它只用来练界面/反馈闭环,
    不计入真实按需采集的证据。回放图不关联任务成功,late 判定也照常执行。
    """
    return receive_image(force_source="replay")


@app.get("/api/images")
def list_images():
    """图像列表(不含二进制)。支持 group_id / request_id / limit。

    request_id 过滤用于"这次任务对应的图是哪张"的精确关联 ——
    第 7 周验收点:上一次成功的图不能出现在失败任务的证据里。
    """
    group_id = request.args.get("group_id", "").strip()
    req_id = request.args.get("request_id", "").strip()
    try:
        limit = max(1, min(100, int(request.args.get("limit", 20))))
    except ValueError:
        limit = 20
    with _image_lock:
        items = [
            dict(it) for it in _images.values()
            if (not group_id or it.get("group_id") == group_id)
            and (not req_id or it.get("request_id") == req_id)
        ]
    items.sort(key=lambda x: x["received_at_ms"], reverse=True)
    return jsonify({"ok": True, "images": items[:limit], "count": len(items)})


@app.get("/api/image/<image_id>")
def get_image(image_id: str):
    """返回 JPEG 二进制本身(前端 <img src> 指向这里)。"""
    p = IMAGE_DIR / image_id
    if not p.exists() or not p.is_file():
        return jsonify({"ok": False, "error": "image not found"}), 404
    return send_file(p, mimetype="image/jpeg", conditional=True)


@app.get("/api/image/<image_id>/analysis")
def get_image_analysis(image_id: str):
    """第 8 周:单张图的视觉判定 + 输入/结果/反馈三者对应。"""
    with _image_lock:
        meta = _images.get(image_id)
    if not meta:
        return jsonify({"ok": False, "error": "image not found"}), 404
    return jsonify({
        "ok": True,
        "image_id": image_id,
        "input": {
            "request_id": meta.get("request_id"),
            "ts_ms": meta.get("ts_ms"),
            "received_at_ms": meta.get("received_at_ms"),
            "source": meta.get("source"),
            "w": meta.get("w"), "h": meta.get("h"),
        },
        "result": meta.get("vision"),
        "feedback": meta.get("feedback"),
        "late": meta.get("late"),
    })


@app.post("/api/image/<image_id>/feedback")
def image_feedback(image_id: str):
    """第 8 周:人工纠错入口。

    body: {"correct_label": "usable|occluded|...", "note": "..."}
    保留输入、结果、反馈三者对应,便于"比较高分误判与正常样例"。
    """
    body = request.get_json(silent=True) or {}
    correct = str(body.get("correct_label") or "").strip()
    note = str(body.get("note") or "").strip()
    if not correct:
        return jsonify({"ok": False, "error": "correct_label is required"}), 400
    with _image_lock:
        meta = _images.get(image_id)
        if not meta:
            return jsonify({"ok": False, "error": "image not found"}), 404
        meta["feedback"] = {
            "correct_label": correct,
            "note": note,
            "at_ms": int(time.time() * 1000),
            "original_label": (meta.get("vision") or {}).get("label"),
            "original_confidence": (meta.get("vision") or {}).get("confidence"),
        }
        snapshot = dict(meta)
    _persist_images()

    # 第 9 周:用户纠错 = 误判已纠正 → 主动解除这次询问,不再打扰。
    try:
        gid = str(meta.get("group_id") or _default_group_id())
        active = inquiry.get_active(gid)
        if active and active.get("source_image_id") == image_id:
            inquiry.resolve(active["inquiry_id"], note=f"[用户纠错为 {correct}]")
    except Exception as e:
        print(f"[inquiry] resolve after feedback failed: {e}")
    return jsonify({"ok": True, "feedback": snapshot["feedback"]})


# ============================================================
#  第 9 周:视觉事件主动询问 —— 确认 / 忽略 / 冷却时间
#
#  当画面不可用 / 模型失败 / 采集失败时,inquiry 模块生成一次询问;
#  用户可选择"确认重拍"(触发新 snapshot 任务)或"忽略"(进入冷却,
#  期间不再主动打扰)。全部回应带 channel,可区分文字/语音/实体按钮。
# ============================================================

def _inquiry_snapshot_callback(group_id: str, device_id: str, channel: str) -> dict:
    """confirm 时创建新的一次 snapshot 任务(与第 2/7 周同一条任务通道)。"""
    dev = _resolve_device_id(group_id, device_id) or device_id
    return _new_task(group_id, dev, "snapshot", channel=channel or "button")


# 注入回调,必须在任何 confirm 之前
inquiry.set_snapshot_callback(_inquiry_snapshot_callback)


@app.get("/api/inquiry")
def get_inquiry():
    """当前待回应的主动询问(前端轮询用)。group_id 可选。"""
    group_id = request.args.get("group_id", "").strip()
    active = inquiry.get_active(group_id)
    st = inquiry.status(group_id)
    return jsonify({
        "ok": True,
        "inquiry": active,
        "cooldown_active": bool(st and st.get("cooldown_active")),
        "cooldown_remaining_ms": (st or {}).get("cooldown_remaining_ms", 0),
    })


@app.get("/api/inquiries")
def list_inquiries():
    """询问历史(含三类触发原因与用户选择)。"""
    group_id = request.args.get("group_id", "").strip()
    try:
        limit = max(1, min(100, int(request.args.get("limit", 20))))
    except ValueError:
        limit = 20
    items = inquiry.list_recent(group_id, limit)
    return jsonify({"ok": True, "inquiries": items, "count": len(items)})


@app.post("/api/inquiry/<inquiry_id>/confirm")
def confirm_inquiry(inquiry_id: str):
    """用户确认重拍。body 可选 {channel, note}。"""
    body = request.get_json(silent=True) or {}
    r = inquiry.confirm(inquiry_id, str(body.get("channel") or "text"),
                        str(body.get("note") or ""))
    if not r.get("ok"):
        return jsonify(r), 404
    return jsonify(_with_voice({
        "ok": True, "inquiry": r["inquiry"], "task": r.get("task"),
        "late_response": r.get("late_response"),
        "answer": r.get("answer", ""), "intent": "inquiry_confirm",
    }, str(body.get("channel") or "text"), str(body.get("session_id") or ""),
       None, int(time.time() * 1000), r.get("task")))


@app.post("/api/inquiry/<inquiry_id>/ignore")
def ignore_inquiry(inquiry_id: str):
    """用户忽略(拒绝重拍)。进入冷却,不再反复打扰。"""
    body = request.get_json(silent=True) or {}
    r = inquiry.ignore(inquiry_id, str(body.get("channel") or "text"),
                       str(body.get("note") or ""))
    if not r.get("ok"):
        return jsonify(r), 404
    return jsonify(_with_voice({
        "ok": True, "inquiry": r["inquiry"],
        "late_response": r.get("late_response"),
        "answer": r.get("answer", ""), "intent": "inquiry_ignore",
    }, str(body.get("channel") or "text"), str(body.get("session_id") or ""),
       None, int(time.time() * 1000), None))


@app.post("/api/inquiry")
def create_inquiry():
    """手动/教学触发一次询问(演示三类场景用)。

    body: {group_id, device_id, scenario: unusable_vision|model_failed|capture_failed}
    """
    body = request.get_json(silent=True) or {}
    gid = str(body.get("group_id") or _default_group_id())
    dev = str(body.get("device_id") or "") or _resolve_device_id(gid)
    scenario = str(body.get("scenario") or "unusable_vision")
    kw = dict(group_id=gid, device_id=dev)
    if scenario == "model_failed":
        kw["vision_error"] = True
        kw["label"] = None
    elif scenario == "capture_failed":
        kw["reason_hint"] = "capture_failed"
    else:
        kw["label"] = "occluded"
        kw["rejected"] = True
    it = inquiry.maybe_trigger(**kw)
    if not it:
        return jsonify({"ok": False, "error": "未触发询问(可能冷却中或已有待回应询问)", "inquiry": None})
    return jsonify({"ok": True, "inquiry": it})


@app.get("/api/inquiry/runtime")
def inquiry_runtime():
    """演示中说明模型 / 设备 / 服务实际运行位置(任务卡当堂验证要求)。

    诚实声明:视觉基线是服务端 Python 文件里的启发式函数,不跑在设备上;
    摄像头在 ESP32-S3-EYE 上;Flask 服务与页面都在本机。
    """
    return jsonify({
        "ok": True,
        "runtime": {
            "model": {
                "where": "服务端(server/vision.py),Python 进程内",
                "type": "启发式基线(亮度/对比度/边缘/颜色),未训练/未校准",
                "version": vision.MODEL_VERSION,
                "not_on_device": True,
            },
            "device": {
                "where": "ESP32-S3-EYE 开发板(板载 OV2640 + QMA7981)",
                "role": "抓拍 JPEG + IMU 采集 + WiFi 上传,不做模型推理",
            },
            "service": {
                "where": "本机 Flask 服务(0.0.0.0:8000)+ 浏览器页面",
                "role": "存储/关联/触发询问/接收用户选择",
            },
        },
        "honest_note": "视觉判定只回答画面是否可用/被遮挡;置信度未校准、不是准确率;不推断场景/位置/人身安全。",
    })


# ============================================================
#  第 10 周:多源观测状态 —— 区分采集/观测/接收时间与四种状态
# ============================================================

@app.get("/api/sources")
def get_sources():
    """各来源独立状态 + 数据年龄。group_id 可选,stale_ms 可覆盖阈值。"""
    group_id = request.args.get("group_id", "").strip()
    try:
        stale_ms = max(1000, int(request.args.get("stale_ms", sources.DEFAULT_STALE_MS)))
    except ValueError:
        stale_ms = sources.DEFAULT_STALE_MS
    return jsonify(sources.snapshot(group_id, stale_ms))


@app.post("/api/source/event")
def post_source_event():
    """记录一次传感源观测事件(教学/补传/端侧扩展用)。

    body: {source, status, group_id, device_id, collected_at_ms,
           observed_at_ms, raw, note, backfill, event_id}
    """
    body = request.get_json(silent=True) or {}
    r = sources.record(
        source=str(body.get("source") or ""),
        group_id=str(body.get("group_id") or ""),
        device_id=str(body.get("device_id") or ""),
        status=str(body.get("status") or "ok"),
        collected_at_ms=body.get("collected_at_ms"),
        observed_at_ms=body.get("observed_at_ms"),
        raw=body.get("raw") or {},
        note=str(body.get("note") or ""),
        event_id=str(body.get("event_id") or ""),
        backfill=bool(body.get("backfill")),
    )
    return jsonify(r), (200 if r.get("ok") else 400)


@app.get("/api/source/history")
def get_source_history():
    """原始观测历史(保留每次观测,不被最新状态覆盖)。"""
    source = request.args.get("source", "").strip()
    group_id = request.args.get("group_id", "").strip()
    try:
        limit = max(1, min(100, int(request.args.get("limit", 20))))
    except ValueError:
        limit = 20
    items = sources.history(source, group_id, limit)
    return jsonify({"ok": True, "events": items, "count": len(items)})


# ============================================================
#  第 11 周:多源证据上下文 —— 三层数据 + 已知事实/待确认
# ============================================================

@app.get("/api/context")
def get_context():
    """三层上下文:raw(原始观测) / derived(派生状态) / decision(交互决策)。"""
    group_id = request.args.get("group_id", "").strip()
    return jsonify(context.build(group_id))


@app.get("/api/context/explain")
def explain_context():
    """把上下文压成一句可解释回复(NLQ / 播报复用)。"""
    group_id = request.args.get("group_id", "").strip()
    return jsonify(context.explain(group_id))


# ============================================================
#  第 12 周:用户纠错影响后续提醒 —— 显式偏好 / 去重 / 版本回退
# ============================================================

@app.get("/api/prefs")
def get_prefs():
    """当前偏好状态(可查看),group_id 可选。"""
    group_id = request.args.get("group_id", "").strip()
    return jsonify(preferences.get(group_id))


@app.post("/api/prefs/feedback")
def post_prefs_feedback():
    """用户反馈:确认/纠正/忽略/稍后/恢复默认。

    body: {action, group_id, event_key, note, channel, reason}
    """
    body = request.get_json(silent=True) or {}
    r = preferences.feedback(
        group_id=str(body.get("group_id") or _default_group_id()),
        action=str(body.get("action") or ""),
        event_key=str(body.get("event_key") or ""),
        note=str(body.get("note") or ""),
        channel=str(body.get("channel") or "text"),
        reason=str(body.get("reason") or ""),
    )
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/prefs/reset")
def post_prefs_reset():
    """恢复默认(等价于 feedback action=reset,单独入口便于撤回)。"""
    body = request.get_json(silent=True) or {}
    return jsonify(preferences.feedback(
        group_id=str(body.get("group_id") or _default_group_id()),
        action="reset", channel=str(body.get("channel") or "button"),
        note=str(body.get("note") or "用户恢复默认")))


@app.get("/api/prefs/history")
def get_prefs_history():
    """配置版本与用户反馈记录(前后对照)。"""
    group_id = request.args.get("group_id", "").strip()
    try:
        limit = max(1, min(100, int(request.args.get("limit", 20))))
    except ValueError:
        limit = 20
    items = preferences.history(group_id, limit)
    return jsonify({"ok": True, "history": items, "count": len(items),
                    "compare": preferences.compare(group_id)})


@app.post("/api/prefs/rollback")
def post_prefs_rollback():
    """回退到某个配置版本。body: {group_id, to_version}"""
    body = request.get_json(silent=True) or {}
    try:
        ver = int(body.get("to_version"))
    except (TypeError, ValueError):
        return jsonify({"ok": False, "error": "to_version is required"}), 400
    r = preferences.rollback(str(body.get("group_id") or _default_group_id()), ver)
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/prefs/dismiss")
def post_prefs_dismiss():
    """清除某事件的提醒记录(可撤回)。body: {group_id, event_key}"""
    body = request.get_json(silent=True) or {}
    return jsonify(preferences.dismiss_event(
        str(body.get("group_id") or _default_group_id()),
        str(body.get("event_key") or "")))


# ============================================================
#  第 13 周:运行位置清单 + 能力路由 + 推理接入记录
# ============================================================

@app.get("/api/runtime/map")
def runtime_map_endpoint():
    """三层运行位置清单(设备/近端边缘/服务器)+ 能力表 + 断网可用性。"""
    return jsonify(runtime_map.capability_map())


@app.get("/api/runtime/route")
def runtime_route():
    """能力路由:给定 capability 与 online 状态,决定本地或提示不可用。"""
    cap = request.args.get("capability", "").strip()
    online = request.args.get("online", "true").lower() not in ("false", "0", "no")
    r = runtime_map.route(cap, online)
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/runtime/inference-record")
def runtime_inference_record():
    """登记推理接入记录(注入需标识,不冒充目标端真实推理)。"""
    body = request.get_json(silent=True) or {}
    r = runtime_map.record_inference(
        capability_id=str(body.get("capability_id") or "target_device_infer"),
        evidence_kind=str(body.get("evidence_kind") or "injected"),
        tier=str(body.get("tier") or "device"),
        detail=str(body.get("detail") or ""),
        target_device_verified=bool(body.get("target_device_verified")),
    )
    return jsonify(r), (200 if r.get("ok") else 400)


@app.get("/api/runtime/inference-record")
def runtime_inference_records():
    """推理接入记录清单(真实目标端 vs 近端边缘 vs 注入)。"""
    try:
        limit = max(1, min(100, int(request.args.get("limit", 20))))
    except ValueError:
        limit = 20
    include_injected = request.args.get("include_injected", "true").lower() not in ("false", "0", "no")
    return jsonify(runtime_map.inference_records(include_injected, limit))


# ============================================================
#  第 14 周:离线队列 —— 本地已保存 ≠ 远端已收,恢复后正确补传
# ============================================================

@app.get("/api/offline/queue")
def offline_queue_status():
    """队列状态:在线/待发送/已接收/失败分布 + 双重状态提示。"""
    try:
        limit = max(1, min(100, int(request.args.get("limit", 50))))
    except ValueError:
        limit = 50
    return jsonify(offline.queue_status(limit))


@app.post("/api/offline/enqueue")
def offline_enqueue():
    """本地入队:body {kind, payload, original_at_ms, note, expires_ms, group_id}。"""
    body = request.get_json(silent=True) or {}
    # capacity 可覆盖(教学测试队列满场景用),但要夹在合理区间避免误用
    try:
        capacity = max(1, min(1000, int(body.get("capacity", offline.DEFAULT_CAPACITY))))
    except (TypeError, ValueError):
        capacity = offline.DEFAULT_CAPACITY
    r = offline.enqueue(
        kind=str(body.get("kind") or "observation"),
        payload=body.get("payload") or {},
        original_at_ms=body.get("original_at_ms"),
        note=str(body.get("note") or ""),
        expires_ms=body.get("expires_ms"),
        group_id=str(body.get("group_id") or ""),
        capacity=capacity,
    )
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/offline/flush")
def offline_flush():
    """恢复网络后受控补传:sent ≠ received,received 需真实 ack。"""
    body = request.get_json(silent=True) or {}
    try:
        limit = max(1, min(100, int(body.get("limit", 100))))
    except (TypeError, ValueError):
        limit = 100
    r = offline.flush(limit)
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/offline/ack")
def offline_ack():
    """远端真实 ack 后才置 received。body: {msg_id}"""
    body = request.get_json(silent=True) or {}
    r = offline.ack_received(str(body.get("msg_id") or ""))
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/offline/fail")
def offline_fail():
    """显式标记失败(不静默隐藏)。body: {msg_id, reason}"""
    body = request.get_json(silent=True) or {}
    r = offline.mark_failed(str(body.get("msg_id") or ""), str(body.get("reason") or ""))
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/offline/event")
def offline_event():
    """状态注入(断网/恢复/队列满/丢包),明确标识非真实链路切换。"""
    body = request.get_json(silent=True) or {}
    return jsonify(offline.inject_event(str(body.get("event") or ""),
                                        str(body.get("detail") or "")))


# ============================================================
#  第 15 周:异常序列注入与系统联调(去重/过期/取消不复活)
# ============================================================

@app.get("/api/chaos/sequence")
def chaos_sequences():
    """确定性异常序列清单(重复/迟到/过期/乱序/服务不可用)。"""
    return jsonify(chaos.sequences())


@app.post("/api/chaos/inject")
def chaos_inject():
    """运行一个异常序列。body: {sequence}"""
    body = request.get_json(silent=True) or {}
    seq = str(body.get("sequence") or "")
    r = chaos.run_sequence(seq)
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/chaos/dedup-check")
def chaos_dedup_check():
    """事件去重检查。body: {event_key, kind}"""
    body = request.get_json(silent=True) or {}
    return jsonify(chaos.register_event(
        str(body.get("event_key") or ""), str(body.get("kind") or "observation")))


@app.post("/api/chaos/task-final")
def chaos_task_final():
    """任务终态裁决:取消/过期/迟到回执不复活不执行。"""
    body = request.get_json(silent=True) or {}
    return jsonify(chaos.check_task_final(
        str(body.get("request_id") or ""),
        str(body.get("status") or "completed"),
        late_ack=bool(body.get("late_ack")),
        cancelled=bool(body.get("cancelled")),
        expires_at_ms=body.get("expires_at_ms"),
    ))


@app.get("/api/chaos/report")
def chaos_report():
    """异常序列回归报告 + 剩余问题清单。"""
    try:
        limit = max(1, min(100, int(request.args.get("limit", 20))))
    except ValueError:
        limit = 20
    return jsonify(chaos.report(limit))


# ============================================================
#  第 16 周:体验测试 —— 任务、观察记录、指标(不补造参与者)
# ============================================================

@app.get("/api/usertest/tasks")
def usertest_tasks():
    return jsonify(usertest.tasks())


@app.post("/api/usertest/record")
def usertest_record():
    """记录一次真实观察。body: {task_id, participant_type, outcome, note, round_no, ...}"""
    body = request.get_json(silent=True) or {}
    r = usertest.record(
        task_id=str(body.get("task_id") or ""),
        participant_type=str(body.get("participant_type") or ""),
        outcome=str(body.get("outcome") or ""),
        participant_id=str(body.get("participant_id") or ""),
        note=str(body.get("note") or ""),
        round_no=int(body.get("round_no") or 2),
        duration_ms=body.get("duration_ms"),
        age_group=str(body.get("age_group") or "adult"),
        injection=bool(body.get("injection")),
    )
    return jsonify(r), (200 if r.get("ok") else 400)


@app.get("/api/usertest/metrics")
def usertest_metrics():
    try:
        rn = request.args.get("round_no")
        round_no = int(rn) if rn else None
    except ValueError:
        round_no = None
    return jsonify(usertest.metrics(round_no))


@app.get("/api/usertest/report")
def usertest_report():
    return jsonify(usertest.report())


# ============================================================
#  第 17 周:模块迁移 —— 可复用模块 / 方案 / 前后对照 / 发布索引
# ============================================================

@app.get("/api/migration/modules")
def migration_modules():
    return jsonify(migration.modules())


@app.post("/api/migration/plan")
def migration_plan():
    """登记迁移方案。body: {module_id, target_project, change_desc, external_deps, pending_verify, hardware_available}"""
    body = request.get_json(silent=True) or {}
    r = migration.add_plan(
        module_id=str(body.get("module_id") or ""),
        target_project=str(body.get("target_project") or ""),
        change_desc=str(body.get("change_desc") or ""),
        external_deps=str(body.get("external_deps") or ""),
        pending_verify=str(body.get("pending_verify") or ""),
        hardware_available=bool(body.get("hardware_available", True)),
    )
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/migration/compare")
def migration_compare_add():
    """记录修改前后对照。body: {plan_id, before, after, evidence, regression}"""
    body = request.get_json(silent=True) or {}
    r = migration.add_compare(
        plan_id=str(body.get("plan_id") or ""),
        before=str(body.get("before") or ""),
        after=str(body.get("after") or ""),
        evidence=str(body.get("evidence") or ""),
        regression=str(body.get("regression") or ""),
    )
    return jsonify(r), (200 if r.get("ok") else 400)


@app.post("/api/migration/publish")
def migration_publish():
    """加入发布索引。body: {plan_id, index_note}"""
    body = request.get_json(silent=True) or {}
    return jsonify(migration.publish(
        plan_id=str(body.get("plan_id") or ""),
        index_note=str(body.get("index_note") or "")))


@app.get("/api/migration/index")
def migration_index():
    return jsonify(migration.index())


# ============================================================
#  第 18 周:现场验收 —— 核心任务 / 证据类型 / 未完成能力
# ============================================================

@app.get("/api/acceptance/scripts")
def acceptance_scripts():
    return jsonify(acceptance.scripts())


@app.post("/api/acceptance/run")
def acceptance_run():
    """记录一次现场核心任务。body: {task_id, evidence_type, passed, detail, ...}"""
    body = request.get_json(silent=True) or {}
    r = acceptance.run_task(
        task_id=str(body.get("task_id") or ""),
        evidence_type=str(body.get("evidence_type") or ""),
        passed=bool(body.get("passed")),
        detail=str(body.get("detail") or ""),
        result_matches_report=bool(body.get("result_matches_report", True)),
        external_fault=bool(body.get("external_fault")),
        retest_needed=bool(body.get("retest_needed")),
    )
    return jsonify(r), (200 if r.get("ok") else 400)


@app.get("/api/acceptance/report")
def acceptance_report():
    return jsonify(acceptance.report())


@app.get("/api/acceptance/gaps")
def acceptance_gaps():
    return jsonify(acceptance.gaps())


if __name__ == "__main__":
    _load_existing()
    _load_tasks()
    _load_events()
    _load_images()
    inquiry.load()
    sources.load()
    preferences.load()
    offline.load()
    chaos.load()
    usertest.load()
    migration.load()
    acceptance.load()
    # 0.0.0.0 让板子能通过局域网 IP 访问
    app.run(host="0.0.0.0", port=8000, debug=False, threaded=True)
