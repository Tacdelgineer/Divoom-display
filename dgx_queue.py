#!/usr/bin/env python3
"""
DGX Compute Queue collector for AI Desk Dashboard.

Reuses the user's existing DGX infrastructure over SSH in a single lightweight probe:
- ~/.local/bin/dgx-queue status --json (Pueue-backed GPU/CPU queue + GB10 telemetry)
- ~/.local/bin/dgx-gate status --json (production admission gate + ComfyUI/Blender claims)
- nvidia-smi (GPU utilization + temperature)
- Actual job progress ONLY when genuinely reported in task output (never invented)

Completely optional: returns NOT CONFIGURED cleanly when dgx_host is unset.
"""
from __future__ import annotations

import datetime
import json
import os
import re
import threading
import time
from typing import Any, Dict, List, Optional

from config import get_cache_path
from models import DgxQueueStatus, MetricItem, PageData
from subproc import run_hidden


# Strict regexes for real progress emitted by Blender / tqdm / ffmpeg / custom renderers
_BLENDER_FRAME_RE = re.compile(r"Fra:(\d+)\b.*?(?:Sample\s+(\d+)/(\d+))?", re.IGNORECASE)
_PERCENT_RE = re.compile(r"(?<!\d)(\d{1,3})(?:\.\d+)?%")
_STEP_FRAC_RE = re.compile(r"\b(?:frame|step|sample|iter|epoch)\s*(\d+)\s*/\s*(\d+)\b", re.IGNORECASE)


def parse_real_progress_pct(log_tail: str) -> Optional[float]:
    """
    Extract actual numeric progress (0-100) from the tail of a running job's log.
    Returns None if no genuine progress indicator is found — NEVER fabricates progress.
    """
    if not log_tail:
        return None
    lines = [ln.strip() for ln in log_tail.splitlines() if ln.strip()]
    for ln in reversed(lines[-25:]):
        # 1. Explicit step/frame/sample fraction (e.g. "Sample 32/48", "Frame 120/240")
        m_frac = _STEP_FRAC_RE.search(ln)
        if m_frac:
            cur, tot = int(m_frac.group(1)), int(m_frac.group(2))
            if 0 <= cur <= tot and tot > 0:
                return round((cur / tot) * 100.0, 1)
        # 2. Explicit percentage (e.g. tqdm "64%|██████|" or "Progress: 64%")
        m_pct = _PERCENT_RE.search(ln)
        if m_pct:
            val = int(m_pct.group(1))
            if 0 <= val <= 100:
                return float(val)
    return None


def _clean_workload_label(label: Optional[str], max_len: int = 20) -> Optional[str]:
    if not label:
        return None
    clean = " ".join(str(label).strip().split())
    if not clean:
        return None
    return clean.upper()[:max_len]


class DgxQueueCollector:
    """
    Lightweight SSH collector for DGX Compute Queue (reusing dgx-queue + dgx-gate).
    Protected by lock + 8-second minimum poll interval so SSH never stacks.
    """

    _ssh_lock = threading.Lock()
    _mem_cache: Dict[str, Dict[str, Any]] = {}
    MIN_POLL_SEC = 8.0

    def __init__(self, host: str = "", cache_file: Optional[str] = None):
        self.host = (host or "").strip()
        self.cache_file = cache_file or get_cache_path(".dgx_queue_cache.json")

    def _read_disk_cache(self) -> Optional[Dict[str, Any]]:
        if os.path.exists(self.cache_file):
            try:
                with open(self.cache_file, "r", encoding="utf-8") as f:
                    return json.load(f)
            except Exception:
                pass
        return None

    def _write_disk_cache(self, payload: Dict[str, Any]) -> None:
        try:
            with open(self.cache_file, "w", encoding="utf-8") as f:
                json.dump(payload, f, indent=2)
        except Exception:
            pass

    @staticmethod
    def _format_time_ago(seconds_ago: float) -> str:
        if seconds_ago < 60:
            return "JUST NOW"
        mins = int(seconds_ago // 60)
        if mins < 60:
            return f"{mins}M AGO"
        hrs = mins // 60
        if hrs < 24:
            return f"{hrs}H AGO"
        return f"{hrs // 24}D AGO"

    def _probe_remote(self) -> Optional[Dict[str, Any]]:
        """Run a single lightweight Python probe on the DGX over SSH."""
        remote_py = (
            "import json,os,subprocess\n"
            "out={'gpu_name':'NVIDIA GB10','gpu_util':None,'gpu_temp':None,'mem_avail_gib':None,'mem_total_gib':None,'queue':None,'gate':None,'running_log_tail':''}\n"
            "try:\n"
            "  smi=subprocess.check_output(['nvidia-smi','--query-gpu=name,utilization.gpu,temperature.gpu','--format=csv,noheader,nounits'],text=True,timeout=2).strip()\n"
            "  p=[x.strip() for x in smi.splitlines()[0].split(',')]\n"
            "  if len(p)>=3:\n"
            "    out['gpu_name']=p[0]\n"
            "    try: out['gpu_util']=float(p[1])\n"
            "    except Exception: pass\n"
            "    try: out['gpu_temp']=int(float(p[2]))\n"
            "    except Exception: pass\n"
            "except Exception: pass\n"
            "try:\n"
            "  mi={}\n"
            "  for l in open('/proc/meminfo'):\n"
            "    if ':' in l:\n"
            "      k,v=l.split(':',1); mi[k.strip()]=int(v.strip().split()[0])\n"
            "  tot=mi.get('MemTotal',0)/(1024*1024); av=mi.get('MemAvailable',0)/(1024*1024)\n"
            "  if tot>0: out['mem_total_gib']=round(tot,2); out['mem_avail_gib']=round(av,2)\n"
            "except Exception: pass\n"
            "qbin=os.path.expanduser('~/.local/bin/dgx-queue')\n"
            "if os.path.exists(qbin):\n"
            "  try:\n"
            "    qraw=subprocess.check_output([qbin,'status','--json'],text=True,timeout=3)\n"
            "    qd=json.loads(qraw)\n"
            "    out['queue']={'telemetry':qd.get('telemetry',{}),'summary':qd.get('summary',{})}\n"
            "    # Find first running gpu or cpu task id and fetch redacted log tail for genuine progress\n"
            "    summ=qd.get('summary',{})\n"
            "    run_id=None\n"
            "    for grp in ('gpu','cpu','default'):\n"
            "      rlist=(summ.get(grp) or {}).get('running') or []\n"
            "      if rlist:\n"
            "        run_id=rlist[0].get('id'); break\n"
            "    if run_id is not None:\n"
            "      try:\n"
            "        lr=subprocess.check_output([qbin,'log',str(run_id)],text=True,timeout=2)\n"
            "        out['running_log_tail']=lr[-1500:]\n"
            "      except Exception: pass\n"
            "  except Exception: pass\n"
            "gbin=os.path.expanduser('~/.local/bin/dgx-gate')\n"
            "if os.path.exists(gbin):\n"
            "  try:\n"
            "    graw=subprocess.check_output([gbin,'status','--json'],text=True,timeout=2)\n"
            "    out['gate']=json.loads(graw)\n"
            "  except Exception: pass\n"
            "print(json.dumps(out))\n"
        )
        cmd = [
            "ssh",
            "-o", "ConnectTimeout=2",
            "-o", "BatchMode=yes",
            "-o", "StrictHostKeyChecking=no",
            self.host,
            "python3", "-",
        ]
        try:
            res = run_hidden(cmd, input=remote_py, capture_output=True, text=True, timeout=4.5)
            if res.returncode == 0 and res.stdout.strip():
                return json.loads(res.stdout.strip().splitlines()[-1])
        except Exception:
            return None
        return None

    def _parse_snapshot(self, raw: Dict[str, Any]) -> DgxQueueStatus:
        gpu_name = raw.get("gpu_name") or "NVIDIA GB10"
        gpu_util = raw.get("gpu_util")
        gpu_temp = raw.get("gpu_temp")
        mem_tot = raw.get("mem_total_gib")
        mem_av = raw.get("mem_avail_gib")

        q = raw.get("queue") or {}
        telem = q.get("telemetry") or {}
        summary = q.get("summary") or {}

        if gpu_util is None and telem.get("gpu_util_pct") is not None:
            gpu_util = float(telem["gpu_util_pct"])
        if mem_tot is None and telem.get("mem_total_gib") is not None:
            mem_tot = float(telem["mem_total_gib"])
        if mem_av is None and telem.get("mem_available_gib") is not None:
            mem_av = float(telem["mem_available_gib"])

        mem_used = None
        mem_util_pct = None
        if mem_tot and mem_av is not None and mem_tot > 0:
            mem_used = max(0.0, mem_tot - mem_av)
            mem_util_pct = round((mem_used / mem_tot) * 100.0, 1)

        # Running workload & queued jobs from dgx-queue summary (GPU group first, then CPU/default)
        running_label: Optional[str] = None
        running_id: Optional[int] = None
        running_group: Optional[str] = None
        queued_entries: List[Dict[str, Any]] = []

        for grp in ("gpu", "cpu", "default"):
            g = summary.get(grp) or {}
            if running_label is None:
                rlist = g.get("running") or []
                if rlist:
                    running_label = rlist[0].get("label") or f"{grp.upper()} JOB #{rlist[0].get('id')}"
                    running_id = rlist[0].get("id")
                    running_group = grp
            for qitem in (g.get("queued") or []):
                queued_entries.append(qitem)

        # Fallback: check dgx-gate production claims / ComfyUI / unmanaged Blender if queue is idle
        gate = raw.get("gate") or {}
        gate_state = gate.get("reason")
        if running_label is None:
            prod = gate.get("production") or []
            if prod:
                running_label = str(prod[0])
                running_group = "gate"
            else:
                comfy = telem.get("comfyui") or {}
                for port, cinfo in comfy.items():
                    if isinstance(cinfo, dict) and (cinfo.get("running") or 0) > 0:
                        running_label = f"COMFYUI :{port}"
                        running_group = "comfyui"
                        break
                if running_label is None and (telem.get("unmanaged_blender_pids") or []):
                    running_label = "BLENDER (UNMANAGED)"
                    running_group = "blender"

        # Add ComfyUI pending jobs if any
        comfy_pending = 0
        for cinfo in (telem.get("comfyui") or {}).values():
            if isinstance(cinfo, dict):
                comfy_pending += int(cinfo.get("pending") or 0)

        queued_count = len(queued_entries) + comfy_pending
        next_label = None
        if queued_entries:
            next_label = queued_entries[0].get("label") or f"JOB #{queued_entries[0].get('id')}"
        elif comfy_pending > 0:
            next_label = "COMFYUI QUEUED"

        # Genuine progress ONLY when reported in task log tail (never invented!)
        progress_pct = None
        if running_id is not None:
            progress_pct = parse_real_progress_pct(raw.get("running_log_tail") or "")

        return DgxQueueStatus(
            host=self.host,
            configured=True,
            online=True,
            gpu_name=gpu_name,
            gpu_util_pct=gpu_util,
            gpu_temp_c=gpu_temp,
            mem_util_pct=mem_util_pct,
            mem_used_gib=round(mem_used, 1) if mem_used is not None else None,
            mem_total_gib=round(mem_tot, 1) if mem_tot is not None else None,
            running_job_label=_clean_workload_label(running_label, 22),
            running_job_id=running_id,
            running_job_group=running_group,
            running_job_progress_pct=progress_pct,
            queued_count=queued_count,
            next_queued_label=_clean_workload_label(next_label, 20),
            gate_state=gate_state,
            fetched_at=datetime.datetime.now(datetime.timezone.utc).isoformat(),
            authority="AUTHORITATIVE",
        )

    def collect(self) -> PageData:
        if not self.host:
            status = DgxQueueStatus(host="", configured=False, online=False, authority="UNAVAILABLE")
            return PageData(
                page_id="dgx_queue",
                title="DGX COMPUTE",
                badge="NOT CONFIGURED",
                badge_color="gray",
                is_offline=True,
                offline_msg="NOT CONFIGURED",
                offline_sub="Optional remote node",
                footer_left="DGX QUEUE",
                footer_right="UNCONFIGURED",
                source_info="Unconfigured (optional; set Remote GPU SSH host in Settings)",
                metrics_provenance={"status": "UNCONFIGURED (UNAVAILABLE)"},
                dgx_queue_data=status,
            )

        now = time.time()
        raw = None
        cached_entry = self._mem_cache.get(self.host)
        if cached_entry and (now - cached_entry["ts"] < self.MIN_POLL_SEC):
            raw = cached_entry["raw"]
        elif self._ssh_lock.acquire(blocking=False):
            try:
                raw = self._probe_remote()
                if raw is not None:
                    self._mem_cache[self.host] = {"ts": time.time(), "raw": raw}
                    disk_snap = dict(raw)
                    disk_snap["timestamp"] = time.time()
                    self._write_disk_cache(disk_snap)
            finally:
                self._ssh_lock.release()
        elif cached_entry:
            raw = cached_entry["raw"]

        if raw is not None:
            st = self._parse_snapshot(raw)
            gpu_val = f"{int(round(st.gpu_util_pct))}%" if st.gpu_util_pct is not None else "N/A"
            temp_s = f"{st.gpu_temp_c}°C" if st.gpu_temp_c is not None else "N/A"
            mem_s = f"{int(round(st.mem_util_pct))}% MEM" if st.mem_util_pct is not None else "MEM N/A"
            run_val = st.running_job_label or "IDLE"
            prog_s = f"{int(round(st.running_job_progress_pct))}%" if st.running_job_progress_pct is not None else None
            q_val = f"{st.queued_count} {'JOB' if st.queued_count == 1 else 'JOBS'}"

            return PageData(
                page_id="dgx_queue",
                title="DGX COMPUTE",
                badge="ONLINE" if st.running_job_label is None else "BUSY",
                badge_color="amber" if st.running_job_label else "green",
                is_offline=False,
                primary_metric=MetricItem(
                    label="GPU LOAD",
                    value=gpu_val,
                    pct=st.gpu_util_pct,
                    reset=f"{temp_s} · {mem_s}",
                    authority="AUTHORITATIVE" if st.gpu_util_pct is not None else "UNAVAILABLE",
                ),
                secondary_metric=MetricItem(
                    label="RUNNING",
                    value=run_val,
                    pct=st.running_job_progress_pct,
                    reset=prog_s,
                    authority="AUTHORITATIVE",
                ),
                extra_metrics=[
                    MetricItem(
                        label="QUEUE",
                        value=q_val,
                        reset=st.next_queued_label or "NONE",
                        authority="AUTHORITATIVE",
                    )
                ],
                footer_left=f"QUEUE: {q_val}",
                footer_right=f"NEXT: {st.next_queued_label or 'NONE'}",
                source_info=f"ssh://{self.host} (dgx-queue + dgx-gate + nvidia-smi)",
                metrics_provenance={
                    "GPU": "remote nvidia-smi (AUTHORITATIVE)",
                    "QUEUE": "remote dgx-queue status --json (AUTHORITATIVE)",
                    "GATE": "remote dgx-gate status --json (AUTHORITATIVE)",
                    "PROGRESS": "task log tail (AUTHORITATIVE)" if st.running_job_progress_pct is not None else "UNAVAILABLE",
                },
                dgx_queue_data=st,
            )

        # Offline fallback with last-seen timestamp
        disk = self._read_disk_cache()
        last_seen = self._format_time_ago(time.time() - disk["timestamp"]) if (disk and "timestamp" in disk) else "NEVER"
        st_off = DgxQueueStatus(
            host=self.host,
            configured=True,
            online=False,
            authority="UNAVAILABLE",
            last_seen=last_seen,
        )
        return PageData(
            page_id="dgx_queue",
            title="DGX COMPUTE",
            badge="OFFLINE",
            badge_color="red",
            is_offline=True,
            offline_msg="OFFLINE",
            offline_sub=last_seen,
            footer_left=f"HOST: {self.host}",
            footer_right="OFFLINE",
            source_info=f"ssh://{self.host} (unreachable; last seen {last_seen})",
            metrics_provenance={"status": "OFFLINE (UNAVAILABLE)"},
            dgx_queue_data=st_off,
        )
