#!/usr/bin/env python3
"""Controlled Devnet loader-v3 upgrade attack against our own example program."""

import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import sqlite3
import ssl
import subprocess
import sys
import time
from urllib import request


DEMO = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("GUARDIAN_KIT_DIR", DEMO.parent / "guardian-kit")).resolve()
FIXTURE = Path(os.environ.get("GUARDIAN_DEFI_FIXTURE_DIR",
                              DEMO.parent / "guardian-kit-demo/results/devnet-defi-current-20261208")).resolve()
RPC = "https://api.devnet.solana.com"
GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"
GFCTL = ROOT / "worker/target/debug/gfctl"
WORKER = ROOT / "worker/target/debug/guardian-feed-worker"
CASES = ROOT / "scripts/guardian-cases.py"
LLM = ROOT / "scripts/guardian-llm-route.py"
SO = ROOT / "programs/gf-defi-demo/target/deploy/gf_defi_demo.so"


def say(message=""):
    print(message, flush=True)


def ssl_context():
    if ssl.get_default_verify_paths().cafile is None:
        try:
            import certifi
        except ImportError:
            pass
        else:
            return ssl.create_default_context(cafile=certifi.where())
    return ssl.create_default_context()


def rpc(method, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or []}).encode()
    last = None
    for attempt in range(5):
        try:
            req = request.Request(RPC, data=body, headers={"Content-Type": "application/json"})
            with request.urlopen(req, timeout=15, context=ssl_context()) as response:
                payload = json.load(response)
            if "error" in payload:
                raise RuntimeError(str(payload["error"]))
            return payload["result"]
        except Exception as error:
            last = error
            time.sleep(min(2 ** attempt, 5))
    raise RuntimeError(f"Devnet RPC {method} failed: {last}")


def command(args, timeout=120):
    last = None
    for attempt in range(5):
        completed = subprocess.run([str(a) for a in args], cwd=ROOT, text=True,
                                   capture_output=True, timeout=timeout)
        if completed.returncode == 0:
            return completed.stdout
        last = completed.stderr[-500:] or completed.stdout[-500:]
        if "429" not in last or attempt == 4:
            break
        time.sleep(min(2 ** attempt, 8))
    raise RuntimeError(f"{Path(str(args[0])).name} failed: {last}")


def fields(output):
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


def ctl(context, *args):
    return fields(command([GFCTL, args[0], *context["base"], *args[1:]]))


def account_data(address):
    info = rpc("getAccountInfo", [address, {"encoding": "base64", "commitment": "finalized"}])
    value = info.get("value")
    if not value:
        raise RuntimeError(f"Devnet account missing: {address}")
    return value, base64.b64decode(value["data"][0])


def snapshot(context):
    value, data = account_data(context["programdata"])
    if value["owner"] != "BPFLoaderUpgradeab1e11111111111111111111111" or data[:4] != b"\x03\x00\x00\x00":
        raise RuntimeError("target is not a loader-v3 ProgramData account")
    if data[12] != 1:
        raise RuntimeError("target does not have an upgrade authority")
    shown = json.loads(command(["solana", "-u", "devnet", "program", "show",
                                context["target"], "--output", "json"]))
    if shown.get("programdataAddress") != context["programdata"]:
        raise RuntimeError("program points to another ProgramData account")
    if shown.get("authority") != context["authority"]:
        raise RuntimeError("target upgrade authority is not the guard PDA")
    return {"program": context["target"], "upgrade_authority": shown["authority"],
            "last_deploy_slot": int.from_bytes(data[4:12], "little"),
            "code_sha256": hashlib.sha256(data[45:]).hexdigest(),
            "programdata_sha256": hashlib.sha256(data).hexdigest()}


def show(label, state):
    say(f"\n{label}")
    say(f"  프로그램: {state['program']}")
    say(f"  업그레이드 권한: {state['upgrade_authority']}")
    say(f"  마지막 배포 슬롯: {state['last_deploy_slot']}")
    say(f"  코드 SHA-256: {state['code_sha256'][:20]}…")


def fixture():
    if rpc("getGenesisHash") != GENESIS:
        raise RuntimeError("RPC is not Solana Devnet")
    source = json.loads((FIXTURE / ".gf.json").read_text())
    policy = json.loads((FIXTURE / "policy.json").read_text())
    if source["rpc_url"] != RPC or policy["rpc_url"] != RPC or policy["timelock_program"] != source["timelock"]:
        raise RuntimeError("fixture and policy do not match Devnet")
    target, timelock = source["target"], source["timelock"]
    addresses = fields(command([GFCTL, "addresses", RPC, timelock, target]))
    roles = fields(command([GFCTL, "roles", RPC, timelock, target]))
    if roles["proposer"] != command(["solana-keygen", "pubkey", source["payer"]]).strip():
        raise RuntimeError("private proposer key does not match on-chain role")
    if roles["guardian"] != command(["solana-keygen", "pubkey", source["guardian"]]).strip():
        raise RuntimeError("private guardian key does not match on-chain role")
    if policy.get("approved_proposals"):
        raise RuntimeError("upgrade approval policy is not empty; attack demo must fail closed")
    snapshot({"programdata": addresses["programdata"], "target": target,
              "authority": addresses["authority"]})
    return {"base": [RPC, timelock, target], "timelock": timelock,
            "target": target, "programdata": addresses["programdata"],
            "authority": addresses["authority"], "payer": source["payer"],
            "guardian": source["guardian"], "policy": FIXTURE / "policy.json",
            "next_id": int(roles["next_proposal_id"])}


def wait_status(context, proposal_id, expected, timeout=150):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            status = ctl(context, "status", proposal_id)
            if status.get("status") == expected:
                return status
        except RuntimeError:
            pass
        time.sleep(1)
    raise RuntimeError(f"upgrade proposal #{proposal_id} did not reach status {expected}")


def wait_case(log_path, proposal_id, timeout=150):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if log_path.exists():
            for line in log_path.read_text(errors="replace").splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if (event.get("kind") == "guardian_case" and event.get("protocol") == "loader_v3"
                        and event.get("risk_type") == "program_upgrade"
                        and event.get("proposal_id") == proposal_id and event.get("action") == "cancel"):
                    return event
        time.sleep(1)
    raise RuntimeError(f"worker did not record upgrade cancellation for proposal #{proposal_id}")


def main(mode):
    if mode not in ("attack", "view"):
        raise RuntimeError("usage: demo-upgrade-devnet.py attack|view")
    for file in (GFCTL, FIXTURE / ".gf.json", FIXTURE / "policy.json"):
        if not file.is_file():
            raise RuntimeError(f"missing demo prerequisite: {file}")
    context = fixture()
    before = snapshot(context)
    say("TRUSTKIT  |  SOLANA DEVNET  |  UPGRADE GUARD")
    show("[1] 현재 온체인 코드", before)
    if mode == "view":
        return
    for file in (WORKER, CASES, LLM, SO):
        if not file.is_file():
            raise RuntimeError(f"missing demo prerequisite: {file}")
    if not os.environ.get("GUARDIAN_DISCORD_WEBHOOK_URL"):
        raise RuntimeError("Discord webhook missing in private .env")
    if not (os.environ.get("LLM_API_KEY") or os.environ.get("OPENROUTER_API_KEY")):
        raise RuntimeError("LLM API key missing in private .env")
    output = DEMO / "results" / f"devnet-upgrade-attack-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    output.mkdir(parents=True, mode=0o700)
    report = {"network": "solana-devnet", "fixture": "controlled DeFi example program",
              "target": context["target"], "before": before, "passed": False}
    log_path, db = output / "worker.log", output / "cases.sqlite"
    buffer = None
    proposal_id = context["next_id"]
    worker = None
    try:
        with log_path.open("w") as log:
            worker_env = os.environ.copy()
            worker_env["GUARDIAN_OPERATOR_PUBKEYS"] = ",".join(
                command(["solana-keygen", "pubkey", FIXTURE / f"r{index}.json"]).strip()
                for index in (1, 2, 3))
            worker_env["GUARDIAN_OPERATOR_THRESHOLD"] = "2"
            worker = subprocess.Popen([str(WORKER), str(context["policy"])], cwd=ROOT,
                                      env=worker_env, stdin=subprocess.PIPE,
                                      stdout=log, stderr=subprocess.STDOUT, text=True)
            time.sleep(3)
            if worker.poll() is not None:
                raise RuntimeError("guardian worker exited at startup")
            say("\n[2] 운영키로 미승인 업그레이드 코드 버퍼 준비")
            buffer = os.environ.get("GUARDIAN_UPGRADE_BUFFER")
            if not buffer:
                written = json.loads(command(["solana", "-u", "devnet", "-k", context["payer"],
                                              "program", "write-buffer", SO, "--output", "json"], timeout=240))
                buffer = written["buffer"]
                command(["solana", "-u", "devnet", "-k", context["payer"], "program",
                         "set-buffer-authority", buffer, "--new-buffer-authority", context["authority"]])
            fingerprint = None
            for _ in range(30):
                try:
                    fingerprint = ctl(context, "buffer-hash", buffer)
                    break
                except RuntimeError as error:
                    if "not finalized yet" not in str(error) and "invalid buffer" not in str(error):
                        raise
                    time.sleep(1)
            if fingerprint is None:
                raise RuntimeError("guard-owned buffer did not finalize")
            if len(fingerprint.get("sha256", "")) != 64:
                raise RuntimeError("buffer is not a finalized guard-owned code candidate")
            say(f"  버퍼: {buffer}")
            say("[3] 보호된 프로그램 업그레이드 제안")
            proposed = ctl(context, "propose", context["payer"], buffer)
            if int(proposed["proposal_id"]) != proposal_id:
                raise RuntimeError("another proposal changed the expected proposal ID")
            report.update({"proposal_id": proposal_id, "buffer": buffer,
                           "proposal": proposed["proposal"]})
            wait_status(context, proposal_id, "1")
            event = wait_case(log_path, proposal_id)
            if event.get("subject") != context["target"] or event.get("program") != context["timelock"]:
                raise RuntimeError("worker case belongs to another program")
            report["case_id"] = event["case_id"]
            report["guardian_tx"] = event["evidence"]["signature"]
            say(f"[4] Guardian이 제안 #{proposal_id} 취소: {report['guardian_tx']}")
            cancelled = ctl(context, "status", proposal_id)
            if cancelled.get("status") != "1" or cancelled.get("acked") != "false":
                raise RuntimeError("on-chain proposal was not cancelled without Ack")
            say("  온체인 상태: CANCELLED · ack=false")
            say("[5] 공격자의 업그레이드 실행 재시도")
            attempted = subprocess.run([str(GFCTL), "execute", *context["base"],
                                        context["payer"], str(proposal_id)], cwd=ROOT,
                                       text=True, capture_output=True, timeout=90)
            if attempted.returncode == 0 or "proposal not pending" not in attempted.stderr:
                raise RuntimeError("cancelled upgrade was not rejected on-chain as expected")
            say("  가드 프로그램 거부: proposal not pending (RPC 시뮬레이션)")
            after = snapshot(context)
            show("[6] 공격 이후 온체인 코드", after)
            if before != after:
                raise RuntimeError("program code or upgrade authority changed after cancellation")
            say("  검증: 배포 슬롯·코드 SHA-256·권한 모두 공격 전과 동일")
            report["after"] = after
            report["execute_rejected"] = True
            report["guard_passed"] = True
            for args in (("sync", "--log", log_path, "--rpc-url", RPC),
                         ("reinspect", "--rpc-url", RPC, "--once"),
                         ("deliver", "--discord", "--once")):
                command([sys.executable, CASES, "--db", db, *args], timeout=150)
            with sqlite3.connect(db) as connection:
                delivered = connection.execute(
                    "SELECT COUNT(*) FROM discord_alert_delivery WHERE delivered_unix_ns IS NOT NULL").fetchone()[0]
            if delivered != 1:
                raise RuntimeError("initial Discord alert was not delivered")
            say("[7] Discord 1차 방어 알림 전송")
            deadline = time.monotonic() + 120
            while True:
                dry = json.loads(command([sys.executable, LLM, "--db", db,
                                         "--case-id", event["case_id"], "--policy", context["policy"],
                                         "--rpc-url", RPC, "--dry-run"], timeout=150))
                if dry.get("route") == "review":
                    break
                if time.monotonic() >= deadline:
                    raise RuntimeError(f"LLM follow-up never reached finalized review: {dry.get('reason')}")
                time.sleep(2)
            routed = json.loads(command([sys.executable, LLM, "--db", db,
                                         "--case-id", event["case_id"], "--policy", context["policy"],
                                         "--rpc-url", RPC, "--notify-discord"], timeout=180))
            if routed.get("llm_status") != "schema_validated" or not routed.get("discord_delivered"):
                raise RuntimeError(f"LLM follow-up or Discord delivery failed: "
                                   f"{routed.get('route')}/{routed.get('reason')}/{routed.get('llm_status')}")
            report["llm"] = {"status": routed["llm_status"], "discord_delivered": True}
            say("[8] Discord 2차 LLM 사후 분석 전송")
            report["passed"] = True
            say("\n결과: 미승인 업그레이드가 취소됐고, 프로그램 코드가 그대로입니다.")
    finally:
        if worker and worker.poll() is None:
            worker.terminate()
            try:
                worker.wait(timeout=5)
            except subprocess.TimeoutExpired:
                worker.kill()
                worker.wait(timeout=5)
        if buffer and not report.get("passed") and "proposal_id" in report:
            try:
                if ctl(context, "status", proposal_id).get("status") == "0":
                    ctl(context, "cancel", context["guardian"], proposal_id)
            except RuntimeError:
                pass
        (output / "report.json").write_text(json.dumps(report, indent=2,
                                                     ensure_ascii=False) + "\n")
    say(f"\n증거 파일: {output / 'report.json'}")


if __name__ == "__main__":
    try:
        main(sys.argv[1] if len(sys.argv) == 2 else "")
    except Exception as error:
        print(f"DEMO FAILED: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
        sys.exit(1)
