"""Read-only Devnet helpers for the project's controlled Token-2022 fee fixture."""

import base64
import hashlib
import json
import os
from pathlib import Path
import re
import ssl
import subprocess
import time
from urllib import request


ROOT = Path(os.environ.get("GUARDIAN_KIT_DIR", Path(__file__).resolve().parent.parent / "guardian-kit")).resolve()
RPC = "https://api.devnet.solana.com"
PROGRAM = "AwtA6nZsc7aJNvR5g4N6x1eSTLprYpLjkybhmHX3xetA"
MINT = "94LDQZ21A8ocE6rPcGXCcc2uuUqczBVze7fiAHoyQtxr"
CONFIG = "Gqj4hpqZ3Yg9z1GSLWELU3v4LAPSpEesov1iQgUWiMgN"
FEE_CLI = ROOT / "worker/target/debug/gf-fee"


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
    last_error = None
    for attempt in range(5):
        try:
            req = request.Request(RPC, data=body,
                                  headers={"Content-Type": "application/json"})
            with request.urlopen(req, timeout=15, context=ssl_context()) as response:
                result = json.load(response)
            if "error" in result:
                raise RuntimeError(f"RPC {method}: {result['error']}")
            return result["result"]
        except Exception as error:
            last_error = error
            if attempt < 4:
                time.sleep(min(2 ** attempt, 5))
    raise RuntimeError(f"RPC {method} failed: {last_error}")


def account(address, commitment="finalized"):
    result = rpc("getAccountInfo", [address, {"encoding": "base64",
                                              "commitment": commitment}])
    value = result["value"]
    if value is None:
        raise RuntimeError(f"missing Devnet account: {address}")
    return value["owner"], base64.b64decode(value["data"][0], validate=True)


def fee_config():
    owner, data = account(CONFIG, "confirmed")
    if owner != PROGRAM or len(data) != 412 or data[0] != 0xE1:
        raise RuntimeError("fee guard config does not match the controlled fixture")
    number = lambda start: int.from_bytes(data[start:start + 8], "little")
    return {"delay_slots": number(99), "next_id": number(107)}


def mint_hash():
    owner, data = account(MINT)
    if owner != "TokenzQdBNbLqP5VEhdkAS6EPFLC1PHnBqCXEpPxuEb":
        raise RuntimeError("controlled mint is not Token-2022")
    return hashlib.sha256(data).hexdigest()


def slot():
    return int(rpc("getSlot", [{"commitment": "confirmed"}]))


def cli(arguments, timeout=50):
    return subprocess.run([str(FEE_CLI), RPC, PROGRAM, MINT, *map(str, arguments)],
                          cwd=ROOT, text=True, capture_output=True, timeout=timeout)


def fields(output):
    return dict(re.findall(r"^([a-z_]+)=([^\n]+)$", output, re.M))


def status(proposal_id, commitment="confirmed"):
    command = "status-confirmed" if commitment == "confirmed" else "status"
    result = cli([command, proposal_id], timeout=20)
    return fields(result.stdout) if result.returncode == 0 else None


def wait_status(proposal_id, predicate, timeout=90, commitment="confirmed"):
    deadline = time.monotonic() + timeout
    latest = None
    while time.monotonic() < deadline:
        try:
            latest = status(proposal_id, commitment)
        except (OSError, subprocess.TimeoutExpired):
            pass
        if latest and predicate(latest):
            return latest
        time.sleep(1.5)
    raise TimeoutError(f"proposal {proposal_id} did not reach expected status: {latest}")


def wait_eta(eta, timeout=120):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            if slot() >= eta + 2:
                return
        except (OSError, RuntimeError):
            pass
        time.sleep(1.5)
    raise TimeoutError(f"timelock ETA slot {eta} did not arrive")


def signature(result):
    return fields(result.stdout).get("signature")


def finalized_signature(value, timeout=60):
    if not value:
        raise RuntimeError("transaction signature missing")
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            result = rpc("getSignatureStatuses", [[value],
                                                   {"searchTransactionHistory": True}])
            item = result["value"][0]
        except (OSError, RuntimeError):
            item = None
        if item and item.get("err") is not None:
            raise RuntimeError(f"Devnet transaction failed: {value}: {item['err']}")
        if item and item.get("confirmationStatus") == "finalized":
            return {"signature": value, "slot": item["slot"], "finalized": True}
        time.sleep(1.5)
    raise TimeoutError(f"Devnet transaction not finalized: {value}")


def wait_action_case(log_path, proposal_id, action, timeout=45):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        if log_path.exists():
            for line in log_path.read_text(errors="replace").splitlines():
                try:
                    event = json.loads(line)
                except json.JSONDecodeError:
                    continue
                if (event.get("kind") == "guardian_case"
                        and event.get("protocol") == "token_2022"
                        and event.get("program") == PROGRAM
                        and event.get("proposal_id") == proposal_id
                        and event.get("action") == action):
                    return event
        time.sleep(1)
    raise TimeoutError(f"worker did not record {action} for proposal {proposal_id}")
