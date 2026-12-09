#!/usr/bin/env python3
"""Disposable Solana Devnet DeFi operating-config demonstration.

The target is our own example program. No third-party protocol or real funds
are attacked. Terminal output is intentionally short enough for screen capture.
"""

import base64
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import ssl
import subprocess
import sys
import time
from urllib import request

from demo_alerts import try_llm_followup, wait_for_initial_alert


DEMO = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("GUARDIAN_KIT_DIR", DEMO.parent / "guardian-kit")).resolve()
FIXTURE = Path(os.environ.get("GUARDIAN_DEFI_FIXTURE_DIR",
                              DEMO.parent / "guardian-kit-demo/results/devnet-defi-current-20261208")).resolve()
RPC = "https://api.devnet.solana.com"
GENESIS = "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG"
CLI = ROOT / "worker/target/debug/gf"
WORKER = ROOT / "worker/target/debug/guardian-feed-worker"
CASES = ROOT / "scripts/guardian-cases.py"
LLM = ROOT / "scripts/guardian-llm-route.py"


def verified_ssl_context():
    if ssl.get_default_verify_paths().cafile is None:
        try:
            import certifi
        except ImportError:
            pass
        else:
            return ssl.create_default_context(cafile=certifi.where())
    return ssl.create_default_context()


def say(message=""):
    print(message, flush=True)


def rpc(method, params=None):
    body = json.dumps({"jsonrpc": "2.0", "id": 1, "method": method,
                       "params": params or []}).encode()
    last_error = None
    for attempt in range(5):
        try:
            req = request.Request(RPC, data=body,
                                  headers={"Content-Type": "application/json"})
            with request.urlopen(req, timeout=15, context=verified_ssl_context()) as response:
                payload = json.load(response)
            if "error" in payload:
                raise RuntimeError(str(payload["error"]))
            return payload["result"]
        except Exception as error:
            last_error = error
            time.sleep(min(2 ** attempt, 5))
    raise RuntimeError(f"Devnet RPC {method} failed: {last_error}")


def command(args, *, env=None, timeout=90):
    completed = subprocess.run(args, cwd=ROOT, env=env, text=True,
                               capture_output=True, timeout=timeout)
    if completed.returncode:
        raise RuntimeError(f"{' '.join(map(str, args[:3]))} failed: "
                           f"{completed.stderr[-400:]}")
    return completed.stdout


def cli(*args, operator_keys=True):
    env = os.environ.copy()
    env["GF_CONFIG_CONTEXT"] = str(FIXTURE / ".gf-config.json")
    if operator_keys:
        env.update(operator_environment())
    return command([str(CLI), "config", *map(str, args)], env=env)


def operator_environment():
    return {"GUARDIAN_OPERATOR_PUBKEYS": ",".join(
                command(["solana-keygen", "pubkey", str(FIXTURE / f"r{n}.json")]).strip()
                for n in (1, 2, 3)),
            "GUARDIAN_OPERATOR_THRESHOLD": "2"}


def fields(output):
    return dict(line.split("=", 1) for line in output.splitlines() if "=" in line)


def state():
    current = fields(cli("state", operator_keys=False))
    context = json.loads((FIXTURE / ".gf-config.json").read_text())
    state_address = context["state"]
    info = rpc("getAccountInfo", [state_address,
                                  {"encoding": "base64", "commitment": "finalized"}])
    value = info.get("value")
    if not value or value.get("owner") != context["target"]:
        raise RuntimeError("DeFi state missing or owned by another program")
    data = base64.b64decode(value["data"][0])
    return {"withdraw_cap": int(current["withdraw_cap"]),
            "admin": current["admin"], "state": state_address,
            "sha256": hashlib.sha256(data).hexdigest()}


def show_state(label, value):
    say(f"\n{label}")
    say(f"  출금 한도: {value['withdraw_cap']:,}")
    say(f"  설정 계정: {value['state']}")
    say(f"  설정 해시: {value['sha256'][:16]}…")


def wait_status(proposal_id, predicate, timeout=150):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        try:
            current = fields(cli("status", proposal_id))
            if predicate(current):
                return current
        except RuntimeError:
            pass
        time.sleep(1)
    raise RuntimeError(f"proposal #{proposal_id} did not reach expected status")


def wait_case(log_path, proposal_id, action, timeout=150):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        if log_path.exists():
            for line in log_path.read_text(errors="replace").splitlines():
                try:
                    item = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if (item.get("kind") == "guardian_case"
                        and item.get("protocol") == "defi_admin"
                        and item.get("proposal_id") == proposal_id
                        and item.get("action") == action):
                    return item
        time.sleep(1)
    raise RuntimeError(f"worker did not record {action} for proposal #{proposal_id}")


def case_command(db, *args):
    arguments = [sys.executable, str(CASES), "--db", str(db), *map(str, args)]
    for attempt in range(5):
        try:
            return command(arguments, timeout=120)
        except RuntimeError as error:
            if "HTTP Error 429" not in str(error) or attempt == 4:
                raise
            time.sleep(min(2 ** attempt, 8))


def llm_route(db, case_id, live):
    arguments = [sys.executable, str(LLM), "--db", str(db),
                 "--case-id", case_id, "--policy", str(FIXTURE / "policy.json"),
                 "--rpc-url", RPC, "--notify-discord" if live else "--dry-run"]
    for attempt in range(5):
        try:
            return json.loads(command(arguments, timeout=150))
        except RuntimeError as error:
            if "HTTP Error 429" not in str(error) or attempt == 4:
                raise
            time.sleep(min(2 ** attempt, 8))


def import_normal_approval(output_dir, cap):
    status = fields(cli("status"))
    deadline = rpc("getSlot", [{"commitment": "confirmed"}]) + 900
    request_file = output_dir / "approval-request.json"
    first_file = output_dir / "approval-one.json"
    signed_file = output_dir / "approval-two.json"
    cli("approval-request", "withdraw-cap", cap, deadline, request_file, 0)
    cli("approval-sign", request_file, FIXTURE / "r1.json", first_file)
    cli("approval-sign", first_file, FIXTURE / "r2.json", signed_file)
    cli("allow-next", signed_file)
    return int(status["next_id"])


def ensure_fixture():
    for path in (CLI, WORKER, CASES, LLM, FIXTURE / ".gf-config.json",
                 FIXTURE / "policy.json", *(FIXTURE / f"r{n}.json" for n in (1, 2, 3))):
        if not path.is_file():
            raise RuntimeError(f"missing demo prerequisite: {path}")
    if rpc("getGenesisHash") != GENESIS:
        raise RuntimeError("RPC is not Solana Devnet")
    context = json.loads((FIXTURE / ".gf-config.json").read_text())
    policy = json.loads((FIXTURE / "policy.json").read_text())
    if context["rpc"] != RPC or policy["rpc_url"] != RPC:
        raise RuntimeError("fixture RPC does not match Devnet")
    if len(policy.get("config_guards", [])) != 1:
        raise RuntimeError("fixture must contain exactly one DeFi guard")
    if policy["config_guards"][0]["program"] != context["guard"]:
        raise RuntimeError("worker policy and DeFi context disagree")
    status = fields(cli("status"))
    if status["released"] != "false" or int(status["delay_slots"]) != 300:
        raise RuntimeError("DeFi fixture is released or has a different timelock")
    return context, status


def main(mode):
    if mode not in ("attack", "normal", "view"):
        raise RuntimeError("usage: demo-defi-devnet.py attack|normal|view")
    if mode == "view":
        if not CLI.is_file() or not (FIXTURE / ".gf-config.json").is_file():
            raise RuntimeError("missing built CLI or private Devnet fixture")
        if rpc("getGenesisHash") != GENESIS:
            raise RuntimeError("RPC is not Solana Devnet")
        context = json.loads((FIXTURE / ".gf-config.json").read_text())
        if context.get("rpc") != RPC:
            raise RuntimeError("fixture RPC does not match Devnet")
        say("TRUSTKIT  |  SOLANA DEVNET  |  READ-ONLY STATE")
        say(f"가드 프로그램: {context['guard']}")
        show_state("현재 온체인 운영 설정", state())
        return
    if mode == "attack":
        if not os.environ.get("GUARDIAN_DISCORD_WEBHOOK_URL"):
            raise RuntimeError("Discord webhook missing in private .env")
        if not (os.environ.get("LLM_API_KEY") or os.environ.get("OPENROUTER_API_KEY")):
            raise RuntimeError("LLM API key missing in private .env")
    context, status = ensure_fixture()
    before = state()
    cap = (2 ** 64 - 1) if mode == "attack" else (11 if before["withdraw_cap"] != 11 else 12)
    output = DEMO / "results" / f"devnet-defi-{mode}-{datetime.now(timezone.utc):%Y%m%d-%H%M%S}"
    output.mkdir(parents=True, mode=0o700)
    output.chmod(0o700)
    log_path = output / "worker.log"
    db = output / "cases.sqlite"
    report = {"network": "solana-devnet", "fixture": "controlled DeFi example program",
              "mode": mode, "guard": context["guard"], "target": context["target"],
              "state": context["state"], "before": before, "requested_withdraw_cap": cap,
              "passed": False}
    say("=" * 68)
    say(f"TRUSTKIT  |  SOLANA DEVNET  |  DEFI {mode.upper()} DEMO")
    say("관리 대상: 프로젝트의 DeFi 운영 설정 예제 (실서비스 아님)")
    show_state("[1] 변경 전 온체인 설정", before)
    if mode == "normal":
        proposal_id = import_normal_approval(output, cap)
        say("\n[2] 운영팀 독립 키 2개로 변경값 사전 승인")
    else:
        proposal_id = int(status["next_id"])
    env = os.environ.copy()
    env.update(operator_environment())
    env["GUARDIAN_REPLAY_LOG_PATH"] = str(output / "cancel-replay.jsonl")
    env["GUARDIAN_ACTION_LOG_PATH"] = str(output / "action-replay.jsonl")
    with log_path.open("w") as log:
        worker = subprocess.Popen([str(WORKER), str(FIXTURE / "policy.json")],
                                  cwd=ROOT, env=env, stdin=subprocess.PIPE,
                                  stdout=log, stderr=subprocess.STDOUT, text=True)
        try:
            time.sleep(3)
            if worker.poll() is not None:
                raise RuntimeError("guardian worker exited at startup")
            step = "[3]" if mode == "normal" else "[2]"
            action_text = "승인된" if mode == "normal" else "미승인 최대값"
            say(f"\n{step} 운영키로 {action_text} 출금 한도 변경 제안: {cap:,}")
            proposed = fields(cli("propose", "withdraw-cap", cap))
            if int(proposed["proposal_id"]) != proposal_id:
                raise RuntimeError("another proposal changed the expected proposal ID")
            report["proposal_id"] = proposal_id
            say(f"  제안 #{proposal_id} Devnet 포함")
            action = "cancel" if mode == "attack" else "ack"
            expected = "1" if mode == "attack" else "0"
            result = wait_status(proposal_id, lambda item: item.get("status") == expected
                                 and (mode == "attack" or int(item.get("ack_expiry_slot", "0")) > 0))
            event = wait_case(log_path, proposal_id, action)
            if event["program"] != context["guard"] or event["subject"] != context["state"]:
                raise RuntimeError("worker case belongs to a different guard")
            report["case_id"] = event["case_id"]
            report["guardian_tx"] = event["evidence"]["signature"]
            if mode == "attack":
                say("\n[3] Guardian: 승인되지 않은 제안 자동 취소")
                case_command(db, "sync", "--log", log_path, "--rpc-url", RPC)
                case_command(db, "reinspect", "--rpc-url", RPC, "--once")
                wait_for_initial_alert(
                    db, GENESIS, event["case_id"], event["evidence"]["signature"],
                    lambda: case_command(db, "deliver", "--discord", "--once"),
                )
                say("[4] Discord 1차 방어 알림 전송")
                followup = try_llm_followup(
                    lambda: llm_route(db, event["case_id"], live=False),
                    lambda: llm_route(db, event["case_id"], live=True),
                )
                report["llm"] = {"status": followup["status"],
                                 "discord_delivered": followup["status"] == "delivered"}
                if followup["status"] == "delivered":
                    impact = followup["result"]["verdict"]["impact_assessment"]
                    report["llm"]["impact"] = impact
                    say(f"[5] Discord 2차 LLM 사후 분석 전송: 잠재 영향 {impact}")
                else:
                    say("[5] LLM 사후 분석 보류 · 온체인 방어 결과에는 영향 없음")
                after = state()
                show_state("[6] 공격 이후 온체인 설정", after)
                if before["sha256"] != after["sha256"] or after["withdraw_cap"] != before["withdraw_cap"]:
                    raise RuntimeError("DeFi operating setting changed after cancellation")
                say("\n결과: 공격 제안은 취소됐고, 출금 한도는 그대로입니다.")
            else:
                say("\n[4] Guardian: 사전 승인값과 일치 · 실행 허가")
                eta = int(result["eta_slot"])
                say(f"[5] 온체인 타임락 대기: ETA 슬롯 {eta}")
                end = time.monotonic() + 300
                while rpc("getSlot", [{"commitment": "confirmed"}]) < eta:
                    if time.monotonic() > end:
                        raise RuntimeError("Devnet did not reach proposal ETA")
                    time.sleep(2)
                cli("execute", proposal_id)
                wait_status(proposal_id, lambda item: item.get("status") == "2")
                case_command(db, "sync", "--log", log_path, "--rpc-url", RPC)
                case_command(db, "reinspect", "--rpc-url", RPC, "--once")
                routed = llm_route(db, event["case_id"], live=False)
                if routed.get("route") != "skip_llm" or routed.get("llm_called"):
                    raise RuntimeError("approved normal action unexpectedly reached LLM")
                report["llm_route"] = "skip_llm"
                after = state()
                show_state("[6] 정상 실행 이후 온체인 설정", after)
                if after["withdraw_cap"] != cap or before["sha256"] == after["sha256"]:
                    raise RuntimeError("approved change did not update the expected setting")
                say("\n결과: 승인된 한도만 반영됐고, 정상 변경은 LLM 분석을 건너뛰었습니다.")
            report["after"] = after
            report["passed"] = True
        finally:
            if worker.poll() is None:
                worker.terminate()
                try:
                    worker.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    worker.kill()
                    worker.wait(timeout=5)
            (output / "report.json").write_text(json.dumps(report, indent=2,
                                                             ensure_ascii=False) + "\n")
    say(f"\n증거 파일: {output / 'report.json'}")
    say("=" * 68)


if __name__ == "__main__":
    try:
        main(sys.argv[1] if len(sys.argv) == 2 else "")
    except Exception as error:
        print(f"DEMO FAILED: {type(error).__name__}: {error}", file=sys.stderr, flush=True)
        sys.exit(1)
