#!/usr/bin/env python3
"""Controlled Token-2022 fee-guard Devnet demonstration.

Only the project's disposable Token-2022 test mint is touched. This is not a
claim of a production exploit or a test against a third-party protocol.
"""

import json
import os
from pathlib import Path
import re
import sqlite3
import subprocess
import sys
import time
from datetime import datetime, timezone


DEMO = Path(__file__).resolve().parent
ROOT = Path(os.environ.get("GUARDIAN_KIT_DIR", DEMO.parent / "guardian-kit")).resolve()
FIXTURE = Path(os.environ.get("GUARDIAN_DEMO_FIXTURE_DIR",
                              DEMO.parent / "guardian-feed/results/devnet-current-20261206")).resolve()
import fee_chain as matrix
CASES = ROOT / "scripts/guardian-cases.py"
LLM = ROOT / "scripts/guardian-llm-route.py"


def say(message=""):
    print(message, flush=True)


def run_case_command(db, *arguments):
    command = [sys.executable, str(CASES), "--db", str(db), *map(str, arguments)]
    for attempt in range(5):
        completed = subprocess.run(command, cwd=ROOT, text=True,
                                   capture_output=True, timeout=90)
        if not completed.returncode:
            return completed.stdout
        if "HTTP Error 429" not in completed.stderr or attempt == 4:
            raise RuntimeError(f"case pipeline failed: {completed.stderr[-350:]}")
        time.sleep(min(2 ** attempt, 8))


def run_route(db, case_id, policy_path, live):
    command = [sys.executable, str(LLM), "--db", str(db), "--case-id", case_id,
               "--policy", str(policy_path), "--rpc-url", matrix.RPC,
               "--notify-discord" if live else "--dry-run"]
    for attempt in range(5):
        completed = subprocess.run(command, cwd=ROOT, text=True,
                                   capture_output=True, timeout=120)
        if not completed.returncode:
            return json.loads(completed.stdout)
        if "HTTP Error 429" not in completed.stderr or attempt == 4:
            raise RuntimeError(f"LLM route failed: {completed.stderr[-350:]}")
        time.sleep(min(2 ** attempt, 8))


def run_review_with_retry(db, case_id, policy_path, attempts=3):
    """Wait for finalized review, then retry only malformed free-model output.

    A validated response is sent to Discord once. Delivery errors are not
    retried here because the remote message might already have been accepted.
    """
    deadline = time.monotonic() + 90
    while True:
        ready = run_route(db, case_id, policy_path, live=False)
        if ready.get("route") == "review":
            break
        if ready.get("route") != "defer" or time.monotonic() >= deadline:
            raise RuntimeError(f"LLM review unavailable: {ready.get('route')}/{ready.get('reason')}")
        time.sleep(2)
    history = []
    for attempt in range(attempts):
        result = run_route(db, case_id, policy_path, live=True)
        history.append({key: result.get(key) for key in (
            "route", "reason", "model", "llm_status", "model_error", "discord_delivered")})
        if result.get("llm_status") == "schema_validated":
            if not result.get("discord_delivered"):
                raise RuntimeError("LLM verdict validated but Discord delivery was not confirmed")
            return result, history
        if result.get("llm_status") != "rejected_model_output":
            raise RuntimeError(f"LLM review changed state: {result.get('route')}/{result.get('reason')}")
        if attempt + 1 < attempts:
            time.sleep(2)
    return result, history


def mint_state():
    completed = subprocess.run(["spl-token", "display", "--program-2022",
                                "--url", "devnet", matrix.MINT], cwd=ROOT,
                               text=True, capture_output=True, timeout=40)
    if completed.returncode:
        raise RuntimeError(f"mint read failed: {completed.stderr[-250:]}")
    output = completed.stdout
    fields = {}
    for label, key in (("Current fee", "current_bps"),
                       ("Current maximum", "current_max"),
                       ("Upcoming fee", "upcoming_bps"),
                       ("Upcoming maximum", "upcoming_max")):
        match = re.search(rf"^\s*{re.escape(label)}:\s*(\d+)", output, re.M)
        if match is None:
            raise RuntimeError(f"unexpected spl-token output: {label} missing")
        fields[key] = int(match.group(1))
    fields["hash"] = matrix.mint_hash()
    return fields


def show_state(title, state):
    say(f"\n{title}")
    say(f"  현재 수수료: {state['current_bps']} bps / 최대 {state['current_max']:,}")
    say(f"  예약 수수료: {state['upcoming_bps']} bps / 최대 {state['upcoming_max']:,}")
    say(f"  Mint 데이터 SHA-256: {state['hash'][:16]}…")


def ensure_fixture():
    for name in ("fee_admin.json", "guardian.json", "policy.json"):
        if not (FIXTURE / name).is_file():
            raise RuntimeError(f"Devnet fixture missing: {name}; set GUARDIAN_DEMO_FIXTURE_DIR")
    for name in ("guardian-feed-worker", "gf-fee"):
        if not (ROOT / "worker/target/debug" / name).is_file():
            raise RuntimeError(f"build Guardian Kit binary first: {name}")
    # Both the RPC and account identity are hardcoded to the project's Devnet fixture.
    genesis = matrix.rpc("getGenesisHash", [])
    if genesis != "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG":
        raise RuntimeError("RPC is not Solana Devnet")
    guard = matrix.fee_config()
    if guard["delay_slots"] != 120:
        raise RuntimeError("Devnet fixture timelock differs from the tested 120 slots")
    return guard


def make_policy(output, proposal_id, mode, bps, maximum):
    base = json.loads((FIXTURE / "policy.json").read_text())
    approved = []
    if mode == "normal":
        approved = [{"id": proposal_id, "basis_points": bps,
                     "maximum_fee": maximum, "expires_at_slot": matrix.slot() + 20000,
                     "review_seconds": 0}]
    policy = {"rpc_url": matrix.RPC,
              "timelock_program": base["timelock_program"],
              "config_account": base["config_account"],
              "guardian_keypair": str(FIXTURE / "guardian.json"),
              "alert_webhook_url": None, "feed_stale_after_secs": 30,
              "policy_revision": 102, "approved_proposals": [],
              "fee_guards": [{"program": matrix.PROGRAM,
                              "config_account": matrix.CONFIG,
                              "mint": matrix.MINT,
                              "approved_changes": approved}]}
    path = output / "policy.json"
    path.write_text(json.dumps(policy, indent=2) + "\n")
    path.chmod(0o600)
    return path


def main(mode):
    if mode not in ("attack", "normal", "view"):
        raise RuntimeError("usage: demo-fee-devnet.py attack|normal|view")
    if mode == "view":
        if matrix.rpc("getGenesisHash") != "EtWTRABZaYq6iMfeYKouRu166VU2xqa1wcaWoxPkrZBG":
            raise RuntimeError("RPC is not Solana Devnet")
        say("TRUSTKIT  |  SOLANA DEVNET  |  TOKEN-2022 FEE STATE")
        say(f"테스트 Mint: {matrix.MINT}")
        show_state("현재 온체인 수수료 설정", mint_state())
        return
    if mode == "attack":
        if not os.environ.get("GUARDIAN_DISCORD_WEBHOOK_URL"):
            raise RuntimeError("Discord webhook missing; configure GUARDIAN_DEMO_ENV_FILE")
        if not (os.environ.get("LLM_API_KEY") or os.environ.get("OPENROUTER_API_KEY")):
            raise RuntimeError("LLM key missing; configure GUARDIAN_DEMO_ENV_FILE")
    guard = ensure_fixture()
    before = mint_state()
    proposal_id = guard["next_id"]
    if mode == "attack":
        bps, maximum = 9000, 1_000_000_000
    else:
        # An exact repeat of the already scheduled fee can execute successfully
        # without changing the mint. Choose a different safe fixture setting.
        bps, maximum = ((50, 200) if
                        (before["upcoming_bps"], before["upcoming_max"]) == (25, 100)
                        else (25, 100))
    timestamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    output = DEMO / "results" / f"devnet-{mode}-{timestamp}"
    output.mkdir(parents=True, mode=0o700)
    output.chmod(0o700)
    policy_path = make_policy(output, proposal_id, mode, bps, maximum)
    log_path = output / "worker.log"
    db = output / "cases.sqlite"
    report = {"network": "solana-devnet", "fixture": "controlled Token-2022 mint",
              "mode": mode, "program": matrix.PROGRAM, "mint": matrix.MINT,
              "proposal_id": proposal_id, "before": before,
              "requested_fee_bps": bps, "requested_maximum_fee": maximum,
              "passed": False}
    say("=" * 68)
    say(f"TRUSTKIT  |  SOLANA DEVNET  |  {mode.upper()} DEMO")
    say("관리 대상: 프로젝트의 테스트 Token-2022 mint (실서비스 아님)")
    show_state("[1] 변경 전 온체인 설정", before)
    env = os.environ.copy()
    env["GUARDIAN_REPLAY_LOG_PATH"] = str(output / "cancel-replay.jsonl")
    env["GUARDIAN_ACTION_LOG_PATH"] = str(output / "action-replay.jsonl")
    with log_path.open("w") as log:
        worker = subprocess.Popen([str(ROOT / "worker/target/debug/guardian-feed-worker"),
                                   str(policy_path)], cwd=ROOT, env=env,
                                  stdin=subprocess.PIPE, stdout=log,
                                  stderr=subprocess.STDOUT, text=True)
        try:
            time.sleep(3)
            if worker.poll() is not None:
                raise RuntimeError("guardian worker exited at startup")
            kind = "미승인 90% 수수료 변경" if mode == "attack" else "승인된 낮은 수수료 변경"
            say(f"\n[2] 운영키로 제안: {kind} ({bps:,} bps / 최대 {maximum:,})")
            proposed = matrix.cli(["propose", str(FIXTURE / "fee_admin.json"),
                                   str(bps), str(maximum)])
            if proposed.returncode or matrix.fields(proposed.stdout).get("proposal_id") != str(proposal_id):
                raise RuntimeError(f"proposal failed: {proposed.stderr[-300:]}")
            report["proposal_tx"] = matrix.finalized_signature(matrix.signature(proposed))
            say(f"  제안 #{proposal_id} Devnet 트랜잭션 확정")
            action = "cancel" if mode == "attack" else "ack"
            desired = (lambda item: item.get("status") == "1") if mode == "attack" else (
                lambda item: item.get("status") == "0" and int(item.get("ack_expiry_slot", "0")) > 0)
            status = matrix.wait_status(proposal_id, desired)
            event = matrix.wait_action_case(log_path, proposal_id, action)
            report["guardian_tx"] = matrix.finalized_signature(event["evidence"]["signature"])
            report["case_id"] = event["case_id"]
            if mode == "attack":
                say("\n[3] Guardian: 정책에 없는 제안 자동 취소 · Devnet 최종 확정")
                final = matrix.wait_status(proposal_id, lambda item: item.get("status") == "1",
                                           commitment="finalized")
                if final["status"] != "1":
                    raise RuntimeError("attack cancellation not finalized")
                run_case_command(db, "sync", "--log", log_path, "--rpc-url", matrix.RPC)
                run_case_command(db, "reinspect", "--rpc-url", matrix.RPC, "--once")
                run_case_command(db, "deliver", "--discord", "--once")
                with sqlite3.connect(db) as connection:
                    delivered = connection.execute(
                        "SELECT COUNT(*) FROM discord_alert_delivery WHERE delivered_unix_ns IS NOT NULL").fetchone()[0]
                if delivered != 1:
                    raise RuntimeError("initial Discord alert was not delivered")
                say("[4] Discord 1차 경보 전송 확인: 변경 제안 취소")
                after = mint_state()
                if before["hash"] != after["hash"]:
                    raise RuntimeError("mint changed after cancelled attack")
                report["defense_passed"] = True
                try:
                    llm, history = run_review_with_retry(db, event["case_id"], policy_path)
                    report["llm_attempts"] = history
                    if llm.get("llm_status") == "schema_validated":
                        report["llm"] = {"model": llm.get("model"), "route": llm["route"],
                                         "status": llm["llm_status"],
                                         "impact": llm["verdict"]["impact_assessment"],
                                         "discord_delivered": True}
                        say(f"[5] Discord 2차 LLM 사후 분석 전송 확인: 잠재 영향 {report['llm']['impact']}")
                    else:
                        detail = llm.get("model_error", "unknown validation error")
                        report["llm"] = {"status": llm.get("llm_status"), "error": detail,
                                         "discord_delivered": False}
                        say(f"[5] LLM 사후 분석 보류: {detail} (방어 결과에는 영향 없음)")
                except Exception as error:
                    report["llm"] = {"status": "unavailable", "error": str(error),
                                     "discord_delivered": False}
                    say(f"[5] LLM 사후 분석 보류: {error} (방어 결과에는 영향 없음)")
                show_state("[6] 공격 이후 온체인 설정", after)
                say("\n결과: Mint 설정 데이터가 공격 전과 동일합니다. 공격 제안은 실행되지 않았습니다.")
            else:
                say("\n[3] Guardian: 사전 승인값과 일치 · ACK 최종 확정")
                say("[4] 온체인 타임락 대기 중…")
                matrix.wait_eta(int(status["eta_slot"]))
                executed = matrix.cli(["execute", str(FIXTURE / "fee_admin.json"),
                                       str(proposal_id)])
                if executed.returncode:
                    raise RuntimeError(f"approved execution failed: {executed.stderr[-300:]}")
                report["execute_tx"] = matrix.finalized_signature(matrix.signature(executed))
                matrix.wait_status(proposal_id, lambda item: item.get("status") == "2",
                                   commitment="finalized")
                run_case_command(db, "sync", "--log", log_path, "--rpc-url", matrix.RPC)
                run_case_command(db, "reinspect", "--rpc-url", matrix.RPC, "--once")
                routed = run_route(db, event["case_id"], policy_path, live=False)
                if routed["route"] != "skip_llm" or routed["llm_called"]:
                    raise RuntimeError("normal execution unexpectedly reached the LLM")
                report["llm_route"] = routed["route"]
                say("[5] 정상 변경 실행 확정 · LLM 분석/경보 없이 통과")
                after = mint_state()
                show_state("[6] 정상 실행 이후 온체인 설정", after)
                if before["hash"] == after["hash"] or (
                    after["upcoming_bps"], after["upcoming_max"]) != (bps, maximum):
                    raise RuntimeError("approved fee change did not alter the expected mint fields")
                say("\n결과: 승인된 설정값만 실제 Mint에 반영됐습니다.")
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
        print(f"DEMO FAILED: {type(error).__name__}: {error}", file=sys.stderr,
              flush=True)
        sys.exit(1)
